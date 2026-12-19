"""Bind saved motion plans to the exact scene the author is approving."""

from typing import Any
from uuid import UUID

from menumotion_pipeline.queue import JobConflict

from menumotion_api.planner.animatic import MotionSketch
from menumotion_api.revisions import revision
from menumotion_specs.models import ProjectSpec


def compatible_motion_scene(planned: dict[str, Any], current: dict[str, Any]) -> bool:
    """Normalized sketch tracks remain valid when only the narration interval changes."""

    def content(scene: dict[str, Any]) -> dict[str, Any]:
        return {
            **{
                key: value
                for key, value in scene.items()
                if key not in {"content_hash", "narration"}
            },
            "narration": {
                key: value
                for key, value in scene.get("narration", {}).items()
                if key not in {"start", "end"}
            },
        }

    return content(planned) == content(current)


def approved_motion_plans(
    conn: Any, project_id: UUID, document: ProjectSpec
) -> dict[str, dict[str, Any]]:
    row = conn.execute(
        "SELECT revision,document FROM plan_runs WHERE project_id=%s "
        "ORDER BY created_at DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    if not isinstance(row, dict) or "revision" not in row or "document" not in row:
        return {}
    source = revision(conn, project_id, row["revision"])["document"]
    planned_scenes = {s["id"]: s for s in source["storyboard"]["scenes"]}
    proposed = {s["id"]: s for s in row["document"].get("validated_plan", {}).get("scenes", [])}
    result = {}
    for scene in document.storyboard.scenes:
        sketch = proposed.get(scene.id, {}).get("sketch")
        if not sketch:
            continue
        planned = planned_scenes.get(scene.id)
        if planned is None or not compatible_motion_scene(planned, scene.model_dump(mode="json")):
            raise JobConflict(f"{scene.title}: update the motion plan after changing this scene")
        result[scene.id] = {
            "content_hash": scene.content_hash,
            "sketch": MotionSketch.model_validate(sketch).model_dump(mode="json"),
        }
    return result
