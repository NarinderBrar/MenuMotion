"""Atomic local handoff, immutable evidence and owner/revision boundaries in PostgreSQL."""

import hashlib
import os
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import HTTPException
from menumotion_api.intake import (
    IntakeEdit,
    IntakeStart,
    RoundStart,
    after_ingest,
    edit_intake,
    read_intake,
    start_intake,
    start_round_one,
)
from menumotion_api.intake_rules import Corrections, SourceCorrection
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore
from menumotion_pipeline.queue import Queue
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic intake reviewer")


def test_video_preferences_pause_ai_until_ingestion_and_confirmation(core: ProjectStore) -> None:
    from unittest.mock import Mock

    from menumotion_api.intake_dispatch import dispatch_project
    from menumotion_api.uploads import Preferences, ResearchVideoPreferences
    from scripts.dispatch_intake import waiting_projects

    project, upload, _, _ = seed(core)
    with core.connection() as conn:
        conn.execute(
            "UPDATE uploads SET preferences=%s WHERE id=%s",
            (Jsonb(Preferences(awaiting_video_preferences=True).model_dump()), upload),
        )
    current = start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    assert current["status"] == "needs_input"
    assert project not in {row["project_id"] for row in waiting_projects(core)}
    reader, paper_reader = Mock(), Mock()
    dispatch_project(core, project, LOCAL_USER_ID, reader=reader, paper_reader=paper_reader)
    reader.assert_not_called()
    paper_reader.assert_not_called()
    with pytest.raises(ProjectConflict, match="preferences"):
        start_round_one(project, RoundStart(revision=current["revision"]), PROFILE, core)
    selected = Preferences(
        duration_seconds=300,
        research_video=ResearchVideoPreferences(
            audience="students",
            technical_detail="accessible",
            narration="silent",
            sections=["Results", "Limitations"],
        ),
    )
    confirmed = start_intake(
        project,
        IntakeStart(upload_id=upload, preferences=selected),
        PROFILE,
        Queue(core.settings.database_url),
        core,
    )
    assert confirmed["corrections"]["duration_s"] == 300
    assert confirmed["corrections"]["narration"]["mode"] == "silent"
    # A lost response is safe to retry, even if AI reading has already started.
    again = start_intake(
        project,
        IntakeStart(upload_id=upload, preferences=selected),
        PROFILE,
        Queue(core.settings.database_url),
        core,
    )
    assert again["revision"] == confirmed["revision"]
    assert project in {row["project_id"] for row in waiting_projects(core)}
    dispatch_project(core, project, LOCAL_USER_ID, paper_reader=paper_reader)
    paper_reader.assert_called_once()


def test_cancel_planning_stops_dispatch_and_fences_late_handoff_after_resume(
    core: ProjectStore,
) -> None:
    from unittest.mock import Mock

    from menumotion_api.intake_dispatch import dispatch_project
    from menumotion_api.operations import cancel_operation, resume_operation

    project, upload, _, _ = seed(core)
    queue = Queue(core.settings.database_url)
    start_intake(project, IntakeStart(upload_id=upload), PROFILE, queue, core)
    start_round(project, core)
    cancel_operation(project, PROFILE, core, queue)
    evidence, planner = Mock(), Mock()
    dispatch_project(core, project, LOCAL_USER_ID, evidence=evidence, planner=planner)
    evidence.assert_not_called()
    planner.assert_not_called()
    assert read_intake(project, PROFILE, core)["planning_request"]["status"] == "not_started"
    resume_operation(project, PROFILE, core)

    def interrupted_evidence(*args: Any) -> dict[str, Any]:
        cancel_operation(project, PROFILE, core, queue)
        resume_operation(project, PROFILE, core)
        return {"id": uuid4(), "document": {"planning_ready": True}}

    dispatch_project(core, project, LOCAL_USER_ID, evidence=interrupted_evidence, planner=planner)
    planner.assert_not_called()
    assert read_intake(project, PROFILE, core)["planning_request"]["status"] == "queued"


def ready_preview(
    project_id: UUID,
    intake_id: UUID,
    owner_id: UUID,
    core: ProjectStore,
    key: str,
) -> dict[str, Any]:
    """Persist a synthetic ready bundle for dispatcher routing/recovery tests."""
    from menumotion_api.evidence.api import create_preview, persist_bundle

    pack = create_preview(project_id, intake_id, owner_id, core, key)
    with core.connection() as conn:
        intake = conn.execute(
            "SELECT * FROM frozen_intakes WHERE project_id=%s AND id=%s", (project_id, intake_id)
        ).fetchone()
    assert intake is not None
    return persist_bundle(
        project_id,
        intake_id,
        owner_id,
        core,
        intake,
        pack["gateway_request_id"],
        {**pack["document"], "planning_ready": True},
    )


def start_round(project: UUID, core: ProjectStore) -> dict[str, Any]:
    """The author presses Start round 1 (planning never starts by itself)."""
    current = read_intake(project, PROFILE, core)
    return start_round_one(project, RoundStart(revision=current["revision"]), PROFILE, core)


def test_duration_conflict_cannot_freeze_until_author_saves_consistent_prompt(
    core: ProjectStore,
) -> None:
    from unittest.mock import Mock

    from menumotion_api.planner.generated_video import generate_video
    from test_generated_video import document

    project, upload, _, _ = seed(core)
    current = start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    answers = Corrections(video="Create a 160-second cinematic video.", duration_s=60)
    current = edit_intake(
        project, IntakeEdit(revision=current["revision"], corrections=answers), PROFILE, core
    )
    assert not current["report"]["ready"]
    assert any(i["code"] == "duration_conflict" for i in current["report"]["issues"])
    gateway = Mock()
    with pytest.raises(ProjectConflict, match="60 s.*160 s"):
        generate_video(
            document(),
            store=core,
            project=project,
            owner=LOCAL_USER_ID,
            gateway=gateway,
            key="synthetic-duration-guard",
            detailed=True,
            treatments={},
        )
    gateway.run.assert_not_called()
    with pytest.raises(ProjectConflict, match="Resolve"):
        start_round(project, core)
    assert read_intake(project, PROFILE, core)["status"] == "needs_input"
    answers.video = "Create a 60-second cinematic video."
    current = edit_intake(
        project, IntakeEdit(revision=current["revision"], corrections=answers), PROFILE, core
    )
    assert current["report"]["ready"]
    frozen = start_round(project, core)
    assert frozen["status"] == "frozen"
    assert frozen["report"]["video"]["target_duration_s"] == 60
    assert frozen["report"]["instructions"]["video"] == answers.video


def seed(
    core: ProjectStore,
    *,
    missing_unit: bool = False,
    instructions: bool = True,
    profiles: bool = True,
    figures: list[dict[str, Any]] | None = None,
    manuscript: tuple[bytes, dict[str, Any]] | None = None,
) -> tuple[UUID, UUID, UUID, UUID]:
    project = core.create("Synthetic intake tests", is_fixture=True)
    upload_id, snapshot_id = uuid4(), uuid4()
    rows: list[tuple[str, str, dict[str, Any]]] = [
        (
            "manuscript.pdf",
            "application/pdf",
            manuscript[1]
            if manuscript
            else {"kind": "pdf", "pages": 1, "extractable_text": True, "issues": []},
        ),
        (
            "data.csv",
            "text/csv",
            {
                "kind": "csv",
                "row_count": 2,
                "columns": {
                    "speed": {
                        "type": "DOUBLE",
                        "unit": None if missing_unit else "µm/s",
                        "unit_source": "unresolved" if missing_unit else "data_dictionary",
                        "null_count": 0,
                    }
                },
                "issues": [
                    {"code": "missing_unit", "column": "speed", "confirmation_blocked": True}
                ]
                if missing_unit
                else [],
            },
        ),
    ]
    if instructions:
        rows.append(
            (
                "instructions.md",
                "text/markdown",
                {
                    "kind": "text",
                    "chunks": [
                        {
                            "text": (
                                "## Video\nDescribe.\n## Lab\nExplore supplied model-output CSVs."
                            ),
                            "anchor": {"offset": 0},
                        }
                    ],
                    "issues": [],
                },
            )
        )
    artifacts = [
        (
            path,
            mime,
            report,
            core.put_artifact(
                project.id,
                manuscript[0]
                if manuscript and path == "manuscript.pdf"
                else (str(project.id) + path).encode(),
                mime=mime,
                kind="original",
                producer="synthetic-intake-test",
            ),
        )
        for path, mime, report in rows
    ]
    data_id = uuid4()
    with core.connection() as conn:
        conn.execute(
            "INSERT INTO uploads (id,project_id,object_key,filename,status,"
            "sha256,size_bytes,artifact_id) VALUES "
            "(%s,%s,%s,'fixture.zip','complete',%s,%s,%s)",
            (
                upload_id,
                project.id,
                f"projects/{project.id}/uploads/{upload_id}/payload",
                artifacts[0][3].sha256,
                artifacts[0][3].size_bytes,
                artifacts[0][3].id,
            ),
        )
        conn.execute(
            "INSERT INTO input_snapshots (id,project_id,upload_id,content_hash,manifest) "
            "VALUES (%s,%s,%s,%s,'{}')",
            (snapshot_id, project.id, upload_id, "sha256:" + "1" * 64),
        )
        for path, mime, report, artifact in artifacts:
            identity = data_id if path == "data.csv" else uuid4()
            metadata = {
                "path": path,
                "mime": mime,
                "stored_only": False,
                "sha256": artifact.sha256,
                "size_bytes": artifact.size_bytes,
            }
            conn.execute(
                "INSERT INTO source_items (id,project_id,snapshot_id,artifact_id,role,metadata) "
                "VALUES (%s,%s,%s,%s,'unclassified',%s)",
                (identity, project.id, snapshot_id, artifact.id, Jsonb(metadata)),
            )
            if profiles:
                if figures and path == "manuscript.pdf":
                    from menumotion_api.parsing_figures import save_figures

                    report = save_figures(
                        conn,
                        core,
                        project.id,
                        {"sha256": artifact.sha256, "artifact_id": str(artifact.id)},
                        {**report, "figures": figures},
                    )
                cache = "sha256:" + hashlib.sha256(path.encode()).hexdigest()
                conn.execute(
                    "INSERT INTO source_profiles (id,project_id,source_item_id,source_sha256,"
                    "runtime_version,cache_key,report,report_artifact_id) "
                    "VALUES (%s,%s,%s,%s,'synthetic-test',%s,%s,%s)",
                    (
                        uuid4(),
                        project.id,
                        identity,
                        artifact.sha256,
                        cache,
                        Jsonb(report),
                        artifact.id,
                    ),
                )
    return project.id, upload_id, snapshot_id, data_id


def test_extracted_figures_autosave_without_overwriting_instructions_and_freeze(
    core: ProjectStore,
) -> None:
    import base64
    import io

    from menumotion_api.evidence.api import create_preview, figure_image
    from menumotion_api.intake import FigureEdit, edit_figure
    from PIL import Image

    crops = []
    raw_images = []
    for index, color in enumerate(["red", "blue"], start=1):
        output = io.BytesIO()
        Image.new("RGB", (24, 16), color).save(output, format="PNG")
        raw = output.getvalue()
        raw_images.append(raw)
        crops.append(
            {
                "png_base64": base64.b64encode(raw).decode(),
                "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
                "caption": f"Figure {index}. Synthetic extracted diagram.",
                "page": 1,
                "bbox": {"l": 0.0, "t": 0.0, "r": 1.0, "b": 1.0},
                "width": 24,
                "height": 16,
            }
        )
    project, upload, _, _ = seed(core, figures=crops)
    current = start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    figures = current["report"]["figures"]
    assert len(figures) == 2 and all(figure["treatment"] == "original" for figure in figures)
    assert (
        figure_image(project, UUID(figures[0]["artifact_id"]), PROFILE, core).body == raw_images[0]
    )
    # Projects ingested before this feature still expose their stored parser crops.
    with core.connection() as conn:
        conn.execute(
            "UPDATE intake_sessions SET report=report-'figures' WHERE project_id=%s", (project,)
        )
    current = read_intake(project, PROFILE, core)
    assert current["report"]["figures"] == figures
    current = edit_intake(
        project,
        IntakeEdit(
            revision=current["revision"],
            corrections=Corrections(
                video="Keep my custom instructions.", lab="Explore model-output data."
            ),
        ),
        PROFILE,
        core,
    )
    stale_revision = current["revision"]
    current = edit_figure(
        project,
        FigureEdit(revision=current["revision"], figure_id=figures[0]["id"], treatment="exclude"),
        PROFILE,
        core,
    )
    assert current["corrections"]["video"] == "Keep my custom instructions."
    assert (
        read_intake(project, PROFILE, core)["corrections"]["figures"][figures[0]["id"]] == "exclude"
    )
    with pytest.raises(ProjectConflict, match="changed"):
        edit_figure(
            project,
            FigureEdit(revision=stale_revision, figure_id=figures[1]["id"], treatment="animate"),
            PROFILE,
            core,
        )
    with pytest.raises(HTTPException) as error:
        edit_figure(
            project,
            FigureEdit(
                revision=current["revision"], figure_id="fig-" + "0" * 32, treatment="original"
            ),
            PROFILE,
            core,
        )
    assert error.value.status_code == 422
    current = edit_figure(
        project,
        FigureEdit(revision=current["revision"], figure_id=figures[1]["id"], treatment="animate"),
        PROFILE,
        core,
    )
    current = edit_figure(
        project,
        FigureEdit(
            revision=current["revision"], figure_id=figures[1]["id"], treatment="animate_original"
        ),
        PROFILE,
        core,
    )
    frozen = start_round(project, core)
    assert [figure["treatment"] for figure in frozen["report"]["figures"]] == [
        "exclude",
        "animate_original",
    ]
    pack = create_preview(
        project,
        frozen["planning_request"]["intake_id"],
        LOCAL_USER_ID,
        core,
        "all-extracted-figures",
    )
    # Exclusion is a video choice, so the image evidence remains intact for lab/page use.
    assert (
        len([item for item in pack["document"]["pack"]["items"] if item["kind"] == "figure"]) == 2
    )
    with pytest.raises(ProjectConflict, match="before"):
        edit_figure(
            project,
            FigureEdit(
                revision=frozen["revision"], figure_id=figures[1]["id"], treatment="original"
            ),
            PROFILE,
            core,
        )
    from menumotion_api.intake import reopen_intake
    from menumotion_api.operation_control import OperationCancelled, operation_scope
    from menumotion_api.operations import cancel_operation, resume_operation

    with pytest.raises(ProjectConflict, match="Cancel"):
        reopen_intake(project, RoundStart(revision=frozen["revision"]), PROFILE, core)
    with operation_scope(core, project):
        cancel_operation(project, PROFILE, core, Queue(core.settings.database_url))
        assert read_intake(project, PROFILE, core)["can_reopen"]
        with pytest.raises(ProjectConflict, match="changed"):
            reopen_intake(project, RoundStart(revision=frozen["revision"] - 1), PROFILE, core)
        with pytest.raises(ProjectNotFound):
            reopen_intake(
                project,
                RoundStart(revision=frozen["revision"]),
                LocalProfile(user_id=uuid4(), reviewer_name="Other owner"),
                core,
            )
        reopened = reopen_intake(project, RoundStart(revision=frozen["revision"]), PROFILE, core)
        # A late result from the cancelled planner stays fenced even after editing resumes.
        from menumotion_api.operation_control import check_operation

        with core.connection() as conn, pytest.raises(OperationCancelled):
            check_operation(conn, project)
    assert reopened["status"] == "needs_input"
    assert reopened["planning_request"] is None
    assert reopened["corrections"] == frozen["corrections"]
    assert reopened["snapshot_id"] == frozen["snapshot_id"]
    assert resume_operation(project, PROFILE, core)["cancelled"] is False
    assert read_intake(project, PROFILE, core)["planning_request"] is None
    edited = edit_figure(
        project,
        FigureEdit(revision=reopened["revision"], figure_id=figures[1]["id"], treatment="original"),
        PROFILE,
        core,
    )
    restarted = start_round(project, core)
    assert edited["corrections"]["figures"][figures[1]["id"]] == "original"
    assert restarted["planning_request"]["id"] != frozen["planning_request"]["id"]
    with core.connection() as raw_conn:
        history: Any = raw_conn
        old = history.execute(
            "SELECT document FROM frozen_intakes WHERE id=%s",
            (frozen["planning_request"]["intake_id"],),
        ).fetchone()
        assert old is not None
        assert old["document"]["report"]["figures"][1]["treatment"] == "animate_original"
        assert history.execute(
            "SELECT payload->'planning_requests'->0->>'id' AS id FROM project_events "
            "WHERE project_id=%s AND event_type='intake.reopened'",
            (project,),
        ).fetchone()["id"] == str(frozen["planning_request"]["id"])


def test_clean_intake_waits_for_start_then_freezes_once(core: ProjectStore) -> None:
    project, upload, _, _ = seed(core)
    result = start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    # Ready, but planning does not start by itself (owner decision 2026-11-12).
    assert result["status"] == "needs_input" and result["report"]["ready"]
    assert result["planning_request"] is None
    assert core.get(project).status == "needs_input"
    with pytest.raises(ProjectConflict):
        start_round_one(project, RoundStart(revision=result["revision"] + 1), PROFILE, core)
    result = start_round(project, core)
    assert result["status"] == "frozen"
    assert result["planning_request"]["status"] == "queued"
    assert core.get(project).status == "planning"
    assert read_intake(project, PROFILE, core)["planning_request"] == result["planning_request"]
    with core.connection() as conn:
        count = conn.execute(
            "SELECT count(*) AS n FROM planning_requests WHERE project_id=%s", (project,)
        ).fetchone()
        assert count is not None and count["n"] == 1
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute("UPDATE frozen_intakes SET document='{}' WHERE project_id=%s", (project,))
    with pytest.raises(ProjectConflict):
        edit_intake(
            project,
            IntakeEdit(revision=result["revision"], corrections=Corrections()),
            PROFILE,
            core,
        )


def test_t3_patch_clears_only_corrected_unit_and_freezes_without_reparse(
    core: ProjectStore,
) -> None:
    project, upload, _, source_id = seed(core, missing_unit=True)
    result = start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    assert result["status"] == "needs_input"
    assert result["report"]["issues"][0]["code"] == "missing_unit"
    change = Corrections(sources={str(source_id): SourceCorrection(units={"speed": "µm/s"})})
    ready = edit_intake(
        project, IntakeEdit(revision=result["revision"], corrections=change), PROFILE, core
    )
    assert ready["status"] == "needs_input" and ready["report"]["ready"]
    frozen = start_round(project, core)
    assert frozen["status"] == "frozen"
    with core.connection() as conn:
        original = conn.execute(
            "SELECT report FROM source_profiles WHERE source_item_id=%s", (source_id,)
        ).fetchone()
        assert original is not None and isinstance(original["report"], dict)
        assert original["report"]["columns"]["speed"]["unit"] is None
        count = conn.execute(
            "SELECT count(*) AS n FROM jobs WHERE project_id=%s", (project,)
        ).fetchone()
        assert count is not None and count["n"] == 0


def test_t13_missing_instructions_block_until_typed(core: ProjectStore) -> None:
    project, upload, _, _ = seed(core, instructions=False)
    result = start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    assert result["status"] == "needs_input"
    assert "missing_instructions" in {issue["code"] for issue in result["report"]["issues"]}
    result = edit_intake(
        project,
        IntakeEdit(
            revision=result["revision"], corrections=Corrections(video="Describe.", lab="Explore.")
        ),
        PROFILE,
        core,
    )
    # 3.10.2a/b: typed instructions count like an uploaded file.
    assert "missing_instructions" not in {issue["code"] for issue in result["report"]["issues"]}
    assert result["report"]["instructions_source"] == "author"


def test_stale_edits_and_foreign_sources_are_rejected_atomically(core: ProjectStore) -> None:
    project, upload, _, _ = seed(core, missing_unit=True)
    result = start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    with pytest.raises(ProjectConflict):
        edit_intake(
            project,
            IntakeEdit(revision=result["revision"] + 1, corrections=Corrections()),
            PROFILE,
            core,
        )
    with pytest.raises(HTTPException) as invalid:
        edit_intake(
            project,
            IntakeEdit(
                revision=result["revision"],
                corrections=Corrections(
                    sources={str(uuid4()): SourceCorrection(role="manuscript")}
                ),
            ),
            PROFILE,
            core,
        )
    assert invalid.value.status_code == 422
    assert read_intake(project, PROFILE, core)["revision"] == result["revision"]
    with core.connection() as conn:
        conn.execute("UPDATE projects SET job_revision=job_revision+1 WHERE id=%s", (project,))
    with pytest.raises(ProjectConflict):
        edit_intake(
            project,
            IntakeEdit(revision=result["revision"], corrections=Corrections()),
            PROFILE,
            core,
        )


def test_other_owners_and_deleting_projects_cannot_read_or_edit(core: ProjectStore) -> None:
    project, upload, _, _ = seed(core, missing_unit=True)
    start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    foreign = LocalProfile(user_id=uuid4(), reviewer_name="Other synthetic reviewer")
    with pytest.raises(ProjectNotFound):
        read_intake(project, foreign, core)
    with core.connection() as conn:
        conn.execute("UPDATE projects SET status='deleting' WHERE id=%s", (project,))
    with pytest.raises(ProjectConflict):
        read_intake(project, PROFILE, core)


def test_accepted_snapshot_queues_one_scoped_parse(core: ProjectStore) -> None:
    project, upload, snapshot, _ = seed(core, profiles=False)
    queue = Queue(core.settings.database_url)
    first = start_intake(project, IntakeStart(upload_id=upload), PROFILE, queue, core)
    second = start_intake(project, IntakeStart(upload_id=upload), PROFILE, queue, core)
    assert first["status"] == second["status"] == "parsing"
    assert len(second["jobs"]) == 1 and second["jobs"][0]["kind"] == "parse_sources"
    with core.connection() as conn:
        # A completion for a different upload/snapshot cannot change the active session.
        after_ingest(conn, project, uuid4(), snapshot, queue, core)
    assert read_intake(project, PROFILE, core)["revision"] == second["revision"]


def test_finish_dispatch_serializes_and_records_no_route(core: ProjectStore) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from menumotion_api.intake_dispatch import dispatch_project

    project_id, upload_id, _, _ = seed(core)
    start_intake(
        project_id,
        IntakeStart(upload_id=upload_id),
        PROFILE,
        Queue(core.settings.database_url),
        core,
    )
    start_round(project_id, core)
    entered, release = Event(), Event()
    calls = []

    def evidence(*args: Any) -> dict[str, Any]:
        calls.append(args)
        entered.set()
        assert release.wait(5)
        return ready_preview(*args)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(
            dispatch_project, core, project_id, LOCAL_USER_ID, evidence=evidence
        )
        assert entered.wait(5)
        second = executor.submit(
            dispatch_project, core, project_id, LOCAL_USER_ID, evidence=evidence
        )
        second.result(timeout=5)
        release.set()
        first.result(timeout=5)
    dispatch_project(core, project_id, LOCAL_USER_ID, evidence=evidence)
    assert len(calls) == 1
    result = read_intake(project_id, PROFILE, core)
    assert result["status"] == "frozen"
    assert result["planning_request"]["status"] == "not_started"
    assert "no API-safe planner route" in result["planning_request"]["message"]


def test_api_loop_leaves_queued_planning_to_the_host_dispatcher(core: ProjectStore) -> None:
    """The in-API loop has no planner; it must not build evidence for queued requests."""
    from menumotion_api.intake_dispatch import dispatch_once

    project_id, upload_id, _, _ = seed(core)
    start_intake(
        project_id,
        IntakeStart(upload_id=upload_id),
        PROFILE,
        Queue(core.settings.database_url),
        core,
    )
    start_round(project_id, core)
    dispatch_once(core)
    result = read_intake(project_id, PROFILE, core)
    assert result["planning_request"]["status"] == "queued"
    with core.connection() as conn:
        packs: Any = conn.execute(
            "SELECT count(*) AS n FROM evidence_packs WHERE project_id=%s", (project_id,)
        ).fetchone()
    assert packs["n"] == 0


def test_host_dispatcher_ignores_a_pack_from_another_evidence_route(core: ProjectStore) -> None:
    """An unready fixture pack must not block the real evidence route."""
    from menumotion_api.evidence.api import create_preview
    from menumotion_api.intake_dispatch import dispatch_project

    project_id, upload_id, _, _ = seed(core)
    start_intake(
        project_id,
        IntakeStart(upload_id=upload_id),
        PROFILE,
        Queue(core.settings.database_url),
        core,
    )
    start_round(project_id, core)
    with core.connection() as conn:
        handoff: Any = conn.execute(
            "SELECT intake_id FROM planning_requests WHERE project_id=%s", (project_id,)
        ).fetchone()
    intake_id: UUID = handoff["intake_id"]
    stale = create_preview(project_id, intake_id, LOCAL_USER_ID, core, "stale-fixture")
    assert stale["document"]["mode"] == "extractive_preview"
    calls = []

    def evidence(*args: Any) -> dict[str, Any]:
        from menumotion_api.evidence.api import persist_bundle

        calls.append(args)
        with core.connection() as conn:
            intake: Any = conn.execute(
                "SELECT * FROM frozen_intakes WHERE project_id=%s AND id=%s",
                (project_id, intake_id),
            ).fetchone()
        document = {**stale["document"], "planning_ready": True}
        document["mode"] = "local_semantic_preview"
        return persist_bundle(
            project_id,
            intake_id,
            LOCAL_USER_ID,
            core,
            intake,
            stale["gateway_request_id"],
            document,
        )

    dispatch_project(
        core,
        project_id,
        LOCAL_USER_ID,
        evidence=evidence,
        planner=lambda *args: {},
        evidence_mode="local_semantic_preview",
    )
    assert len(calls) == 1
    result = read_intake(project_id, PROFILE, core)
    assert result["planning_request"]["status"] == "succeeded"


def test_concurrent_start_freezes_and_hands_off_once(core: ProjectStore) -> None:
    from concurrent.futures import ThreadPoolExecutor

    project_id, upload_id, _, data_id = seed(core, missing_unit=True)
    queue = Queue(core.settings.database_url)
    current = start_intake(project_id, IntakeStart(upload_id=upload_id), PROFILE, queue, core)
    with pytest.raises(ProjectConflict, match="Resolve the listed issues"):
        start_round(project_id, core)
    edit = IntakeEdit(
        revision=current["revision"],
        corrections=Corrections(sources={str(data_id): SourceCorrection(units={"speed": "µm/s"})}),
    )
    ready = edit_intake(project_id, edit, PROFILE, core)
    assert ready["status"] == "needs_input" and ready["report"]["ready"]
    start = RoundStart(revision=ready["revision"])

    def save() -> str:
        try:
            return str(start_round_one(project_id, start, PROFILE, core)["status"])
        except ProjectConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(lambda _: save(), range(2))) == ["conflict", "frozen"]
    with core.connection() as conn:
        row = conn.execute(
            "SELECT count(*) AS n FROM planning_requests WHERE project_id=%s", (project_id,)
        ).fetchone()
        assert row is not None and row["n"] == 1


def test_role_suggestion_is_audited_and_requires_author_decision(core: ProjectStore) -> None:
    from menumotion_api.intake_dispatch import dispatch_project

    project_id, upload_id, _, _ = seed(core)
    with core.connection() as conn:
        conn.execute(
            "UPDATE source_items SET metadata=jsonb_set(metadata,'{path}',%s) "
            "WHERE project_id=%s AND metadata->>'path'='manuscript.pdf'",
            (Jsonb("unclassified.pdf"), project_id),
        )
    start_intake(
        project_id,
        IntakeStart(upload_id=upload_id),
        PROFILE,
        Queue(core.settings.database_url),
        core,
    )
    dispatch_project(core, project_id, LOCAL_USER_ID)
    current = read_intake(project_id, PROFILE, core)
    assert current["status"] == "needs_input"
    paper = next(file for file in current["report"]["files"] if file["path"] == "unclassified.pdf")
    assert paper["role"] is None and paper["role_suggestion"]["role"] == "supporting_text"
    with pytest.raises(ProjectConflict, match="Accept or reject"):
        edit_intake(
            project_id,
            IntakeEdit(
                revision=current["revision"],
                corrections=Corrections(
                    sources={paper["source_id"]: SourceCorrection(role="manuscript")}
                ),
            ),
            PROFILE,
            core,
        )
    edit_intake(
        project_id,
        IntakeEdit(
            revision=current["revision"],
            corrections=Corrections(
                sources={
                    paper["source_id"]: SourceCorrection(
                        role="manuscript", role_suggestion_decision="rejected"
                    )
                }
            ),
        ),
        PROFILE,
        core,
    )
    frozen = start_round(project_id, core)
    assert frozen["status"] == "frozen"
    with core.connection() as conn:
        calls = conn.execute(
            "SELECT stage FROM llm_calls WHERE project_id=%s", (project_id,)
        ).fetchall()
        assert [call["stage"] for call in calls] == ["ambiguous_roles"]


def test_configured_dispatch_runs_evidence_then_plan_once(core: ProjectStore) -> None:
    from menumotion_api.intake_dispatch import dispatch_project

    project_id, upload_id, _, _ = seed(core)
    start_intake(
        project_id,
        IntakeStart(upload_id=upload_id),
        PROFILE,
        Queue(core.settings.database_url),
        core,
    )
    start_round(project_id, core)
    order: list[str] = []

    def evidence(*args: Any) -> dict[str, Any]:
        order.append("evidence")
        return ready_preview(*args)

    def planner(*args: Any) -> dict[str, Any]:
        order.append("plan")
        return {}

    for _ in range(2):
        dispatch_project(core, project_id, LOCAL_USER_ID, evidence=evidence, planner=planner)
    assert order == ["evidence", "plan"]
    assert read_intake(project_id, PROFILE, core)["planning_request"]["status"] == "succeeded"


@pytest.mark.parametrize(
    "kind,field", [("safe_ingest", "upload_id"), ("parse_sources", "snapshot_id")]
)
def test_recovered_intake_step_supersedes_failed_job_without_losing_history(
    core: ProjectStore, kind: str, field: str
) -> None:
    project, upload, snapshot, _ = seed(core)
    queue = Queue(core.settings.database_url)
    start_intake(project, IntakeStart(upload_id=upload), PROFILE, queue, core)
    spec = {field: str(upload if field == "upload_id" else snapshot)}
    with core.connection() as conn:
        old = queue.enqueue(conn, project, key="failed-original", kind=kind, spec=spec)
        conn.execute(
            "UPDATE jobs SET status='failed',error='Worker reported failure',"
            "created_at=clock_timestamp()-interval '1 minute' WHERE id=%s",
            (old["id"],),
        )
        replacement = queue.enqueue(conn, project, key="successful-recovery", kind=kind, spec=spec)
        conn.execute("UPDATE jobs SET status='succeeded' WHERE id=%s", (replacement["id"],))
        # A newer job for a different input must not replace this step's status.
        unrelated = queue.enqueue(
            conn, project, key="different-input", kind=kind, spec={field: str(uuid4())}
        )
        conn.execute("UPDATE jobs SET status='failed' WHERE id=%s", (unrelated["id"],))
    current = read_intake(project, PROFILE, core)
    assert [(job["id"], job["status"]) for job in current["jobs"]] == [
        (replacement["id"], "succeeded")
    ]
    with core.connection() as conn:
        original = conn.execute("SELECT status FROM jobs WHERE id=%s", (old["id"],)).fetchone()
        assert original is not None and original["status"] == "failed"
        # A genuine current failure must still be visible.
        conn.execute("UPDATE jobs SET status='failed' WHERE id=%s", (replacement["id"],))
    assert read_intake(project, PROFILE, core)["jobs"][0]["status"] == "failed"
