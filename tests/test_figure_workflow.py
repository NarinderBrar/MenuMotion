"""Source-aware figure choices stay reviewable, immutable and bound to real scene inputs."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from menumotion_api.figure_workflow import initial_workflow, workflow_issues
from menumotion_api.revision_rules import apply_patch, checked_document, sealed_document
from scripts.check_local_revisions import fixture_document

from menumotion_specs.canonical import seal
from menumotion_specs.models import EvidencePack, FigureEvidence, FigureTreatment

FIGURE = "fig-source"
HASH = "sha256:" + "a" * 64


def figure_document(
    treatment: FigureTreatment = "animate",
    kind: str = "quantitative_plot",
    *,
    image: bool = False,
    visual: dict[str, Any] | None = None,
    assessed: bool = True,
) -> dict[str, Any]:
    document = fixture_document(uuid4())
    figure = FigureEvidence.model_validate(
        {
            "kind": "figure",
            "id": FIGURE,
            "caption": "Figure 1. Synthetic fuel response.",
            "evidence_label": "model_output",
            "source": {
                "kind": "page",
                "artifact_hash": HASH,
                "page": 3,
                "quote": "Figure 1. Synthetic fuel response.",
            },
            "artifact": {"name": "figure-1", "sha256": HASH, "visibility": "private"},
        }
    )
    pack = EvidencePack.model_validate(document["evidence"])
    document["evidence"] = seal(
        pack.model_copy(update={"items": [*pack.items, figure]})
    ).model_dump(mode="json")
    scene = document["storyboard"]["scenes"][0]
    scene["visual"]["params"]["dataset_id"] = "d01"
    if visual is not None:
        scene["visual"] = visual
    scene["sources"].append(
        {"evidence_id": FIGURE, "anchor": figure.source.model_dump(mode="json")}
    )
    if image:
        scene["visual"] = {
            "adapter": "manim",
            "template": "figure_callout@1",
            "params": {
                "figure_id": FIGURE,
                "motion": "none" if treatment in {"original", "enhance"} else "guided",
            },
        }
    assessments = [
        {
            "figure_id": FIGURE,
            "kind": kind,
            "renderer": "matplotlib",
            "reason": "Synthetic source assessment.",
            "needs_source_data": kind == "quantitative_plot",
        }
    ][: 1 if assessed else 0]
    return sealed_document(initial_workflow(document, {FIGURE: treatment}, assessments), 1, None)


def proposal(document: dict[str, Any]) -> dict[str, Any]:
    return dict(document["storyboard"]["figure_workflow"]["proposals"][0])


def test_historical_hashes_are_unchanged_by_optional_workflow() -> None:
    historical = json.loads(Path("packages/spec-types/fixtures/project-v1.json").read_text())
    assert checked_document(historical).model_dump(mode="json") == historical


@pytest.mark.parametrize("treatment", ["original", "animate_original"])
def test_original_image_modes_have_explicit_executable_motion(treatment: FigureTreatment) -> None:
    document = figure_document(treatment, "microscopy", image=True)
    value = proposal(document)
    assert value["readiness"] == "ready_for_review"
    assert value["fidelity"] == "source_preserving"
    assert value["requested_treatment"] == value["proposed_treatment"] == treatment
    assert (
        value["production"][0]["scene_hash"] == document["storyboard"]["scenes"][0]["content_hash"]
    )
    checked_document(document)


def test_data_reconstruction_binds_the_actual_dataset_columns_and_source_hashes() -> None:
    document = figure_document()
    value = proposal(document)
    assert value["readiness"] == "ready_for_review"
    assert value["fidelity"] == "model_derived"
    assert {source["evidence_id"] for source in value["sources"]} == {FIGURE, "c01", "d01"}
    assert value["production"][0]["params"]["dataset_id"] == "d01"
    assert value["image_hash"] == HASH and value["source"]["page"] == 3
    assert value["assumptions"] and not workflow_issues(document)


@pytest.mark.parametrize(
    ("template", "params"),
    [
        (
            "histogram_reveal@1",
            {"x": "speed_um_per_s", "bins": {"start": 0, "width": 5, "count": 4}},
        ),
        (
            "distribution_compare@1",
            {"x": "h2o2_wt_pct", "y": "speed_um_per_s", "summary": "box_tukey"},
        ),
    ],
)
def test_distribution_reconstruction_checks_its_own_column_roles(
    template: str, params: dict[str, Any]
) -> None:
    actions = [
        {
            "id": "show",
            "kind": "reveal",
            "start": 0.1,
            "end": 0.6,
            "after": [],
            "targets": [],
            "narration_anchor": "This synthetic model assigns a speed",
        }
    ]
    visual: dict[str, Any] = {
        "adapter": "matplotlib",
        "template": template,
        "params": {
            "version": "chart-actions-v1",
            "dataset_id": "d01",
            "actions": actions,
            **params,
        },
        "results_ref": None,
    }
    value = proposal(figure_document(visual=visual))
    assert value["readiness"] == "ready_for_review", value["missing_inputs"]
    broken = deepcopy(visual)
    broken["params"]["x"] = "absent_column"
    assert proposal(figure_document(visual=broken))["readiness"] == "missing_input"


def test_available_but_unbound_data_does_not_make_reconstruction_ready() -> None:
    document = figure_document(image=True)
    value = proposal(document)
    assert value["readiness"] == "missing_input"
    assert value["alternative"] == "animate_original"
    assert value["proposed_treatment"] == "animate"
    assert any("verified source data" in text for text in value["missing_inputs"])


def test_fallback_citing_a_figure_without_showing_it_still_blocks() -> None:
    document = figure_document(kind="signal", image=True)
    scenes = deepcopy(document["storyboard"]["scenes"])
    scenes[0]["generation"] = {"route": "fallback", "attempts": 0}
    scenes[0]["visual"]["params"]["figure_id"] = "another-figure"
    value = proposal(apply_patch(document, {"storyboard": {"scenes": scenes}}))
    assert value["readiness"] == "missing_input"
    assert value["proposed_treatment"] == "animate"


def test_static_microscopy_is_not_reconstructed_as_invented_dynamics() -> None:
    document = figure_document(kind="microscopy")
    assert proposal(document)["readiness"] == "unsupported_request"
    assert any("Static images" in text for text in proposal(document)["missing_inputs"])


def test_source_data_alone_does_not_create_a_missing_specialist_renderer() -> None:
    document = figure_document(kind="heatmap")
    assert proposal(document)["readiness"] == "unavailable_capability"
    assert proposal(document)["alternative"] == "animate_original"


def test_proposals_refresh_on_edits_without_mutating_inputs_or_unrelated_scenes() -> None:
    original = figure_document("original", "observation", image=True)
    before = deepcopy(original)
    scenes = deepcopy(original["storyboard"]["scenes"])
    scenes[0]["title"] = "A new viewer goal"
    updated = apply_patch(original, {"storyboard": {"scenes": scenes}})
    assert original == before
    assert updated["evidence"] == original["evidence"]
    assert proposal(updated)["viewer_goal"] == "A new viewer goal"
    assert proposal(updated)["content_hash"] != proposal(original)["content_hash"]
    assert updated["content_hash"] != original["content_hash"]


def test_client_cannot_forge_readiness_or_edit_source_assessments() -> None:
    document = figure_document(image=True)
    forged = deepcopy(document["storyboard"]["figure_workflow"])
    forged["proposals"][0]["readiness"] = "ready_for_review"
    result = apply_patch(document, {"storyboard": {"figure_workflow": forged}})
    assert proposal(result)["readiness"] == "missing_input"
    forged["assessments"][0]["kind"] = "mechanism_2d"
    with pytest.raises(ValueError, match="assessments"):
        apply_patch(document, {"storyboard": {"figure_workflow": forged}})


def test_exclusion_keeps_evidence_and_blocks_remaining_video_appearances() -> None:
    document = figure_document()
    excluded = apply_patch(
        document, {"storyboard": {"figure_workflow": {"choices": {FIGURE: "exclude"}}}}
    )
    assert proposal(excluded)["readiness"] == "treatment_mismatch"
    assert workflow_issues(excluded)
    assert excluded["evidence"] == document["evidence"]


def test_legacy_reconstruction_and_enhance_keep_their_documented_meanings() -> None:
    reconstructed = figure_document()
    assert proposal(reconstructed)["requested_treatment"] == "animate"
    original = figure_document("enhance", "observation", image=True)
    assert proposal(original)["requested_treatment"] == "original"


def test_invalid_or_removed_workflow_is_rejected_as_a_draft_patch() -> None:
    document = figure_document()
    for value in (None, "invalid", 42):
        with pytest.raises(ValueError):
            apply_patch(document, {"storyboard": {"figure_workflow": value}})


def test_legacy_adoption_is_explicit_and_requires_exact_source_choices() -> None:
    original = figure_document("original", "observation", image=True)
    assessments = original["storyboard"].pop("figure_workflow")["assessments"]
    original = sealed_document(original, 1, None)
    ordinary = apply_patch(original, {"page": {"title": "A revised page title"}})
    assert "figure_workflow" not in ordinary["storyboard"]
    with pytest.raises(ValueError, match="exact source choices"):
        apply_patch(original, {"storyboard": {"figure_workflow": {"choices": {}}}})
    patch: dict[str, Any] = {"storyboard": {"figure_workflow": {"choices": {FIGURE: "original"}}}}
    adopted = apply_patch(original, patch, figure_assessments=assessments)
    assert proposal(adopted)["category"] == "observation"
    assert proposal(adopted)["readiness"] == "ready_for_review"
    assert "figure_workflow" not in original["storyboard"]
    assert original["storyboard"]["scenes"] == adopted["storyboard"]["scenes"]
    patch["storyboard"]["figure_workflow"]["assessments"] = assessments
    with pytest.raises(ValueError, match="no client assessments"):
        apply_patch(original, patch)


def test_paper_bound_diagram_reconstruction_uses_cited_text_as_illustration() -> None:
    document = figure_document(kind="mechanism_2d")
    scenes = deepcopy(document["storyboard"]["scenes"])
    scenes[0]["visual"] = {
        "adapter": "manim",
        "template": "flow_chain@1",
        "params": {"items": ["Input", "Response"]},
    }
    scenes[0]["sources"] = [s for s in scenes[0]["sources"] if s["evidence_id"] != "d01"]
    document = apply_patch(document, {"storyboard": {"scenes": scenes}})
    assert proposal(document)["readiness"] == "ready_for_review"
    assert proposal(document)["fidelity"] == "illustrative"
    assert {s["evidence_id"] for s in proposal(document)["sources"]} == {FIGURE, "c01"}


def test_recreation_without_an_image_assessment_is_missing_input() -> None:
    # Cited paper text alone turned figures into generic box diagrams that passed review.
    document = figure_document(kind="mechanism_2d", assessed=False)
    scenes = deepcopy(document["storyboard"]["scenes"])
    scenes[0]["visual"] = {
        "adapter": "manim",
        "template": "flow_chain@1",
        "params": {"items": ["Input", "Response"]},
    }
    scenes[0]["sources"] = [s for s in scenes[0]["sources"] if s["evidence_id"] != "d01"]
    document = apply_patch(document, {"storyboard": {"scenes": scenes}})
    figure = proposal(document)
    assert figure["readiness"] == "missing_input"
    assert figure["alternative"] == "animate_original"
    assert any("analysis of the figure image" in m for m in figure["missing_inputs"])
    assert any("analysis of the figure image" in m for m in workflow_issues(document))


def test_current_choices_are_enforced_again_at_production_approval() -> None:
    from types import SimpleNamespace

    from menumotion_api.production import approval_warnings

    document = figure_document("original", "observation", image=True)
    project = SimpleNamespace(is_fixture=True, status="storyboard_review")
    stale = {"project_issues": [{"code": "selected_figure_missing", "severity": "error"}]}
    current = {"document": document, "stale": False}
    assert not approval_warnings(project, current, stale)
    current["document"] = apply_patch(
        document, {"storyboard": {"figure_workflow": {"choices": {FIGURE: "animate"}}}}
    )
    assert any("Figure" in warning for warning in approval_warnings(project, current, stale))


def test_mixed_figure_preserves_parent_identity_across_multiple_renderers() -> None:
    document = figure_document(kind="mixed")
    scenes = deepcopy(document["storyboard"]["scenes"])
    other = deepcopy(scenes[0])
    other.update(id="s02", title="Explain the second panel")
    other["narration"].update(start=20, end=30)
    other["visual"] = {
        "adapter": "manim",
        "template": "flow_chain@1",
        "params": {"items": ["Input", "Response"]},
    }
    document = apply_patch(document, {"storyboard": {"scenes": [*scenes, other]}})
    value = proposal(document)
    assert value["figure_id"] == FIGURE and len(value["production"]) == 2
    assert {b["adapter"] for b in value["production"]} == {"matplotlib", "manim"}
    assert any("Mixed panels" in note for note in value["assumptions"])


def test_planner_inspects_recreated_figures_only_when_a_route_can_read_images() -> None:
    from types import SimpleNamespace

    from menumotion_api.llm.types import GatewayConfig, Stage
    from menumotion_api.planner.service import figures_to_inspect

    document = figure_document()
    pack = EvidencePack.model_validate(document["evidence"])
    config = GatewayConfig()
    provider = config.routes[Stage.FIGURE_ANALYSIS].primary.provider

    def gateway(images: bool, detailed: bool = False) -> Any:
        return SimpleNamespace(
            config=config.model_copy(update={"detailed_visuals": detailed}),
            providers={provider: SimpleNamespace(supports_images=images)},
        )

    assert figures_to_inspect(pack, {FIGURE: "animate"}, gateway(True)) == {FIGURE}
    assert figures_to_inspect(pack, {FIGURE: "original"}, gateway(True)) == set()
    # A text-only route (local fixtures, OpenCode) leaves recreations unassessed.
    assert figures_to_inspect(pack, {FIGURE: "animate"}, gateway(False)) == set()
    assert figures_to_inspect(pack, {FIGURE: "animate"}, None) == set()
    assert figures_to_inspect(pack, {FIGURE: "original"}, gateway(True, True)) == {FIGURE}
    assert figures_to_inspect(pack, {FIGURE: "exclude"}, gateway(True, True)) == set()


def test_one_recreation_fallback_does_not_block_a_generated_sibling() -> None:
    from test_generated_video import payload

    doc = figure_document(
        kind="mechanism_2d",
        visual={
            "adapter": "manim_code",
            "template": "generated_manim@1",
            "params": payload().model_dump(mode="json"),
        },
    )
    first = doc["storyboard"]["scenes"][0]
    first["generation"] = {"route": "generated", "attempts": 1}
    second = deepcopy(first)
    second.update(
        id="s-fallback",
        title="Guided original",
        visual={
            "adapter": "manim",
            "template": "figure_callout@1",
            "params": {"figure_id": FIGURE, "motion": "guided"},
        },
        generation={"route": "fallback", "attempts": 4, "reason": "QA failed"},
    )
    second["narration"]["start"] = first["narration"]["end"]
    second["narration"]["end"] = first["narration"]["end"] + 20
    doc["storyboard"]["scenes"].append(second)
    refreshed = sealed_document(doc, 1, None)
    result = proposal(refreshed)
    assert result["requested_treatment"] == "animate"
    assert result["proposed_treatment"] == "animate"
    assert result["readiness"] == "ready_for_review", result["missing_inputs"]
    assert len(result["production"]) == 2
    assert "original" in result["production"][1]["actions"][0]
