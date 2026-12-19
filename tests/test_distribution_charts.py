"""Histograms and box/violin plots: declared statistics computed from every source observation."""

import json
import math
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.adapters.chart_check import selected_series
from menumotion_agent.adapters.distribution_charts import (
    BOX_HALF,
    VIOLIN_HALF,
    compile_distribution,
    densities,
    expected,
    quantile,
)
from menumotion_agent.adapters.matplotlib_adapter import MatplotlibAdapter
from menumotion_agent.adapters.priority_charts import DISTRIBUTIONS, action_errors, caption
from menumotion_api.planner.rules import _schema_errors
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import Array, read_result
from test_matplotlib_adapter import chart_spec
from test_planner_rules import proposal, scene, validate

from menumotion_specs.models import DatasetAnchor, DatasetEvidence, RenderSpec

NARRATION = "The source values appear. Compare the selected category."


def example(template: str) -> dict[str, Any]:
    return dict(
        json.loads(Path("adapters/matplotlib/examples/priority_charts.json").read_text())[template]
    )


def source(
    template: str, rows: list[dict[str, str]] | None = None
) -> tuple[dict[str, Any], dict[str, Array]]:
    value = example(template)
    dataset = DatasetEvidence(
        id="fixture",
        description="Synthetic distribution fixture",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "a" * 64, columns=list(value["units"])),
        units=value["units"],
    )
    return read_result(build_result(dataset, rows or value["rows"]))


def with_params(spec: RenderSpec, **changes: Any) -> RenderSpec:
    params = deepcopy(dict(spec.params))
    params.update(changes)
    return spec.model_copy(update={"params": params})


def retarget(spec: RenderSpec, targets: list[str]) -> RenderSpec:
    params: dict[str, Any] = deepcopy(dict(spec.params))
    params["actions"][1]["targets"] = targets
    return spec.model_copy(update={"params": params})


@pytest.mark.parametrize("template", sorted(DISTRIBUTIONS))
def test_closed_schema_reveal_order_and_adapter_acceptance(template: str) -> None:
    spec = chart_spec(template=template, quality="preview")
    metadata, columns = source(template)
    data = compile_distribution(columns, spec, metadata)
    assert action_errors(spec, NARRATION) == []
    schema = next(t for t in MatplotlibAdapter().catalog() if t.name == template).params_schema
    assert _schema_errors(spec.params, schema, "params") == []
    assert MatplotlibAdapter().validate(spec) == []
    assert all(series == [] for series in expected(columns, spec, 0))
    final = expected(columns, spec, 29)
    assert selected_series(columns, spec, 29) == final
    if template == "histogram_reveal@1":
        assert final == [[(float(i), float(c)) for i, c in enumerate(data.counts)]]
        assert sum(data.counts) == len(columns["speed"])
    else:
        # Every observation is drawn at its exact source value.
        assert sorted(v for _, v in final[0]) == sorted(columns["speed"])
    assert expected(columns, spec, 12) != final  # Partial reveal at an intermediate beat.


def test_histogram_bins_are_left_closed_with_a_closed_last_bin() -> None:
    spec = with_params(
        chart_spec(template="histogram_reveal@1"),
        bins={"start": 0, "width": 1, "count": 3},
        actions=[{**example("histogram_reveal@1")["params"]["actions"][0]}],
    )
    rows = [{"speed": v} for v in ("0", "0.5", "1", "1", "2.999", "3")]
    metadata, columns = source("histogram_reveal@1", rows)
    data = compile_distribution(columns, spec, metadata)
    assert data.edges == [0.0, 1.0, 2.0, 3.0]
    assert data.counts == [2, 2, 2]  # 1 belongs to [1, 2); 3 closes the final bin.
    assert data.xs == ["0", "1", "2"]
    for outside in ("-0.001", "3.001"):
        _, bad = source("histogram_reveal@1", rows[:-1] + [{"speed": outside}])
        with pytest.raises(ValueError, match="never drop data"):
            compile_distribution(bad, spec, metadata)
    with pytest.raises(ValueError, match="5–5000"):
        compile_distribution(source("histogram_reveal@1", rows[:4])[1], spec, metadata)
    emphasized = retarget(chart_spec(template="histogram_reveal@1"), ["5.5"])
    metadata, columns = source("histogram_reveal@1")
    with pytest.raises(ValueError, match="left-edge"):
        compile_distribution(columns, emphasized, metadata)


def test_histogram_rejects_bins_that_lose_precision_or_are_not_increasing() -> None:
    base = chart_spec(template="histogram_reveal@1")
    for bins in ({"start": 0, "width": 0, "count": 3}, {"start": 0, "width": 1, "count": 31}):
        assert MatplotlibAdapter().validate(with_params(base, bins=bins))
    with pytest.raises(ValueError):
        action_errors(with_params(base, bins={"start": 0, "width": -1, "count": 3}))
    tiny = with_params(base, bins={"start": 1e15, "width": 1e-6, "count": 3})
    rows = [{"speed": "1e15"}] * 5
    metadata, columns = source("histogram_reveal@1", rows)
    with pytest.raises(ValueError):
        compile_distribution(columns, tiny, metadata)


def test_type_seven_quartiles_and_whisker_rules() -> None:
    assert [quantile([1.0, 2.0, 3.0, 4.0], p) for p in (0.25, 0.5, 0.75)] == [1.75, 2.5, 3.25]
    assert quantile([7.0], 0.75) == 7.0
    rows = [{"condition": "A", "speed": v} for v in ("1", "2", "3", "4", "5", "6", "7", "8", "30")]
    spec = retarget(chart_spec(template="distribution_compare@1"), ["A"])
    metadata, columns = source("distribution_compare@1", rows)
    tukey = compile_distribution(columns, spec, metadata).summaries[0]
    assert (tukey.q1, tukey.median, tukey.q3) == (3.0, 5.0, 7.0)
    assert tukey.whiskers == (1.0, 8.0)  # 30 lies beyond Q3 + 1.5 IQR = 13.
    assert tukey.outline == [(-BOX_HALF, 3.0), (BOX_HALF, 3.0), (BOX_HALF, 7.0), (-BOX_HALF, 7.0)]
    spread = with_params(spec, summary="box_min_max")
    assert compile_distribution(columns, spread, metadata).summaries[0].whiskers == (1.0, 30.0)
    # The outlier is still drawn as an observation, never dropped.
    final = expected(columns, spec, 0)
    assert 30.0 in [v for _, v in final[0]]


def test_violin_density_is_scott_kde_on_a_shared_width_scale() -> None:
    values = [1.0, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 6.0, 9.0]
    grid, ds = densities(values)
    mean = sum(values) / 10
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / 9)
    h = sd * 10 ** (-1 / 5)
    direct = sum(math.exp(-0.5 * ((grid[0] - v) / h) ** 2) for v in values) / (
        10 * h * math.sqrt(2 * math.pi)
    )
    assert grid[0] == 1.0 and grid[-1] == 9.0 and math.isclose(ds[0], direct)
    with pytest.raises(ValueError, match="constant group"):
        densities([2.0] * 10)
    spec = with_params(chart_spec(template="distribution_compare@1"), summary="violin_scott")
    metadata, columns = source("distribution_compare@1")
    data = compile_distribution(columns, spec, metadata)
    widths = [max(x for x, _ in s.outline) - g for g, s in enumerate(data.summaries)]
    assert math.isclose(max(widths), VIOLIN_HALF) and all(w <= VIOLIN_HALF for w in widths)
    for g, s in enumerate(data.summaries):
        left, right = s.outline[: len(s.outline) // 2], s.outline[len(s.outline) // 2 :]
        assert all(
            math.isclose(g - lx, rx - g) and ly == ry
            for (lx, ly), (rx, ry) in zip(left, reversed(right), strict=True)
        )
    assert "Smoothed estimate" in caption(metadata, spec, columns)


def test_group_minimums_limits_and_declared_captions() -> None:
    spec = retarget(chart_spec(template="distribution_compare@1"), ["A"])
    metadata, columns = source("distribution_compare@1")
    few = [{"condition": "A", "speed": str(v)} for v in range(9)] + [
        {"condition": "B", "speed": str(v)} for v in range(4)
    ]
    with pytest.raises(ValueError, match="at least 5"):
        compile_distribution(source(spec.template, few)[1], spec, metadata)
    violin = with_params(spec, summary="violin_scott")
    with pytest.raises(ValueError, match="at least 10"):
        compile_distribution(source(spec.template, few[:9])[1], violin, metadata)
    many = [{"condition": str(i), "speed": str(j)} for i in range(7) for j in range(5)]
    with pytest.raises(ValueError, match="6 groups"):
        compile_distribution(source(spec.template, many)[1], spec, metadata)
    no_unit = deepcopy(metadata)
    no_unit["columns"]["speed"]["unit"] = ""
    with pytest.raises(ValueError, match="unit"):
        compile_distribution(columns, chart_spec(template=spec.template), no_unit)
    tukey = caption(metadata, chart_spec(template=spec.template), columns)
    assert "type 7" in tukey and "1.5×IQR" in tukey and "not data" in tukey
    histogram = chart_spec(template="histogram_reveal@1")
    hm, hc = source(histogram.template)
    assert "no density scaling" in caption(hm, histogram, hc)


def test_invalid_distribution_plans_block_draft_validation() -> None:
    value = example("distribution_compare@1")["params"]
    value["summary"] = "mean_sd"
    checked = validate(
        proposal(
            scenes=[scene(template="distribution_compare@1", params=value, narration=NARRATION)]
        )
    )
    assert checked.blocking
    histogram = example("histogram_reveal@1")["params"]
    histogram["bins"]["count"] = 1
    checked = validate(
        proposal(
            scenes=[scene(template="histogram_reveal@1", params=histogram, narration=NARRATION)]
        )
    )
    assert checked.blocking


def test_source_review_reports_values_outside_declared_bins() -> None:
    from menumotion_api.planner.source_checks import source_issues

    from menumotion_specs.models import EvidencePack, Narration, SceneSpec, Visual

    value = example("histogram_reveal@1")
    dataset = DatasetEvidence(
        id="fixture",
        description="Synthetic observations",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "a" * 64, columns=list(value["units"])),
        units=value["units"],
    )
    shot = SceneSpec(
        id="histogram",
        title="Histogram",
        evidence_label="recorded_data",
        narration=Narration(source="script", start=0, end=10, text=NARRATION),
        sources=[],
        visual=Visual(adapter="matplotlib", template="histogram_reveal@1", params=value["params"]),
    )
    evidence = EvidencePack(items=[dataset])
    issues = source_issues([shot], evidence, lambda _: value["rows"])
    assert not any(i.code == "chart_source_contract" for i in issues)
    issues = source_issues([shot], evidence, lambda _: value["rows"] + [{"speed": "42"}])
    assert any(i.code == "chart_source_contract" and i.severity == "error" for i in issues)
