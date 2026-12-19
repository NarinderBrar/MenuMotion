"""Reject misleading registrations/models and preserve source-bound production plans."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.adapters.image_compare import (
    Comparison,
    image_mode,
    provenance,
    verify_provenance,
)
from menumotion_agent.adapters.linear_model_actions import (
    ModelPlan,
    expression,
    source_errors,
    state_at,
)
from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.registered_overlay import composite, geometry
from menumotion_agent.adapters.registered_overlay import source_errors as registration_errors
from PIL import Image
from test_image_compare import sources
from test_manim_adapter import manim_spec
from test_planner_rules import proposal, scene
from test_planner_rules import validate as validate_existing

from menumotion_specs.models import ArtifactRef, EquationEvidence, Issue


def plan_issues(*args: Any, **kwargs: Any) -> tuple[Issue, ...]:
    return validate_existing(*args, **kwargs).issues


def example(name: str) -> dict[str, Any]:
    return dict(json.loads(Path(f"adapters/manim/examples/{name}.json").read_text()))


def test_registered_geometry_and_actual_blend_preserve_source_pixels() -> None:
    params = example("registered_overlay")
    plan = Comparison.model_validate(params)
    assert plan.registration is not None
    sizes = {"figure": (400, 240), "comparison": (240, 400)}
    assert geometry(plan.registration, sizes) == {
        "scale": 0.5,
        "translation": [40, 20],
        "bounds": [0, 0, 400, 240],
    }
    images = {
        "figure": Image.new("RGB", sizes["figure"], (240, 40, 20)),
        "comparison": Image.new("RGB", sizes["comparison"], (20, 80, 240)),
    }
    before = {k: v.tobytes() for k, v in images.items()}
    start, end = composite(images, plan.registration, 0), composite(images, plan.registration, 1)
    assert start.getpixel((200, 200)) == (240, 40, 20)
    assert end.getpixel((200, 200)) == (130, 60, 130)
    assert end.getpixel((10, 10)) == (240, 40, 20)  # missing B support is not black data
    assert before == {k: v.tobytes() for k, v in images.items()}
    assert image_mode("image_compare@1", params, "figure-a") == "guided"
    assert registration_errors(plan.registration, {"figure-a", "figure-b"})
    assert not registration_errors(plan.registration, {"calibration-evidence"})
    spec = manim_spec("image_compare@1").model_copy(update={"params": params})
    record = provenance(spec, sizes, [0])
    assert verify_provenance(spec, record, [0])
    assert not verify_provenance(spec, {**record, "comparison_views": "{}"}, [0])


@pytest.mark.parametrize("defect", ["residual", "scale", "duplicate", "bounds", "focus"])
def test_invalid_registrations_fail_before_render(defect: str) -> None:
    params = example("registered_overlay")
    if defect == "residual":
        params["registration"]["translation"] = [45, 20]
    elif defect == "scale":
        params["registration"]["moving_pixel_size"] = 10
    elif defect == "duplicate":
        params["registration"]["landmarks"][1] = params["registration"]["landmarks"][0]
    elif defect == "bounds":
        plan = Comparison.model_validate(params)
        assert plan.registration is not None
        with pytest.raises(ValueError, match="outside"):
            geometry(plan.registration, {"figure": (40, 24), "comparison": (24, 40)})
        return
    else:
        params["focus"] = example("image_compare")["focus"]
    assert ManimAdapter().validate(
        manim_spec("image_compare@1").model_copy(update={"params": params})
    )


def test_overlay_planner_requires_calibration_citation_and_animate_original_permission() -> None:
    from menumotion_api.planner.contracts import InstructionReport

    params = example("registered_overlay")
    plan = proposal(
        scenes=[
            scene(
                template="image_compare@1",
                params=params,
                evidence_ids=["figure-a", "figure-b"],
                narration="Reveal the registered overlay.",
            )
        ]
    )
    issues = plan_issues(plan, evidence=sources())
    assert any(i.code == "comparison_registration_source" for i in issues)
    params["registration"]["source_ids"] = ["figure-a"]
    for treatment, expected in (
        ("original", "original_figure_modified"),
        ("animate_original", None),
        ("exclude", "figure_excluded"),
    ):
        issues = plan_issues(
            proposal(
                scenes=[
                    scene(
                        template="image_compare@1",
                        params=params,
                        evidence_ids=["figure-a", "figure-b"],
                        narration="Reveal the registered overlay.",
                    )
                ]
            ),
            evidence=sources(),
            report=InstructionReport.model_validate(
                {"target_seconds": 90.0, "figure_treatments": {"figure-a": treatment}}
            ),
        )
        if expected:
            assert any(i.code == expected for i in issues)
        else:
            assert not any(
                i.code in {"comparison_registration_source", "figure_image_motion_required"}
                for i in issues
            )


def test_affine_derivation_and_plot_use_cited_coefficients_and_ordered_actions() -> None:
    params = example("linear_model_explain")
    plan = ModelPlan.model_validate(params)
    narration = "Rearrange the model. Draw the computed curve."
    assert not source_errors(plan, expression(plan), narration)
    assert source_errors(plan, "y = 3 x + (1)", narration)
    assert not source_errors(plan, "y=2x+1", narration)
    precise = ModelPlan.model_validate({**params, "slope": 1.23456789})
    assert not source_errors(precise, "y=1.23456789x+1", narration)
    assert source_errors(precise, "y=1.23457x+1", narration)
    assert source_errors(plan, expression(plan), "Draw the computed curve. Rearrange the model.")
    assert state_at(plan, 0) == {"step": 0, "curve": 0}
    assert state_at(plan, 0.3)["step"] == 1
    assert state_at(plan, 0.5) == {"step": 2, "curve": 0}
    assert state_at(plan, 1) == {"step": 2, "curve": 1}
    for tier in ("still", "preview", "final"):
        assert not ManimAdapter().validate(manim_spec("linear_model_explain@1", tier))
    evidence = sources()
    equation = next(i for i in evidence.items if isinstance(i, EquationEvidence))
    equation.expression = expression(plan)
    params["equation_id"] = equation.id
    issues = plan_issues(
        proposal(
            scenes=[
                scene(
                    template="linear_model_explain@1",
                    params=params,
                    evidence_ids=[equation.id],
                    evidence_label="model_output",
                    narration=narration,
                )
            ]
        ),
        evidence=evidence,
    )
    assert not any(i.code == "action_source_binding" for i in issues)
    params["slope"] = 3
    issues = plan_issues(
        proposal(
            scenes=[
                scene(
                    template="linear_model_explain@1",
                    params=params,
                    evidence_ids=[equation.id],
                    evidence_label="model_output",
                    narration=narration,
                )
            ]
        ),
        evidence=evidence,
    )
    assert any(i.code == "action_source_binding" for i in issues)


@pytest.mark.parametrize("defect", ["zero", "domain", "order", "dependency", "target"])
def test_affine_model_refuses_unsupported_algebra_and_actions(defect: str) -> None:
    params = deepcopy(example("linear_model_explain"))
    if defect == "zero":
        params["slope"] = 0
    elif defect == "domain":
        params["x_range"] = [4, 0]
    elif defect == "order":
        params["actions"].reverse()
    elif defect == "dependency":
        params["actions"][1]["after"] = ["missing"]
    else:
        params["actions"][1]["targets"] = ["unbound-curve"]
    assert ManimAdapter().validate(
        manim_spec("linear_model_explain@1").model_copy(update={"params": params})
    )


@pytest.mark.parametrize("source", [b"y=2x+1", b"y=3x+1"])
def test_sandbox_checks_the_actual_model_input_bytes(tmp_path: Path, source: bytes) -> None:
    spec = manim_spec("linear_model_explain@1").model_copy(
        update={"inputs": [ArtifactRef(name="equation", sha256=digest(source))]}
    )
    (tmp_path / "equation").write_bytes(source)
    if source == b"y=2x+1":
        assert ManimAdapter().read_inputs(spec, tmp_path) == {"equation": source}
    else:
        with pytest.raises(ValueError, match="coefficients"):
            ManimAdapter().read_inputs(spec, tmp_path)


def test_cargo_label_too_wide_for_its_box_fails_planning_not_the_render() -> None:
    # A 17-character label passed planning and then stopped the final render (2026-11-18).
    def layout_issues(cargo: str) -> list[Issue]:
        params = deepcopy(example("cargo_transport"))
        params["objects"]["cargo"] = cargo
        narration = "Cargo attaches, travels with the carrier, and releases at the destination."
        issues = plan_issues(
            proposal(
                scenes=[
                    scene(
                        template="cargo_transport@1",
                        params=params,
                        evidence_ids=["claim"],
                        narration=narration,
                    )
                ]
            )
        )
        return [i for i in issues if i.code == "render_layout"]

    assert not layout_issues("Beads")
    flagged = layout_issues("Polystyrene beads")
    assert [(i.field_path, i.severity) for i in flagged] == [("scenes/0/params", "error")]
    assert "Object label does not fit its readable box" in flagged[0].message
