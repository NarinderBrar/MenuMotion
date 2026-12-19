"""Read the latest owned plan summary without changing approval or revisions."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response

from menumotion_api.motion_plans import compatible_motion_scene
from menumotion_api.parsing_figures import figure_artifact
from menumotion_api.planner.service import read_plan
from menumotion_api.production_mode import detailed_storyboard
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectStoreDep
from menumotion_api.revisions import draft, revision

router = APIRouter(tags=["Local plans"])


@router.get("/v1/projects/{project_id}/plan")
def get_plan(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    response: Response,
    draft_version: Annotated[int | None, Query(ge=0, le=2147483647)] = None,
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, profile.user_id)
        row = read_plan(conn, project_id)
        source = revision(conn, project_id, row["revision"])["document"]
        scene_hashes = {
            scene["id"]: scene["content_hash"] for scene in source["storyboard"]["scenes"]
        }
        if draft_version is not None:
            current = draft(conn, project_id, revision(conn, project_id))
            if current["stale"] or current["version"] != draft_version:
                raise HTTPException(409, "Draft changed; reload the motion sketches")
            planned_scenes = {scene["id"]: scene for scene in source["storyboard"]["scenes"]}
            for scene in current["document"]["storyboard"]["scenes"]:
                planned = planned_scenes.get(scene["id"])
                if planned is not None and compatible_motion_scene(planned, scene):
                    scene_hashes[scene["id"]] = scene["content_hash"]
        figure_urls = {}
        for figure in source.get("evidence", {}).get("items", []):
            if figure["kind"] == "figure":
                artifact = figure_artifact(conn, project_id, figure["artifact"]["sha256"])
                if artifact:
                    figure_urls[figure["id"]] = (
                        f"/v1/projects/{project_id}/figures/{artifact['id']}"
                    )
    document = row["document"]
    detailed = document.get("production_style") == "detailed" or detailed_storyboard(source)
    sketches = [
        {
            "scene_id": scene["id"],
            "scene_hash": scene_hashes[scene["id"]],
            "sketch": scene["sketch"],
            "figures": {
                obj["figure_id"]: figure_urls[obj["figure_id"]]
                for obj in scene["sketch"]["objects"]
                if obj.get("figure_id") in figure_urls
            },
        }
        for scene in document.get("validated_plan", {}).get("scenes", [])
        if not detailed and scene.get("sketch") and scene["id"] in scene_hashes
    ]
    return {
        "plan_run_id": row["id"],
        "revision": row["revision"],
        "created_at": row["created_at"],
        "approved": False,
        "production_style": "detailed" if detailed else "basic",
        "blocking": document["blocking"],
        "issues": document["issues"],
        "project_issues": document["project_issues"],
        # Plans stored before the key-topic stage (prompt v1-v3) have no shortlist.
        "key_topics": document.get("key_topics", []),
        "simulation": document["simulation"],
        "prompt_version": row["prompt_version"],
        "catalog_digest": row["catalog_digest"],
        "outputs": document.get("outputs", {"video": True, "lab": True, "page": True}),
        "narration": document.get("narration", {"mode": "silent", "voice": "af_heart"}),
        "animatic": {"fps": 5, "scenes": sketches},
        "figure_images": figure_urls,
        "figure_choices": (document.get("instructions") or {}).get("figure_treatments", {}),
        # Phase B research coverage, paper tables and chart source checks (absent on older plans).
        **({"source_review": document["source_review"]} if document.get("source_review") else {}),
    }
