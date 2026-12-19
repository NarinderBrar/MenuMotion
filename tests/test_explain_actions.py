"""Equation term highlights and pipeline traces: typed plans, source binding and timing."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.adapters.equation_actions import (
    EquationPlan,
    narration_errors,
    term_errors,
)
from menumotion_agent.adapters.equation_actions import state_at as equation_state
from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.manim_adapter import ManimAdapter, action_provenance, schema_accepts
from menumotion_agent.adapters.pipeline_actions import PipelinePlan, source_errors
from menumotion_agent.adapters.pipeline_actions import state_at as pipeline_state
from menumotion_agent.adapters.reference import digest
from test_planner_rules import proposal, scene, validate

from menumotion_specs.models import ArtifactRef, RenderSpec, Timing

EXPRESSION = r"F_d = 6\pi\mu R v"
EQUATION_NARRATION = (
    "The drag force follows Stokes' law. It grows with fluid viscosity and radius, "
    "and rises in proportion to speed."
)
PIPELINE_NARRATION = (
    "The analysis has four steps. Each recording passes through every step. "
    "Linking turns positions into trajectories."
)


def example(name: str) -> dict[str, Any]:
    return dict(json.loads(Path(f"adapters/manim/examples/{name}.json").read_text()))


def spec(template: str, params: dict[str, Any], quality: str = "preview") -> RenderSpec:
    tier = tier_settings(quality)  # type: ignore[arg-type]
    inputs = (
        [ArtifactRef(name="equation", sha256=digest(EXPRESSION.encode()))]
        if template == "equation_explain@1"
        else []
    )
    return RenderSpec(
        adapter="manim",
        adapter_version=ManimAdapter().version,
        template=template,
        params=params,
        inputs=inputs,
        quality=quality,  # type: ignore[arg-type]
        resolution=list(tier.resolution),
        timing=Timing(fps=tier.fps, frames=tier.frames),
        alpha=False,
        seed=42,
    )


@pytest.mark.parametrize(
    ("template", "name"),
    [("equation_explain@1", "equation_explain"), ("pipeline_trace@1", "pipeline_trace")],
)
def test_examples_validate_in_catalog_and_adapter(template: str, name: str) -> None:
    entry = next(t for t in ManimAdapter().catalog() if t.name == template)
    assert schema_accepts(example(name), entry.params_schema)
    for quality in ("still", "preview", "final"):
        assert ManimAdapter().validate(spec(template, example(name), quality)) == []
    provenance = action_provenance(spec(template, example(name)))
    assert provenance["representation"] == "simplified" and "cargo_kit" not in provenance


def test_terms_must_split_the_cited_expression_exactly() -> None:
    plan = EquationPlan.model_validate(example("equation_explain"))
    assert term_errors(plan, EXPRESSION) == []
    assert term_errors(plan, r"F_d = 6\pi\mu R  v ") == []  # Whitespace is not meaning.
    for changed in (r"F_d = 6\pi\mu R v^2", r"F_d = 6\pi\mu R", r"F_d = 6\pi R\mu v"):
        assert term_errors(plan, changed)
    unbalanced = deepcopy(example("equation_explain"))
    unbalanced["terms"][1]["latex"] = r"6 \pi \mu R}"
    assert term_errors(EquationPlan.model_validate(unbalanced), EXPRESSION + "}")
    unsafe = deepcopy(example("equation_explain"))
    unsafe["terms"][2]["latex"] = r"\input{v}"
    assert term_errors(EquationPlan.model_validate(unsafe), r"F_d = 6\pi\mu R \input{v}")


def test_highlight_labels_and_anchors_come_from_the_narration() -> None:
    plan = EquationPlan.model_validate(example("equation_explain"))
    assert narration_errors(plan, EQUATION_NARRATION) == []
    invented = deepcopy(example("equation_explain"))
    invented["actions"][2]["label"] = "terminal velocity"
    errors = narration_errors(EquationPlan.model_validate(invented), EQUATION_NARRATION)
    assert any("quoted from the narration" in e for e in errors)
    assert narration_errors(plan, "Different narration entirely.")


@pytest.mark.parametrize(
    "defect", ["first", "target", "label", "dependency", "overlap", "hold", "duplicate"]
)
def test_invalid_equation_plans_are_refused(defect: str) -> None:
    value = deepcopy(example("equation_explain"))
    actions = value["actions"]
    if defect == "first":
        actions[0]["kind"] = "highlight"
    elif defect == "target":
        actions[1]["targets"] = ["absent"]
    elif defect == "label":
        actions[1]["label"] = ""
    elif defect == "dependency":
        actions[2]["after"] = ["show"]
    elif defect == "overlap":
        actions[2]["start"] = 0.5
    elif defect == "hold":
        actions[2]["end"] = 1.0
    else:
        value["terms"][1]["id"] = "lhs"
    with pytest.raises(ValueError):
        EquationPlan.model_validate(value)


def test_equation_state_reveals_in_order_then_highlights_one_term_and_ends_clean() -> None:
    plan = EquationPlan.model_validate(example("equation_explain"))
    assert equation_state(plan, 0.0).visible == (0.0, 0.0, 0.0)
    middle = equation_state(plan, 0.2)
    assert middle.visible[0] == 1.0 and middle.visible[2] == 0.0
    first = equation_state(plan, 0.5)
    assert first.highlighted == "coefficient" and first.label == "fluid viscosity and radius"
    assert equation_state(plan, 0.8).highlighted == "velocity"
    end = equation_state(plan, 1.0)
    assert end.visible == (1.0, 1.0, 1.0) and end.highlighted is None and not end.label


@pytest.mark.parametrize("defect", ["backward", "unknown", "two", "output", "reveal"])
def test_invalid_pipeline_plans_are_refused(defect: str) -> None:
    value = deepcopy(example("pipeline_trace"))
    actions = value["actions"]
    if defect == "backward":
        actions[1]["targets"] = ["measure", "record"]
    elif defect == "unknown":
        actions[2]["targets"] = ["absent"]
    elif defect == "two":
        actions[2]["targets"] = ["link", "measure"]
    elif defect == "output":
        value["stages"][-1]["output"] = "report"
    else:
        actions[2]["kind"] = "reveal"
    with pytest.raises(ValueError):
        PipelinePlan.model_validate(value)


def test_pipeline_repair_gets_the_actual_contract_error() -> None:
    value = deepcopy(example("pipeline_trace"))
    value["stages"][-1]["output"] = "report"
    checked = validate(proposal(scenes=[scene(template="pipeline_trace@1", params=value)]))
    issue = next(i for i in checked.issues if i.code == "invalid_action_plan")
    assert "final stage has no downstream output" in issue.message
    assert "1 validation error" not in issue.message


def test_pipeline_repair_has_runtime_rules_and_clears_render_blockers() -> None:
    from uuid import uuid4

    from menumotion_api.planner.catalog import stub_catalog
    from menumotion_api.planner.scene_repair import repair_scenes, require_renderable_scenes
    from test_planner_rules import pack
    from test_planner_scene_repair import Gateway

    good = proposal(
        scenes=[
            scene(
                template="pipeline_trace@1",
                params=example("pipeline_trace"),
                narration=PIPELINE_NARRATION,
            )
        ]
    )
    bad = good.model_copy(deep=True)
    params = bad.scenes[0].params
    params["stages"][-1]["output"] = "report"
    params["actions"][0]["targets"] = [params["stages"][0]["id"]]
    params["actions"][-1]["end"] = 0.98
    gateway = Gateway(
        {"fixes": [{"scene_index": 0, "scene": good.scenes[0].model_dump(mode="json")}]}
    )
    fixed, _ = repair_scenes(
        gateway,  # type: ignore[arg-type]
        uuid4(),
        uuid4(),
        "repair",
        bad,
        lambda candidate: validate(candidate).issues,
        validate(bad).issues,
        pack(),
        stub_catalog(),
    )
    require_renderable_scenes(validate(fixed).issues)
    assert fixed.scenes[0].params == good.scenes[0].params
    guidance = gateway.context["scenes"][0]["template_rules"]
    assert "last stage output MUST be an empty string" in guidance
    assert "targets=[]" in guidance and "<=0.95" in guidance


def test_pipeline_token_moves_forward_and_sources_must_be_cited() -> None:
    plan = PipelinePlan.model_validate(example("pipeline_trace"))
    assert pipeline_state(plan, 0.33).token is None
    positions = [pipeline_state(plan, t).token for t in (0.37, 0.5, 0.65)]
    moving = [p for p in positions if p is not None]
    assert len(moving) == 3 and moving == sorted(moving) and moving[0] < 0.1 < 2.9 < moving[-1]
    assert pipeline_state(plan, 0.8).highlighted == "link"
    end = pipeline_state(plan, 1.0)
    assert end.visible == (1.0,) * 4 and end.token is None and end.highlighted is None
    assert source_errors(plan, ["claim"], PIPELINE_NARRATION) == []
    assert source_errors(plan, ["other"], PIPELINE_NARRATION)


def test_sandbox_refuses_terms_that_differ_from_the_received_equation(tmp_path: Path) -> None:
    render = spec("equation_explain@1", example("equation_explain"))
    (tmp_path / "equation").write_bytes(EXPRESSION.encode())
    assert ManimAdapter().read_inputs(render, tmp_path)["equation"] == EXPRESSION.encode()
    other = r"F_d = 6\pi\mu R v^2"
    (tmp_path / "equation").write_bytes(other.encode())
    changed = render.model_copy(
        update={"inputs": [ArtifactRef(name="equation", sha256=digest(other.encode()))]}
    )
    with pytest.raises(ValueError, match="cited expression"):
        ManimAdapter().read_inputs(changed, tmp_path)


def test_planner_blocks_unsourced_or_mismatched_action_plans() -> None:
    # The planner fixture cites the expression "v = x/t".
    matching = deepcopy(example("equation_explain"))
    matching["terms"] = [
        {"id": "lhs", "latex": "v ="},
        {"id": "coefficient", "latex": "x"},
        {"id": "velocity", "latex": "/t"},
    ]
    good = validate(
        proposal(
            scenes=[
                scene(template="equation_explain@1", params=matching, narration=EQUATION_NARRATION)
            ]
        )
    )
    assert not any(i.code == "action_source_binding" for i in good.issues)
    stokes = validate(
        proposal(
            scenes=[
                scene(
                    template="equation_explain@1",
                    params=example("equation_explain"),
                    narration=EQUATION_NARRATION,
                )
            ]
        )
    )
    assert any("cited expression" in i.message for i in stokes.issues)
    invented = deepcopy(matching)
    invented["actions"][1]["label"] = "an invented meaning"
    checked = validate(
        proposal(
            scenes=[
                scene(template="equation_explain@1", params=invented, narration=EQUATION_NARRATION)
            ]
        )
    )
    assert checked.blocking and any(i.code == "action_source_binding" for i in checked.issues)
    pipeline = validate(
        proposal(
            scenes=[
                scene(
                    template="pipeline_trace@1",
                    params=example("pipeline_trace"),
                    narration="Unrelated narration.",
                )
            ]
        )
    )
    assert pipeline.blocking
