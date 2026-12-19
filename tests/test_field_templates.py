"""Phase D field templates: contracts, source fidelity, failure paths and the ODE benchmark."""

from __future__ import annotations

import json
import math
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.adapters import field_templates as ft
from menumotion_agent.adapters.matplotlib_adapter import MatplotlibAdapter, accepts
from menumotion_agent.adapters.priority_charts import (
    TEMPLATES,
    action_errors,
    column_roles,
    compile_grid,
)
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import Array, read_result, write_result

from menumotion_specs.models import DatasetAnchor, DatasetEvidence, RenderSpec, Timing

EXAMPLES = json.loads(Path("adapters/matplotlib/examples/field_templates.json").read_text())
BENCHMARK = json.loads(Path("docs/benchmarks/Phase_D_ODE_Trace_v1.json").read_text())


def spec(template: str, params: dict[str, Any], quality: str = "preview") -> RenderSpec:
    frames = 1 if quality == "still" else 60
    return RenderSpec(
        adapter="matplotlib",
        adapter_version="test",
        template=template,
        params=params,
        inputs=[],
        quality=quality,  # type: ignore[arg-type]
        resolution=[960, 540],
        timing=Timing(fps=30, frames=frames),
        alpha=False,
        seed=42,
    )


def source(
    template: str, rows: list[dict[str, Any]] | None = None, units: dict[str, str] | None = None
) -> tuple[dict[str, Any], dict[str, Array]]:
    example = EXAMPLES[template]
    rows = example["rows"] if rows is None else rows
    units = example["units"] if units is None else units
    dataset = DatasetEvidence(
        id="fixture",
        description="Synthetic Phase D fixture",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "b" * 64, columns=list(rows[0])),
        units=units,
    )
    metadata, columns = read_result(
        build_result(dataset, [{k: str(v) for k, v in row.items()} for row in rows])
    )
    metadata["synthetic_fixture"] = True
    return read_result(write_result(metadata, columns))


DATASET = sorted(ft.DATASET_TEMPLATES)


def test_templates_are_registered_with_closed_schemas() -> None:
    catalog = {t.name: t for t in MatplotlibAdapter().catalog()}
    for name in ft.TEMPLATES:
        assert name in TEMPLATES and name in catalog
        schema = catalog[name].params_schema
        assert schema["additionalProperties"] is False
        assert accepts(EXAMPLES[name]["params"], schema)
        assert not accepts({**EXAMPLES[name]["params"], "extra": 1}, schema)
    assert catalog[ft.ODE].data == "equation"
    assert catalog[ft.ODE].allowed_labels == ("model_output",)


@pytest.mark.parametrize("template", DATASET)
def test_fixture_compiles_and_reveals_progressively(template: str) -> None:
    params = EXAMPLES[template]["params"]
    metadata, columns = source(template)
    still = spec(template, params, "still")
    preview = spec(template, params)
    assert compile_grid(columns, still, metadata) is not None
    assert action_errors(preview, EXAMPLES[template]["narration"]) == []
    full = ft.expected(columns, still, 0)
    start = ft.expected(columns, preview, 0)
    end = ft.expected(columns, preview, 59)
    count = sum(len(series) for series in full)
    assert count > 0
    # Nothing (or only hidden markers) at the start; everything by the end of the reveal.
    assert end == full
    assert start != full
    categorical, numeric = column_roles(template, params)
    assert set(categorical + numeric) <= set(columns)


def test_synthetic_fixtures_are_captioned_as_such() -> None:
    for template in DATASET:
        metadata, columns = source(template)
        text = ft.caption(metadata, spec(template, EXAMPLES[template]["params"]), columns)
        assert text.startswith("Synthetic fixture"), template
    ode = ft.caption({}, spec(ft.ODE, EXAMPLES[ft.ODE]["params"]), {})
    assert "computed from the cited equations" in ode and "not measured" in ode


def test_emphasis_windows_select_declared_targets() -> None:
    for template in ft.TEMPLATES:
        params = EXAMPLES[template]["params"]
        preview = spec(template, params)
        assert ft.targets(preview, 10) == set()
        assert ft.targets(preview, 45) == set(params["actions"][1]["targets"])


def mutate(
    template: str, change: Any
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, str]]:
    example = deepcopy(EXAMPLES[template])
    change(example)
    return example["params"], example["rows"], example["units"]


FAILURES = [
    (ft.SCALAR, lambda e: e["rows"].append(dict(e["rows"][0])), "Duplicate grid"),
    (ft.SCALAR, lambda e: e["rows"].__setitem__(0, {**e["rows"][0], "x": 0.1}), "uniformly spaced"),
    (
        ft.SCALAR,
        lambda e: e["params"]["actions"][1].__setitem__("targets", ["elsewhere"]),
        "declared regions",
    ),
    (
        ft.TRAJECTORY,
        lambda e: e["params"].__setitem__("sampling_interval", 0.2),
        "declared interval",
    ),
    (ft.TRAJECTORY, lambda e: e["units"].__setitem__("y", "mm"), "share one unit"),
    (
        ft.MESH,
        lambda e: e["rows"][0].update({"x3": e["rows"][0]["x1"], "y3": e["rows"][0]["y1"]}),
        "Degenerate triangle",
    ),
    (ft.COMPARE, lambda e: e["rows"][0].__setitem__("mask", 0.5), "binary"),
    (ft.COMPARE, lambda e: e["rows"].pop(), "complete grid"),
    (ft.STRUCTURE, lambda e: [e["units"].__setitem__(k, "nm") for k in "xyz"], "ångströms"),
    (
        ft.STRUCTURE,
        lambda e: e["params"]["highlights"][0].update({"start": 21, "end": 22}),
        "present in the source",
    ),
]


@pytest.mark.parametrize(("template", "change", "message"), FAILURES)
def test_unfaithful_sources_are_rejected(template: str, change: Any, message: str) -> None:
    params, rows, units = mutate(template, change)
    with pytest.raises(ValueError, match=message):
        metadata, columns = source(template, rows, units)
        compile_grid(columns, spec(template, params, "still"), metadata)


def test_structure_gaps_are_not_bridged() -> None:
    metadata, columns = source(ft.STRUCTURE)
    backbone = ft.compile_source(
        columns, spec(ft.STRUCTURE, EXAMPLES[ft.STRUCTURE]["params"]), metadata
    )
    # Each chain has a numbering gap after residue 20, so each splits into two segments.
    assert [len(residues) for _, residues, _ in backbone.segments] == [20, 10, 20, 10]


def test_ode_contract_rejects_undeclared_names_and_divergence() -> None:
    params = deepcopy(EXAMPLES[ft.ODE]["params"])
    params["variables"][0]["rhs"][0]["params"] = ["missing"]
    with pytest.raises(ValueError, match="declared parameters"):
        ft.parse(ft.ODE, params)
    params = deepcopy(EXAMPLES[ft.ODE]["params"])
    params["variables"][1]["rhs"] = [{"factor": 5, "powers": {"y": 2}}]
    params["reset"] = None
    with pytest.raises(ValueError, match="diverged"):
        ft.simulate(ft.parse(ft.ODE, params))


def test_ode_reset_keeps_the_trace_below_threshold() -> None:
    plan = ft.parse(ft.ODE, EXAMPLES[ft.ODE]["params"])
    simulation = ft.simulate(plan)
    assert simulation.resets > 0
    assert max(simulation.states["x"]) <= 0.8 + 1e-9


def resets_per_oscillation(vth: float, eps: float) -> float:
    params = deepcopy(BENCHMARK["params"])
    for item in params["parameters"]:
        if item["name"] == "vth":
            item["value"] = vth
        if item["name"] == "eps":
            item["value"] = eps
    plan = ft.parse(ft.ODE, params)
    simulation = ft.simulate(plan)
    window = BENCHMARK["acceptance"]["steady_state_window"]
    start = plan.t_end * window[0]
    late = [t for t in simulation.reset_times if t >= start]
    period = 2 * math.pi / math.sqrt(-0.18 * -1.0)
    return float(len(late) / ((plan.t_end - start) / period))


def test_paper_014_benchmark_reproduces_one_reset_per_oscillation() -> None:
    """Theorem 1 prediction for vth inside (0.9156, 1.035); recorded, not a scientific claim."""
    acceptance = BENCHMARK["acceptance"]
    inside = resets_per_oscillation(1.0, 0.05)
    assert abs(inside - 1.0) <= acceptance["inside_interval_tolerance"]
    outside = resets_per_oscillation(0.85, 0.1)
    assert outside < 1.0 - acceptance["outside_interval_margin"]


def test_bound_columns_need_units_even_if_metadata_is_edited() -> None:
    metadata, columns = source(ft.SCALAR)
    metadata["columns"]["value"]["unit"] = ""
    with pytest.raises(ValueError, match="requires a unit"):
        compile_grid(columns, spec(ft.SCALAR, EXAMPLES[ft.SCALAR]["params"], "still"), metadata)


def test_adapter_validate_accepts_fixture_specs_and_input_bindings() -> None:
    from menumotion_agent.adapters.layout import tier_settings
    from menumotion_agent.adapters.reference import digest

    from menumotion_specs.models import ArtifactRef

    adapter = MatplotlibAdapter()
    tier = tier_settings("still")
    for template in ft.TEMPLATES:
        name = "equation" if template == ft.ODE else "results"
        good = RenderSpec(
            adapter="matplotlib",
            adapter_version=adapter.version,
            template=template,
            params=EXAMPLES[template]["params"],
            inputs=[ArtifactRef(name=name, sha256=digest(b"x"))],
            quality="still",
            resolution=list(tier.resolution),
            timing=Timing(fps=tier.fps, frames=1),
            alpha=False,
            seed=42,
        )
        assert adapter.validate(good) == [], template
        wrong = "results" if name == "equation" else "equation"
        bad = good.model_copy(update={"inputs": [ArtifactRef(name=wrong, sha256=digest(b"x"))]})
        assert adapter.validate(bad), template


def test_planner_offers_field_templates_only_when_data_fits() -> None:
    from menumotion_api.planner.catalog import stub_catalog
    from menumotion_api.planner.prompt import FIELD_TEMPLATES, offered_catalog

    from menumotion_specs.models import EquationEvidence, EvidencePack, PageAnchor

    def pack(*items: Any) -> Any:
        return EvidencePack.model_construct(items=list(items))

    def dataset(units: dict[str, str]) -> DatasetEvidence:
        return DatasetEvidence(
            id="d",
            description="data",
            evidence_label="recorded_data",
            source=DatasetAnchor(dataset_hash="sha256:" + "d" * 64, columns=list(units)),
            units=units,
        )

    def offered(*items: Any) -> set[str]:
        names = {t.name for t in offered_catalog(stub_catalog(), pack(*items), lab=False).templates}
        return names & set(FIELD_TEMPLATES)

    assert offered(dataset({"dose": "mg", "response": "1"})) == set()
    assert offered(dataset({"x": "mm", "y": "mm", "stress": "kPa"})) == {"scalar_field_map@1"}
    assert offered(dataset({"track": "1", "t": "s", "x": "m", "y": "m"})) >= {
        "trajectory_playback@1"
    }
    assert "structure_trace@1" in offered(
        dataset({"chain": "1", "residue": "1", "x": "Å", "y": "Å", "z": "Å"})
    )
    assert "volcano_plot@1" in offered(
        dataset({"gene": "1", "avg_log2FC": "log2", "p_val_adj": "1"})
    )
    assert "volcano_plot@1" not in offered(dataset({"gene": "1", "score": "1", "p_val_adj": "1"}))
    anchor = PageAnchor(artifact_hash="sha256:" + "e" * 64, page=1, quote="eq. (1)")
    assert offered(EquationEvidence(id="e", expression=r"\dot{v} = k h", source=anchor)) == {
        "ode_trace@1"
    }
    assert offered(EquationEvidence(id="e", expression="E = m c^2", source=anchor)) == set()


VARIANTS = [
    (template, name) for template, item in EXAMPLES.items() for name in item.get("variants", {})
]


def variant_source(
    template: str, name: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Array]]:
    item = EXAMPLES[template]["variants"][name]
    if template == ft.ODE:  # equation variants bind no dataset
        return item, {}, {}
    metadata, columns = source(template, item["rows"], item["units"])
    return item, metadata, columns


@pytest.mark.parametrize(("template", "name"), VARIANTS)
def test_variants_compile_and_reveal(template: str, name: str) -> None:
    item, metadata, columns = variant_source(template, name)
    still = spec(template, item["params"], "still")
    preview = spec(template, item["params"])
    assert compile_grid(columns, still, metadata or None) is not None
    assert action_errors(preview, item["narration"]) == []
    assert ft.expected(columns, preview, 59) == ft.expected(columns, still, 0)


def test_field_sequence_plays_complete_snapshots_in_time_order() -> None:
    item, metadata, columns = variant_source(ft.SCALAR, "sequence")
    preview = spec(ft.SCALAR, item["params"])
    shown = [ft.expected(columns, preview, frame)[1][0] for frame in (0, 20, 59)]
    assert [t for _, t in shown] == sorted(t for _, t in shown)
    assert shown[0][1] == 0.0 and shown[-1][1] == 2.5
    assert len(ft.expected(columns, preview, 0)[0]) == 14 * 10
    rows = [r for r in item["rows"] if not (r["t"] == 1.0 and r["x"] == 0.0 and r["y"] == 0.0)]
    with pytest.raises(ValueError, match="complete grid"):
        _, cols = (
            source(ft.SCALAR, rows, item["units"])[0],
            source(ft.SCALAR, rows, item["units"])[1],
        )
        compile_grid(cols, spec(ft.SCALAR, item["params"], "still"), metadata)


def test_categorical_map_uses_source_categories_only() -> None:
    item, metadata, columns = variant_source(ft.SCALAR, "categorical")
    field = compile_grid(columns, spec(ft.SCALAR, item["params"], "still"), metadata)
    assert field.categories == ("farmland", "forest", "grassland", "settlement")
    assert field.limits == (-0.5, 3.5)


def test_unmasked_compare_rejects_mask_emphasis() -> None:
    item = deepcopy(EXAMPLES[ft.COMPARE]["variants"]["unmasked"])
    metadata, columns = source(ft.COMPARE, item["rows"], item["units"])
    params = item["params"]
    params["actions"] = deepcopy(EXAMPLES[ft.COMPARE]["params"]["actions"])
    with pytest.raises(ValueError, match="only when a mask is bound"):
        compile_grid(columns, spec(ft.COMPARE, params, "still"), metadata)


def test_iterated_map_converges_to_its_fixed_point() -> None:
    item = EXAMPLES[ft.ODE]["variants"]["map"]
    simulation = ft.simulate(ft.parse(ft.ODE, item["params"]))
    assert simulation.times == [float(n) for n in range(31)]
    assert abs(simulation.states["x"][-1] - 2.0) < 1e-6
    bad = deepcopy(item["params"])
    bad["step"] = 0.5
    with pytest.raises(ValueError, match="step 1"):
        ft.parse(ft.ODE, bad)


def test_volcano_categories_floor_and_labels_follow_declared_thresholds() -> None:
    metadata, columns = source(ft.VOLCANO)
    params = EXAMPLES[ft.VOLCANO]["params"]
    still = spec(ft.VOLCANO, params, "still")
    volcano = compile_grid(columns, still, metadata)
    assert volcano.floored == 1
    for f, y, kind, _ in volcano.points:
        significant = y > -math.log10(0.05)
        if kind == "up":
            assert f > 1.0 and significant
        if kind == "down":
            assert f < -1.0 and significant
    trace = ft.expected(columns, still, 0)
    assert len(trace[4]) == 4  # top labels shown once every point is revealed
    assert ft.expected(columns, spec(ft.VOLCANO, params), 10)[4] == []
    bad_rows = deepcopy(EXAMPLES[ft.VOLCANO]["rows"])
    bad_rows[1]["p_adj"] = 1.5
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        m, c = source(ft.VOLCANO, bad_rows)
        compile_grid(c, still, m)
    text = ft.caption(metadata, still, columns)
    assert "1 p = 0 floored at 1e-10" in text and text.startswith("Synthetic fixture")


def test_stochastic_paths_are_seeded_and_match_the_exact_gbm_mean() -> None:
    bench = json.loads(Path("docs/benchmarks/Phase_D_GBM_015_v1.json").read_text())
    plan = ft.parse(ft.ODE, bench["params"])
    assert ft.simulate(plan).runs == ft.simulate(plan).runs
    assert len(ft.simulate(plan).runs) == 5
    ends = []
    for k in range(60):
        params = deepcopy(bench["params"])
        params.update({"seed": 1000 + 8 * k, "paths": 8, "step": 0.005})
        ends += [run["S"][-1] for run in ft.simulate(ft.parse(ft.ODE, params)).runs]
    mean = sum(ends) / len(ends)
    spread = math.sqrt(sum((e - mean) ** 2 for e in ends) / (len(ends) - 1))
    assert abs(mean - math.exp(0.5)) < 3 * spread / math.sqrt(len(ends))


def test_noise_requires_a_seed_and_the_stochastic_method() -> None:
    bench = json.loads(Path("docs/benchmarks/Phase_D_GBM_015_v1.json").read_text())
    unseeded = {**deepcopy(bench["params"]), "seed": None}
    with pytest.raises(ValueError, match="declared seed"):
        ft.parse(ft.ODE, unseeded)
    with pytest.raises(ValueError, match="euler_maruyama"):
        ft.parse(ft.ODE, {**deepcopy(bench["params"]), "method": "rk4"})
    text = ft.caption({}, spec(ft.ODE, bench["params"]), {})
    assert "seed 7" in text and "one seeded realisation" in text
