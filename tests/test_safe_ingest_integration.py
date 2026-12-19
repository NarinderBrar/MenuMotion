"""Freeze scoped, rehashed ingest results in isolated synthetic database/object namespaces."""

import hashlib
import io
import os
from uuid import UUID

import psycopg
import pytest
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectStore
from menumotion_api.safe_ingest import (
    IngestManifest,
    Rejection,
    complete_ingest,
    enqueue_ingest,
    register_manifest,
    reject_ingest,
)
from menumotion_api.uploads import UploadRequest, complete_upload, issue_upload
from menumotion_pipeline.queue import JobConflict, Queue

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic ingest reviewer")
DATA = b'from pathlib import Path\nPath("MENUMOTION_MODEL_EXECUTED.txt").write_text("bad")\n'


def preparation(core: ProjectStore) -> tuple[Queue, UUID, UUID, dict[str, object]]:
    project = core.create("Synthetic ingest persistence", is_fixture=True)
    request = UploadRequest(
        filename="model.py",
        size_bytes=len(DATA),
        sha256="sha256:" + hashlib.sha256(DATA).hexdigest(),
    )
    ticket = issue_upload(core, project.id, LOCAL_USER_ID, request, "ingest-upload-1")
    with core.connection() as conn:
        row = conn.execute(
            "SELECT object_key FROM uploads WHERE id=%s", (ticket.upload.id,)
        ).fetchone()
        assert row is not None
        key = str(row["object_key"])
    core.store.put_object(core.settings.s3_bucket, key, io.BytesIO(DATA), len(DATA))
    complete_upload(core, ticket.upload.id, LOCAL_USER_ID)
    queue = Queue(core.settings.database_url)
    queued = enqueue_ingest(ticket.upload.id, PROFILE, queue, core)
    leased = queue.lease(queue.session("ingest", project.id))
    assert leased is not None
    assert enqueue_ingest(ticket.upload.id, PROFILE, queue, core)["job_id"] == queued["job_id"]
    return queue, project.id, ticket.upload.id, leased


def manifest() -> IngestManifest:
    return IngestManifest.model_validate(
        {
            "version": 1,
            "status": "accepted",
            "code_policy": "stored_only",
            "scan": {
                "engine": "ClamAV synthetic API test; real engine exercised in ingest-check",
                "status": "clean",
            },
            "files": [
                {
                    "path": "model.py",
                    "sha256": "sha256:" + hashlib.sha256(DATA).hexdigest(),
                    "size_bytes": len(DATA),
                    "mime": "text/x-python",
                    "stored_only": True,
                }
            ],
        }
    )


def stage(core: ProjectStore, job: dict[str, object], content: bytes = DATA) -> None:
    key = (
        f"projects/{job['project_id']}/attempts/{job['id']}/{job['attempt_id']}/files/"
        f"{hashlib.sha256(DATA).hexdigest()}"
    )
    core.store.put_object(core.settings.s3_bucket, key, io.BytesIO(content), len(content))


def test_frozen_snapshot_and_code_source_do_not_execute(core: ProjectStore) -> None:
    queue, project_id, upload_id, job = preparation(core)
    register_manifest(UUID(str(job["id"])), manifest(), str(job["token"]), queue)
    stage(core, job)
    frozen = complete_ingest(UUID(str(job["id"])), str(job["token"]), queue, core)
    with core.connection() as conn:
        snapshot = conn.execute(
            "SELECT * FROM input_snapshots WHERE id=%s", (frozen["snapshot_id"],)
        ).fetchone()
        assert snapshot is not None and snapshot["upload_id"] == upload_id
        snapshot_manifest = snapshot["manifest"]
        assert isinstance(snapshot_manifest, dict)
        assert snapshot_manifest["code_policy"] == "stored_only"
        source = conn.execute(
            "SELECT role,metadata FROM source_items WHERE project_id=%s", (project_id,)
        ).fetchone()
        assert source is not None and source["role"] == "stored_code"
        metadata = source["metadata"]
        assert isinstance(metadata, dict) and metadata["stored_only"]
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "UPDATE input_snapshots SET manifest='{}' WHERE id=%s", (frozen["snapshot_id"],)
            )
    with pytest.raises(JobConflict):
        complete_ingest(UUID(str(job["id"])), str(job["token"]), queue, core)


def test_corrupt_output_creates_no_snapshot_and_can_retry(core: ProjectStore) -> None:
    queue, project_id, _, job = preparation(core)
    register_manifest(UUID(str(job["id"])), manifest(), str(job["token"]), queue)
    stage(core, job, b"X" * len(DATA))
    with pytest.raises(JobConflict):
        complete_ingest(UUID(str(job["id"])), str(job["token"]), queue, core)
    with core.connection() as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM input_snapshots WHERE project_id=%s", (project_id,)
        ).fetchone() == {"n": 0}
    stage(core, job)
    assert complete_ingest(UUID(str(job["id"])), str(job["token"]), queue, core)["snapshot_id"]


def test_cancelled_or_expired_attempt_cannot_freeze(core: ProjectStore) -> None:
    queue, project_id, _, job = preparation(core)
    register_manifest(UUID(str(job["id"])), manifest(), str(job["token"]), queue)
    stage(core, job)
    queue.cancel(project_id, UUID(str(job["id"])), LOCAL_USER_ID)
    with pytest.raises(JobConflict):
        complete_ingest(UUID(str(job["id"])), str(job["token"]), queue, core)
    with core.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM input_snapshots").fetchone() == {"n": 0}


def test_rejection_is_terminal_and_requests_input(core: ProjectStore) -> None:
    queue, project_id, _, job = preparation(core)
    reject_ingest(
        UUID(str(job["id"])), Rejection(reason="path_traversal"), str(job["token"]), queue
    )
    assert core.get(project_id).status == "needs_input"
    assert queue.lease(queue.session("ingest", project_id)) is None
    with core.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM input_snapshots").fetchone() == {"n": 0}
        assert conn.execute("SELECT status FROM jobs WHERE id=%s", (job["id"],)).fetchone() == {
            "status": "failed"
        }


def test_completion_requires_registered_manifest(core: ProjectStore) -> None:
    queue, _, _, job = preparation(core)
    with pytest.raises(JobConflict, match="Register"):
        complete_ingest(UUID(str(job["id"])), str(job["token"]), queue, core)
