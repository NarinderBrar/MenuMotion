"""Requested, selected, execution and QA outcomes remain distinct. Fake providers only."""

from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api import previews
from menumotion_api.figure_workflow import refresh_workflow
from menumotion_api.revision_rules import checked_document, sealed_document
from menumotion_api.scene_outcome import NOT_GENERATED, require_scene_visuals, scene_outcome
from menumotion_api.scene_versions import select_alternative
from menumotion_pipeline.queue import JobConflict
from test_custom_storyboard import direction
from test_figure_workflow import FIGURE, figure_document
from test_generated_video import FakeGateway, document, frames, run, store

from menumotion_specs.models import GenerationRecord, Visual


def failed(*, explicit: bool = True) -> dict[str, Any]:
    scene: dict[str, Any] = document()["storyboard"]["scenes"][0]
    scene["generation"] = {
        "route": "fallback",
        "attempts": 1,
        "adapter": "blender_code",
        "render_style": "realistic",
        "history": [
            {
                "attempt": 1,
                "outcome": "static_rejected",
                "seconds": 1,
                "issues": ["Unsupported construct"],
                "frames": [],
            }
        ],
        "review_status": "unavailable",
    }
    if explicit:
        scene["direction"] = direction(renderer="blender_cycles").model_dump(mode="json")
    return scene


def test_historical_detailed_fallback_without_a_failure_marker_is_blocked() -> None:
    scene = failed(explicit=False)
    result = scene_outcome(scene, detailed=True)
    assert result["render_blocked"] and result["alternative_available"]
    assert result["static_status"] == "rejected" and result["qa_status"] == "unavailable"
    assert result["generated_adapter"] == "blender_code" and result["selected_adapter"] == "manim"
    assert "Cycles requested" in result["message"]
    with pytest.raises(JobConflict, match="fallback"):
        require_scene_visuals([scene], detailed=True)
    basic = scene_outcome(scene)
    assert basic["status"] == "fallback" and not basic["render_blocked"]


def test_retained_figure_and_verified_chart_are_not_unrequested_fallbacks() -> None:
    for adapter, template in [("manim", "figure_callout@1"), ("matplotlib", "line_chart@1")]:
        scene = failed()
        scene["generation"].update(route="template", attempts=0, history=[])
        scene["visual"].update(adapter=adapter, template=template)
        assert not scene_outcome(scene, detailed=True)["render_blocked"]


def test_preflight_failure_without_a_code_attempt_stays_incomplete() -> None:
    scene = failed(explicit=False)
    scene["generation"].update(attempts=0, history=[])
    result = scene_outcome(scene, detailed=True)
    assert result["render_blocked"] and result["static_status"] == "unknown"
    scene["generation"]["route"] = "template"
    assert scene_outcome(scene, detailed=True)["render_blocked"]


def test_changing_code_without_its_hash_cannot_reuse_previous_preview_or_qa() -> None:
    scene = run(document(), FakeGateway(), render=lambda *_: frames())["storyboard"]["scenes"][0]
    scene["visual"]["params"]["code"] += "\n# changed source\n"
    outcome = scene_outcome(scene, detailed=True)
    assert outcome["render_blocked"] and outcome["static_status"] == "rejected"
    assert outcome["qa_status"] == "unavailable" and outcome["selected_candidate"] is None


def test_changed_style_does_not_inherit_a_qa_pass_or_force_an_approval_loop() -> None:
    scene = run(document(), FakeGateway(), render=lambda *_: frames())["storyboard"]["scenes"][0]
    scene["visual"]["params"]["style"]["background"] = "#ff0000"
    outcome = scene_outcome(scene, detailed=True)
    assert outcome["status"] == "needs_review" and not outcome["render_blocked"]
    assert outcome["qa_status"] == "unavailable" and outcome["static_status"] == "passed"


def test_selected_manim_candidate_does_not_satisfy_requested_cycles() -> None:
    scene = run(document(), FakeGateway(), render=lambda *_: frames())["storyboard"]["scenes"][0]
    scene["direction"] = direction(renderer="blender_cycles").model_dump(mode="json")
    result = scene_outcome(scene, detailed=True)
    assert result["static_status"] == "passed"  # Execution passed for Manim.
    assert result["render_blocked"]  # The requested treatment is still missing.
    assert result["generated_adapter"] == result["selected_adapter"] == "manim_code"


def test_renderable_candidate_with_qa_findings_is_advisory() -> None:
    result = run(document(), FakeGateway(qa_failures=1), render=lambda *_: frames())
    scene = result["storyboard"]["scenes"][0]
    outcome = scene_outcome(scene, detailed=True)
    assert outcome["status"] == "needs_review" and outcome["qa_status"] == "needs_review"
    assert (
        outcome["static_status"] == "passed" and outcome["generation_render_status"] == "rendered"
    )
    require_scene_visuals([scene], detailed=True)
    scene["generation"]["review_status"] = "unavailable"
    assert scene_outcome(scene, detailed=True)["status"] == "needs_review"


@pytest.mark.parametrize(
    "field",
    [
        "visual",
        "direction",
        "narration",
        "sources",
        "generation",
        "overlays",
        "title",
        "evidence_label",
    ],
)
def test_explicit_alternative_receipt_is_bound_to_visual_intent_and_science(field: str) -> None:
    scene = failed()
    scene["unresolved"] = [
        {"code": NOT_GENERATED, "severity": "error", "message": "No animation"},
        {"code": "scientific_conflict", "severity": "error", "message": "Conflict"},
    ]
    selected = select_alternative(scene)
    assert scene_outcome(selected, detailed=True)["alternative_selected"]
    assert GenerationRecord.model_validate(
        selected["generation"]
    ) == GenerationRecord.model_validate(scene["generation"])
    assert [i["code"] for i in selected["unresolved"]] == ["scientific_conflict"]
    require_scene_visuals([selected], detailed=True)
    changed = deepcopy(selected)
    if field == "visual":
        changed[field]["params"]["title"] = "Changed visual"
    elif field == "direction":
        changed[field]["renderer"] = "manim"
    elif field == "narration":
        changed[field]["text"] = "Changed science"
    elif field == "sources":
        changed[field] = []
    elif field == "overlays":
        changed[field] = [{"kind": "text", "items": ["Changed label"], "at": 0}]
    elif field == "title":
        changed[field] = "Changed title"
    elif field == "evidence_label":
        changed[field] = "model_output"
    else:
        changed[field]["attempts"] = 2
    assert scene_outcome(changed, detailed=True)["render_blocked"]
    assert not scene_outcome(changed, detailed=True)["alternative_selected"]


def test_failed_visual_cannot_leak_cached_pixels_or_schedule_a_fallback_render(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = document()
    doc["storyboard"]["production_style"] = "detailed"
    doc["storyboard"]["scenes"] = [failed()]
    original = deepcopy(doc["storyboard"]["scenes"][0]["visual"])
    value = checked_document(sealed_document(doc, 1, None))
    scene = value.storyboard.scenes[0]
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [
        {
            "scene_id": scene.id,
            "content_hash": scene.content_hash,
            "status": "rendered",
            "artifact_id": uuid4(),
        }
    ]
    result = previews.listing(conn, uuid4(), value)
    preview = result["previews"][0]
    assert preview["artifact_url"] is None and preview["video_url"] is None
    assert preview["outcome"]["render_blocked"]
    assert result["timeline"]["clips"][0]["outcome"] == preview["outcome"]
    enqueue, still = MagicMock(), MagicMock()
    monkeypatch.setattr(previews, "enqueue_render", enqueue)
    monkeypatch.setattr(previews, "still_chunk", still)
    previews.request_scenes(conn, MagicMock(), MagicMock(), uuid4(), value)
    still.assert_not_called()
    enqueue.assert_not_called()
    assert value.storyboard.scenes[0].visual == Visual.model_validate(original)


def test_failed_recreation_keeps_the_request_until_source_alternative_is_chosen() -> None:
    doc = figure_document("animate", "observation", image=True)
    doc["storyboard"]["production_style"] = "detailed"
    scene = doc["storyboard"]["scenes"][0]
    scene["generation"] = failed()["generation"]
    scene["direction"] = direction(renderer="blender_cycles").model_dump(mode="json")
    pending = refresh_workflow(doc)
    assert scene_outcome(scene, detailed=True)["render_blocked"]
    scene = select_alternative(scene)
    doc["storyboard"]["scenes"] = [scene]
    selected = refresh_workflow(doc)["storyboard"]["figure_workflow"]
    proposal = next(p for p in selected["proposals"] if p["figure_id"] == FIGURE)
    assert selected["choices"][FIGURE] == "animate"
    assert proposal["requested_treatment"] == "animate"
    assert proposal["proposed_treatment"] in {"original", "animate_original"}
    assert proposal["readiness"] == "ready_for_review"
    assert (
        pending["storyboard"]["figure_workflow"]["proposals"][0]["requested_treatment"] == "animate"
    )


def test_new_failed_attempt_invalidates_alternative_without_erasing_the_retained_visual() -> None:
    doc = document()
    doc["storyboard"]["scenes"][0] = select_alternative(failed())
    original = deepcopy(doc["storyboard"]["scenes"][0]["visual"])
    result = run(doc, FakeGateway(["bad python!"]), store=store(), render=lambda *_: frames())
    scene = result["storyboard"]["scenes"][0]
    assert "alternative_choice" not in scene
    assert scene["visual"] == original
    assert scene_outcome(scene, detailed=True)["render_blocked"]
