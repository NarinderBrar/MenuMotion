"""Fixture-only CPU render jobs and immutable project-scoped chunk cache."""

import base64
import binascii
import io
import json
import logging
import struct
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter
from menumotion_agent.adapters.harness import MAX_FILE, MAX_TOTAL
from menumotion_agent.adapters.layout import MAX_INPUT_BYTES, chunk_frames
from menumotion_agent.adapters.reference import ReferenceAdapter, digest
from menumotion_agent.adapters.sandbox import MANIM_JOB_TIMEOUT_SECONDS, get_adapter
from menumotion_agent.adapters.sdk import Chunk, RenderResult, cache_key
from menumotion_pipeline.queue import JobConflict, Queue
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from menumotion_api.jobs import QueueDep, Token
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectStore, ProjectStoreDep, local_input_allowed
from menumotion_api.results.npz import MAX_BYTES
from menumotion_api.safe_ingest import signer
from menumotion_specs.canonical import content_hash
from menumotion_specs.models import Check, RenderSpec, Timing

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Local render jobs"])
MAX_ENVELOPE = 12 * 1024 * 1024


def render_identity(chunk: Chunk, scene_content_hash: str | None = None) -> str:
    key = cache_key(chunk.spec, chunk, chunk.spec.adapter_version)
    return (
        content_hash({"render": key, "scene_content_hash": scene_content_hash})
        if scene_content_hash
        else key
    )


def enqueue_render(
    conn: Any,
    queue: Queue,
    project_id: UUID,
    chunk: Chunk,
    *,
    scene_content_hash: str | None = None,
    retry: bool = False,
    queue_position: int = 0,
) -> dict[str, Any]:
    project = queue.project(conn, project_id)
    if not local_input_allowed(project):
        raise JobConflict("Only synthetic or published-paper renders are enabled")
    try:
        adapter = get_adapter(chunk.spec.adapter)
    except ValueError as error:
        raise JobConflict("Unsupported render adapter") from error
    if adapter.validate(chunk.spec):
        raise JobConflict("Unsupported render specification")
    if chunk.spec.adapter in {
        "manim",
        "manim_code",
    } and chunk.end_frame - chunk.start_frame > chunk_frames(chunk.spec.resolution):
        raise JobConflict("Manim chunk exceeds frame limit")
    resolve_inputs(conn, project_id, chunk)
    key = render_identity(chunk, scene_content_hash)
    cached = conn.execute(
        "SELECT artifact_id,result FROM render_cache WHERE project_id=%s AND cache_key=%s",
        (project_id, key),
    ).fetchone()
    if cached:
        return {
            "cache_key": key,
            "cache_hit": True,
            "artifact_id": cached["artifact_id"],
            "result": cached["result"],
        }
    job = queue.enqueue(
        conn,
        project_id,
        # A retry of failed work needs a fresh idempotency key, or the failed job returns.
        key=f"render-{project['job_revision']}-{key}"
        + (f"-retry-{uuid4().hex[:8]}" if retry else ""),
        kind="render_chunk",
        pool="cpu",
        timeout_seconds=render_deadline(chunk, queue_position),
        spec={
            "chunk": chunk.model_dump(mode="json"),
            "cache_key": key,
            **({"scene_content_hash": scene_content_hash} if scene_content_hash else {}),
        },
    )
    return {"cache_key": key, "cache_hit": False, "job_id": job["id"], "status": job["status"]}


QUEUE_SECONDS_PER_CHUNK = 30
MAX_JOB_SECONDS = 3600  # queue limit


def render_deadline(chunk: Chunk, queue_position: int = 0) -> int:
    """Job deadlines count from enqueue, so later chunks of a batch get queue-wait time."""
    base = (
        MANIM_JOB_TIMEOUT_SECONDS
        if chunk.spec.adapter in {"manim", "manim_code", "blender", "blender_code"}
        else 120
    )
    wait = 180 if chunk.spec.adapter in {"blender", "blender_code"} else QUEUE_SECONDS_PER_CHUNK
    return min(MAX_JOB_SECONDS, base + max(0, queue_position) * wait)


@router.post("/v1/projects/{project_id}/render-chunks")
def request_render(
    project_id: UUID,
    chunk: Chunk,
    profile: CurrentLocalProfile,
    queue: QueueDep,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        return enqueue_render(conn, queue, project_id, chunk)


ASSET_PRODUCER = "asset-build-v1"
MAX_ASSET_BYTES = 24 * 1024 * 1024


def resolve_inputs(conn: Any, project_id: UUID, chunk: Chunk) -> list[dict[str, Any]]:
    """Bind project-owned artifact IDs and exact hashes, never arbitrary URLs."""
    sources = []
    for binding in chunk.spec.inputs:
        if chunk.spec.adapter == "matplotlib":
            row = conn.execute(
                "SELECT a.object_key,a.mime,a.size_bytes FROM canonical_results c "
                "JOIN artifacts a ON a.project_id=c.project_id AND a.id=c.artifact_id "
                "AND a.sha256=c.sha256 WHERE c.project_id=%s AND c.sha256=%s "
                "AND a.classification='private'",
                (project_id, binding.sha256),
            ).fetchone()
            if (
                binding.name != "results"
                or not row
                or row["mime"] != "application/x-npz"
                or not 0 < row["size_bytes"] <= MAX_BYTES + 65536
            ):
                raise JobConflict("Render input must be a project-owned canonical result NPZ")
            sources.append({"name": binding.name, "sha256": binding.sha256, **row})
            continue
        if chunk.spec.adapter == "blender_code":
            # Reusable assets (plan Phase 7): only GLBs the asset builder produced.
            row = conn.execute(
                "SELECT object_key,mime,size_bytes FROM artifacts WHERE project_id=%s "
                "AND sha256=%s AND classification='private' AND producer=%s",
                (project_id, binding.sha256, ASSET_PRODUCER),
            ).fetchone()
            if (
                not row
                or row["mime"] != "model/gltf-binary"
                or not 0 < row["size_bytes"] <= MAX_ASSET_BYTES
            ):
                raise JobConflict("Render input must be a project-owned built asset")
            sources.append({"name": binding.name, "sha256": binding.sha256, **row})
            continue
        native_microscopy = (
            getattr(chunk.spec, "template", None) == "native_microscopy@1"
            and binding.name == "source"
        )
        artifact_id = chunk.spec.params.get(
            "source_artifact_id" if native_microscopy else binding.name + "_id"
        )
        try:
            identifier = UUID(str(artifact_id))
        except ValueError as error:
            raise JobConflict("Render input must identify a project artifact") from error
        row = conn.execute(
            "SELECT object_key,mime,size_bytes,producer FROM artifacts "
            "WHERE project_id=%s AND id=%s AND sha256=%s AND classification='private'",
            (project_id, identifier, binding.sha256),
        ).fetchone()
        if row is not None:
            row = dict(row)
            producer = row.pop("producer")
            # Safe ingest stores originals as octet-stream; the type its sandbox
            # validated is recorded on the source item.
            if row["mime"] == "application/octet-stream" and producer == "safe-ingest-v1":
                source = conn.execute(
                    "SELECT metadata->>'mime' AS mime FROM source_items "
                    "WHERE project_id=%s AND artifact_id=%s LIMIT 1",
                    (project_id, identifier),
                ).fetchone()
                row["mime"] = source["mime"] if source else row["mime"]
        mime = (
            "image/tiff"
            if native_microscopy
            else "image/png"
            if binding.name in {"figure", "comparison"}
            else "text/plain"
        )
        if not row or row["mime"] != mime or not 0 < row["size_bytes"] <= MAX_INPUT_BYTES:
            raise JobConflict("Render input is missing, oversized or has an unsupported format")
        sources.append({"name": binding.name, "sha256": binding.sha256, **row})
    return sources


def render_transfers(
    conn: Any, job: dict[str, Any], attempt: dict[str, Any], store: ProjectStore
) -> dict[str, object]:
    conn.execute(
        "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
        (job["id"],),
    )
    chunk = Chunk.model_validate_json(json.dumps(job["spec"]["chunk"]))
    sources = resolve_inputs(conn, job["project_id"], chunk)
    for source in sources:
        source["url"] = signer(store).presigned_get_object(
            store.settings.s3_bucket, source.pop("object_key"), expires=timedelta(seconds=15)
        )
        source.pop("mime")
    return {
        "inputs": sources,
        "chunk": job["spec"]["chunk"],
        "upload_url": signer(store).presigned_put_object(
            store.settings.s3_bucket, attempt["staging_key"], expires=timedelta(seconds=15)
        ),
    }


def validate_completion(content: bytes, chunk: Chunk) -> tuple[RenderResult, dict[str, bytes]]:
    """Reject malformed manifests before writing any artifact or cache metadata."""
    try:
        envelope = json.loads(content)
        result = RenderResult.model_validate_json(json.dumps(envelope["result"]))
        adapter = get_adapter(chunk.spec.adapter)
        if adapter.validate(chunk.spec) or any(
            not c.passed for c in adapter.verify(result, chunk.spec)
        ):
            raise ValueError("Adapter differs")
        if digest(result.logs.encode()) != result.logs_digest:
            raise ValueError("Log digest differs")
        if not result.checks or any(not check.passed for check in result.checks):
            raise ValueError("Verification missing")
        expected_names = [
            f"frame-{frame:06}.png" for frame in range(chunk.start_frame, chunk.end_frame)
        ]
        if [item.path for item in result.files] != expected_names:
            raise ValueError("Output frame set differs")
        blobs = {}
        if len(envelope["blobs"]) != len(result.files):
            raise ValueError("Blob count differs")
        for blob, item in zip(envelope["blobs"], result.files, strict=True):
            data = base64.b64decode(blob["data"], validate=True)
            if (
                len(data) != item.size_bytes
                or len(data) > MAX_FILE
                or digest(data) != item.sha256
                or blob["sha256"] != item.sha256
            ):
                raise ValueError("Output identity differs")
            if (
                data[:8] != b"\x89PNG\r\n\x1a\n"
                or data[12:16] != b"IHDR"
                or len(data) < 33
                or list(struct.unpack("!II", data[16:24])) != chunk.spec.resolution
                or data[24:29] != bytes((8, 6 if chunk.spec.alpha else 2, 0, 0, 0))
            ):
                raise ValueError("Invalid PNG dimensions or format")
            blobs[item.sha256] = data
        if sum(item.size_bytes for item in result.files) > MAX_TOTAL:
            raise ValueError("Total output exceeds limit")
        return result, blobs
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        ValidationError,
        binascii.Error,
    ) as error:
        raise JobConflict("Render output failed manifest, checksum or format validation") from error


def finish_render(queue: Queue, store: ProjectStore, job_id: UUID, token: str) -> dict[str, Any]:
    with store.connection() as conn:
        job, attempt = queue.locked_attempt(conn, job_id, token)
        if job["kind"] != "render_chunk":
            raise JobConflict("Attempt is not a render job")
        chunk = Chunk.model_validate_json(json.dumps(job["spec"]["chunk"]))
        response = store.store.get_object(store.settings.s3_bucket, attempt["staging_key"])
        try:
            content = response.read(MAX_ENVELOPE + 1)
        finally:
            response.close()
            response.release_conn()
        if len(content) > MAX_ENVELOPE:
            raise JobConflict("Render upload exceeds limit")
        result, blobs = validate_completion(content, chunk)
        key = render_identity(chunk, job["spec"].get("scene_content_hash"))
        if key != job["spec"]["cache_key"]:
            raise JobConflict("Render cache identity differs")
        producer = {
            "manim": "manim-render-v1",
            "manim_code": "generated-manim-render-v1",
            "matplotlib": "matplotlib-render-v1",
            "blender": "blender-render-v1",
            "blender_code": "generated-blender-render-v1",
        }.get(chunk.spec.adapter, "reference-render-v1")
        artifact_ids = []
        for sha, data in blobs.items():
            existing = conn.execute(
                "SELECT id,producer,classification FROM artifacts "
                "WHERE project_id=%s AND sha256=%s",
                (job["project_id"], sha),
            ).fetchone()
            if existing:
                if (existing["producer"], existing["classification"]) != (
                    producer,
                    "private",
                ):
                    raise JobConflict("Existing output has different provenance")
                artifact_ids.append(str(existing["id"]))
                continue
            artifact_id = uuid4()
            object_key = f"projects/{job['project_id']}/objects/{sha[7:]}"
            store.store.put_object(
                store.settings.s3_bucket,
                object_key,
                io.BytesIO(data),
                len(data),
                content_type="image/png",
            )
            conn.execute(
                "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,kind,"
                "classification,producer,tool_versions) VALUES (%s,%s,%s,%s,'image/png',%s,"
                "'derived','private',%s,%s)",
                (
                    artifact_id,
                    job["project_id"],
                    sha,
                    object_key,
                    len(data),
                    producer,
                    Jsonb(result.tool_versions),
                ),
            )
            artifact_ids.append(str(artifact_id))
        stored = {"render": result.model_dump(mode="json"), "artifact_ids": artifact_ids}
        queue.locked_attempt(conn, job_id, token)
        conn.execute(
            "INSERT INTO render_cache (project_id,cache_key,artifact_id,result) "
            "VALUES (%s,%s,%s,%s)",
            (job["project_id"], key, UUID(artifact_ids[0]), Jsonb(stored)),
        )
        from menumotion_api.previews import finish_scene_previews

        finish_scene_previews(conn, store, job_id, next(iter(blobs.values())))
        queue.locked_attempt(conn, job_id, token)
        queue.end_attempt(conn, job, "succeeded")
        conn.execute(
            "UPDATE jobs SET status='succeeded',lease_until=NULL,result_artifact_id=%s WHERE id=%s",
            (UUID(artifact_ids[0]), job_id),
        )
        from menumotion_api.production import advance_or_record

        # The chunk is saved even if the final video can't be assembled yet.
        advance_or_record(conn, queue, job["project_id"])
        staging_key = attempt["staging_key"]
        outcome = {"artifact_id": artifact_ids[0], "cache_key": key, "result": stored}
    # The frames are now stored as artifacts; drop the upload envelope once committed.
    # Envelopes were never removed and filled the 4 GB object store (2026-11-21).
    try:
        store.store.remove_object(store.settings.s3_bucket, staging_key)
    except Exception:
        logger.warning("Could not remove render upload %s", staging_key, exc_info=True)
    return outcome


@router.post("/internal/jobs/{job_id}/complete-render")
def complete_render(
    job_id: UUID, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, Any]:
    return finish_render(queue, store, job_id, token)


def reference_spec() -> RenderSpec:
    """Small synthetic example usable by SDK clients and smoke tests."""
    return RenderSpec(
        adapter="compositor",
        adapter_version=ReferenceAdapter().version,
        template="reference_card@1",
        params={"colour": 0x336699},
        inputs=[],
        timing=Timing(fps=30, frames=1),
        quality="still",
        resolution=[32, 18],
        alpha=False,
        seed=42,
    )


@router.post("/internal/jobs/{job_id}/fail-render")
def fail_render(job_id: UUID, check: Check, token: Token, queue: QueueDep) -> dict[str, bool]:
    # Persist only known safe diagnostics; worker exceptions and paths are never stored.
    messages = {
        "render_spec": "Adapter rejected the render specification",
        "render_sandbox": "CPU sandbox unavailable, stopped or timed out",
        "render_verify": "Adapter output verification failed",
        "output_path": "Output path failed validation",
        "output_size": "Output size exceeded its limit",
        "output_file": "Output was not a regular file",
        "output_integrity": "Output checksum or size differed",
        "render_failed": "CPU render failed validation or execution",
    }
    code = check.code if check.code in messages else "render_failed"
    safe = Check(code=code, passed=False, message=messages[code])
    with queue.connection() as conn:
        job, _ = queue.locked_attempt(conn, job_id, token)
        if job["kind"] != "render_chunk":
            raise JobConflict("Attempt is not a render job")
        queue.retry(conn, job, "failed", safe.model_dump_json())
    return {"reported": True}
