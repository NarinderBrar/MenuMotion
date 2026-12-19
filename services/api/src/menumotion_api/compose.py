"""Owner-scoped draft composition; reusable by the future approval coordinator."""

import base64
import io
import json
from datetime import timedelta
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Response
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Chunk
from menumotion_agent.composition import (
    MAX_OUTPUT,
    Clip,
    Composition,
    Input,
    Segment,
    Strict,
    timing,
)
from menumotion_pipeline.queue import JobConflict, Queue
from psycopg.types.json import Jsonb
from pydantic import Field

from menumotion_api.audio_response import media_response
from menumotion_api.jobs import QueueDep, Token
from menumotion_api.parsing_figures import figure_artifact
from menumotion_api.planner.animatic import MotionSketch
from menumotion_api.previews import PreviewRequest, selected_document
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import (
    ProjectNotFound,
    ProjectStore,
    ProjectStoreDep,
    local_input_allowed,
)
from menumotion_api.safe_ingest import signer
from menumotion_specs.canonical import content_hash
from menumotion_specs.models import Issue, ProjectSpec

router = APIRouter(tags=["Private video composition"])
# Base64 JSON envelope: 4/3 of the video plus captions and the composition report.
MAX_ENVELOPE = MAX_OUTPUT * 4 // 3 + 16 * 1024 * 1024


class ComposeRequest(Strict):
    draft_version: int = Field(ge=0)
    # Ordered cache keys per scene. Chunks must cover the complete plate sequence.
    plates: dict[str, list[str]]
    voiceover_artifact_id: UUID | None = Field(default=None, strict=False)
    segments: list[Segment] = Field(default_factory=list, max_length=1000)


def build_composition(
    conn: Any,
    project_id: UUID,
    document: ProjectSpec,
    body: ComposeRequest,
    *,
    motions: dict[str, dict[str, Any]] | None = None,
    profile_override: Literal["legacy", "final"] | None = None,
) -> tuple[Composition, list[dict[str, Any]]]:
    clips, inputs, sources, issues = [], [], [], []
    final_resolution = False
    segments = body.segments
    provenance = None
    transcript_status = "owner_supplied"
    if body.voiceover_artifact_id is not None:
        audio = conn.execute(
            "SELECT * FROM artifacts WHERE project_id=%s AND id=%s AND classification='private' "
            "AND mime IN ('audio/wav','audio/x-wav','audio/wave')",
            (project_id, body.voiceover_artifact_id),
        ).fetchone()
        if not audio or not 0 < audio["size_bytes"] <= 64 * 1024 * 1024:
            raise JobConflict("Voiceover must be a private project WAV of at most 64 MiB")
        provenance = str(
            audio["tool_versions"].get(
                "provenance", "Author-uploaded WAV; timed transcript supplied by the local owner"
            )
        )
        baseline = conn.execute(
            "SELECT segments,transcript_status FROM composition_recordings "
            "WHERE project_id=%s AND artifact_id=%s",
            (project_id, body.voiceover_artifact_id),
        ).fetchone()
        if baseline:
            transcript_status = baseline["transcript_status"]
            saved = [Segment.model_validate(item) for item in baseline["segments"]]
            if segments and segments != saved:
                raise JobConflict("Recording transcript is immutable; upload a new recording")
            segments = saved
        else:
            if not segments:
                profile = conn.execute(
                    "SELECT report FROM source_profiles WHERE project_id=%s "
                    "AND source_sha256=%s AND report->>'kind'='audio' "
                    "ORDER BY created_at DESC LIMIT 1",
                    (project_id, audio["sha256"]),
                ).fetchone()
                if not profile:
                    raise JobConflict(
                        "First composition requires a parsed or supplied timed transcript"
                    )
                segments = [
                    Segment(start=c["anchor"]["start"], end=c["anchor"]["end"], text=c["text"])
                    for c in profile["report"]["chunks"]
                ]
                transcript_status = "unreviewed"
            if any(a.end > b.start for a, b in zip(segments, segments[1:], strict=False)):
                raise JobConflict("Recording transcript segments overlap or are unordered")
            conn.execute(
                "INSERT INTO composition_recordings"
                "(project_id,artifact_id,segments,transcript_status) "
                "VALUES (%s,%s,%s,%s)",
                (
                    project_id,
                    body.voiceover_artifact_id,
                    Jsonb([s.model_dump() for s in segments]),
                    transcript_status,
                ),
            )
        issues.append(
            Issue(
                code="supplied_audio",
                severity="info",
                message="Composition uses the supplied voiceover recording",
            )
        )
        if transcript_status == "ai_voice":
            issues.append(
                Issue(
                    code="ai_voice",
                    severity="info",
                    message="Narration is an AI voice (Kokoro text-to-speech), not a recording",
                )
            )
        if transcript_status == "unreviewed":
            issues.append(
                Issue(
                    code="transcript_unreviewed",
                    severity="warning",
                    message="Recording timings use an unreviewed parser transcript",
                )
            )
        inputs.append(
            Input(name="voiceover.wav", sha256=audio["sha256"], size_bytes=audio["size_bytes"])
        )
        sources.append({"name": "voiceover.wav", "artifact_id": str(audio["id"])})
    if set(body.plates) != {scene.id for scene in document.storyboard.scenes}:
        raise JobConflict("Supply plate cache keys for exactly the selected draft scenes")
    from menumotion_api.scene_outcome import require_scene_visuals
    from menumotion_api.video_duration import require_duration

    require_scene_visuals(
        [s.model_dump(mode="json") for s in document.storyboard.scenes],
        detailed=document.storyboard.production_style == "detailed",
    )
    require_duration(conn, project_id, document, segments)
    for index, scene in enumerate(document.storyboard.scenes):
        duration, audio_start, warnings = timing(scene, segments)
        issues.extend(warnings)
        motion = (motions or {}).get(scene.id)
        if motion:
            if motion["content_hash"] != scene.content_hash or body.plates[scene.id]:
                raise JobConflict("Motion plan differs from the approved scene")
            sketch = MotionSketch.model_validate(motion["sketch"])
            bindings = {}
            for position, obj in enumerate(sketch.objects):
                if not obj.figure_id or obj.figure_id in bindings:
                    continue
                figure = next(
                    (
                        item
                        for item in document.evidence.items
                        if item.id == obj.figure_id and item.kind == "figure"
                    ),
                    None,
                )
                cited = {source.evidence_id for source in scene.sources}
                if figure is None or obj.figure_id not in cited:
                    raise JobConflict("Motion figure must cite an owned evidence figure")
                artifact = figure_artifact(conn, project_id, figure.artifact.sha256)
                if not artifact:
                    raise JobConflict("Motion figure artifact is unavailable")
                name = f"figure-{index}-{position}.png"
                bindings[obj.figure_id] = name
                inputs.append(
                    Input(name=name, sha256=artifact["sha256"], size_bytes=artifact["size_bytes"])
                )
                sources.append({"name": name, "artifact_id": str(artifact["id"])})
            clips.append(
                Clip(
                    scene=scene.model_copy(update={"evidence_label": "illustration"}),
                    frames=[],
                    fps=30,
                    duration=duration,
                    audio_start=audio_start,
                    motion=sketch,
                    figures=bindings,
                )
            )
            continue
        frames: list[str] = []
        previous = None
        for key in body.plates[scene.id]:
            row = conn.execute(
                "SELECT result FROM render_cache WHERE project_id=%s AND cache_key=%s",
                (project_id, key),
            ).fetchone()
            if not row:
                raise JobConflict("Plate render is not complete")
            stored = row["result"]
            # Recover the exact validated chunk and scene binding from its originating job.
            job = conn.execute(
                "SELECT spec FROM jobs WHERE project_id=%s AND kind='render_chunk' "
                "AND spec->>'cache_key'=%s AND status='succeeded' ORDER BY created_at LIMIT 1",
                (project_id, key),
            ).fetchone()
            if not job or job["spec"].get("scene_content_hash") != scene.content_hash:
                raise JobConflict("Plate does not belong to this scene content hash")
            chunk = Chunk.model_validate(job["spec"]["chunk"])
            if chunk.spec.quality not in ("preview", "final") or chunk.spec.alpha:
                raise JobConflict("Composition requires opaque preview/final plates")
            if chunk.start_frame != len(frames) or (
                previous is not None and chunk.spec != previous
            ):
                raise JobConflict("Plate chunks must cover one ordered contiguous render spec")
            previous = chunk.spec
            files = stored["render"]["files"]
            if len(files) != chunk.end_frame - chunk.start_frame:
                raise JobConflict("Plate frame count differs")
            for frame_file in files:
                artifact = conn.execute(
                    "SELECT * FROM artifacts WHERE project_id=%s AND sha256=%s "
                    "AND mime='image/png' "
                    "AND classification='private'",
                    (project_id, frame_file["sha256"]),
                ).fetchone()
                if not artifact or artifact["size_bytes"] > 2 * 1024 * 1024:
                    raise JobConflict("Plate artifact is unavailable")
                name = f"plate-{index}-{len(frames)}.png"
                frames.append(name)
                inputs.append(
                    Input(name=name, sha256=artifact["sha256"], size_bytes=artifact["size_bytes"])
                )
                sources.append({"name": name, "artifact_id": str(artifact["id"])})
        if previous is None or len(frames) != previous.timing.frames:
            raise JobConflict("Plate sequence is incomplete")
        final_resolution = final_resolution or (
            previous.quality == "final" and previous.resolution == [1920, 1080]
        )
        clips.append(
            Clip(
                scene=scene.model_copy(update={"evidence_label": "illustration"})
                if previous.adapter == "manim" and previous.template == "concept_sketch@1"
                else scene,
                frames=frames,
                fps=previous.timing.fps,
                stretch=previous.adapter == "matplotlib"
                and abs(len(frames) / previous.timing.fps - duration) > 1 / previous.timing.fps,
                duration=duration,
                audio_start=audio_start,
            )
        )
    return Composition(
        clips=clips,
        inputs=inputs,
        issues=issues,
        recording_provenance=provenance,
        # Owner decision 2026-11-20 (replaces 2026-11-15): no status text in the picture
        # on any render. The evidence label and AI-voice provenance stay in metadata
        # and on the review page.
        badges=False,
        profile=profile_override
        or (
            "final"
            if final_resolution or any(clip.motion or clip.stretch for clip in clips)
            else "legacy"
        ),
    ), sources


def enqueue_composition(
    conn: Any, queue: Queue, project_id: UUID, request: Composition, sources: list[dict[str, Any]]
) -> dict[str, Any]:
    project = queue.project(conn, project_id)
    if not local_input_allowed(project):
        raise JobConflict("Only synthetic or published-paper composition is currently enabled")
    key = content_hash(request.model_dump(mode="json"))
    row = conn.execute(
        "SELECT * FROM compositions WHERE project_id=%s AND content_hash=%s", (project_id, key)
    ).fetchone()
    retry_cancelled = False
    if row:
        job = conn.execute(
            "SELECT status,revision FROM jobs WHERE id=%s", (row["job_id"],)
        ).fetchone()
        retry_cancelled = job["status"] == "cancelled"
        if row["artifacts"] or (job["revision"] == project["job_revision"] and not retry_cancelled):
            return {
                "content_hash": key,
                "job_id": str(row["job_id"]),
                "status": job["status"],
                "artifacts": row["artifacts"],
                "issues": [i.model_dump() for i in request.issues],
            }
        conn.execute(
            "DELETE FROM compositions WHERE project_id=%s AND content_hash=%s", (project_id, key)
        )
    job = queue.enqueue(
        conn,
        project_id,
        key=f"compose-{project['job_revision']}-{key}"
        + (f"-retry-{uuid4().hex[:8]}" if retry_cancelled else ""),
        kind="compose_video",
        pool="cpu",
        timeout_seconds=3600,  # queue ceiling; videos may run 480 s
        spec={
            "composition": request.model_dump(mode="json"),
            "sources": sources,
            "content_hash": key,
        },
    )
    conn.execute(
        "INSERT INTO compositions(project_id,content_hash,job_id) VALUES (%s,%s,%s)",
        (project_id, key, job["id"]),
    )
    return {
        "content_hash": key,
        "job_id": str(job["id"]),
        "status": job["status"],
        "artifacts": None,
        "issues": [i.model_dump() for i in request.issues],
    }


@router.post("/v1/projects/{project_id}/compositions")
def request_composition(
    project_id: UUID,
    body: ComposeRequest,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    queue: QueueDep,
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        document = selected_document(
            conn, project_id, PreviewRequest(draft_version=body.draft_version)
        )
        try:
            request, sources = build_composition(conn, project_id, document, body)
        except ValueError as error:
            raise JobConflict("Composition timing or inputs are invalid") from error
        return enqueue_composition(conn, queue, project_id, request, sources)


@router.get("/v1/projects/{project_id}/compositions")
def list_compositions(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        rows = conn.execute(
            "SELECT "
            "c.content_hash,c.job_id,c.artifacts,j.status,"
            "j.spec->'composition'->'issues' AS issues FROM compositions c "
            "JOIN jobs j ON j.id=c.job_id WHERE c.project_id=%s",
            (project_id,),
        ).fetchall()
        return {"compositions": rows}


@router.get("/v1/projects/{project_id}/compositions/{key}/{name}")
def get_composition(
    project_id: UUID,
    key: str,
    name: str,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        row: Any = conn.execute(
            "SELECT artifacts FROM compositions WHERE project_id=%s AND content_hash=%s",
            (project_id, key),
        ).fetchone()
        if (
            name not in ("video.mp4", "captions.vtt", "composition.json")
            or not row
            or not row["artifacts"]
        ):
            raise ProjectNotFound("Composition output not found")
        artifact: Any = conn.execute(
            "SELECT * FROM artifacts WHERE project_id=%s AND id=%s AND classification='private'",
            (project_id, UUID(row["artifacts"][name])),
        ).fetchone()
        raw = read_object(store, artifact["object_key"], MAX_OUTPUT)
        if len(raw) != artifact["size_bytes"] or digest(raw) != artifact["sha256"]:
            raise JobConflict("Composition output identity differs")
        if artifact["mime"] == "video/mp4":
            return media_response(raw, range_header, media_type="video/mp4")
        return Response(raw, media_type=artifact["mime"], headers={"Cache-Control": "no-store"})


def read_object(store: ProjectStore, key: str, limit: int) -> bytes:
    response = store.store.get_object(store.settings.s3_bucket, key)
    try:
        raw = response.read(limit + 1)
    finally:
        response.close()
        response.release_conn()
    if len(raw) > limit:
        raise JobConflict("Composition object exceeds limit")
    return raw


def composition_transfers(
    conn: Any, job: dict[str, Any], attempt: dict[str, Any], store: ProjectStore
) -> dict[str, Any]:
    request = Composition.model_validate(job["spec"]["composition"])
    conn.execute(
        "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
        (job["id"],),
    )
    # One query for every input: a 4,000-frame video ran 4,000 queries per refresh while
    # holding the job lock, so heartbeats timed out and composition failed (2026-11-18).
    rows = conn.execute(
        "SELECT * FROM artifacts WHERE project_id=%s AND id=ANY(%s::uuid[]) "
        "AND classification='private'",
        (job["project_id"], [UUID(source["artifact_id"]) for source in job["spec"]["sources"]]),
    ).fetchall()
    artifacts = {row["id"]: row for row in rows}
    transfers = []
    for source, binding in zip(job["spec"]["sources"], request.inputs, strict=True):
        artifact = artifacts.get(UUID(source["artifact_id"]))
        if (
            not artifact
            or artifact["sha256"] != binding.sha256
            or artifact["size_bytes"] != binding.size_bytes
            or source["name"] != binding.name
        ):
            raise JobConflict("Composition input identity differs")
        transfers.append(
            {
                **binding.model_dump(),
                "url": signer(store).presigned_get_object(
                    store.settings.s3_bucket, artifact["object_key"], expires=timedelta(seconds=15)
                ),
            }
        )
    return {
        "composition": request.model_dump(mode="json"),
        "inputs": transfers,
        "upload_url": signer(store).presigned_put_object(
            store.settings.s3_bucket, attempt["staging_key"], expires=timedelta(seconds=15)
        ),
    }


def validate_outputs(raw: bytes, request: Composition) -> tuple[dict[str, bytes], dict[str, Any]]:
    try:
        envelope = json.loads(raw)
        if set(envelope) != {"video.mp4", "captions.vtt", "composition.json"}:
            raise ValueError("Output set differs")
        blobs = {name: base64.b64decode(value, validate=True) for name, value in envelope.items()}
        from menumotion_agent.composition import captions

        if (
            blobs["captions.vtt"] != captions(request).encode()
            or not 0 < len(blobs["video.mp4"]) <= MAX_OUTPUT
        ):
            raise ValueError("Output differs")
        if (
            len(blobs["captions.vtt"]) > 512 * 1024
            or len(blobs["composition.json"]) > 2 * 1024 * 1024
        ):
            raise ValueError("Composition sidecar exceeds limit")
        video = blobs["video.mp4"]
        if video[4:8] != b"ftyp" or not 0 < video.find(b"moov") < video.find(b"mdat"):
            raise ValueError("Faststart MP4 required")
        report = json.loads(blobs["composition.json"])
        if request.profile == "final" and report.get("output") != {
            "width": request.width,
            "height": request.height,
            "fps": request.fps,
        }:
            raise ValueError("Final export profile differs")
        expected: list[dict[str, Any]] = []
        offset = 0
        for clip in request.clips:
            count = round(clip.duration * request.fps)
            if request.badges:
                expected.extend(
                    {"frame": n, "label": clip.scene.evidence_label, "passed": True}
                    for n in sorted({offset, offset + count // 2, offset + count - 1})
                )
            offset += count
        if (
            report["badge_samples"] != expected
            or abs(report["duration_s"] - offset / request.fps) > 0.001
            or not report["tool_versions"].get("ffmpeg")
        ):
            raise ValueError("Composition checks differ")
        return blobs, report
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise JobConflict("Composition output validation failed") from error


@router.post("/internal/jobs/{job_id}/complete-composition")
def complete_composition(
    job_id: UUID, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        job, attempt = queue.locked_attempt(conn, job_id, token)
        if job["kind"] != "compose_video":
            raise JobConflict("Attempt is not a composition job")
        request = Composition.model_validate(job["spec"]["composition"])
        blobs, report = validate_outputs(
            read_object(store, attempt["staging_key"], MAX_ENVELOPE), request
        )
        from menumotion_api.video_duration import duration_problem, duration_selection

        selection = duration_selection(conn, job["project_id"])
        problem = duration_problem(
            report["duration_s"], selection["target_seconds"], "Rendered video"
        )
        if problem:
            raise JobConflict(problem)
        artifacts = {}
        for name, raw in blobs.items():
            sha = digest(raw)
            existing = conn.execute(
                "SELECT id,mime,producer FROM artifacts WHERE project_id=%s AND sha256=%s AND "
                "classification='private'",
                (job["project_id"], sha),
            ).fetchone()
            mime = {
                "video.mp4": "video/mp4",
                "captions.vtt": "text/vtt",
                "composition.json": "application/json",
            }[name]
            if existing and (existing["mime"], existing["producer"]) != (mime, "compose-v1"):
                raise JobConflict("Existing composition output has different provenance")
            identifier = existing["id"] if existing else uuid4()
            if not existing:
                key = f"projects/{job['project_id']}/objects/{sha[7:]}"
                store.store.put_object(
                    store.settings.s3_bucket, key, io.BytesIO(raw), len(raw), content_type=mime
                )
                conn.execute(
                    "INSERT INTO "
                    "artifacts(id,project_id,sha256,object_key,mime,size_bytes,kind,"
                    "classification,producer,tool_versions) "
                    "VALUES (%s,%s,%s,%s,%s,%s,'derived','private','compose-v1',%s)",
                    (
                        identifier,
                        job["project_id"],
                        sha,
                        key,
                        mime,
                        len(raw),
                        Jsonb(report["tool_versions"]),
                    ),
                )
            for source in job["spec"]["sources"]:
                conn.execute(
                    "INSERT INTO artifact_parents(project_id,artifact_id,parent_id) "
                    "VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                    (job["project_id"], identifier, UUID(source["artifact_id"])),
                )
            artifacts[name] = str(identifier)
        queue.locked_attempt(conn, job_id, token)
        conn.execute(
            "UPDATE compositions SET artifacts=%s WHERE project_id=%s AND "
            "content_hash=%s AND job_id=%s",
            (Jsonb(artifacts), job["project_id"], job["spec"]["content_hash"], job_id),
        )
        queue.end_attempt(conn, job, "succeeded")
        conn.execute(
            "UPDATE jobs SET status='succeeded',lease_until=NULL,result_artifact_id=%s WHERE id=%s",
            (UUID(artifacts["video.mp4"]), job_id),
        )
        from menumotion_api.production import advance_production

        advance_production(conn, queue, job["project_id"])
        return {"artifacts": artifacts}


class PlateRequest(Strict):
    draft_version: int = Field(ge=0)
    quality: str = Field(default="preview", pattern="^(preview|final)$")


@router.post("/v1/projects/{project_id}/composition-plates")
def request_plates(
    project_id: UUID,
    body: PlateRequest,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    queue: QueueDep,
) -> dict[str, Any]:
    from menumotion_agent.adapters.sandbox import get_adapter

    from menumotion_api.previews import bind_visual_inputs, still_chunk
    from menumotion_api.render_jobs import enqueue_render
    from menumotion_specs.models import Timing

    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        document = selected_document(
            conn, project_id, PreviewRequest(draft_version=body.draft_version)
        )
        plates = {}
        jobs: list[dict[str, Any]] = []
        for scene in document.storyboard.scenes:
            chunk, _ = still_chunk(
                conn, project_id, bind_visual_inputs(conn, store, project_id, scene, document)
            )
            # Render the two-second plate animation; composition holds its final frame
            # to the narration duration. Adapters reveal during the first second.
            fps = 30
            spec = chunk.spec.model_copy(
                update={
                    "quality": body.quality,
                    "timing": Timing(fps=fps, frames=2 * fps),
                    "resolution": [512, 288]
                    if chunk.spec.adapter == "compositor"
                    else ([640, 360] if body.quality == "preview" else [1920, 1080]),
                }
            )
            chunks = get_adapter(spec.adapter).plan(spec)
            results = [
                enqueue_render(
                    conn,
                    queue,
                    project_id,
                    item,
                    scene_content_hash=scene.content_hash,
                    queue_position=len(jobs) + index,
                )
                for index, item in enumerate(chunks)
            ]
            plates[scene.id] = [item["cache_key"] for item in results]
            jobs.extend(results)
        return {"plates": plates, "renders": jobs}


@router.get("/v1/projects/{project_id}/composition-narration")
def check_narration(
    project_id: UUID,
    voiceover_artifact_id: UUID,
    draft_version: int,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    """Check an edited draft against its immutable recording without rerendering plates."""
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        document = selected_document(conn, project_id, PreviewRequest(draft_version=draft_version))
        baseline: Any = conn.execute(
            "SELECT segments FROM composition_recordings WHERE project_id=%s AND artifact_id=%s",
            (project_id, voiceover_artifact_id),
        ).fetchone()
        if not baseline:
            raise ProjectNotFound(
                "Recording transcript has not been bound by a composition request"
            )
        segments = [Segment.model_validate(item) for item in baseline["segments"]]
        issues: list[dict[str, Any]] = []
        clips = []
        for scene in document.storyboard.scenes:
            try:
                duration, start, warnings = timing(scene, segments)
            except ValueError as error:
                raise JobConflict("Voiceover scene has no matching transcript segment") from error
            issues.extend(issue.model_dump() for issue in warnings)
            clips.append({"scene_id": scene.id, "duration_s": duration, "audio_start_s": start})
        return {"issues": issues, "clips": clips}
