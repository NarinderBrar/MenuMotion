"""Loopback queue control and opaque-token worker protocol for a fixed synthetic probe."""

import hashlib
import io
import json
import logging
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Response
from menumotion_pipeline.queue import InvalidToken, JobConflict, Queue
from minio import Minio
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from menumotion_api.config import Settings
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import (
    ProjectConflict,
    ProjectStore,
    ProjectStoreDep,
    local_input_allowed,
)

logger = logging.getLogger(__name__)
MAX_RESULT_BYTES = 65536


class ProbeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, Field(max_length=1000)] = "Synthetic queue probe"
    delay_seconds: Annotated[float, Field(ge=0, le=20, allow_inf_nan=False)] = 0
    input_artifact_id: UUID | None = None


def queue_store() -> Queue:
    try:
        return Queue(Settings.from_env().database_url)
    except (KeyError, ValueError) as exc:
        raise HTTPException(503, "Queue is unavailable") from exc


QueueDep = Annotated[Queue, Depends(queue_store)]


def bearer(authorization: Annotated[list[str] | None, Header()] = None) -> str:
    if authorization is None or len(authorization) != 1:
        raise HTTPException(401, "One bearer token required")
    scheme, _, token = authorization[0].partition(" ")
    if scheme != "Bearer" or not 20 <= len(token) <= 100:
        raise HTTPException(401, "Invalid bearer token")
    return token


Token = Annotated[str, Depends(bearer)]
router = APIRouter(tags=["Local jobs"])


class WorkerSessionRequest(BaseModel):
    project_id: UUID
    model_config = ConfigDict(extra="forbid")
    pool: Literal["cpu", "ingest", "gpu"] = "cpu"


@router.post("/v1/worker-sessions")
def worker_session(
    body: WorkerSessionRequest,
    profile: CurrentLocalProfile,
    queue: QueueDep,
    store: ProjectStoreDep,
) -> dict[str, str | int]:
    with store.connection() as conn:
        project = store.lock_project(conn, body.project_id, profile.user_id)
        if not local_input_allowed(project) or project.status == "deleting":
            raise JobConflict(
                "Only active synthetic or published-paper projects can receive worker sessions"
            )
    return {"token": queue.session(body.pool, body.project_id), "expires_in": 300}


@router.get("/v1/projects/{project_id}/jobs")
def list_jobs(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> list[dict[str, object]]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        rows = conn.execute(
            "SELECT id,project_id,kind,pool,status,attempt_count,max_attempts,"
            "lease_until,deadline,error,result_artifact_id FROM jobs "
            "WHERE project_id=%s ORDER BY created_at DESC LIMIT 100",
            (project_id,),
        ).fetchall()
        return rows


@router.post("/v1/projects/{project_id}/jobs/{job_id}/cancel", status_code=204)
def cancel_job(
    project_id: UUID, job_id: UUID, profile: CurrentLocalProfile, queue: QueueDep
) -> Response:
    queue.cancel(project_id, job_id, profile.user_id)
    return Response(status_code=204)


@router.post("/internal/lease")
def lease(token: Token, queue: QueueDep) -> dict[str, object] | None:
    job = queue.lease(token)
    if job is None:
        return None
    return {
        key: job[key]
        for key in (
            "id",
            "project_id",
            "revision",
            "kind",
            "spec",
            "attempt_id",
            "token",
            "lease_until",
            "deadline",
        )
    }


class Heartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Plain one-line status shown to the author; workers sanitize it, the API bounds it.
    progress: (
        Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")] | None
    ) = None


@router.post("/internal/jobs/{job_id}/heartbeat")
def heartbeat(
    job_id: UUID, token: Token, queue: QueueDep, body: Heartbeat | None = None
) -> dict[str, object]:
    progress = body.progress if body else None
    return {"lease_until": queue.heartbeat(job_id, token, progress)}


@router.post("/internal/jobs/{job_id}/transfers")
def transfers(
    job_id: UUID, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, object]:
    with queue.connection() as conn:
        job, attempt = queue.locked_attempt(conn, job_id, token)
        if job["kind"] == "compose_video":
            from menumotion_api.compose import composition_transfers

            return composition_transfers(conn, job, attempt, store)
        if job["kind"] == "render_chunk":
            from menumotion_api.render_jobs import render_transfers

            return render_transfers(conn, job, attempt, store)
        if job["kind"] == "lab_thumbnail":
            from menumotion_api.lab_previews import lab_thumbnail_transfers

            return lab_thumbnail_transfers(conn, job, attempt, store)
        if job["kind"] == "prepare_evidence_media":
            from menumotion_api.evidence.media import media_transfers

            return media_transfers(conn, job, attempt, store)
        if job["kind"] == "parse_sources":
            from menumotion_api.parsing import parse_transfers

            return parse_transfers(conn, job, attempt, store)
        if job["kind"] == "ai_voice":
            from menumotion_api.ai_voice import voice_transfers

            return voice_transfers(conn, job, attempt, store)
        if job["kind"] == "safe_ingest":
            from menumotion_api.safe_ingest import input_transfer

            return input_transfer(conn, job, store)
        spec = ProbeSpec.model_validate(job["spec"])
        conn.execute(
            "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
            (job_id,),
        )
        # Signing uses the host-visible endpoint without a container DNS name or region lookup.
        signer = Minio(
            "127.0.0.1:9000",
            access_key=store.settings.s3_access_key,
            secret_key=store.settings.s3_secret_key,
            secure=False,
            region="us-east-1",
        )
        urls: dict[str, object] = {
            "upload_url": signer.presigned_put_object(
                store.settings.s3_bucket, attempt["staging_key"], expires=timedelta(seconds=15)
            ),
            "input_url": None,
        }
        if spec.input_artifact_id is not None:
            artifact = conn.execute(
                "SELECT object_key FROM artifacts WHERE id=%s AND project_id=%s",
                (spec.input_artifact_id, job["project_id"]),
            ).fetchone()
            if artifact is None:
                raise ProjectConflict("Input artifact is unavailable")
            urls["input_url"] = signer.presigned_get_object(
                store.settings.s3_bucket, artifact["object_key"], expires=timedelta(seconds=15)
            )
        return urls


class Completion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def finish(queue: Queue, store: ProjectStore, job_id: UUID, token: str, claimed_hash: str) -> UUID:
    with store.connection() as conn:
        job, attempt = queue.locked_attempt(conn, job_id, token)
        if job["kind"] != "synthetic_probe":
            raise JobConflict("Unsupported job kind")
        spec = ProbeSpec.model_validate(job["spec"])
        response = store.store.get_object(store.settings.s3_bucket, attempt["staging_key"])
        try:
            content = response.read(MAX_RESULT_BYTES + 1)
        finally:
            response.close()
            response.release_conn()
        if len(content) > MAX_RESULT_BYTES or hashlib.sha256(content).hexdigest() != claimed_hash:
            raise JobConflict("Result size or content hash mismatch")
        input_hash = None
        if spec.input_artifact_id is not None:
            artifact = conn.execute(
                "SELECT sha256 FROM artifacts WHERE project_id=%s AND id=%s",
                (job["project_id"], spec.input_artifact_id),
            ).fetchone()
            if artifact is None:
                raise JobConflict("Input artifact is unavailable")
            input_hash = str(artifact["sha256"])[7:]
        expected = json.dumps(
            {"text": spec.text, "input_sha256": input_hash}, sort_keys=True
        ).encode()
        if content != expected:
            raise JobConflict("Synthetic probe result differs from expected output")
        # Recheck the wall clock after external I/O while still holding project/job locks.
        queue.locked_attempt(conn, job_id, token)
        sha = "sha256:" + claimed_hash
        existing = conn.execute(
            "SELECT id,kind,classification,producer FROM artifacts "
            "WHERE project_id=%s AND sha256=%s",
            (job["project_id"], sha),
        ).fetchone()
        key = f"projects/{job['project_id']}/objects/{claimed_hash}"
        if existing is not None:
            if (existing["kind"], existing["classification"], existing["producer"]) != (
                "derived",
                "private",
                "synthetic_probe-v1",
            ):
                raise JobConflict("Existing result has different provenance")
            artifact_id = existing["id"]
        else:
            artifact_id = uuid4()
            conn.execute(
                "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,"
                "kind,classification,producer,tool_versions) VALUES (%s,%s,%s,%s,"
                "'application/json',%s,"
                "'derived','private','synthetic_probe-v1','{}')",
                (artifact_id, job["project_id"], sha, key, len(content)),
            )
            if spec.input_artifact_id is not None:
                conn.execute(
                    "INSERT INTO artifact_parents VALUES (%s,%s,%s)",
                    (job["project_id"], artifact_id, spec.input_artifact_id),
                )
        store.store.put_object(
            store.settings.s3_bucket,
            key,
            io.BytesIO(content),
            len(content),
            content_type="application/json",
        )
        queue.locked_attempt(conn, job_id, token)
        queue.end_attempt(conn, job, "succeeded")
        conn.execute(
            "UPDATE jobs SET status='succeeded',result_artifact_id=%s,lease_until=NULL WHERE id=%s",
            (artifact_id, job_id),
        )
        return UUID(str(artifact_id))


@router.post("/internal/jobs/{job_id}/complete")
def complete(
    job_id: UUID, body: Completion, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, UUID]:
    return {"artifact_id": finish(queue, store, job_id, token, body.sha256)}


@router.post("/internal/jobs/{job_id}/fail", status_code=204)
def fail(job_id: UUID, token: Token, queue: QueueDep) -> Response:
    queue.fail(job_id, token)
    return Response(status_code=204)


def install_job_api(app: FastAPI) -> None:
    app.include_router(router)

    @app.exception_handler(JobConflict)
    def conflict_handler(_request: object, exc: JobConflict) -> Response:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(InvalidToken)
    def token_handler(_request: object, exc: InvalidToken) -> Response:
        return JSONResponse(status_code=401, content={"detail": str(exc)})

    @app.exception_handler(psycopg.Error)
    def database_handler(_request: object, exc: psycopg.Error) -> Response:
        logger.error("Queue database operation failed: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503, content={"detail": "Queue is unavailable; retry the request"}
        )
