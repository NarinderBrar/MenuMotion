"""Author duration resolutions and measured render timing; frozen intake stays immutable."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter
from menumotion_agent.composition import Segment, timing
from menumotion_pipeline.queue import JobConflict
from psycopg.types.json import Jsonb
from pydantic import Field

from menumotion_api.operation_control import check_operation
from menumotion_api.planner.contracts import MAX_VIDEO_SECONDS, MIN_VIDEO_SECONDS
from menumotion_api.planner.timing import (
    TIMING_TOLERANCE_FRACTION,
    TIMING_TOLERANCE_SECONDS,
    duration_conflict,
)
from menumotion_api.production_narration import recording_choice
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectStoreDep
from menumotion_api.revisions import Preconditions, draft, precondition, revision
from menumotion_specs.models import ProjectSpec

router = APIRouter(tags=["Video duration"])
EVENT = "video.duration_resolved"


def duration_selection(conn: Any, project_id: UUID) -> dict[str, Any]:
    saved = conn.execute(
        "SELECT id,payload FROM project_events WHERE project_id=%s AND event_type=%s "
        "ORDER BY id DESC LIMIT 1",
        (project_id, EVENT),
    ).fetchone()
    if saved and isinstance(saved.get("payload"), dict):
        return {**saved["payload"], "resolution_id": saved["id"]}
    intake = conn.execute(
        "SELECT report FROM intake_sessions WHERE project_id=%s",
        (project_id,),
    ).fetchone()
    report = intake.get("report", {}) if intake else {}
    return {
        "target_seconds": (report.get("video") or {}).get("target_duration_s"),
        "video_text": (report.get("instructions") or {}).get("video", ""),
        "resolution_id": None,
    }


def duration_problem(seconds: float, target: float | None, label: str) -> str | None:
    if target is None:
        return None
    tolerance = max(TIMING_TOLERANCE_SECONDS, target * TIMING_TOLERANCE_FRACTION)
    if abs(seconds - target) <= tolerance + 1e-6:
        return None
    return (
        f"{label} is {seconds:.2f} s; selected duration is {target:g} s "
        f"(tolerance ±{tolerance:g} s). Edit scene timing or explicitly choose a new total."
    )


def verified_ai_segments(
    conn: Any, project_id: UUID, document: dict[str, Any]
) -> list[Segment] | None:
    """A completed voice matching this exact narration supersedes word-rate estimates."""
    from menumotion_api.ai_voice import voice_matches

    voice = conn.execute(
        "SELECT j.spec,v.report FROM ai_voices v JOIN jobs j ON j.id=v.job_id "
        "AND j.project_id=v.project_id WHERE v.project_id=%s "
        "AND v.artifact_id IS NOT NULL AND j.status='succeeded' ORDER BY v.created_at DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    if voice is None or not voice_matches(voice["spec"], voice["report"], document):
        return None
    return [
        Segment(start=s["start"], end=s["end"], text=s["text"]) for s in voice["report"]["segments"]
    ]


def timing_status(
    selection: dict[str, Any],
    document: ProjectSpec,
    segments: list[Segment],
) -> dict[str, Any]:
    target = selection["target_seconds"]
    conflict = duration_conflict(selection["video_text"], target)
    problems = [conflict] if conflict else []
    planned = sum(s.narration.end - s.narration.start for s in document.storyboard.scenes)
    composed = 0.0
    complete = True
    for scene in document.storyboard.scenes:
        try:
            length, start, _ = timing(scene, segments)
        except ValueError:
            complete = False
            problems.append(f"{scene.title}: choose aligned narration before rendering.")
            continue
        composed += length
        if segments and scene.narration.text.strip() and start is None:
            problems.append(f"{scene.title}: selected narration has no matching scene start.")
        if start is not None:
            segment = next(s for s in segments if abs(s.start - start) < 0.001)
            if segment.end - segment.start > length + 1 / 30:
                problems.append(
                    f"{scene.title}: measured narration lasts {segment.end - segment.start:.2f} s "
                    f"but the scene lasts {length:.2f} s. Extend the scene to avoid cutting speech."
                )
    # Clips are concatenated; current transitions are inside each clip, not extra time.
    if complete:
        problem = duration_problem(composed, target, "Composition timeline")
        if problem:
            problems.append(problem)
    return {
        **selection,
        "planned_seconds": planned,
        "composition_seconds": composed if complete else None,
        "narration_end_seconds": max((s.end for s in segments), default=None),
        "tolerance_seconds": max(TIMING_TOLERANCE_SECONDS, target * TIMING_TOLERANCE_FRACTION)
        if target is not None
        else None,
        "problems": problems,
        "ready": not problems,
    }


def require_duration(
    conn: Any,
    project_id: UUID,
    document: ProjectSpec,
    segments: list[Segment],
) -> dict[str, Any]:
    result = timing_status(duration_selection(conn, project_id), document, segments)
    if result["problems"]:
        raise JobConflict(" ".join(result["problems"][:6]))
    return result


class DurationResolution(Preconditions):
    target_seconds: int = Field(ge=int(MIN_VIDEO_SECONDS), le=int(MAX_VIDEO_SECONDS), strict=True)
    video_text: str = Field(min_length=1, max_length=50000)
    expected_resolution_id: int | None = Field(default=None, ge=1, strict=True)


@router.get("/v1/projects/{project_id}/video-duration")
def read_duration(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    voiceover_artifact_id: UUID | None = None,
) -> dict[str, Any]:
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        current = draft(conn, project_id, revision(conn, project_id))
        recording = recording_choice(conn, project_id, voiceover_artifact_id, [], bind=False)
        return {
            **timing_status(
                duration_selection(conn, project_id),
                ProjectSpec.model_validate(current["document"]),
                [Segment.model_validate(s) for s in recording["segments"]],
            ),
            "base_revision": current["current_revision"],
            "draft_version": current["version"],
            "editable": project.status == "storyboard_review",
        }


@router.put("/v1/projects/{project_id}/video-duration")
def resolve_duration(
    project_id: UUID,
    body: DurationResolution,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status != "storyboard_review":
            raise ProjectConflict("Duration can only change while reviewing the storyboard")
        check_operation(conn, project_id)
        current = draft(conn, project_id, revision(conn, project_id))
        precondition(conn, project_id, body, current)
        previous = duration_selection(conn, project_id)
        if previous["resolution_id"] != body.expected_resolution_id:
            if all(
                previous.get(key) == value
                for key, value in {
                    "target_seconds": body.target_seconds,
                    "video_text": body.video_text,
                    "previous_resolution_id": body.expected_resolution_id,
                    "base_revision": body.base_revision,
                    "draft_version": body.expected_version,
                }.items()
            ):
                return {
                    "resolution_id": previous["resolution_id"],
                    "target_seconds": body.target_seconds,
                }
            raise ProjectConflict("Duration changed; reload before saving your selection")
        if not body.video_text.strip():
            raise ProjectConflict("Retain the video instructions when choosing a duration")
        conflict = duration_conflict(body.video_text, body.target_seconds)
        if conflict:
            raise ProjectConflict(conflict)
        payload = {
            "target_seconds": body.target_seconds,
            "video_text": body.video_text,
            "previous_resolution_id": previous["resolution_id"],
            "base_revision": body.base_revision,
            "draft_version": body.expected_version,
        }
        event = conn.execute(
            "INSERT INTO project_events(project_id,event_type,payload) VALUES (%s,%s,%s) "
            "RETURNING id",
            (project_id, EVENT, Jsonb(payload)),
        ).fetchone()
        assert event is not None
        return {"resolution_id": event["id"], "target_seconds": body.target_seconds}
