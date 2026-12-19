"""Tasks 4.7.8–4.7.9: per-chapter lab thumbnails from the real lab bundle.

A chapter's thumbnail identity is a content hash of everything the lab runtime uses to
draw that chapter (chapter, its chart, the lab parameters, the lab label, the bound
canonical result hashes and the lab bundle digest). Requesting previews enqueues a
sandboxed `lab_thumbnail` job only for chapters whose hash has no thumbnail yet, so an
edit re-renders only the chapter it changes. Chapters without a chart get an immediate
"unsupported" placeholder carrying the planner's suggested alternative. Each finished or
placeholder thumbnail emits `lab_chapter_preview_ready`.
"""

import base64
import binascii
import io
import json
import re
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from menumotion_agent.lab_thumbnail import (
    SAFE_FAILURES,
    THUMBNAIL_VERSION,
    ThumbnailFailure,
    bundle_digest,
    sha256,
    validate_png,
)
from menumotion_agent.lab_thumbnail_worker import LABSHOT_JOB_TIMEOUT_SECONDS
from menumotion_pipeline.queue import JobConflict, Queue
from psycopg.types.json import Jsonb

from menumotion_api.jobs import QueueDep, Token
from menumotion_api.lab_origin import lab_directory
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import (
    ProjectConflict,
    ProjectNotFound,
    ProjectStore,
    ProjectStoreDep,
    local_input_allowed,
)
from menumotion_api.results.npz import MAX_BYTES
from menumotion_api.results.service import latest_pack, resolve_in_connection
from menumotion_api.revisions import draft, owned, revision
from menumotion_api.safe_ingest import signer
from menumotion_specs.canonical import content_hash
from menumotion_specs.models import Check

router = APIRouter(tags=["Lab chapter previews"])
EVENT = "lab_chapter_preview_ready"
PRODUCER = THUMBNAIL_VERSION
MAX_ENVELOPE = 8 * 1024 * 1024
ALTERNATIVE = re.compile(r"Nearest available alternative:\s*(.+?)\.?\s*$")


def chapter_identity(
    lab: dict[str, Any], chapter: dict[str, Any], results: dict[str, str], bundle: str
) -> str:
    """Hash of every input the lab runtime uses to draw this chapter."""
    chart = next((c for c in lab["charts"] if c["id"] == chapter["chart"]), None)
    datasets = sorted({chart["dataset_id"]} if chart else set())
    return content_hash(
        {
            "version": THUMBNAIL_VERSION,
            "bundle": bundle,
            "chapter": {k: v for k, v in chapter.items() if k != "content_hash"},
            "chart": chart,
            "lab": {
                "mode": lab["mode"],
                "template": lab["template"],
                "evidence_label": lab["evidence_label"],
                "params": lab["params"],
                "assumptions": lab["assumptions"],
                **(
                    {
                        **{
                            key: lab.get(key)
                            for key in ("seed", "model_version", "constants", "reference_cases")
                        },
                        "simulation_profile": "seeded-main-thread-128-v1",
                    }
                    if lab["mode"] == "reviewed_simulation"
                    else {}
                ),
            },
            "results": {key: results.get(key) for key in datasets},
        }
    )


def unsupported_details(chapter: dict[str, Any]) -> dict[str, str]:
    """Reason and suggested alternative from the chapter's unresolved issues."""
    for issue in chapter.get("unresolved", []):
        message = str(issue.get("message", ""))
        match = ALTERNATIVE.search(message)
        if match:
            return {"reason": message[: match.start()].strip(), "alternative": match.group(1)}
    reason = next((str(i.get("message", "")) for i in chapter.get("unresolved", [])), "")
    return {"reason": reason or "No lab chart can build this chapter.", "alternative": ""}


def thumbnail_request(
    lab: dict[str, Any],
    chapter: dict[str, Any],
    evidence: dict[str, Any],
    results: dict[str, str],
    bundle: str,
    identity: str,
) -> dict[str, Any]:
    """Sandbox request with only this chapter's chart dataset bound by hash."""
    chart = next(c for c in lab["charts"] if c["id"] == chapter["chart"])
    lab_charts = [c for c in lab["charts"] if c["dataset_id"] == chart["dataset_id"]]
    if lab["mode"] == "reviewed_simulation" and lab["template"] == "feedback_delay_lab@1":
        return {
            "chapter_id": chapter["id"],
            "content_hash": identity,
            "bundle_digest": bundle,
            "lab": {**lab, "charts": [chart], "chapters": [chapter]},
            "results": {},
        }
    items = {item["id"]: item for item in evidence["items"]}
    dataset = items.get(chart["dataset_id"])
    sha = results.get(chart["dataset_id"])
    if (
        dataset is None
        or dataset.get("kind") != "dataset"
        or dataset.get("evidence_label") not in {"recorded_data", "model_output"}
        or sha is None
    ):
        raise JobConflict("Chapter chart has no canonical result")
    return {
        "chapter_id": chapter["id"],
        "content_hash": identity,
        "bundle_digest": bundle,
        # The runtime needs only this chapter and the charts on its dataset.
        "lab": {**lab, "charts": lab_charts, "chapters": [chapter]},
        "results": {
            chart["dataset_id"]: {
                "file": "result-0.npz",
                "sha256": sha,
                "label": dataset["evidence_label"],
                "dataset_hash": dataset["source"]["dataset_hash"],
            }
        },
    }


def emit(conn: Any, project_id: UUID, payload: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO project_events (project_id,event_type,payload) VALUES (%s,%s,%s)",
        (project_id, EVENT, Jsonb(payload)),
    )


def current_lab(
    conn: Any, store: ProjectStore, project_id: UUID, owner_id: UUID
) -> tuple[dict[str, Any] | None, dict[str, Any], dict[str, str]]:
    document = draft(conn, project_id, revision(conn, project_id))["document"]
    lab = document.get("lab")
    if not lab:
        return None, document["evidence"], {}
    try:
        refs = resolve_in_connection(
            conn, project_id, owner_id, latest_pack(conn, project_id), store, build=False
        )
    except (ProjectNotFound, ProjectConflict):
        refs = {}
    return lab, document["evidence"], {key: ref.sha256 for key, ref in refs.items()}


def chapter_states(
    conn: Any, project_id: UUID, lab: dict[str, Any], results: dict[str, str], bundle: str
) -> list[dict[str, Any]]:
    states = []
    for chapter in lab["chapters"]:
        identity = chapter_identity(lab, chapter, results, bundle)
        state: dict[str, Any] = {
            "chapter_id": chapter["id"],
            "title": chapter["title"],
            "evidence_label": "model_output"
            if lab["mode"] == "reviewed_simulation"
            else chapter["evidence_label"],
            "content_hash": identity,
            "artifact_id": None,
            "status": "missing",
        }
        if chapter["chart"] is None:
            state.update(status="unsupported", **unsupported_details(chapter))
            states.append(state)
            continue
        row = conn.execute(
            "SELECT artifact_id FROM lab_chapter_previews "
            "WHERE project_id=%s AND chapter_id=%s AND content_hash=%s",
            (project_id, chapter["id"], identity),
        ).fetchone()
        if row:
            state.update(status="rendered", artifact_id=str(row["artifact_id"]))
        else:
            job = conn.execute(
                "SELECT status FROM jobs WHERE project_id=%s AND kind='lab_thumbnail' "
                "AND spec->>'content_hash'=%s ORDER BY created_at DESC LIMIT 1",
                (project_id, identity),
            ).fetchone()
            if job:
                state["status"] = (
                    "failed" if job["status"] in {"failed", "cancelled"} else ("pending")
                )
        states.append(state)
    return states


@router.get("/v1/projects/{project_id}/lab-previews")
def list_previews(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep, response: Response
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        owned(conn, store, project_id, profile.user_id)
        lab, _, results = current_lab(conn, store, project_id, profile.user_id)
        if lab is None:
            return {"chapters": []}
        return {"chapters": chapter_states(conn, project_id, lab, results, bundle())}


@router.post("/v1/projects/{project_id}/lab-previews")
def request_previews(
    project_id: UUID,
    profile: CurrentLocalProfile,
    queue: QueueDep,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    """Enqueue thumbnails for chapters whose content hash has none; idempotent."""
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, profile.user_id)
        project = queue.project(conn, project_id)
        if not local_input_allowed(project):
            raise HTTPException(409, "Only synthetic or published-paper renders are enabled")
        lab, evidence, results = current_lab(conn, store, project_id, profile.user_id)
        if lab is None:
            return {"chapters": []}
        digest = bundle()
        states = chapter_states(conn, project_id, lab, results, digest)
        chapters = {chapter["id"]: chapter for chapter in lab["chapters"]}
        for state in states:
            if state["status"] == "unsupported":
                announced = conn.execute(
                    "SELECT 1 FROM project_events WHERE project_id=%s AND event_type=%s "
                    "AND payload->>'content_hash'=%s LIMIT 1",
                    (project_id, EVENT, state["content_hash"]),
                ).fetchone()
                if not announced:
                    emit(conn, project_id, event_payload(state))
            elif state["status"] in {"missing", "failed"}:
                chapter = chapters[state["chapter_id"]]
                try:
                    spec = thumbnail_request(
                        lab, chapter, evidence, results, digest, state["content_hash"]
                    )
                except JobConflict as error:
                    state.update(status="unavailable", reason=str(error))
                    continue
                # A failed attempt gets a fresh key so the author can retry.
                suffix = f"-{uuid4().hex[:8]}" if state["status"] == "failed" else ""
                job = queue.enqueue(
                    conn,
                    project_id,
                    key=f"labthumb-{project['job_revision']}-{state['content_hash'][7:]}{suffix}",
                    kind="lab_thumbnail",
                    pool="cpu",
                    timeout_seconds=LABSHOT_JOB_TIMEOUT_SECONDS,
                    spec=spec,
                )
                state.update(status="pending", job_id=str(job["id"]))
        return {"chapters": states}


def event_payload(state: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "chapter_id": state["chapter_id"],
        "content_hash": state["content_hash"],
        "artifact_id": state["artifact_id"],
        "status": state["status"],
    }
    if state["status"] == "unsupported":
        payload.update(reason=state.get("reason", ""), alternative=state.get("alternative", ""))
    return payload


@router.get("/v1/projects/{project_id}/lab-previews/{artifact_id}/image")
def preview_image(
    project_id: UUID, artifact_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> Response:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        owned(conn, store, project_id, profile.user_id)
        row = conn.execute(
            "SELECT a.object_key,a.size_bytes,a.sha256 FROM lab_chapter_previews p "
            "JOIN artifacts a ON a.project_id=p.project_id AND a.id=p.artifact_id "
            "WHERE p.project_id=%s AND p.artifact_id=%s AND a.producer=%s "
            "AND a.classification='private' LIMIT 1",
            (project_id, artifact_id, PRODUCER),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Lab thumbnail not found")
    data = read_object(store, row["object_key"], row["size_bytes"])
    if sha256(data) != row["sha256"]:
        raise HTTPException(409, "Lab thumbnail checksum differs")
    return Response(
        data,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


def read_object(store: ProjectStore, key: str, size: int) -> bytes:
    response = store.store.get_object(store.settings.s3_bucket, key)
    try:
        return bytes(response.read(size + 1))
    finally:
        response.close()
        response.release_conn()


def bundle() -> str:
    try:
        return bundle_digest(lab_directory())
    except (OSError, ThumbnailFailure) as error:
        raise HTTPException(503, "Lab bundle unavailable; run make lab-build") from error


# ------------------------------------------------------------------ worker endpoints


def lab_thumbnail_transfers(
    conn: Any, job: dict[str, Any], attempt: dict[str, Any], store: ProjectStore
) -> dict[str, object]:
    conn.execute(
        "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
        (job["id"],),
    )
    request = job["spec"]
    inputs = []
    for dataset_id, binding in request["results"].items():
        row = conn.execute(
            "SELECT a.object_key,a.size_bytes FROM canonical_results c "
            "JOIN artifacts a ON a.project_id=c.project_id AND a.id=c.artifact_id "
            "AND a.sha256=c.sha256 WHERE c.project_id=%s AND c.sha256=%s "
            "AND a.classification='private' AND a.mime='application/x-npz' LIMIT 1",
            (job["project_id"], binding["sha256"]),
        ).fetchone()
        if row is None or not 0 < row["size_bytes"] <= MAX_BYTES + 65536:
            raise JobConflict("Lab thumbnail input must be a project-owned canonical result")
        inputs.append(
            {
                "dataset_id": dataset_id,
                "sha256": binding["sha256"],
                "size_bytes": row["size_bytes"],
                "url": signer(store).presigned_get_object(
                    store.settings.s3_bucket, row["object_key"], expires=timedelta(seconds=15)
                ),
            }
        )
    return {
        "request": request,
        "inputs": inputs,
        "upload_url": signer(store).presigned_put_object(
            store.settings.s3_bucket, attempt["staging_key"], expires=timedelta(seconds=15)
        ),
    }


def validate_envelope(content: bytes, request: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    try:
        envelope = json.loads(content)
        report = envelope["report"]
        png = base64.b64decode(envelope["png"], validate=True)
        validate_png(png)
        if (
            report["chapter_id"] != request["chapter_id"]
            or report["content_hash"] != request["content_hash"]
            or report["bundle_digest"] != request["bundle_digest"]
            or report["thumbnail_version"] != THUMBNAIL_VERSION
            or not isinstance(report.get("tool_versions"), dict)
        ):
            raise ValueError("Report identity differs")
        return png, report
    except (ValueError, KeyError, TypeError, binascii.Error, ThumbnailFailure) as error:
        raise JobConflict("Lab thumbnail output failed validation") from error


def finish_lab_thumbnail(
    queue: Queue, store: ProjectStore, job_id: UUID, token: str
) -> dict[str, Any]:
    with store.connection() as conn:
        job, attempt = queue.locked_attempt(conn, job_id, token)
        if job["kind"] != "lab_thumbnail":
            raise JobConflict("Attempt is not a lab thumbnail job")
        request = job["spec"]
        response = store.store.get_object(store.settings.s3_bucket, attempt["staging_key"])
        try:
            content = response.read(MAX_ENVELOPE + 1)
        finally:
            response.close()
            response.release_conn()
        if len(content) > MAX_ENVELOPE:
            raise JobConflict("Lab thumbnail upload exceeds limit")
        png, report = validate_envelope(content, request)
        sha = sha256(png)
        project_id = job["project_id"]
        existing = conn.execute(
            "SELECT id,producer FROM artifacts WHERE project_id=%s AND sha256=%s",
            (project_id, sha),
        ).fetchone()
        if existing and existing["producer"] != PRODUCER:
            raise JobConflict("Existing output has different provenance")
        artifact_id = existing["id"] if existing else uuid4()
        if not existing:
            object_key = f"projects/{project_id}/objects/{sha[7:]}"
            store.store.put_object(
                store.settings.s3_bucket,
                object_key,
                io.BytesIO(png),
                len(png),
                content_type="image/png",
            )
            conn.execute(
                "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,kind,"
                "classification,producer,tool_versions) VALUES (%s,%s,%s,%s,'image/png',%s,"
                "'derived','private',%s,%s)",
                (
                    artifact_id,
                    project_id,
                    sha,
                    object_key,
                    len(png),
                    PRODUCER,
                    Jsonb(report["tool_versions"]),
                ),
            )
        queue.locked_attempt(conn, job_id, token)
        conn.execute(
            "INSERT INTO lab_chapter_previews (project_id,chapter_id,content_hash,artifact_id,"
            "report) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (
                project_id,
                request["chapter_id"],
                request["content_hash"],
                artifact_id,
                Jsonb(report),
            ),
        )
        emit(
            conn,
            project_id,
            {
                "chapter_id": request["chapter_id"],
                "content_hash": request["content_hash"],
                "artifact_id": str(artifact_id),
                "status": "rendered",
            },
        )
        queue.end_attempt(conn, job, "succeeded")
        conn.execute(
            "UPDATE jobs SET status='succeeded',lease_until=NULL,result_artifact_id=%s WHERE id=%s",
            (artifact_id, job_id),
        )
        return {"artifact_id": str(artifact_id), "content_hash": request["content_hash"]}


@router.post("/internal/jobs/{job_id}/complete-lab-thumbnail")
def complete_lab_thumbnail(
    job_id: UUID, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, Any]:
    return finish_lab_thumbnail(queue, store, job_id, token)


@router.post("/internal/jobs/{job_id}/fail-lab-thumbnail")
def fail_lab_thumbnail(
    job_id: UUID, check: Check, token: Token, queue: QueueDep
) -> dict[str, bool]:
    # Only fixed diagnostics are stored; worker exception text never is.
    code = check.code if check.code in SAFE_FAILURES else "lab_render"
    safe = Check(code=code, passed=False, message=SAFE_FAILURES[code])
    with queue.connection() as conn:
        job, _ = queue.locked_attempt(conn, job_id, token)
        if job["kind"] != "lab_thumbnail":
            raise JobConflict("Attempt is not a lab thumbnail job")
        queue.retry(conn, job, "failed", safe.model_dump_json())
    return {"reported": True}
