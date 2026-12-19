"""Private, fenced media preparation from frozen sources through the offline host worker."""

import base64
import hashlib
import io
import json
import math
import struct
import zlib
from datetime import timedelta
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Response
from menumotion_agent.evidence_media import algorithm_hash
from menumotion_agent.local_model import invalid_constant, unique_object
from menumotion_pipeline.queue import JobConflict
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator

from menumotion_api.evidence.api import frozen_inputs
from menumotion_api.jobs import QueueDep, Token
from menumotion_api.llm.types import ClosedModel, canonical, content_hash
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore, ProjectStoreDep
from menumotion_api.safe_ingest import signer

MAX_IMAGE = 8 * 1024 * 1024
MAX_ENVELOPE = 44 * 1024 * 1024
Coordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False, strict=True)]
router = APIRouter(tags=["Private evidence media"])


class Selection(ClosedModel):
    source_id: UUID
    kind: Literal["figure", "page"]
    page: int | None = Field(default=None, ge=1, le=100, strict=True)
    box: list[Coordinate] = Field(
        default_factory=lambda: [0.0, 0.0, 1.0, 1.0], min_length=4, max_length=4
    )

    @model_validator(mode="after")
    def valid_selection(self) -> "Selection":
        if (self.kind == "page") != (self.page is not None):
            raise ValueError("Only a PDF selection requires a page")
        if not self.box[0] < self.box[2] or not self.box[1] < self.box[3]:
            raise ValueError("Crop coordinates must be ordered")
        return self


class MediaRequest(ClosedModel):
    intake_id: UUID
    selections: list[Selection] = Field(min_length=1, max_length=4)


def png_dimensions(content: bytes) -> list[int]:
    """Check bounded, metadata-free RGB PNG structure and inflated row bounds."""
    if len(content) > MAX_IMAGE or content[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Expected a bounded PNG")
    offset, dimensions, compressed = 8, [], bytearray()
    finished = False
    while offset < len(content):
        if offset + 12 > len(content):
            raise ValueError("Truncated PNG")
        size = struct.unpack(">I", content[offset : offset + 4])[0]
        kind = content[offset + 4 : offset + 8]
        end = offset + size + 12
        if end > len(content) or kind not in {b"IHDR", b"IDAT", b"IEND"}:
            raise ValueError("Unexpected PNG chunk or metadata")
        body = content[offset + 8 : end - 4]
        if zlib.crc32(kind + body) != struct.unpack(">I", content[end - 4 : end])[0]:
            raise ValueError("PNG CRC differs")
        if kind == b"IHDR":
            if offset != 8 or size != 13:
                raise ValueError("Invalid PNG header")
            width, height, depth, color, comp, filtering, interlace = struct.unpack(
                ">IIBBBBB", body
            )
            if (
                not 1 <= width <= 1280
                or not 1 <= height <= 1280
                or (depth, color, comp, filtering, interlace) != (8, 2, 0, 0, 0)
            ):
                raise ValueError("Expected bounded RGB PNG")
            dimensions = [width, height]
        elif kind == b"IDAT":
            if not dimensions:
                raise ValueError("PNG data precedes header")
            compressed.extend(body)
        else:
            if size or end != len(content):
                raise ValueError("Invalid PNG end")
            finished = True
        offset = end
    if not dimensions or not finished:
        raise ValueError("Incomplete PNG")
    stride = 1 + 3 * dimensions[0]
    expected = stride * dimensions[1]
    decoder = zlib.decompressobj()
    pixels = decoder.decompress(compressed, expected + 1)
    if (
        len(pixels) != expected
        or not decoder.eof
        or decoder.unused_data
        or any(pixels[index] > 4 for index in range(0, expected, stride))
    ):
        raise ValueError("Invalid PNG scanline data")
    return dimensions


def validate_result(
    content: bytes, spec: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, bytes]]:
    if len(content) > MAX_ENVELOPE:
        raise ValueError("Media envelope too large")
    result = json.loads(content, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    report = result["report"]
    if len(canonical(report)) > 32768:
        raise ValueError("Media metadata exceeds limit")
    selections = spec["selections"]
    if (
        report["version"] != "evidence-media-v1"
        or report["algorithm_hash"] != spec["algorithm_hash"]
        or len(report["prepared"]) != len(selections)
        or not isinstance(report["pillow"], str)
        or len(report["pillow"]) > 100
    ):
        raise ValueError("Media report version or selection set differs")
    blobs = result["blobs"]
    if not isinstance(blobs, list) or not 1 <= len(blobs) <= 4:
        raise ValueError("Invalid media blob set")
    images = {}
    for blob in blobs:
        if len(blob["data"]) > (MAX_IMAGE + 2) // 3 * 4:
            raise ValueError("Encoded media exceeds limit")
        raw = base64.b64decode(blob["data"], validate=True)
        sha = "sha256:" + hashlib.sha256(raw).hexdigest()
        if sha != blob["sha256"] or sha in images:
            raise ValueError("Media hash differs or duplicated")
        png_dimensions(raw)
        images[sha] = raw
    if set(images) != {item["sha256"] for item in report["prepared"]}:
        raise ValueError("Media blob set differs from report")
    for index, (selection, item) in enumerate(zip(selections, report["prepared"], strict=True)):
        if any(item[key] != selection[key] for key in ("kind", "page", "box")) or (
            item["source_sha256"] != selection["sha256"]
        ):
            raise ValueError("Media selection provenance differs")
        raw = images[item["sha256"]]
        dims = item["source_dimensions"]
        if (
            item["dimensions"] != png_dimensions(raw)
            or type(item["size_bytes"]) is not int
            or item["size_bytes"] != len(raw)
            or item["path"] != f"prepared-{index}.png"
            or len(dims) != 2
            or any(type(value) is not int or not 1 <= value <= 8192 for value in dims)
            or math.prod(dims) > 16000000
            or item["pixel_box"]
            != [
                math.floor(selection["box"][0] * dims[0]),
                math.floor(selection["box"][1] * dims[1]),
                math.ceil(selection["box"][2] * dims[0]),
                math.ceil(selection["box"][3] * dims[1]),
            ]
        ):
            raise ValueError("Media dimensions or crop differ")
        crop_width = item["pixel_box"][2] - item["pixel_box"][0]
        crop_height = item["pixel_box"][3] - item["pixel_box"][1]
        width, height = item["dimensions"]
        scale = min(1.0, 1280 / max(crop_width, crop_height))
        if (
            max(width, height) != min(1280, max(crop_width, crop_height))
            or abs(width - crop_width * scale) > 1
            or abs(height - crop_height * scale) > 1
        ):
            raise ValueError("Prepared image dimensions do not match the bounded crop")
    canonical(report)
    return report, images


@router.post("/v1/projects/{project_id}/evidence-media", status_code=202)
def enqueue_media(
    project_id: UUID,
    body: MediaRequest,
    profile: CurrentLocalProfile,
    queue: QueueDep,
    store: ProjectStoreDep,
) -> dict[str, object]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        intake, inputs = frozen_inputs(conn, store, project_id, profile.user_id, body.intake_id)
        by_id = {item["source_id"]: item for item in inputs}
        selections = []
        for selection in body.selections:
            source = by_id.get(str(selection.source_id))
            if (
                source is None
                or (selection.kind == "figure" and source["role"] != "figure")
                or (
                    selection.kind == "page"
                    and (
                        source["report"].get("kind") != "pdf"
                        or selection.page is None
                        or selection.page > source["report"]["pages"]
                    )
                )
            ):
                raise ProjectConflict("Selection is outside this frozen intake")
            row = conn.execute(
                "SELECT a.id,a.size_bytes,s.metadata FROM source_items s JOIN artifacts a "
                "ON a.project_id=s.project_id AND a.id=s.artifact_id "
                "WHERE s.project_id=%s AND s.id=%s",
                (project_id, selection.source_id),
            ).fetchone()
            allowed = (
                {"image/png", "image/jpeg"} if selection.kind == "figure" else {"application/pdf"}
            )
            if (
                row is None
                or row["size_bytes"] > 32 * 1024 * 1024
                or row["metadata"]["mime"] not in allowed
            ):
                raise ProjectConflict("Media source type or size is unsupported")
            selections.append(
                {
                    **selection.model_dump(mode="json"),
                    "sha256": source["sha256"],
                    "profile_id": source["profile_id"],
                    "artifact_id": str(row["id"]),
                }
            )
        spec = {
            "intake_id": str(body.intake_id),
            "intake_hash": intake["content_hash"],
            "algorithm_hash": algorithm_hash(),
            "selections": selections,
        }
        job = queue.enqueue(
            conn,
            project_id,
            key="media-" + content_hash(spec)[7:],
            kind="prepare_evidence_media",
            pool="cpu",
            spec=spec,
            timeout_seconds=300,
        )
        return {"job_id": job["id"], "status": job["status"]}


def media_transfers(
    conn: Any, job: dict[str, Any], attempt: dict[str, Any], store: ProjectStore
) -> dict[str, object]:
    signing = signer(store)
    sources = []
    for selection in job["spec"]["selections"]:
        row = conn.execute(
            "SELECT object_key,size_bytes FROM artifacts "
            "WHERE project_id=%s AND id=%s AND sha256=%s",
            (job["project_id"], UUID(selection["artifact_id"]), selection["sha256"]),
        ).fetchone()
        if row is None:
            raise JobConflict("Frozen media source is unavailable")
        sources.append(
            {
                **selection,
                "size_bytes": row["size_bytes"],
                "input_url": signing.presigned_get_object(
                    store.settings.s3_bucket, row["object_key"], expires=timedelta(seconds=15)
                ),
            }
        )
    conn.execute(
        "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
        (job["id"],),
    )
    return {
        "sources": sources,
        "upload_url": signing.presigned_put_object(
            store.settings.s3_bucket, attempt["staging_key"], expires=timedelta(seconds=15)
        ),
    }


def persist_blob(
    conn: Any,
    store: ProjectStore,
    project_id: UUID,
    raw: bytes,
    mime: str,
    parents: set[UUID],
    versions: dict[str, Any],
) -> UUID:
    sha = "sha256:" + hashlib.sha256(raw).hexdigest()
    previous = conn.execute(
        "SELECT id,classification,size_bytes FROM artifacts WHERE project_id=%s AND sha256=%s",
        (project_id, sha),
    ).fetchone()
    if previous:
        if previous["classification"] != "private" or previous["size_bytes"] != len(raw):
            raise JobConflict("Existing media bytes have incompatible metadata")
        # Deduplication reuses bytes without rewriting their producer or adding a cyclic parent.
        return UUID(str(previous["id"]))
    identity = uuid4()
    key = f"projects/{project_id}/objects/{sha[7:]}"
    store.store.put_object(
        store.settings.s3_bucket, key, io.BytesIO(raw), len(raw), content_type=mime
    )
    conn.execute(
        "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,"
        "kind,classification,producer,tool_versions) "
        "VALUES (%s,%s,%s,%s,%s,%s,'derived','private','evidence-media-v1',%s)",
        (identity, project_id, sha, key, mime, len(raw), Jsonb(versions)),
    )
    for parent in parents:
        conn.execute(
            "INSERT INTO artifact_parents VALUES (%s,%s,%s)", (project_id, identity, parent)
        )
    return identity


@router.post("/internal/jobs/{job_id}/complete-media")
def complete_media(
    job_id: UUID, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, UUID]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        job, attempt = queue.locked_attempt(conn, job_id, token)
        if job["kind"] != "prepare_evidence_media":
            raise JobConflict("Attempt is not a media job")
        response = store.store.get_object(store.settings.s3_bucket, attempt["staging_key"])
        try:
            content = response.read(MAX_ENVELOPE + 1)
        finally:
            response.close()
            response.release_conn()
        try:
            report, images = validate_result(content, job["spec"])
        except (ValueError, KeyError, TypeError, zlib.error, struct.error) as error:
            raise JobConflict("Invalid prepared media output") from error
        versions = {"algorithm_hash": report["algorithm_hash"], "pillow": report["pillow"]}
        parents = {UUID(item["artifact_id"]) for item in job["spec"]["selections"]}
        outputs = {}
        for sha, raw in images.items():
            image_parents = {
                UUID(s["artifact_id"])
                for s, p in zip(job["spec"]["selections"], report["prepared"], strict=True)
                if p["sha256"] == sha
            }
            outputs[sha] = persist_blob(
                conn, store, job["project_id"], raw, "image/png", image_parents, versions
            )
        report_id = persist_blob(
            conn, store, job["project_id"], canonical(report), "application/json", parents, versions
        )
        run_id = uuid4()
        conn.execute(
            "INSERT INTO evidence_media_runs "
            "(id,project_id,intake_id,job_id,report_artifact_id,document) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (
                run_id,
                job["project_id"],
                UUID(job["spec"]["intake_id"]),
                job_id,
                report_id,
                Jsonb(report),
            ),
        )
        for index, (selection, prepared) in enumerate(
            zip(job["spec"]["selections"], report["prepared"], strict=True)
        ):
            conn.execute(
                "INSERT INTO evidence_media_items "
                "(project_id,run_id,ordinal,source_item_id,profile_id,artifact_id,document) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    job["project_id"],
                    run_id,
                    index,
                    UUID(selection["source_id"]),
                    UUID(selection["profile_id"]),
                    outputs[prepared["sha256"]],
                    Jsonb(prepared),
                ),
            )
        queue.locked_attempt(conn, job_id, token)
        queue.end_attempt(conn, job, "succeeded")
        conn.execute(
            "UPDATE jobs SET status='succeeded',lease_until=NULL,result_artifact_id=%s WHERE id=%s",
            (report_id, job_id),
        )
        return {"run_id": run_id, "artifact_id": report_id}


@router.get("/v1/projects/{project_id}/evidence-media/{job_id}")
def read_media(
    project_id: UUID, job_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        run = conn.execute(
            "SELECT * FROM evidence_media_runs WHERE project_id=%s AND job_id=%s",
            (project_id, job_id),
        ).fetchone()
        if run is None:
            raise ProjectNotFound("Prepared media not found")
        items = conn.execute(
            "SELECT * FROM evidence_media_items WHERE project_id=%s AND run_id=%s ORDER BY ordinal",
            (project_id, run["id"]),
        ).fetchall()
        return {**run, "items": items}


@router.get("/v1/projects/{project_id}/evidence-media/{job_id}/{ordinal}")
def read_image(
    project_id: UUID,
    job_id: UUID,
    ordinal: int,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
) -> Response:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        row = conn.execute(
            "SELECT a.object_key,a.sha256 FROM evidence_media_items m "
            "JOIN evidence_media_runs r ON r.project_id=m.project_id AND r.id=m.run_id "
            "JOIN artifacts a ON a.project_id=m.project_id AND a.id=m.artifact_id "
            "WHERE r.project_id=%s AND r.job_id=%s AND m.ordinal=%s",
            (project_id, job_id, ordinal),
        ).fetchone()
        if row is None:
            raise ProjectNotFound("Prepared image not found")
        response = store.store.get_object(store.settings.s3_bucket, row["object_key"])
        try:
            raw = response.read(MAX_IMAGE + 1)
        finally:
            response.close()
            response.release_conn()
        if "sha256:" + hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ProjectConflict("Stored image checksum differs")
        return Response(
            raw,
            media_type="image/png",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
