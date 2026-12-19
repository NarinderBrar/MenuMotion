"""Final review (plan 5.2/5.3): watch the finished video, accept each scene, sign off.

Acceptances use the approvals table, bound to content hashes: a scene acceptance holds
for a scene whose content hash is unchanged in the latest candidate; the final approval
holds for that candidate. "Redo this scene" returns the project to the storyboard; the
next production re-renders only changed scenes (render cache by content hash), so the
other acceptances stay valid. Publishing itself is plan 5.4.
"""

from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStoreDep
from menumotion_api.revisions import revision
from menumotion_api.studio_routes import storyboard_url

router = APIRouter(tags=["Final review"])


class Accept(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    comment: Annotated[str, Field(max_length=2000)] = ""


def latest_candidate(conn: Any, project_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        "SELECT c.*, r.revision FROM candidates c JOIN generation_runs r "
        "ON r.project_id=c.project_id AND r.id=c.generation_run_id "
        "WHERE c.project_id=%s ORDER BY c.created_at DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    if row is None:
        raise ProjectNotFound("No finished video to review yet")
    return dict(row)


def composition_issues(conn: Any, candidate: dict[str, Any]) -> list[dict[str, Any]]:
    """Issues recorded when the video was put together (e.g. ai_voice, timing warnings)."""
    row = conn.execute(
        "SELECT j.spec FROM generation_runs r JOIN compositions c "
        "ON c.project_id=r.project_id AND c.content_hash=r.composition_hash "
        "JOIN jobs j ON j.id=c.job_id WHERE r.project_id=%s AND r.id=%s",
        (candidate["project_id"], candidate["generation_run_id"]),
    ).fetchone()
    issues = ((row or {}).get("spec") or {}).get("composition", {}).get("issues", [])
    result = [issue for issue in issues if isinstance(issue, dict)]
    if candidate.get("manifest", {}).get("render_quality") == "preview":
        result.append(
            {
                "code": "preview_render",
                "severity": "error",
                "message": "This is a preview. Render final quality from the storyboard "
                "before final approval.",
            }
        )
    return result


def review(conn: Any, project_id: UUID) -> dict[str, Any]:
    candidate = latest_candidate(conn, project_id)
    document = revision(conn, project_id, candidate["revision"])["document"]
    hashes = {
        scene["scene_id"]: scene.get("render_hash", scene["content_hash"])
        for scene in candidate["manifest"]["scenes"]
    }
    accepted = {
        row["scene_id"]: row
        for row in conn.execute(
            "SELECT scene_id,target_hash,reviewer_name,comment,created_at FROM approvals "
            "WHERE project_id=%s AND scope='scene' AND invalidated_at IS NULL "
            "ORDER BY created_at",
            (project_id,),
        ).fetchall()
    }
    scenes = []
    for scene in document["storyboard"]["scenes"]:
        if scene["id"] not in hashes:
            continue
        mark = accepted.get(scene["id"])
        valid = mark is not None and mark["target_hash"] == hashes[scene["id"]]
        scenes.append(
            {
                "id": scene["id"],
                "title": scene["title"],
                "evidence_label": scene["evidence_label"],
                "start": scene["narration"]["start"],
                "end": scene["narration"]["end"],
                "narration": scene["narration"]["text"],
                "accepted": valid,
                "accepted_by": mark["reviewer_name"] if valid and mark else None,
                "comment": mark["comment"] if valid and mark else None,
            }
        )
    final = conn.execute(
        "SELECT reviewer_name,created_at FROM approvals WHERE project_id=%s AND scope='final' "
        "AND invalidated_at IS NULL AND target_hash=%s ORDER BY created_at DESC LIMIT 1",
        (project_id, candidate["content_hash"]),
    ).fetchone()
    issues = composition_issues(conn, candidate)
    blocking = [issue for issue in issues if issue.get("severity") in {"error", "critical"}]
    status = conn.execute("SELECT status FROM projects WHERE id=%s", (project_id,)).fetchone()
    return {
        "project_status": status["status"],
        "candidate": {
            "id": str(candidate["id"]),
            "revision": candidate["revision"],
            "quality": candidate["manifest"].get("render_quality", "final"),
            "video_url": f"/v1/projects/{project_id}/candidates/{candidate['id']}/video.mp4",
            "ai_voice": any(issue.get("code") == "ai_voice" for issue in issues),
        },
        "scenes": scenes,
        "blocking_issues": blocking,
        "all_accepted": bool(scenes) and all(scene["accepted"] for scene in scenes),
        "final_approval": {
            "by": final["reviewer_name"],
            "at": final["created_at"].isoformat(),
        }
        if final
        else None,
    }


@router.get("/v1/projects/{project_id}/final-review")
def read_review(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        return review(conn, project_id)


def scene_hash(conn: Any, project_id: UUID, scene_id: str) -> tuple[dict[str, Any], str]:
    candidate = latest_candidate(conn, project_id)
    for scene in candidate["manifest"]["scenes"]:
        if scene["scene_id"] == scene_id:
            return candidate, str(scene.get("render_hash", scene["content_hash"]))
    raise ProjectNotFound("Scene not in the finished video")


def in_final_review(conn: Any, store: Any, project_id: UUID, owner: UUID) -> None:
    project = store.lock_project(conn, project_id, owner)
    if project.status != "final_review":
        raise ProjectConflict("Final review needs a finished video")


@router.post("/v1/projects/{project_id}/final-review/scenes/{scene_id}/accept")
def accept_scene(
    project_id: UUID,
    scene_id: str,
    body: Accept,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    with store.connection() as conn:
        in_final_review(conn, store, project_id, profile.user_id)
        candidate, digest = scene_hash(conn, project_id, scene_id)
        conn.execute(
            "UPDATE approvals SET invalidated_at=now() WHERE project_id=%s AND scope='scene' "
            "AND scene_id=%s AND invalidated_at IS NULL",
            (project_id, scene_id),
        )
        conn.execute(
            "INSERT INTO approvals (id,project_id,target_hash,scope,reviewer_id,reviewer_name,"
            "candidate_id,scene_id,comment) VALUES (%s,%s,%s,'scene',%s,%s,%s,%s,%s)",
            (
                uuid4(),
                project_id,
                digest,
                profile.user_id,
                profile.reviewer_name,
                candidate["id"],
                scene_id,
                body.comment or None,
            ),
        )
        return review(conn, project_id)


@router.post("/v1/projects/{project_id}/final-review/scenes/{scene_id}/unaccept")
def unaccept_scene(
    project_id: UUID, scene_id: str, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        in_final_review(conn, store, project_id, profile.user_id)
        conn.execute(
            "UPDATE approvals SET invalidated_at=now() WHERE project_id=%s AND "
            "((scope='scene' AND scene_id=%s) OR scope='final') AND invalidated_at IS NULL",
            (project_id, scene_id),
        )
        return review(conn, project_id)


@router.post("/v1/projects/{project_id}/final-review/approve")
def final_approve(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        in_final_review(conn, store, project_id, profile.user_id)
        state = review(conn, project_id)
        if not state["all_accepted"]:
            raise ProjectConflict("Accept every scene before the final approval")
        if state["blocking_issues"]:
            raise ProjectConflict("Resolve the open problems before the final approval")
        candidate = latest_candidate(conn, project_id)
        conn.execute(
            "INSERT INTO approvals (id,project_id,target_hash,scope,reviewer_id,reviewer_name,"
            "candidate_id) VALUES (%s,%s,%s,'final',%s,%s,%s)",
            (
                uuid4(),
                project_id,
                candidate["content_hash"],
                profile.user_id,
                profile.reviewer_name,
                candidate["id"],
            ),
        )
        return review(conn, project_id)


@router.post("/v1/projects/{project_id}/final-review/scenes/{scene_id}/redo")
def redo_scene(
    project_id: UUID, scene_id: str, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    """Back to the storyboard to change one scene; others keep their acceptances."""
    with store.connection() as conn:
        in_final_review(conn, store, project_id, profile.user_id)
        scene_hash(conn, project_id, scene_id)
        conn.execute(
            "UPDATE approvals SET invalidated_at=now() WHERE project_id=%s AND "
            "((scope='scene' AND scene_id=%s) OR scope='final') AND invalidated_at IS NULL",
            (project_id, scene_id),
        )
        conn.execute("UPDATE projects SET status='storyboard_review' WHERE id=%s", (project_id,))
        conn.execute(
            "INSERT INTO project_events(project_id,event_type,payload) VALUES (%s,%s,%s)",
            (project_id, "final_review.redo", Jsonb({"scene_id": scene_id})),
        )
        return {"workspace_url": storyboard_url(project_id, scene_id)}
