"""Scientific action boundaries, source enforcement and tier correspondence."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.adapters.cargo_actions import CargoPlan, source_errors, state_at
from menumotion_agent.adapters.manim_adapter import ManimAdapter, schema_accepts
from menumotion_agent.adapters.sdk import cache_key
from menumotion_api.planner.rules import _schema_errors
from pydantic import ValidationError
from test_manim_adapter import manim_spec
from test_planner_rules import proposal, scene, validate

from menumotion_specs.models import Timing

NARRATION = "Cargo attaches, travels with the carrier, then releases at the destination."


def params() -> dict[str, Any]:
    return dict(json.loads(Path("adapters/manim/examples/cargo_transport.json").read_text()))


def test_boundaries_and_ending_state() -> None:
    plan = CargoPlan.model_validate(params())
    initial = state_at(plan, 0)
    attached = state_at(plan, 0.3)
    transported = state_at(plan, 0.65)
    released = state_at(plan, 0.9)
    assert initial.cargo_x < initial.carrier_x - 1.25 and not initial.attached
    assert attached.attached and attached.cargo_x - attached.carrier_x == pytest.approx(0.9)
    for t in (0.4, 0.45, 0.5, 0.6, 0.65, 0.7):
        state = state_at(plan, t)
        assert state.attached and state.cargo_x - state.carrier_x == pytest.approx(0.9)
    assert transported.carrier_x > attached.carrier_x
    assert released.cargo_x == pytest.approx(4.5)
    assert released.carrier_x == pytest.approx(2)
    assert not released.attached
    assert state_at(plan, 1) == released
    assert initial == state_at(plan, 0.05)
    assert state_at(plan, 0.2).cargo_x > initial.cargo_x
    assert state_at(plan, 0.8).cargo_x > transported.cargo_x


@pytest.mark.parametrize(
    "defect",
    [
        "target",
        "order",
        "overlap",
        "cycle",
        "duplicate",
        "ending",
        "instant",
        "no_hold",
        "nan",
        "unknown",
    ],
)
def test_invalid_action_plans(defect: str) -> None:
    value = params()
    if defect == "target":
        value["actions"][1]["target"] = "missing"
    elif defect == "order":
        value["actions"].reverse()
    elif defect == "overlap":
        value["actions"][1]["start"] = 0.2
    elif defect == "cycle":
        value["actions"][0]["after"] = ["deliver"]
    elif defect == "duplicate":
        value["actions"][1]["id"] = "capture"
    elif defect == "ending":
        value["ending_state"] = "attached"
    elif defect == "instant":
        value["actions"][0]["end"] = 0.1
    elif defect == "no_hold":
        value["actions"][-1]["end"] = 1.0
    elif defect == "nan":
        value["actions"][0]["start"] = float("nan")
    else:
        value["code"] = "arbitrary rendering code"
    with pytest.raises(ValidationError):
        CargoPlan.model_validate(value)
    spec = manim_spec("cargo_transport@1").model_copy(update={"params": value})
    assert ManimAdapter().validate(spec)
    value_for_planner = deepcopy(value)
    if defect == "nan":
        return  # JSON transport itself rejects non-finite numbers.
    checked = validate(
        proposal(
            scenes=[
                scene(template="cargo_transport@1", params=value_for_planner, narration=NARRATION)
            ]
        )
    )
    assert checked.blocking


def test_source_and_narration_bindings_block_approval() -> None:
    plan = CargoPlan.model_validate(params())
    assert source_errors(plan, ["claim"], NARRATION) == []
    for evidence, text in (
        ([], NARRATION),
        (["claim"], "No matching narration"),
        (["claim"], NARRATION + NARRATION),
    ):
        assert source_errors(plan, evidence, text)
    assert not validate(
        proposal(scenes=[scene(template="cargo_transport@1", params=params(), narration=NARRATION)])
    ).blocking
    value = params()
    value["source_ids"] = ["not_cited"]
    checked = validate(
        proposal(scenes=[scene(template="cargo_transport@1", params=value, narration=NARRATION)])
    )
    assert any(i.code == "action_source_binding" for i in checked.issues)
    assert checked.blocking


def test_schema_tiers_and_cache_identity() -> None:
    adapter = ManimAdapter()
    template = next(t for t in adapter.catalog() if t.name == "cargo_transport@1")
    assert schema_accepts(params(), template.params_schema)
    assert _schema_errors(params(), template.params_schema, "params") == []
    assert "title" in template.params_schema["properties"]
    for quality in ("still", "preview", "final"):
        spec = manim_spec("cargo_transport@1", quality)
        assert adapter.validate(spec) == []
    # Too-short shots must not skip actions between frame samples.
    spec = manim_spec("cargo_transport@1", "preview")
    assert adapter.validate(spec.model_copy(update={"timing": Timing(fps=15, frames=5)}))
    chunk = adapter.plan(spec)[0]
    before = cache_key(spec, chunk, adapter.version)
    changed = spec.model_copy(update={"params": {**spec.params, "viewer_goal": "New goal"}})
    assert cache_key(changed, adapter.plan(changed)[0], adapter.version) != before


def test_annotations_and_narration_order_are_checked_before_rendering() -> None:
    spec = manim_spec("cargo_transport@1")
    spec.params["objects"] = {"carrier": "x" * 40, "cargo": "Cargo", "destination": "End"}
    assert ManimAdapter().validate(spec)
    plan = CargoPlan.model_validate(params())
    assert source_errors(
        plan, ["claim"], "releases at the destination, travels with the carrier, Cargo attaches"
    )
    repeated = params()
    repeated["actions"][1]["narration_anchor"] = repeated["actions"][0]["narration_anchor"]
    with pytest.raises(ValidationError):
        CargoPlan.model_validate(repeated)
