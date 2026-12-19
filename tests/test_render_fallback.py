from typing import Any

from menumotion_api.render_fallback import concept_params, render_scene

from menumotion_specs.models import SceneSpec


def scene(adapter: str, template: str, params: dict[str, Any]) -> SceneSpec:
    return SceneSpec.model_validate(
        {
            "id": "s2",
            "title": "Structure, propulsion and magnetic steering",
            "evidence_label": "illustration",
            "narration": {
                "source": "script",
                "start": 20.0,
                "end": 45.0,
                "text": "This is an illustration, not a micrograph. Thin films roll up.",
            },
            "sources": [],
            "visual": {"adapter": adapter, "template": template, "params": params},
        }
    )


BLENDER = {"camera": "orbit", "object": "tube_motor", "bubbles": 0.7}


def test_concept_params_describe_the_planned_3d_shot() -> None:
    params = concept_params(scene("blender", "hero_object_closeup@1", BLENDER))
    assert params == {
        "title": "Structure, propulsion and magnetic steering",
        "shot": "Thin films roll up.",
        "elements": ["Bubbles", "Tube motor"],
        "camera": "orbit",
    }


def test_unbuilt_adapter_renders_as_concept_sketch_without_changing_the_plan() -> None:
    planned = scene("threejs", "hero_object_closeup@1", BLENDER)
    rendered, reason = render_scene(planned)
    assert rendered.visual is not None and rendered.visual.template == "concept_sketch@1"
    assert rendered.visual.adapter == "manim"
    assert rendered.evidence_label == "illustration"
    assert reason == "Concept sketch; the 3D version needs the Three.js adapter"
    # The planned 3D visual is untouched, so Blender can render it later.
    assert planned.visual is not None and planned.visual.template == "hero_object_closeup@1"


def test_supported_adapter_is_unchanged() -> None:
    planned = scene("manim", "title_card@1", {"title": "A title"})
    assert render_scene(planned) == (planned, None)


def test_blender_is_now_an_executable_adapter() -> None:
    planned = scene("blender", "hero_object_closeup@1", BLENDER)
    assert render_scene(planned) == (planned, None)
