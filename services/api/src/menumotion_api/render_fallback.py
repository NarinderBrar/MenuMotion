"""Deterministic render-only stand-ins; planned scene visuals remain immutable."""

import re
from typing import Any

from menumotion_agent.adapters.sandbox import get_adapter

from menumotion_specs.models import SceneSpec, Visual


def concept_params(scene: SceneSpec) -> dict[str, Any]:
    """Describe planned objects and effects without pretending to render their data."""
    visual = scene.visual
    assert visual is not None

    def humanise(value: str) -> str:
        return " ".join(value.replace("_", " ").replace("-", " ").split()).capitalize()

    elements = []
    for key, value in sorted(visual.params.items()):
        if key == "camera":
            continue
        label = humanise(value if isinstance(value, str) else key)[:40].strip()
        if label and label not in elements:
            elements.append(label)
        if len(elements) == 6:
            break
    sentences = re.split(r"(?<=[.!?])\s+", scene.narration.text.strip())
    # Skip disclaimers ("This is an illustration, not a micrograph."): the sketch
    # is already labelled; its line should say what the shot shows.
    shot = next(
        (
            sentence
            for sentence in sentences
            if not re.search(r"\billustration\b|\bnot a (micrograph|photo)", sentence, re.I)
        ),
        sentences[0] if sentences else "",
    )
    params: dict[str, Any] = {
        "title": scene.title[:120],
        "shot": shot[:200],
        "elements": elements or ["Main object"],
    }
    camera = visual.params.get("camera")
    if isinstance(camera, str):
        params["camera"] = camera[:40]
    return params


def render_scene(scene: SceneSpec) -> tuple[SceneSpec, str | None]:
    """Substitute only adapters absent from the sandbox's reviewed allowlist.

    Invalid templates, missing inputs and bad parameters on supported adapters still
    fail their normal validation. A returned copy keeps the original content hash.
    """
    if scene.visual is None:
        return scene, None
    try:
        get_adapter(scene.visual.adapter)
    except ValueError:
        name = {"blender": "Blender", "threejs": "Three.js"}.get(
            scene.visual.adapter, scene.visual.adapter
        )
        return scene.model_copy(
            update={
                "visual": Visual(
                    adapter="manim", template="concept_sketch@1", params=concept_params(scene)
                ),
                "evidence_label": "illustration",
            }
        ), f"Concept sketch; the 3D version needs the {name} adapter"
    return scene, None
