"""Queue scoped ingest and freeze rehashed worker outputs without parsing input archives."""

import hashlib
import io
import json
import tempfile
from datetime import timedelta
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from menumotion_agent.ingest import MAX_ARCHIVE, MAX_EXPANDED, Rejected, safe_path
from menumotion_pipeline.queue import JobConflict
from minio import Minio
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from menumotion_api.jobs import QueueDep, Token
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore, ProjectStoreDep


class IngestFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: Annotated[str, Field(min_length=1, max_length=500)]
    sha256: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    size_bytes: Annotated[int, Field(ge=0, le=MAX_ARCHIVE, strict=True)]
    mime: Literal[
        "text/csv",
        "text/markdown",
        "text/plain",
        "text/x-python",
        "application/pdf",
        "image/png",
        "image/jpeg",
        "audio/x-wav",
        "audio/vnd.wave",
        "audio/wav",
    ]
    stored_only: bool

    @field_validator("path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        try:
            if safe_path(value) != value:
                raise ValueError("File path must be normalized")
        except Rejected as exc:
            raise ValueError("Unsafe source path") from exc
        return value

    @model_validator(mode="after")
    def code_is_data(self) -> "IngestFile":
        if self.stored_only != (PurePosixPath(self.path).suffix.lower() == ".py"):
            raise ValueError("Python sources must remain stored-only data")
        return self


class Scan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: Annotated[str, Field(pattern=r"^ClamAV ", max_length=200)]
    status: Literal["clean"]


class IngestManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    status: Literal["accepted"]
    files: Annotated[list[IngestFile], Field(min_length=1, max_length=200)]
    scan: Scan
    code_policy: Literal["stored_only"]

    @model_validator(mode="after")
    def limits(self) -> "IngestManifest":
        if len({file.path.casefold() for file in self.files}) != len(self.files):
            raise ValueError("Duplicate source paths")
        if sum(file.size_bytes for file in self.files) > MAX_EXPANDED:
            raise ValueError("Expanded content exceeds its limit")
        return self


def signer(store: ProjectStore) -> Minio:
    return Minio(
        "127.0.0.1:9000",
        access_key=store.settings.s3_access_key,
        secret_key=store.settings.s3_secret_key,
        secure=False,
        region="us-east-1",
    )


def input_transfer(conn: Any, job: dict[str, Any], store: ProjectStore) -> dict[str, object]:
    row = conn.execute(
        "SELECT u.filename,u.size_bytes,u.sha256,a.object_key FROM uploads u "
        "JOIN artifacts a ON a.id=u.artifact_id WHERE u.id=%s AND u.project_id=%s "
        "AND u.status='complete'",
        (UUID(job["spec"]["upload_id"]), job["project_id"]),
    ).fetchone()
    if row is None:
        raise JobConflict("Verified upload is unavailable")
    conn.execute(
        "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
        (job["id"],),
    )
    return {
        "filename": row["filename"],
        "size_bytes": row["size_bytes"],
        "sha256": row["sha256"],
        "input_url": signer(store).presigned_get_object(
            store.settings.s3_bucket, row["object_key"], expires=timedelta(seconds=15)
        ),
    }


def locked_ingest(
    queue: Any, conn: Any, job_id: UUID, token: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    job, attempt = queue.locked_attempt(conn, job_id, token)
    if job["kind"] != "safe_ingest" or job["pool"] != "ingest":
        raise JobConflict("Attempt is not an ingest job")
    return job, attempt


router = APIRouter(tags=["Safe ingest"])


@router.post("/v1/uploads/{upload_id}/ingest", status_code=202)
def enqueue_ingest(
    upload_id: UUID, profile: CurrentLocalProfile, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, object]:
    with store.connection() as conn:
        row = conn.execute(
            "SELECT project_id,status FROM uploads WHERE id=%s", (upload_id,)
        ).fetchone()
        if row is None:
            raise ProjectNotFound("Upload not found")
        project = store.lock_project(conn, UUID(str(row["project_id"])), profile.user_id)
        if row["status"] != "complete":
            raise ProjectConflict("Verify the upload before ingest")
        job = queue.enqueue(
            conn,
            project.id,
            key=f"ingest-{upload_id}",
            kind="safe_ingest",
            pool="ingest",
            spec={"upload_id": str(upload_id)},
            timeout_seconds=600,
            expected_status="created" if project.status == "created" else None,
            next_status="ingesting" if project.status == "created" else None,
        )
        return {"job_id": job["id"], "status": job["status"]}


@router.post("/internal/jobs/{job_id}/ingest-manifest")
def register_manifest(
    job_id: UUID, body: IngestManifest, token: Token, queue: QueueDep
) -> dict[str, str]:
    with queue.connection() as conn:
        _, attempt = locked_ingest(queue, conn, job_id, token)
        manifest = body.model_dump(mode="json")
        if attempt["ingest_manifest"] is not None and attempt["ingest_manifest"] != manifest:
            raise JobConflict("Attempt already registered a different manifest")
        conn.execute(
            "UPDATE job_attempts SET ingest_manifest=%s WHERE id=%s",
            (Jsonb(manifest), attempt["id"]),
        )
    return {"status": "registered"}


@router.post("/internal/jobs/{job_id}/ingest-output/{sha256}")
def output_transfer(
    job_id: UUID, sha256: str, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, str]:
    with queue.connection() as conn:
        job, attempt = locked_ingest(queue, conn, job_id, token)
        if attempt["ingest_manifest"] is None:
            raise JobConflict("Register an ingest manifest first")
        manifest = IngestManifest.model_validate(attempt["ingest_manifest"])
        if "sha256:" + sha256 not in {file.sha256 for file in manifest.files}:
            raise JobConflict("Object is not in the registered manifest")
        conn.execute(
            "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
            (job_id,),
        )
        key = f"projects/{job['project_id']}/attempts/{job_id}/{attempt['id']}/files/{sha256}"
        return {
            "upload_url": signer(store).presigned_put_object(
                store.settings.s3_bucket, key, expires=timedelta(seconds=15)
            )
        }


def promote(
    store: ProjectStore, conn: Any, project_id: UUID, key: str, file: IngestFile, parent: UUID
) -> UUID:
    response = store.store.get_object(store.settings.s3_bucket, key)
    digest, size = hashlib.sha256(), 0
    with tempfile.TemporaryFile() as temporary:
        try:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > file.size_bytes:
                    raise JobConflict("Worker output exceeds declared size")
                digest.update(chunk)
                temporary.write(chunk)
        finally:
            response.close()
            response.release_conn()
        if size != file.size_bytes or "sha256:" + digest.hexdigest() != file.sha256:
            raise JobConflict("Worker output checksum or size differs")
        existing = conn.execute(
            "SELECT id,kind,classification FROM artifacts WHERE project_id=%s AND sha256=%s",
            (project_id, file.sha256),
        ).fetchone()
        if existing is not None and (existing["kind"], existing["classification"]) != (
            "original",
            "private",
        ):
            raise JobConflict("Existing bytes have different classification")
        artifact_id = existing["id"] if existing else uuid4()
        final = f"projects/{project_id}/objects/{digest.hexdigest()}"
        temporary.seek(0)
        store.store.put_object(
            store.settings.s3_bucket,
            final,
            temporary,
            size,
            content_type="application/octet-stream",
        )
        if existing is None:
            conn.execute(
                "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,"
                "kind,classification,producer) "
                "VALUES (%s,%s,%s,%s,'application/octet-stream',%s,"
                "'original','private','safe-ingest-v1')",
                (artifact_id, project_id, file.sha256, final, size),
            )
        if artifact_id != parent:
            conn.execute(
                "INSERT INTO artifact_parents VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                (project_id, artifact_id, parent),
            )
        return UUID(str(artifact_id))


@router.post("/internal/jobs/{job_id}/complete-ingest")
def complete_ingest(
    job_id: UUID, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, UUID]:
    with store.connection() as conn:
        job, attempt = locked_ingest(queue, conn, job_id, token)
        if attempt["ingest_manifest"] is None:
            raise JobConflict("Register an ingest manifest first")
        manifest = IngestManifest.model_validate(attempt["ingest_manifest"])
        upload_id = UUID(job["spec"]["upload_id"])
        upload = conn.execute(
            "SELECT * FROM uploads WHERE id=%s AND project_id=%s AND status='complete'",
            (upload_id, job["project_id"]),
        ).fetchone()
        if upload is None:
            raise JobConflict("Verified upload is unavailable")
        frozen_files = []
        for file in manifest.files:
            key = (
                f"projects/{job['project_id']}/attempts/{job_id}/{attempt['id']}/files/"
                f"{file.sha256[7:]}"
            )
            artifact_id = promote(
                store, conn, job["project_id"], key, file, UUID(str(upload["artifact_id"]))
            )
            queue.locked_attempt(conn, job_id, token)
            frozen_files.append({**file.model_dump(), "artifact_id": str(artifact_id)})
        frozen = {
            **manifest.model_dump(),
            "files": frozen_files,
            "upload_id": str(upload_id),
            "input_sha256": upload["sha256"],
            "ingest_version": "safe-ingest-v1",
        }
        content = json.dumps(
            frozen, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
        sha = "sha256:" + hashlib.sha256(content).hexdigest()
        snapshot_id, artifact_id = uuid4(), uuid4()
        final = f"projects/{job['project_id']}/objects/{sha[7:]}"
        store.store.put_object(
            store.settings.s3_bucket,
            final,
            io.BytesIO(content),
            len(content),
            content_type="application/json",
        )
        queue.locked_attempt(conn, job_id, token)
        conn.execute(
            "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,"
            "kind,classification,producer) "
            "VALUES (%s,%s,%s,%s,'application/json',%s,"
            "'derived','private','safe-ingest-manifest-v1')",
            (artifact_id, job["project_id"], sha, final, len(content)),
        )
        conn.execute(
            "INSERT INTO input_snapshots (id,project_id,upload_id,content_hash,manifest) "
            "VALUES (%s,%s,%s,%s,%s)",
            (snapshot_id, job["project_id"], upload_id, sha, Jsonb(frozen)),
        )
        for entry in frozen_files:
            conn.execute(
                "INSERT INTO source_items (id,project_id,snapshot_id,artifact_id,role,metadata) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (
                    uuid4(),
                    job["project_id"],
                    snapshot_id,
                    UUID(entry["artifact_id"]),
                    "stored_code" if entry["stored_only"] else "unclassified",
                    Jsonb(entry),
                ),
            )
        queue.locked_attempt(conn, job_id, token)
        queue.end_attempt(conn, job, "succeeded")
        conn.execute(
            "UPDATE jobs SET status='succeeded',lease_until=NULL,result_artifact_id=%s WHERE id=%s",
            (artifact_id, job_id),
        )
        from menumotion_api.intake import after_ingest

        after_ingest(conn, job["project_id"], upload_id, snapshot_id, queue, store)
        return {"snapshot_id": snapshot_id}


class Rejection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Annotated[str, Field(pattern=r"^[a-z_]{1,50}$")]


@router.post("/internal/jobs/{job_id}/reject-ingest")
def reject_ingest(job_id: UUID, body: Rejection, token: Token, queue: QueueDep) -> dict[str, str]:
    with queue.connection() as conn:
        job, _ = locked_ingest(queue, conn, job_id, token)
        queue.end_attempt(conn, job, "failed", body.reason)
        conn.execute(
            "UPDATE jobs SET status='failed',lease_until=NULL,error=%s WHERE id=%s",
            (body.reason, job_id),
        )
        conn.execute(
            "UPDATE projects SET status='needs_input' WHERE id=%s AND status='ingesting'",
            (job["project_id"],),
        )
    return {"status": "rejected", "reason": body.reason}


@router.get("/v1/uploads/{upload_id}/snapshot")
def read_snapshot(
    upload_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, object]:
    with store.connection() as conn:
        row = conn.execute("SELECT project_id FROM uploads WHERE id=%s", (upload_id,)).fetchone()
        if row is None:
            raise ProjectNotFound("Upload not found")
        store.lock_project(conn, UUID(str(row["project_id"])), profile.user_id)
        snapshot = conn.execute(
            "SELECT id,content_hash,manifest,created_at FROM input_snapshots WHERE upload_id=%s",
            (upload_id,),
        ).fetchone()
        if snapshot is None:
            raise ProjectNotFound("No accepted input snapshot exists")
        return snapshot
