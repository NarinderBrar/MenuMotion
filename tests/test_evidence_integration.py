"""Frozen source/profile binding, immutable previews and gateway-backed idempotency."""

import base64
import hashlib
import io
import json
import os
import struct
import zlib
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from menumotion_agent.local_model import LocalModel
from menumotion_api.evidence.api import create_preview, read_preview
from menumotion_api.evidence.loopback import create_local_preview, load_media
from menumotion_api.evidence.media import (
    MediaRequest,
    complete_media,
    enqueue_media,
    read_image,
    read_media,
)
from menumotion_api.intake import IntakeStart, RoundStart, start_intake, start_round_one
from menumotion_api.llm.api import read_gateway
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore, project_store
from menumotion_pipeline.queue import JobConflict, Queue
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic evidence reviewer")


def test_manuscript_text_is_owned_and_keeps_page_boundaries(core: ProjectStore) -> None:
    from menumotion_api.intake import read_manuscript

    project, _ = parsed_fixture(core, detailed_pages=True)
    result = read_manuscript(project, PROFILE, core)
    assert len(result["documents"]) == 1  # CSV and instruction files are not manuscript text.
    document = result["documents"][0]
    assert document["path"] == "manuscript.pdf"
    assert document["pages"] == [
        {"page": 1, "text": "Synthetic model output does not establish work extraction."},
        {"page": 2, "text": "Detailed second-page methods."},
        {"page": 3, "text": ""},
    ]
    with pytest.raises(ProjectNotFound):
        read_manuscript(project, LocalProfile(user_id=uuid4(), reviewer_name="Other"), core)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[current_local_profile] = lambda: PROFILE
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.get(f"/v1/projects/{project}/intake/manuscript")
        assert response.status_code == 200
        assert response.json() == result


def frozen_fixture(core: ProjectStore) -> tuple[UUID, UUID]:
    project, revision = parsed_fixture(core)
    result = start_round_one(project, RoundStart(revision=revision), PROFILE, core)
    assert result["status"] == "frozen"
    with core.connection() as conn:
        row = conn.execute(
            "SELECT id FROM frozen_intakes WHERE project_id=%s", (project,)
        ).fetchone()
        assert row is not None
        return project, UUID(str(row["id"]))


def parsed_fixture(core: ProjectStore, *, detailed_pages: bool = False) -> tuple[UUID, int]:
    """A parsed synthetic upload whose intake still needs the author's answers."""
    project = core.create("Synthetic evidence persistence", is_fixture=True)
    upload, snapshot = uuid4(), uuid4()
    quote = "Synthetic model output does not establish work extraction."
    rows: list[tuple[str, str, dict[str, Any]]] = [
        (
            "manuscript.pdf",
            "application/pdf",
            {
                "kind": "pdf",
                "extractable_text": True,
                "pages": 3 if detailed_pages else 1,
                "chunks": [
                    {"text": quote, "anchor": {"page": 1, "offset": 0, "layer": "native_pdf_text"}}
                ]
                + (
                    [{"text": "Detailed second-page methods.", "anchor": {"page": 2, "offset": 0}}]
                    if detailed_pages
                    else []
                ),
            },
        ),
        (
            "data.csv",
            "text/csv",
            {
                "kind": "csv",
                "row_count": 2,
                "columns": {"speed_um_per_s": {"type": "DOUBLE", "unit": "µm/s", "null_count": 0}},
                "issues": [],
            },
        ),
        (
            "instructions.md",
            "text/markdown",
            {
                "kind": "text",
                "chunks": [
                    {
                        "text": (
                            "## Video\nDescribe synthetic results.\n## Lab\n"
                            "Explore supplied model-output CSVs."
                        ),
                        "anchor": {"offset": 0},
                    }
                ],
            },
        ),
    ]
    artifacts = [
        (
            path,
            mime,
            report,
            core.put_artifact(
                project.id,
                (str(project.id) + path).encode(),
                mime=mime,
                kind="original",
                producer="synthetic-evidence-test",
            ),
        )
        for path, mime, report in rows
    ]
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        artifact = artifacts[0][3]
        conn.execute(
            "INSERT INTO uploads (id,project_id,object_key,filename,status,"
            "sha256,size_bytes,artifact_id) "
            "VALUES (%s,%s,%s,'synthetic.zip','complete',%s,%s,%s)",
            (
                upload,
                project.id,
                f"projects/{project.id}/uploads/{upload}/payload",
                artifact.sha256,
                artifact.size_bytes,
                artifact.id,
            ),
        )
        conn.execute(
            "INSERT INTO input_snapshots (id,project_id,upload_id,content_hash,manifest) "
            "VALUES (%s,%s,%s,%s,'{}')",
            (snapshot, project.id, upload, "sha256:" + "1" * 64),
        )
        for path, mime, report, artifact in artifacts:
            identity = uuid4()
            conn.execute(
                "INSERT INTO source_items (id,project_id,snapshot_id,artifact_id,role,metadata) "
                "VALUES (%s,%s,%s,%s,'unclassified',%s)",
                (
                    identity,
                    project.id,
                    snapshot,
                    artifact.id,
                    Jsonb({"path": path, "mime": mime, "stored_only": False}),
                ),
            )
            conn.execute(
                "INSERT INTO source_profiles (id,project_id,source_item_id,source_sha256,"
                "runtime_version,cache_key,report,report_artifact_id) "
                "VALUES (%s,%s,%s,%s,'synthetic-evidence-test',%s,%s,%s)",
                (
                    uuid4(),
                    project.id,
                    identity,
                    artifact.sha256,
                    artifact.sha256,
                    Jsonb(report),
                    artifact.id,
                ),
            )
    result = start_intake(
        project.id, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    return project.id, result["revision"]


def test_preview_keeps_unresolved_quotes_and_stable_dataset_ids(core: ProjectStore) -> None:
    project, intake = frozen_fixture(core)
    first = create_preview(project, intake, LOCAL_USER_ID, core, "synthetic-evidence-one")
    second = create_preview(project, intake, LOCAL_USER_ID, core, "synthetic-evidence-two")
    replay = create_preview(project, intake, LOCAL_USER_ID, core, "synthetic-evidence-one")
    assert first["id"] == second["id"] == replay["id"]
    report = first["document"]
    assert not report["planning_ready"] and report["quote_checks"][0]["matched"]
    assert len(report["pack"]["items"]) == 1 and report["pack"]["items"][0]["kind"] == "dataset"
    assert "evidence_label_unresolved" in {issue["code"] for issue in report["pack"]["unresolved"]}
    assert report["brief"]["findings"] == []
    with core.connection() as conn:
        count = conn.execute(
            "SELECT count(*) AS n FROM evidence_items WHERE project_id=%s", (project,)
        ).fetchone()
        assert count is not None and count["n"] == 1
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute("UPDATE evidence_packs SET document='{}' WHERE project_id=%s", (project,))
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute("UPDATE evidence_items SET document='{}' WHERE project_id=%s", (project,))


def test_no_frozen_intake_or_revision_change_cannot_start_evidence(core: ProjectStore) -> None:
    created = core.create("Synthetic not yet accepted", is_fixture=True)
    with pytest.raises(ProjectConflict):
        create_preview(created.id, uuid4(), LOCAL_USER_ID, core, "synthetic-no-intake")
    project, intake = frozen_fixture(core)
    with core.connection() as conn:
        conn.execute("UPDATE projects SET job_revision=job_revision+1 WHERE id=%s", (project,))
    with pytest.raises(ProjectConflict):
        create_preview(project, intake, LOCAL_USER_ID, core, "synthetic-stale-intake")


def test_foreign_owner_intake_and_pack_are_not_readable(core: ProjectStore) -> None:
    project, intake = frozen_fixture(core)
    other, foreign_intake = frozen_fixture(core)
    with pytest.raises(ProjectNotFound):
        create_preview(project, foreign_intake, LOCAL_USER_ID, core, "synthetic-wrong-intake")
    with pytest.raises(ProjectNotFound):
        create_preview(project, intake, uuid4(), core, "synthetic-wrong-owner")
    result = create_preview(other, foreign_intake, LOCAL_USER_ID, core, "synthetic-foreign-pack")
    with pytest.raises(ProjectNotFound):
        read_preview(project, result["id"], PROFILE, core)


def test_frozen_profile_identity_cannot_be_substituted(core: ProjectStore) -> None:
    project, intake = frozen_fixture(core)
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        frozen = conn.execute("SELECT * FROM frozen_intakes WHERE id=%s", (intake,)).fetchone()
        document = frozen["document"]
        document["report"]["files"][0]["profile_id"] = str(uuid4())
        replacement = uuid4()
        conn.execute(
            "INSERT INTO frozen_intakes (id,project_id,snapshot_id,content_hash,document) "
            "VALUES (%s,%s,%s,%s,%s)",
            (replacement, project, frozen["snapshot_id"], "sha256:" + "2" * 64, Jsonb(document)),
        )
    with pytest.raises(ProjectConflict):
        create_preview(project, replacement, LOCAL_USER_ID, core, "synthetic-profile-swap")


def test_evidence_http_boundary_and_shared_schema_document(core: ProjectStore) -> None:
    project, intake = frozen_fixture(core)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[current_local_profile] = lambda: PROFILE
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        path = f"/v1/projects/{project}/evidence-packs"
        headers = {"X-MenuMotion-Local-Request": "1", "Idempotency-Key": "synthetic-evidence-http"}
        result = client.post(path, json={"intake_id": str(intake)}, headers=headers)
        assert result.status_code == 201
        data = result.json()
        read = client.get(path + "/" + data["id"])
        assert read.status_code == 200 and read.headers["cache-control"] == "no-store"
        assert read.json()["document"]["pack"]["schema_version"] == "1.0.0"
        assert (
            client.post(
                path, json={"intake_id": str(intake), "proposal": {}}, headers=headers
            ).status_code
            == 422
        )
        assert (
            client.post(
                path,
                json={"intake_id": str(intake)},
                headers={**headers, "Origin": "https://foreign.invalid"},
            ).status_code
            == 403
        )


def media_job(core: ProjectStore) -> tuple[Queue, UUID, MediaRequest, dict[str, Any]]:
    project, intake = frozen_fixture(core)
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        document = conn.execute(
            "SELECT document FROM frozen_intakes WHERE id=%s", (intake,)
        ).fetchone()["document"]
    source = next(item for item in document["report"]["files"] if item["role"] == "manuscript")
    body = MediaRequest.model_validate(
        {
            "intake_id": intake,
            "selections": [{"source_id": source["source_id"], "kind": "page", "page": 1}],
        }
    )
    queue = Queue(core.settings.database_url)
    result = enqueue_media(project, body, PROFILE, queue, core)
    assert enqueue_media(project, body, PROFILE, queue, core)["job_id"] == result["job_id"]
    leased = queue.lease(queue.session("cpu", project))
    assert leased is not None and leased["id"] == result["job_id"]
    return queue, project, body, leased


def stage_media(core: ProjectStore, job: dict[str, Any], tamper: bool = False) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    raw = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\0\x12\x34\x56"))
        + chunk(b"IEND", b"")
    )
    selection = job["spec"]["selections"][0]
    sha = "sha256:" + hashlib.sha256(raw).hexdigest()
    report = {
        "version": "evidence-media-v1",
        "algorithm_hash": job["spec"]["algorithm_hash"],
        "pillow": "synthetic-test",
        "prepared": [
            {
                "source_sha256": selection["sha256"],
                "kind": selection["kind"],
                "page": 2 if tamper else 1,
                "box": selection["box"],
                "pixel_box": [0, 0, 1, 1],
                "source_dimensions": [1, 1],
                "dimensions": [1, 1],
                "sha256": sha,
                "size_bytes": len(raw),
                "path": "prepared-0.png",
            }
        ],
    }
    content = json.dumps(
        {"report": report, "blobs": [{"sha256": sha, "data": base64.b64encode(raw).decode()}]}
    ).encode()
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        key = conn.execute(
            "SELECT staging_key FROM job_attempts WHERE id=%s", (job["attempt_id"],)
        ).fetchone()["staging_key"]
    core.store.put_object(core.settings.s3_bucket, key, io.BytesIO(content), len(content))
    return raw


def test_media_is_private_immutable_and_deduplicates_without_reparenting(
    core: ProjectStore,
) -> None:
    queue, project, body, job = media_job(core)
    raw = stage_media(core, job)
    original = core.put_artifact(
        project,
        raw,
        mime="application/octet-stream",
        kind="original",
        producer="synthetic-original",
    )
    result = complete_media(job["id"], job["token"], queue, core)
    saved = read_media(project, job["id"], PROFILE, core)
    assert saved["id"] == result["run_id"]
    assert saved["items"][0]["artifact_id"] == original.id
    assert read_image(project, job["id"], 0, PROFILE, core).body == raw
    media, images = load_media(core, project, body.intake_id, LOCAL_USER_ID, [job["id"]])
    assert len(media) == len(images) == 1 and media[0]["job_id"] == str(job["id"])
    assert enqueue_media(project, body, PROFILE, queue, core)["job_id"] == job["id"]
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        row = conn.execute(
            "SELECT kind,producer FROM artifacts WHERE id=%s", (original.id,)
        ).fetchone()
        assert row == {"kind": "original", "producer": "synthetic-original"}
        assert not conn.execute(
            "SELECT 1 FROM artifact_parents WHERE artifact_id=%s", (original.id,)
        ).fetchone()
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "UPDATE evidence_media_items SET document='{}' WHERE run_id=%s", (result["run_id"],)
            )
    other, other_intake = frozen_fixture(core)
    with pytest.raises(ProjectConflict):
        load_media(core, other, other_intake, LOCAL_USER_ID, [job["id"]])
    with pytest.raises(ProjectNotFound):
        read_image(other, job["id"], 0, PROFILE, core)
    with pytest.raises(ProjectNotFound):
        read_media(project, job["id"], LocalProfile(user_id=uuid4(), reviewer_name="Other"), core)


@pytest.mark.parametrize("invalid", ["page", "cancel", "revision"])
def test_media_rejects_tampering_and_stale_attempts(core: ProjectStore, invalid: str) -> None:
    queue, project, _, job = media_job(core)
    stage_media(core, job, tamper=invalid == "page")
    if invalid == "cancel":
        queue.cancel(project, job["id"], LOCAL_USER_ID)
    elif invalid == "revision":
        with core.connection() as conn:
            conn.execute("UPDATE projects SET job_revision=job_revision+1 WHERE id=%s", (project,))
    with pytest.raises(JobConflict):
        complete_media(job["id"], job["token"], queue, core)
    with core.connection() as conn:
        assert not conn.execute(
            "SELECT id FROM evidence_media_runs WHERE project_id=%s", (project,)
        ).fetchone()


def test_media_selection_cannot_refer_to_foreign_or_stale_intake(core: ProjectStore) -> None:
    queue, project, body, job = media_job(core)
    foreign = body.model_copy(
        update={"selections": [body.selections[0].model_copy(update={"source_id": uuid4()})]}
    )
    with pytest.raises(ProjectConflict):
        enqueue_media(project, foreign, PROFILE, queue, core)
    with core.connection() as conn:
        conn.execute("UPDATE projects SET job_revision=job_revision+1 WHERE id=%s", (project,))
    with pytest.raises(ProjectConflict):
        enqueue_media(project, body, PROFILE, queue, core)


def test_local_semantic_preview_records_usage_and_reuses_stable_bundle(
    core: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, intake = frozen_fixture(core)
    model = LocalModel("synthetic:test", "a" * 64)
    monkeypatch.setattr(LocalModel, "installed", lambda name: model)
    calls = []

    def chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(args)
        return {
            "prompt_eval_count": 100,
            "prompt_eval_cached_count": 20,
            "eval_count": 10,
            "message": {"content": json.dumps({"selections": {"s0": "f"}})},
        }

    monkeypatch.setattr(LocalModel, "chat", chat)
    result = create_local_preview(project, intake, LOCAL_USER_ID, core, model.name)
    replay = create_local_preview(project, intake, LOCAL_USER_ID, core, model.name)
    assert result["id"] == replay["id"] and len(calls) == 1
    document = result["document"]
    # One verified finding is enough to plan; missing parts are warnings (2026-11-16).
    assert document["mode"] == "local_semantic_preview" and document["planning_ready"]
    assert not document["approved"]
    assert document["brief"]["findings"][0]["evidence_ids"]
    assert document["quote_checks"][0]["matched"]
    from menumotion_api.evidence.replay import reground

    regrounded = reground(project, result["id"], LOCAL_USER_ID, core)
    assert len(calls) == 1
    assert regrounded["document"]["grounding"]["new_model_calls"] == 0
    assert regrounded["document"]["quote_checks"][0]["matched"]
    assert not regrounded["document"]["approved"]
    with pytest.raises(ProjectNotFound):
        reground(project, result["id"], uuid4(), core)
    monkeypatch.setattr("menumotion_api.evidence.replay.SYSTEM", "Changed classifier input")
    with pytest.raises(ProjectConflict, match="does not cover"):
        reground(project, result["id"], LOCAL_USER_ID, core)
    audit = read_gateway(project, PROFILE, core)
    assert audit["mode"] == "local_fixture_and_loopback"
    assert not audit["external_provider_calls_enabled"] and audit["local_inference_observed"]
    assert audit["calls"][0]["tokens_in"] == 100
    assert audit["calls"][0]["cache_read_input_tokens"] == 20
    assert audit["budget"]["spent_microusd"] == audit["budget"]["held_microusd"] == 0


def test_foreign_local_span_never_enters_successful_cache(
    core: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, intake = frozen_fixture(core)
    model = LocalModel("synthetic:test", "a" * 64)
    monkeypatch.setattr(LocalModel, "installed", lambda name: model)
    content = json.dumps({"selections": {"s999": "f"}})
    monkeypatch.setattr(
        LocalModel,
        "chat",
        lambda *a, **kw: {
            "prompt_eval_count": 100,
            "eval_count": 10,
            "message": {"content": content},
        },
    )
    with pytest.raises(ProjectConflict, match="Evidence review stopped"):
        create_local_preview(project, intake, LOCAL_USER_ID, core, model.name)
    audit = read_gateway(project, PROFILE, core)
    assert audit["calls"][0]["error_code"] == "invalid_output"
    assert audit["calls"][0]["usage_confirmed"]
    with core.connection() as conn:
        assert not conn.execute(
            "SELECT 1 FROM llm_cache WHERE project_id=%s", (project,)
        ).fetchone()
        assert not conn.execute(
            "SELECT 1 FROM evidence_packs WHERE project_id=%s", (project,)
        ).fetchone()


def test_early_reading_fills_the_brief_and_storyboard_reuses_it(
    core: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api.evidence.reading import read_paper
    from menumotion_api.intake import view

    project, revision = parsed_fixture(core)
    model = LocalModel("synthetic:test", "a" * 64)
    monkeypatch.setattr(LocalModel, "installed", lambda name: model)
    calls = []

    def chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(args)
        return {
            "prompt_eval_count": 100,
            "eval_count": 10,
            "message": {"content": json.dumps({"selections": {"s0": "f"}})},
        }

    monkeypatch.setattr(LocalModel, "chat", chat)
    read_paper(core, project, LOCAL_USER_ID, model.name)
    assert len(calls) == 1
    with core.connection() as conn:
        reading = view(conn, project)["paper_reading"]
    assert reading["status"] == "succeeded" and reading["total"] == 1
    brief = reading["brief"]
    assert brief["findings"] == [
        {"text": "Synthetic model output does not establish work extraction.", "page": 1}
    ]
    assert (
        brief["problem"] is None
        and "No problem statement was found in the paper." in (brief["warnings"])
    )
    # Same sources: a second pass reads nothing.
    read_paper(core, project, LOCAL_USER_ID, model.name)
    assert len(calls) == 1
    # Storyboard: the evidence step asks the same page questions and is answered from the
    # gateway cache, so no page is read again.
    start_round_one(project, RoundStart(revision=revision), PROFILE, core)
    with core.connection() as conn:
        intake = conn.execute(
            "SELECT id FROM frozen_intakes WHERE project_id=%s", (project,)
        ).fetchone()
    assert intake is not None
    result = create_local_preview(project, UUID(str(intake["id"])), LOCAL_USER_ID, core, model.name)
    assert len(calls) == 1
    assert result["document"]["labels"] and result["document"]["brief_rules"] == "ai-labels-v1"


def test_failed_early_reading_can_be_retried_before_storyboard(
    core: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api.evidence.reading import read_paper
    from menumotion_api.intake import retry_paper_reading, view

    project, _ = parsed_fixture(core)
    model = LocalModel("synthetic:test", "a" * 64)
    monkeypatch.setattr(LocalModel, "installed", lambda name: model)
    replies = [RuntimeError("provider exited early"), {"selections": {"s0": "f"}}]

    def chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return {
            "prompt_eval_count": 100,
            "eval_count": 10,
            "message": {"content": json.dumps(reply)},
        }

    monkeypatch.setattr(LocalModel, "chat", chat)
    with pytest.raises(ProjectConflict):
        retry_paper_reading(project, PROFILE, core)  # Nothing has failed yet.
    read_paper(core, project, LOCAL_USER_ID, model.name)
    with core.connection() as conn:
        assert view(conn, project)["paper_reading"]["status"] == "failed"
    # Before the fix, a failed reading was never read again until Storyboard.
    read_paper(core, project, LOCAL_USER_ID, model.name)
    assert len(replies) == 1  # No second read happened.
    retried = retry_paper_reading(project, PROFILE, core)
    assert retried["paper_reading"] is None  # The page shows "Reading your paper…".
    read_paper(core, project, LOCAL_USER_ID, model.name)
    with core.connection() as conn:
        assert view(conn, project)["paper_reading"]["status"] == "succeeded"
        assert conn.execute(
            "SELECT 1 FROM project_events WHERE project_id=%s "
            "AND event_type='paper_reading.retry_requested'",
            (project,),
        ).fetchone()
    with pytest.raises(ProjectConflict):
        retry_paper_reading(project, PROFILE, core)  # Only a failed reading.
    with core.connection() as conn:
        conn.execute("UPDATE paper_readings SET status='failed' WHERE project_id=%s", (project,))
        for _ in range(2):
            conn.execute(
                "INSERT INTO project_events(project_id,event_type,payload) "
                "VALUES (%s,'paper_reading.retry_requested','{}')",
                (project,),
            )
    with pytest.raises(ProjectConflict, match="three times"):
        retry_paper_reading(project, PROFILE, core)  # Bounded: no endless retry loop.


def test_early_reading_drafts_video_and_lab_instructions(
    core: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api.evidence.instructions import FakeInstructionsProvider, draft_instructions
    from menumotion_api.evidence.reading import read_paper
    from menumotion_api.intake import view
    from menumotion_api.llm.gateway import Gateway

    project, _ = parsed_fixture(core)
    model = LocalModel("synthetic:test", "a" * 64)
    monkeypatch.setattr(LocalModel, "installed", lambda name: model)
    monkeypatch.setattr(
        LocalModel,
        "chat",
        lambda *a, **kw: {
            "prompt_eval_count": 100,
            "eval_count": 10,
            "message": {"content": json.dumps({"selections": {"s0": "f"}})},
        },
    )
    gateway = Gateway(core, {"fixture": FakeInstructionsProvider()})
    seen: list[dict[str, Any]] = []

    def drafter(brief: dict[str, Any], captions: list[str]) -> dict[str, str] | None:
        seen.append(brief)
        return draft_instructions(core, project, LOCAL_USER_ID, brief, captions, gateway)

    read_paper(core, project, LOCAL_USER_ID, model.name, drafter=drafter)
    assert seen and seen[0]["findings"]
    with core.connection() as conn:
        brief = view(conn, project)["paper_reading"]["brief"]
    assert brief["instructions"]["video"].startswith("Video: Show")
    assert brief["instructions"]["lab"].startswith("Lab: Show")
    assert brief["findings"], "the brief itself is kept"
