"""Read production mode without changing historical revision hashes."""

from typing import Any


def detailed_storyboard(document: dict[str, Any]) -> bool:
    board = document.get("storyboard") or {}
    if board.get("production_style") is not None:
        return bool(board["production_style"] == "detailed")
    scenes = board.get("scenes") or []
    return any(s.get("direction") for s in scenes) or bool(
        board.get("style_guide") and scenes and all(s.get("generation") for s in scenes)
    )


VISUAL_ADVISORIES = {"figure_recreation_required", "figure_image_motion_required"}
