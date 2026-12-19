"""Author treatment takes precedence over automatic Detailed renderer variety."""

import re
from collections.abc import Callable
from typing import Literal

from menumotion_api.planner.contracts import ProposedScene
from menumotion_specs.models import GenerationRecord

Renderer = Literal["manim", "blender_workbench", "blender_cycles"]

# Storyboards with this many generated scenes get at least one Cycles and one
# Workbench scene.
MIN_SCENES_FOR_VARIETY = 4


def video_renderer(text: str) -> Renderer | None:
    """Recognize explicit video treatment, excluding figure-local and subject mentions.

    Ambiguous or mixed requests remain director-owned. This is a conservative
    instruction check, not an inference from scientific subject matter.
    """
    choices: set[Renderer] = set()
    workbench_requested = False
    for clause in re.split(r"(?<=[.!?;])\s+|\n+", text.casefold()):
        if re.match(r"\s*[-*#\s]*(?:fig(?:ure)?\.?\s*\d)\b", clause):
            continue
        if re.search(r"\b(?:not|no|never|don't|without|mixed|mix)\b", clause):
            continue
        if not re.search(r"\b(?:video|film|animation|treatment|render(?:ing)?)\b", clause):
            continue
        if re.search(r"\bblender\b", clause) or re.search(
            r"\b(?:3d|3-d)\s+(?:(?:cinematic|scientific|detailed)\s+)*(?:animation|video|film)\b",
            clause,
        ):
            choices.add("blender_workbench")
            workbench_requested |= bool(re.search(r"\bworkbench\b", clause))
        if re.search(r"\bmanim\b|\b(?:2d|2-d)\s+(?:animation|video|film)\b", clause):
            choices.add("manim")
    if len(choices) != 1:
        return None
    result = choices.pop()
    if (
        result == "blender_workbench"
        and not workbench_requested
        and re.search(r"\b(?:cinematic|cycles|realistic|photorealistic)\b", text, re.I)
    ):
        return "blender_cycles"
    return result


def requested_renderer(text: str, current: Renderer) -> Renderer:
    """Honor an explicit author request without another model call or a renderer menu."""
    value = text.casefold()
    if re.search(r"\b(blender|3d|3-d)\b", value):
        return (
            "blender_cycles"
            if re.search(r"\b(cinematic|cycles|realistic|photorealistic)\b", value)
            else "blender_workbench"
        )
    if re.search(r"\b(manim|2d|2-d)\b", value):
        return "manim"
    return current


def renderer_mix(
    scenes: list[ProposedScene],
    is_chart: Callable[[str | None], bool] = lambda _: False,
    is_source_image: Callable[[ProposedScene], bool] = lambda _: False,
    *,
    requested: Renderer | None = None,
) -> list[ProposedScene]:
    """Apply explicit treatment to eligible shots, otherwise balance the director's mix.

    Automatic promotion uses spatial fit; explicit treatment does not. Verified
    charts and retained source images keep their routes in either mode.
    """
    chosen: list[ProposedScene] = [
        scene if scene.renderer else scene.model_copy(update={"renderer": "manim"})
        for scene in scenes
    ]
    eligible = [
        index
        for index, scene in enumerate(chosen)
        if (scene.template is not None or scene.direction is not None)
        and not is_chart(scene.template)
        and not is_source_image(scene)
    ]
    if requested is not None:
        for index in eligible:
            chosen[index] = chosen[index].model_copy(
                update={
                    "renderer": requested,
                    "renderer_reason": (
                        "Author requested this video treatment; automatic mix skipped."
                    ),
                }
            )
        return _sync_directions(chosen)
    if len(eligible) < MIN_SCENES_FOR_VARIETY:
        return _sync_directions(chosen)
    for needed, label in (
        ("blender_cycles", "hero object with realistic light"),
        ("blender_workbench", "clean 3D view of the structure"),
    ):
        if any(chosen[i].renderer == needed for i in eligible):
            continue
        candidates = sorted(
            (i for i in eligible if chosen[i].renderer == "manim" and chosen[i].three_d_fit > 0),
            key=lambda i: (-chosen[i].three_d_fit, i),
        )
        if not candidates:
            continue
        index = candidates[0]
        reason = (
            f"Promoted for renderer variety ({label}); 3D fit "
            f"{chosen[index].three_d_fit}/3."
            + (f" {chosen[index].renderer_reason}" if chosen[index].renderer_reason else "")
        )
        chosen[index] = chosen[index].model_copy(
            update={"renderer": needed, "renderer_reason": reason[:400]}
        )
    target = (len(eligible) + 1) // 2
    for index in sorted(eligible, key=lambda i: (-chosen[i].three_d_fit, i)):
        counts = {
            r: sum(chosen[i].renderer == r for i in eligible)
            for r in ("blender_workbench", "blender_cycles")
        }
        if sum(counts.values()) >= target:
            break
        if chosen[index].renderer != "manim" or chosen[index].three_d_fit == 0:
            continue
        renderer = (
            "blender_workbench"
            if counts["blender_workbench"] <= counts["blender_cycles"]
            else "blender_cycles"
        )
        chosen[index] = chosen[index].model_copy(
            update={
                "renderer": renderer,
                "renderer_reason": (
                    "Spatial content supports the target renderer mix; "
                    f"3D fit {chosen[index].three_d_fit}/3. "
                    + (chosen[index].renderer_reason or "")
                )[:400],
            }
        )
    return _sync_directions(chosen)


def _sync_directions(chosen: list[ProposedScene]) -> list[ProposedScene]:
    return [
        scene.model_copy(
            update={
                "direction": scene.direction.model_copy(
                    update={
                        "renderer": scene.renderer,
                        "renderer_reason": scene.renderer_reason,
                        "three_d_fit": scene.three_d_fit,
                    }
                )
            }
        )
        if scene.direction is not None
        else scene
        for scene in chosen
    ]


def generation_for(scene: ProposedScene) -> GenerationRecord | None:
    """The scene's starting generation record: which code family and Blender engine
    its generated code uses. None for scenes without a renderer choice."""
    if scene.renderer is None:
        return None
    return GenerationRecord(
        route="template",
        attempts=0,
        adapter="manim_code" if scene.renderer == "manim" else "blender_code",
        render_style="realistic" if scene.renderer == "blender_cycles" else "shaded",
        reason=(scene.renderer_reason or "")[:1600],
    )
