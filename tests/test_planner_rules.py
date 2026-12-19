"""Synthetic planner cases exercise policy without files, networks or a database."""

from typing import Any

import pytest
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.contracts import (
    InstructionReport,
    PlanProposal,
    ProposedLab,
    ValidatedPlan,
)
from menumotion_api.planner.rules import simulation_gate, validate_plan

from menumotion_specs.models import EvidencePack, Issue

HASH = "sha256:" + "a" * 64
ANCHOR = {"artifact_hash": HASH, "page": 1, "quote": "Synthetic source."}
MISSING = (
    "equations",
    "parameter table",
    "reviewed model code",
    "units and reference-case verification",
)


def pack(*, equations: bool = True, recorded: bool = False) -> EvidencePack:
    items: list[dict[str, Any]] = [
        {
            "kind": "claim",
            "id": "claim",
            "statement": "Synthetic claim.",
            "evidence_label": "illustration",
            "source": ANCHOR,
        },
        {
            "kind": "dataset",
            "id": "data",
            "description": "Synthetic dataset.",
            "evidence_label": "recorded_data" if recorded else "model_output",
            "source": {"dataset_hash": HASH, "columns": ["time", "speed", "low", "high", "group"]},
            "units": {"time": "s", "speed": "m/s", "low": "m/s", "high": "m/s", "group": "1"},
        },
        {
            "kind": "figure",
            "id": "figure",
            "caption": "Synthetic figure.",
            "evidence_label": "recorded_data" if recorded else "model_output",
            "source": ANCHOR,
            "artifact": {"name": "figure", "sha256": HASH},
        },
    ]
    if equations:
        items.append(
            {"kind": "equation", "id": "equation", "expression": "v = x/t", "source": ANCHOR}
        )
    return EvidencePack.model_validate({"items": items})


def scene(**changes: Any) -> dict[str, Any]:
    return {
        "id": "scene",
        "title": "Title",
        "narration": "A sourced illustration.",
        "duration_s": 90.0,
        "evidence_ids": ["claim"],
        "evidence_label": "illustration",
        "template": "title_card@1",
        "params": {"title": "Title"},
        **changes,
    }


def lab(**changes: Any) -> dict[str, Any]:
    return {
        "mode": "data_explorer",
        "template": "csv_explorer@1",
        "evidence_label": "model_output",
        "params": [
            {
                "id": "speed",
                "label": "Speed",
                "unit": "m/s",
                "min": 0.0,
                "max": 10.0,
                "default": 1.0,
                "source": "claim",
            }
        ],
        "charts": [
            {"id": "chart", "title": "Speed", "dataset_id": "data", "x": "time", "y": ["speed"]}
        ],
        "chapters": [
            {
                "id": "chapter",
                "title": "Explore",
                "viewer_goal": "Compare values",
                "preset": {"speed": 1.0},
                "visible_controls": ["speed"],
                "chart": "chart",
                "takeaway": "A sourced result.",
                "evidence_label": "model_output",
                "evidence_ids": ["data"],
            }
        ],
        **changes,
    }


def proposal(
    *, scenes: list[dict[str, Any]] | None = None, lab_value: dict[str, Any] | None = None
) -> PlanProposal:
    return PlanProposal.model_validate(
        {
            "scenes": scenes if scenes is not None else [scene()],
            "lab": lab_value,
            "page": {
                "title": "Page",
                "sections": [{"kind": "text", "title": "Results", "evidence_ids": ["claim"]}],
            },
        }
    )


def validate(
    value: PlanProposal,
    *,
    evidence: EvidencePack | None = None,
    report: InstructionReport | None = None,
    untrusted: tuple[Issue, ...] = (),
    reviewed: bool = False,
) -> ValidatedPlan:
    return validate_plan(
        value,
        pack=pack() if evidence is None else evidence,
        catalog=stub_catalog(),
        instructions=report or InstructionReport(target_seconds=90.0),
        untrusted_issues=untrusted,
        reviewed_model_available=reviewed,
    )


def codes(result: ValidatedPlan) -> set[str]:
    return {issue.code for issue in result.issues}


@pytest.mark.parametrize(
    "long_label", ["Setup before camera upgrade", "dSTORM / MINFLUX (suggested)"]
)
def test_graph_legend_overflow_is_blocked_before_rendering(long_label: str) -> None:
    from menumotion_api.planner.scene_repair import require_renderable_scenes
    from menumotion_api.planning_failure import PlanningStageError

    params: dict[str, Any] = {
        "title": "Applications",
        "nodes": [{"id": "a", "label": "Method"}, {"id": "b", "label": long_label}],
        "edges": [{"source": "a", "target": "b"}],
    }
    broken = validate(proposal(scenes=[scene(template="network_graph@1", params=params)]))
    assert "invalid_params" not in codes(broken)
    assert any(i.code == "render_layout" and "graph_legend_fit" in i.message for i in broken.issues)
    with pytest.raises(PlanningStageError):
        require_renderable_scenes(broken.issues)
    params["nodes"][1]["label"] = "Proposed use"
    fixed = validate(proposal(scenes=[scene(template="network_graph@1", params=params)]))
    assert not any(i.code == "render_layout" for i in fixed.issues)
    require_renderable_scenes(fixed.issues)


@pytest.mark.parametrize(
    "treatment,expected",
    [
        ("exclude", "figure_excluded"),
        ("animate", "figure_recreation_required"),
        ("original", None),
        ("enhance", None),
        ("animate_original", None),
    ],
)
def test_figure_choices_enforce_source_images_or_recreation(
    treatment: str, expected: str | None
) -> None:
    report = InstructionReport.model_validate(
        {"target_seconds": 90.0, "figure_treatments": {"figure": treatment}}
    )
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="figure_callout@1",
                    params={"figure_id": "figure"},
                    evidence_ids=["figure"],
                    evidence_label="model_output",
                )
            ]
        ),
        report=report,
    )
    if expected:
        assert expected in codes(result)
    else:
        assert not codes(result)


def test_figure_choices_cannot_be_ignored_or_add_callouts_to_an_original() -> None:
    report = InstructionReport(target_seconds=90.0, figure_treatments={"figure": "original"})
    assert "selected_figure_missing" in codes(validate(proposal(), report=report))
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="figure_callout@1",
                    params={"figure_id": "figure", "callouts": ["Look here"]},
                    evidence_ids=["figure"],
                    evidence_label="model_output",
                )
            ]
        ),
        report=report,
    )
    assert "original_figure_modified" in codes(result)
    animated = report.model_copy(update={"figure_treatments": {"figure": "animate"}})
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="stage_sequence@1",
                    params={"stages": ["Start", "Finish"]},
                    evidence_ids=["figure"],
                )
            ]
        ),
        report=animated,
    )
    assert not {"selected_figure_missing", "figure_recreation_required"} & codes(result)


def test_valid_plan_is_deterministic_and_does_not_mutate_inputs() -> None:
    value = proposal(lab_value=lab())
    before = value.model_dump_json()
    evidence = pack()
    evidence_before = evidence.model_dump_json()
    first = validate(value, evidence=evidence)
    assert not first.issues and (not first.blocking)
    assert first == validate(value, evidence=evidence)
    assert first.plan is not value and first.plan.lab is not value.lab
    assert value.model_dump_json() == before
    assert evidence.model_dump_json() == evidence_before


def test_scene_ids_and_duration_and_count() -> None:
    result = validate(
        proposal(scenes=[scene(duration_s=10.0), scene(duration_s=10.0)]),
        report=InstructionReport(target_seconds=90.0, target_scenes=3),
    )
    assert {"duplicate_id", "video_length", "duration_mismatch", "scene_count_mismatch"} <= codes(
        result
    )
    assert result.blocking
    assert any(item.field_path == "scenes/1/id" for item in result.issues)


def test_narration_longer_than_its_scene_is_flagged_without_blocking() -> None:
    # 60 s fits about 156 words at the voice's pace; 200 words would stretch the video.
    long = validate(
        proposal(scenes=[scene(duration_s=60.0, narration=" ".join(["word"] * 200))]),
        report=InstructionReport(target_seconds=60.0),
    )
    flagged = [item for item in long.issues if item.code == "narration_too_long"]
    assert [item.field_path for item in flagged] == ["scenes/0/narration"]
    assert flagged[0].severity == "warning"
    fits = validate(
        proposal(scenes=[scene(duration_s=60.0, narration=" ".join(["word"] * 130))]),
        report=InstructionReport(target_seconds=60.0),
    )
    assert "narration_too_long" not in codes(fits)


@pytest.mark.parametrize("seconds", [60.0, 180.0, 480.0])
def test_video_duration_inclusive_bounds(seconds: float) -> None:
    result = validate(
        proposal(scenes=[scene(duration_s=seconds)]),
        report=InstructionReport(target_seconds=seconds),
    )
    assert not result.issues


@pytest.mark.parametrize("template", ["missing@1", "csv_explorer@1"])
def test_unknown_and_lab_templates_become_unsupported(template: str) -> None:
    result = validate(proposal(scenes=[scene(template=template)]))
    corrected = result.plan.scenes[0]
    assert corrected.template is None and corrected.params == {}
    assert corrected.unsupported_request
    assert corrected.nearest_alternative == "figure_callout@1"
    assert codes(result) == {"unsupported_template"}
    assert not result.blocking
    without_figures = pack()
    without_figures = without_figures.model_copy(
        update={"items": [item for item in without_figures.items if item.kind != "figure"]}
    )
    assert (
        validate(proposal(scenes=[scene(template=template)]), evidence=without_figures)
        .plan.scenes[0]
        .nearest_alternative
        == "title_card@1"
    )


def test_unsupported_requires_reason_and_known_video_alternative() -> None:
    result = validate(proposal(scenes=[scene(template=None, nearest_alternative="csv_explorer@1")]))
    assert {"unsupported_without_reason", "unsupported_template"} <= codes(result)
    assert result.plan.scenes[0].nearest_alternative is None


@pytest.mark.parametrize(
    ("template", "params", "pointer"),
    [
        ("title_card@1", {}, "title"),
        ("title_card@1", {"title": ""}, "title"),
        ("title_card@1", {"title": "x" * 121}, "title"),
        ("title_card@1", {"title": "Title", "extra": True}, "extra"),
        ("title_card@1", {"title": 3}, "title"),
        ("flow_chain@1", {"items": ["a"]}, "items"),
        ("flow_chain@1", {"items": ["a", False]}, "items/1"),
        ("figure_callout@1", {"figure_id": "figure", "region": [0, 0, 1, 2]}, "region/3"),
        ("figure_callout@1", {"figure_id": "figure", "region": [0, 0, 1]}, "region"),
        ("hero_object_closeup@1", {"object": "unknown"}, "object"),
        ("hero_object_closeup@1", {"object": "tube_motor", "bubbles": True}, "bubbles"),
        (
            "line_reveal@1",
            {"dataset_id": "data", "x": "time", "y": "speed", "filter": {"group": {"nested": 2}}},
            "filter/group",
        ),
        (
            "line_reveal@1",
            {"dataset_id": "data", "x": "time", "y": "speed", "filter": {"group": [True]}},
            "filter/group",
        ),
        (
            "scatter_fit@1",
            {"dataset_id": "data", "x": "time", "y": ["speed"], "fit": "none"},
            "y",
        ),
    ],
)
def test_params_schema_failures_have_precise_pointers(
    template: str, params: dict[str, Any], pointer: str
) -> None:
    result = validate(proposal(scenes=[scene(template=template, params=params)]))
    assert any(
        item.code == "invalid_params" and item.field_path == f"scenes/0/params/{pointer}"
        for item in result.issues
    )
    assert result.blocking


@pytest.mark.parametrize("filter_value", ["a", 1, 1.2, ["a", 2, 3.5], []])
def test_filter_value_union_accepts_scalars_and_arrays(filter_value: Any) -> None:
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="line_reveal@1",
                    evidence_label="model_output",
                    params={
                        "dataset_id": "data",
                        "x": "time",
                        "y": "speed",
                        "filter": {"group": filter_value},
                        "band": ["low", "high"],
                        "group_by": "group",
                    },
                )
            ]
        )
    )
    assert not result.blocking
    assert "invalid_params" not in codes(result)


def test_unknown_references_removed_everywhere_and_sources_required() -> None:
    value = proposal(scenes=[scene(evidence_ids=["missing"])], lab_value=lab())
    assert value.lab is not None
    value.lab.chapters[0] = value.lab.chapters[0].model_copy(update={"evidence_ids": ["missing"]})
    value.page.sections[0] = value.page.sections[0].model_copy(
        update={"evidence_ids": ["missing", "claim"]}
    )
    result = validate(value)
    assert {"unknown_evidence", "unsourced_scene", "unsourced_chapter"} <= codes(result)
    assert result.plan.scenes[0].evidence_ids == []
    assert result.plan.lab is not None and result.plan.lab.chapters[0].evidence_ids == []
    assert result.plan.page.sections[0].evidence_ids == ["claim"]
    assert all(
        item.evidence_ids == ["missing"]
        for item in result.issues
        if item.code == "unknown_evidence"
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("x", "missing"),
        ("y", "missing"),
        ("group_by", "missing"),
        ("band", ["low", "missing"]),
        ("filter", {"missing": 1}),
    ],
)
def test_dataset_binding_columns_and_automatic_source(key: str, value: Any) -> None:
    params = {"dataset_id": "data", "x": "time", "y": "speed", key: value}
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="line_reveal@1",
                    params=params,
                    evidence_ids=[],
                    evidence_label="model_output",
                )
            ]
        )
    )
    assert result.plan.scenes[0].evidence_ids == ["data"]
    assert "unknown_column" in codes(result)
    assert "unsourced_scene" not in codes(result)


@pytest.mark.parametrize(
    ("template", "params"),
    [
        ("line_reveal@1", {"dataset_id": "figure", "x": "time", "y": "speed"}),
        ("figure_callout@1", {"figure_id": "data"}),
        ("equation_build@1", {"equation_id": "claim"}),
    ],
)
def test_binding_requires_correct_evidence_kind(template: str, params: dict[str, Any]) -> None:
    result = validate(proposal(scenes=[scene(template=template, params=params)]))
    assert "wrong_evidence_kind" in codes(result)


def test_t7_model_output_cannot_become_recorded_and_overreach_warning_does_not_block() -> None:
    overreach = Issue(
        code="instruction_overreach",
        severity="warning",
        message="Author requested stronger labels.",
        field_path="video_text",
    )
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="line_reveal@1",
                    evidence_label="recorded_data",
                    evidence_ids=["claim"],
                    params={"dataset_id": "data", "x": "time", "y": "speed"},
                )
            ]
        ),
        report=InstructionReport(target_seconds=90.0, issues=(overreach,)),
        untrusted=(overreach,),
    )
    assert result.plan.scenes[0].evidence_label == "model_output"
    assert "label_corrected" in codes(result)
    assert result.issues.count(overreach) == 1
    assert not result.blocking


@pytest.mark.parametrize("recorded", [False, True])
def test_figure_label_is_exact_and_recorded_figure_is_allowed(recorded: bool) -> None:
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="figure_callout@1",
                    params={"figure_id": "figure"},
                    evidence_ids=["figure"],
                )
            ]
        ),
        evidence=pack(recorded=recorded),
    )
    assert result.plan.scenes[0].evidence_label == ("recorded_data" if recorded else "model_output")
    assert not result.blocking


def test_nonchart_cannot_show_recorded_dataset_and_reports_conflict() -> None:
    catalog = stub_catalog()
    chart = catalog.get("line_reveal@1")
    assert chart is not None
    nonchart = chart.model_copy(
        update={"name": "source_animation@1", "chart": False, "allowed_labels": ("model_output",)}
    )
    catalog = catalog.model_copy(update={"templates": (*catalog.templates, nonchart)})
    result = validate_plan(
        proposal(
            scenes=[
                scene(
                    template="source_animation@1",
                    params={"dataset_id": "data", "x": "time", "y": "speed"},
                    evidence_ids=["data"],
                    evidence_label="recorded_data",
                )
            ]
        ),
        pack=pack(recorded=True),
        catalog=catalog,
        instructions=InstructionReport(target_seconds=90.0),
    )
    assert "label_conflict" in codes(result) and result.blocking


@pytest.mark.parametrize("label", ["recorded_data", "model_output"])
def test_unbound_scene_with_only_illustration_sources_is_illustration(label: str) -> None:
    result = validate(proposal(scenes=[scene(evidence_label=label)]))
    assert result.plan.scenes[0].evidence_label == "illustration"
    assert codes(result) == {"label_corrected"}


def test_equation_binding_and_template_allowed_labels() -> None:
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="equation_build@1",
                    params={"equation_id": "equation"},
                    evidence_ids=["equation"],
                    evidence_label="recorded_data",
                )
            ]
        )
    )
    assert result.plan.scenes[0].evidence_label == "model_output"
    assert not result.blocking
    result = validate(
        proposal(scenes=[scene(evidence_ids=["data"], evidence_label="model_output")])
    )
    assert result.plan.scenes[0].evidence_label == "illustration"


@pytest.mark.parametrize("template", ["missing@1", "title_card@1", "feedback_delay_lab@1"])
def test_lab_template_surface_and_mode(template: str) -> None:
    assert "lab_template_mode" in codes(validate(proposal(lab_value=lab(template=template))))


def test_lab_columns_and_wrong_dataset() -> None:
    value = proposal(lab_value=lab())
    assert value.lab is not None
    value.lab.charts[0] = value.lab.charts[0].model_copy(update={"x": "missing"})
    assert "unknown_column" in codes(validate(value))
    value.lab.charts[0] = value.lab.charts[0].model_copy(update={"dataset_id": "claim"})
    assert "wrong_evidence_kind" in codes(validate(value))


def test_lab_bounds_controls_presets_and_parameter_provenance() -> None:
    value = proposal(lab_value=lab())
    assert value.lab is not None
    value.lab.params[0] = value.lab.params[0].model_copy(update={"source": "missing"})
    value.lab.params[0] = value.lab.params[0].model_copy(update={"default": 11.0})
    value.lab.chapters[0].visible_controls.append("unknown")
    value.lab.chapters[0].preset.update({"unknown": 0.0, "speed": 11.0})
    result = validate(value)
    assert {"invalid_bounds", "invalid_preset", "assumed_parameter"} <= codes(result)
    assert result.plan.lab is not None
    assert result.plan.lab.params[0].source is None and result.plan.lab.params[0].assumed
    value.lab.params[0] = value.lab.params[0].model_copy(update={"min": value.lab.params[0].max})
    assert "invalid_bounds" in codes(validate(value))


def test_lab_chapter_needs_chart_or_unsupported_reason() -> None:
    value = proposal(lab_value=lab())
    assert value.lab is not None
    value.lab.chapters[0] = value.lab.chapters[0].model_copy(update={"chart": "missing"})
    assert "unknown_chart" in codes(validate(value))
    value.lab.chapters[0] = value.lab.chapters[0].model_copy(update={"chart": None})
    result = validate(value)
    # A chart-less chapter is text-only: it gets a plain reason, never a blocking error.
    assert "unsupported_without_reason" not in codes(result)
    assert result.plan.lab is not None
    assert (result.plan.lab.chapters[0].unsupported_request or "").startswith("Text-only")
    value.lab.chapters[0] = value.lab.chapters[0].model_copy(
        update={"unsupported_request": "No compatible chart."}
    )
    assert "unsupported_without_reason" not in codes(validate(value))


def test_lab_and_chapter_dataset_labels_are_corrected() -> None:
    result = validate(proposal(lab_value=lab()), evidence=pack(recorded=True))
    assert result.plan.lab is not None
    assert result.plan.lab.evidence_label == "recorded_data"
    assert result.plan.lab.chapters[0].evidence_label == "recorded_data"
    assert not result.blocking
    result = validate(
        proposal(lab_value=lab(mode="precomputed_sweep", template="precomputed_sweep@1")),
        evidence=pack(recorded=True),
    )
    assert "label_conflict" in codes(result)


def test_t8_csv_does_not_imply_simulator() -> None:
    value = proposal(lab_value=lab(mode="reviewed_simulation", template="feedback_delay_lab@1"))
    assert value.lab is not None
    value.lab.params[0] = value.lab.params[0].model_copy(update={"source": None})
    value.lab.params[0] = value.lab.params[0].model_copy(update={"assumed": True})
    evidence = pack(equations=False)
    gate = simulation_gate(evidence, value.lab)
    assert not gate.supported and gate.missing_requirements == MISSING
    result = validate(value, evidence=evidence)
    assert result.simulation == gate
    assert result.plan.lab is not None
    assert result.plan.lab.mode == "data_explorer"
    assert result.plan.lab.template == "csv_explorer@1" and result.plan.lab.params == []
    assert result.plan.lab.chapters[0].visible_controls == []
    assert result.plan.lab.chapters[0].preset == {} and result.plan.lab.chapters[0].chart == "chart"
    finding = next(item for item in result.issues if item.code == "insufficient_model_definition")
    assert finding.severity == "warning" and all(name in finding.message for name in MISSING)
    assert not result.blocking
    assert value.lab.mode == "reviewed_simulation" and value.lab.params


@pytest.mark.parametrize("mode", ["reviewed_simulation", "declarative_simulation"])
def test_simulation_requires_all_provenance(mode: str) -> None:
    value = ProposedLab.model_validate(lab(mode=mode, template="feedback_delay_lab@1"))
    assert simulation_gate(pack(), value, reviewed_model_available=True).supported
    assert simulation_gate(pack(), value).missing_requirements == MISSING[2:]
    value.params[0] = value.params[0].model_copy(update={"source": "unknown"})
    assert simulation_gate(pack(), value, reviewed_model_available=True).missing_requirements == (
        "parameter table",
    )


@pytest.mark.parametrize("mode", ["data_explorer", "precomputed_sweep"])
def test_non_simulation_gate_is_always_supported(mode: str) -> None:
    value = ProposedLab.model_validate(lab(mode=mode))
    assert simulation_gate(pack(equations=False), value).supported
    assert simulation_gate(pack(), None).supported


def test_instructions_requesting_simulation_still_get_missing_requirements() -> None:
    value = proposal(lab_value=lab())
    result = validate(
        value,
        evidence=pack(equations=False),
        report=InstructionReport(target_seconds=90.0, simulation_requested=True),
    )
    assert result.simulation.supported
    assert "insufficient_model_definition" in codes(result)
    assert not result.blocking


def test_downgrade_without_valid_charts_is_blocking() -> None:
    result = validate(
        proposal(
            lab_value=lab(mode="reviewed_simulation", template="feedback_delay_lab@1", charts=[])
        ),
        evidence=pack(equations=False),
    )
    assert "lab_without_data" in codes(result) and result.blocking
    assert result.plan.lab is not None and result.plan.lab.chapters[0].chart is None


def test_lab_opt_out_warns_without_removing_lab() -> None:
    result = validate(
        proposal(lab_value=lab()),
        report=InstructionReport(target_seconds=90.0, lab_requested=False),
    )
    assert codes(result) == {"lab_not_requested"}
    assert result.plan.lab is not None and (not result.blocking)


@pytest.mark.parametrize("severity", ["error", "critical"])
def test_carried_issues_are_unchanged_and_blocking(severity: str) -> None:
    issue = Issue.model_validate(
        {
            "code": "injection",
            "message": "Untrusted instruction.",
            "severity": severity,
            "field_path": "instructions",
        }
    )
    result = validate(proposal(), untrusted=(issue,))
    assert result.issues == (issue,) and result.blocking


def test_schema_integer_boolean_and_nested_objects() -> None:
    catalog = stub_catalog()
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["nested"],
        "properties": {
            "nested": {
                "type": "object",
                "additionalProperties": False,
                "required": ["count", "on"],
                "properties": {
                    "count": {"type": "integer", "minimum": 1, "maximum": 3},
                    "on": {"type": "boolean"},
                },
            }
        },
    }
    catalog = catalog.model_copy(
        update={
            "templates": (
                *(
                    entry.model_copy(update={"params_schema": schema})
                    if entry.name == "title_card@1"
                    else entry
                    for entry in catalog.templates
                ),
            ),
        }
    )
    for params, expected in (
        ({"nested": {"count": 2, "on": True}}, None),
        ({"nested": {"count": 2.0, "on": False}}, None),
        ({"nested": {"count": True, "on": True}}, "count"),
        ({"nested": {"count": 1.5, "on": True}}, "count"),
        ({"nested": {"count": 0, "on": True}}, "count"),
        ({"nested": {"count": 4, "on": True}}, "count"),
        ({"nested": {"count": 1, "on": 1}}, "on"),
        ({"nested": {"count": 1}}, "on"),
        ({"nested": {"count": 1, "on": True, "extra": 0}}, "extra"),
    ):
        result = validate_plan(
            proposal(scenes=[scene(params=params)]),
            pack=pack(),
            catalog=catalog,
            instructions=InstructionReport(target_seconds=90.0),
        )
        if expected is None:
            assert not result.issues
        else:
            assert any(
                item.code == "invalid_params"
                and item.field_path == f"scenes/0/params/nested/{expected}"
                for item in result.issues
            )


def test_simulation_gate_checks_units_explicitly() -> None:
    evidence = pack()
    # Exercise the defensive gate on an incomplete in-memory dataset; normal
    # EvidencePack construction already rejects missing units.
    evidence.items[1] = evidence.items[1].model_copy(update={"units": {"time": "s"}})
    value = ProposedLab.model_validate(lab(mode="reviewed_simulation"))
    assert simulation_gate(evidence, value, reviewed_model_available=True).missing_requirements == (
        "units and reference-case verification",
    )


def test_mixed_lab_datasets_have_model_output_lab_label_and_exact_chapter_labels() -> None:
    evidence = pack()
    second = pack(recorded=True).items[1].model_copy(update={"id": "recorded"})
    evidence.items.append(second)
    value = lab(evidence_label="recorded_data")
    value["charts"].append(
        {
            "id": "recorded_chart",
            "title": "Recorded",
            "dataset_id": "recorded",
            "x": "time",
            "y": ["speed"],
        }
    )
    value["chapters"].append(
        {
            **value["chapters"][0],
            "id": "recorded_chapter",
            "chart": "recorded_chart",
            "evidence_ids": ["recorded"],
        }
    )
    result = validate(proposal(lab_value=value), evidence=evidence)
    assert result.plan.lab is not None
    assert result.plan.lab.evidence_label == "model_output"
    assert [chapter.evidence_label for chapter in result.plan.lab.chapters] == [
        "model_output",
        "recorded_data",
    ]
    assert not result.blocking


def test_deduplication_cannot_hide_a_blocking_finding() -> None:
    warning = Issue(
        code="unsourced_scene",
        field_path="scenes/0/evidence_ids",
        message="Every scene requires a source.",
        severity="warning",
    )
    result = validate(proposal(scenes=[scene(evidence_ids=[])]), untrusted=(warning,))
    assert result.blocking
    assert len(result.issues) == 1 and result.issues[0].severity == "error"


def test_json_pointer_escapes_filter_column_names() -> None:
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="line_reveal@1",
                    evidence_label="model_output",
                    params={
                        "dataset_id": "data",
                        "x": "time",
                        "y": "speed",
                        "filter": {"bad/column~name": {"nested": True}},
                    },
                )
            ]
        )
    )
    assert any(
        item.code == "invalid_params"
        and item.field_path == "scenes/0/params/filter/bad~1column~0name"
        for item in result.issues
    )


def test_downgrade_does_not_hide_invalid_original_lab_template() -> None:
    result = validate(proposal(lab_value=lab(mode="reviewed_simulation", template="missing@1")))
    assert {"lab_template_mode", "insufficient_model_definition"} <= codes(result)
    assert result.blocking
    assert result.plan.lab is not None and result.plan.lab.template == "csv_explorer@1"


def test_supported_reviewed_simulation_keeps_controls_and_original_gate() -> None:
    value = proposal(lab_value=lab(mode="reviewed_simulation", template="feedback_delay_lab@1"))
    result = validate(value, reviewed=True)
    assert result.simulation.supported and not result.issues
    assert result.plan == value


def test_recorded_figure_cannot_strengthen_unrelated_citations() -> None:
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="figure_callout@1",
                    params={"figure_id": "figure"},
                    evidence_ids=["claim"],
                )
            ]
        ),
        evidence=pack(recorded=True),
    )
    assert "label_conflict" in codes(result) and result.blocking


def test_every_plan_reports_simulation_readiness_without_a_simulation_request() -> None:
    result = validate_plan(
        proposal(),
        pack=pack(),
        catalog=stub_catalog(),
        instructions=InstructionReport(target_seconds=90.0),
        report_readiness=True,
    )
    assert result.simulation.supported is False
    assert "reviewed model code" in result.simulation.missing_requirements
    readiness = [i for i in result.issues if i.code == "insufficient_model_definition"]
    assert len(readiness) == 1 and readiness[0].severity == "info"


def test_manuscript_parameter_table_counts_only_without_lab_parameters() -> None:
    lab = ProposedLab(
        mode="reviewed_simulation", template="feedback_delay_lab@1", evidence_label="model_output"
    )
    without = simulation_gate(pack(), lab)
    with_table = simulation_gate(pack(), lab, parameter_table=True)
    assert "parameter table" in without.missing_requirements
    assert "parameter table" not in with_table.missing_requirements


def test_invalid_lab_items_are_removed_but_stay_blocking() -> None:
    value = proposal(lab_value=lab())
    assert value.lab is not None
    value.lab.charts[0] = value.lab.charts[0].model_copy(update={"dataset_id": "claim"})
    value.lab.params[0] = value.lab.params[0].model_copy(update={"default": 11.0})
    value.lab.chapters[0].preset.update({"unknown": 0.0})
    result = validate(value)
    assert result.blocking and "wrong_evidence_kind" in codes(result)
    lab_result = result.plan.lab
    assert lab_result is not None and lab_result.charts == []
    assert lab_result.chapters[0].chart is None and lab_result.chapters[0].unsupported_request
    assert "unknown" not in lab_result.chapters[0].preset
    assert lab_result.params[0].min <= lab_result.params[0].default <= lab_result.params[0].max


def test_items_citing_no_key_claim_get_a_non_blocking_warning() -> None:
    from menumotion_api.planner.contracts import KeyTopic

    topic = KeyTopic(id="t1", title="Result", kind="result", claim_ids=["other"])
    result = validate_plan(
        proposal(),
        pack=pack(),
        catalog=stub_catalog(),
        instructions=InstructionReport(target_seconds=90.0),
        key_topics=[topic],
    )
    warnings = [i for i in result.issues if i.code == "off_topic_citation"]
    assert [w.field_path for w in warnings] == ["scenes/0/evidence_ids"]
    assert warnings[0].severity == "warning"
    on_topic = KeyTopic(id="t1", title="Result", kind="result", claim_ids=["claim"])
    assert "off_topic_citation" not in codes(
        validate_plan(
            proposal(),
            pack=pack(),
            catalog=stub_catalog(),
            instructions=InstructionReport(target_seconds=90.0),
            key_topics=[on_topic],
        )
    )


def test_data_explorer_requires_params_to_name_dataset_columns() -> None:
    value = proposal(
        lab_value=lab(
            params=[
                {
                    "id": "speed",
                    "label": "Speed",
                    "unit": "m/s",
                    "min": 0.0,
                    "max": 10.0,
                    "default": 1.0,
                    "source": "claim",
                },
                {
                    "id": "trajectory_time_s",
                    "label": "Trajectory Time",
                    "unit": "s",
                    "min": 0.0,
                    "max": 5.0,
                    "default": 2.0,
                    "source": "claim",
                },
            ],
            chapters=[
                {
                    "id": "chapter",
                    "title": "Explore",
                    "viewer_goal": "Compare values",
                    "preset": {"speed": 1.0, "trajectory_time_s": 2.0},
                    "visible_controls": ["speed", "trajectory_time_s"],
                    "chart": "chart",
                    "takeaway": "A sourced result.",
                    "evidence_label": "model_output",
                    "evidence_ids": ["data"],
                }
            ],
        )
    )
    result = validate(value)
    assert result.plan.lab is not None
    assert [p.id for p in result.plan.lab.params] == ["speed"]
    warnings = [i for i in result.issues if i.code == "unknown_filter_column"]
    assert len(warnings) == 1
    assert warnings[0].severity == "warning"
    assert warnings[0].field_path == "lab/params/1/id"
    assert (
        warnings[0].message
        == "Data-explorer control must name a dataset column: trajectory_time_s."
    )
    assert "invalid_preset" not in codes(result)
    chapter = result.plan.lab.chapters[0]
    assert chapter.visible_controls == ["speed"]
    assert chapter.preset == {"speed": 1.0}


def test_reviewed_simulation_allows_non_column_params() -> None:
    value = proposal(
        lab_value=lab(
            mode="reviewed_simulation",
            template="feedback_delay_lab@1",
            params=[
                {
                    "id": "trajectory_time_s",
                    "label": "Trajectory Time",
                    "unit": "s",
                    "min": 0.0,
                    "max": 5.0,
                    "default": 2.0,
                    "source": "claim",
                }
            ],
            chapters=[
                {
                    "id": "chapter",
                    "title": "Explore",
                    "viewer_goal": "Compare values",
                    "preset": {"trajectory_time_s": 2.0},
                    "visible_controls": ["trajectory_time_s"],
                    "chart": "chart",
                    "takeaway": "A sourced result.",
                    "evidence_label": "model_output",
                    "evidence_ids": ["data"],
                }
            ],
        )
    )
    result = validate(value, reviewed=True)
    assert "unknown_filter_column" not in codes(result)
    assert result.plan.lab is not None
    assert [p.id for p in result.plan.lab.params] == ["trajectory_time_s"]
    chapter = result.plan.lab.chapters[0]
    assert chapter.visible_controls == ["trajectory_time_s"]
    assert chapter.preset == {"trajectory_time_s": 2.0}


def test_feedback_output_columns_require_existing_code_owned_gate() -> None:
    proposed = lab(mode="reviewed_simulation", template="feedback_delay_lab@1")
    proposed["charts"][0].update(x="timeS", y=["feedbackMsdUm2", "yokedMsdUm2"])
    available = validate(proposal(lab_value=proposed), reviewed=True)
    assert available.simulation.supported
    assert "unknown_column" not in codes(available)
    assert available.plan.lab is not None and available.plan.lab.chapters[0].chart is not None
    unavailable = validate(proposal(lab_value=proposed), reviewed=False)
    assert not unavailable.simulation.supported
    assert unavailable.plan.lab is not None and unavailable.plan.lab.mode == "data_explorer"
    assert unavailable.plan.lab.chapters[0].chart is None


def test_unrenderable_labels_are_flagged_during_planning() -> None:
    result = validate(
        proposal(
            scenes=[
                scene(
                    template="concept_sketch@1",
                    params={
                        "title": "Synthetic concept",
                        "shot": "A test object.",
                        "elements": ["x" * 40],
                    },
                )
            ]
        )
    )
    assert result.blocking
    assert any(
        i.code == "render_layout" and "sketch_element_fit" in i.message for i in result.issues
    )


def callout(index: int) -> dict[str, Any]:
    return scene(
        id=f"s{index}",
        duration_s=15.0,
        template="stage_sequence@1",
        params={"stages": ["One", "Two"]},
    )


def test_more_than_two_same_templates_in_a_row_warns_once_per_run() -> None:
    scenes = [callout(i) for i in range(4)] + [
        scene(id="t", duration_s=30.0),
    ]
    result = validate(proposal(scenes=scenes), report=InstructionReport(target_seconds=90.0))
    repeated = [i for i in result.issues if i.code == "template_repetition"]
    assert [i.field_path for i in repeated] == ["scenes/2/template"]
    assert all(i.severity == "warning" for i in repeated) and not result.blocking


def test_two_in_a_row_and_one_text_scene_are_fine() -> None:
    scenes = [callout(0), callout(1), scene(id="t", duration_s=60.0)]
    result = validate(proposal(scenes=scenes))
    assert not {"template_repetition", "text_only_scene"} & codes(result)


def test_second_text_only_scene_warns() -> None:
    scenes = [
        scene(id="a", duration_s=45.0),
        scene(id="b", duration_s=45.0, template="flow_chain@1", params={"items": ["x", "y"]}),
    ]
    result = validate(proposal(scenes=scenes))
    warned = [i for i in result.issues if i.code == "text_only_scene"]
    assert [i.field_path for i in warned] == ["scenes/1/template"] and not result.blocking


def test_repeated_blender_shot_warns() -> None:
    from types import SimpleNamespace

    from menumotion_api.planner.rules import variety

    shot = {"object": "tube_motor", "action": "propulsion", "camera": "orbit"}
    found: list[tuple[str, str]] = []
    variety(
        [
            SimpleNamespace(template="hero_object_closeup@1", params=shot),
            SimpleNamespace(template="figure_callout@1", params={}),
            SimpleNamespace(template="hero_object_closeup@1", params={**shot, "camera": "static"}),
            SimpleNamespace(template="hero_object_closeup@1", params=dict(shot)),
        ],
        lambda code, path, message, **kw: found.append((code, path)),
    )
    assert found == [("blender_shot_repeated", "scenes/3/params")]
