"""Source-preserving categorical encodings, action timing and immutable prompt schemas."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.adapters.chart_check import selected_series
from menumotion_agent.adapters.matplotlib_adapter import MatplotlibAdapter
from menumotion_agent.adapters.priority_charts import (
    CATEGORICAL,
    action_errors,
    compile_grid,
    expected,
    parse,
)
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.prompt import catalog_prompt
from menumotion_api.planner.rules import _schema_errors
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import Array, read_result
from test_matplotlib_adapter import chart_spec
from test_planner_rules import proposal, scene, validate

from menumotion_specs.models import DatasetAnchor, DatasetEvidence, Timing

NARRATION = "The source values appear. Compare the selected category."


def example(template: str) -> dict[str, Any]:
    return dict(
        json.loads(Path("adapters/matplotlib/examples/priority_charts.json").read_text())[template]
    )


def source(template: str) -> tuple[dict[str, Any], dict[str, Array]]:
    value = example(template)
    dataset = DatasetEvidence(
        id="fixture",
        description="Synthetic category fixture",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "a" * 64, columns=list(value["rows"][0])),
        units=value["units"],
    )
    return read_result(build_result(dataset, value["rows"]))


@pytest.mark.parametrize("template", sorted(CATEGORICAL))
def test_closed_schema_and_timed_source_reveal(template: str) -> None:
    spec = chart_spec(template=template, quality="preview")
    metadata, columns = source(template)
    grid = compile_grid(columns, spec, metadata)
    assert action_errors(spec, NARRATION) == []
    assert (
        _schema_errors(
            spec.params,
            next(t for t in MatplotlibAdapter().catalog() if t.name == template).params_schema,
            "params",
        )
        == []
    )
    assert expected(columns, spec, 0)[0] == []
    assert expected(columns, spec, 12)[0]  # First category revealed at its true values.
    assert expected(columns, spec, 29)[0] == [(float(i), v) for i, v in sorted(grid.cells.items())]
    assert selected_series(columns, spec, 29) == expected(columns, spec, 29)
    assert compile_grid(columns, spec, metadata).limits == grid.limits
    assert MatplotlibAdapter().validate(spec) == []
    assert MatplotlibAdapter().validate(
        spec.model_copy(update={"timing": Timing(fps=15, frames=5)})
    )
    assert action_errors(spec, "Changed narration")


def test_source_values_are_not_averaged_and_zero_is_not_missing() -> None:
    spec = chart_spec(template="heatmap_reveal@1")
    metadata, columns = source(spec.template)
    trace = expected(columns, spec, 0)
    assert trace[0] == [(0.0, 0.0), (1.0, 4.0), (2.0, 3.0)]
    assert trace[1] == trace[2] == [(3.0, 1.0)]
    duplicate: dict[str, Any] = {
        name: list(values) + [values[0]] for name, values in columns.items()
    }
    with pytest.raises(ValueError, match="Duplicate"):
        compile_grid(duplicate, spec, metadata)
    bad = deepcopy(columns)
    bad["value"] = ["0", "", "4"]
    with pytest.raises(ValueError, match="finite numeric"):
        compile_grid(bad, spec, metadata)


def test_benchmark_missing_pairs_intervals_and_zero_baseline() -> None:
    spec = chart_spec(template="benchmark_compare@1")
    metadata, columns = source(spec.template)
    grid = compile_grid(columns, spec, metadata)
    assert grid.ys == ["Control", "New"]
    assert grid.limits[0] == 0.0 and grid.limits[1] > 6.0
    assert expected(columns, spec, 0) == [
        [(0.0, 2.0), (1.0, 3.0), (2.0, 4.0)],
        [(0.0, 1.0), (1.0, 2.0), (2.0, 3.0)],
        [(0.0, 3.0), (1.0, 4.0), (2.0, 6.0)],
        [(3.0, 1.0)],
    ]
    for change in ("bounds", "n", "units", "target", "duplicate"):
        data, meta, altered = deepcopy(columns), deepcopy(metadata), spec.model_copy(deep=True)
        if change == "bounds":
            data["low"] = [9.0, 2.0, 3.0]
        elif change == "n":
            data["n"] = [1.5, 5.0, 8.0]
        elif change == "units":
            meta["columns"]["high"]["unit"] = "seconds"
        elif change == "target":
            updated: dict[str, Any] = dict(altered.params)
            updated["actions"][1]["targets"] = ["absent"]
            altered.params = updated
        else:
            data["category"] = ["A", "A", "A"]
            data["condition"] = ["Control", "New", "Control"]
        with pytest.raises(ValueError):
            compile_grid(data, altered, meta)
    negative = chart_spec(template="bar_compare@1")
    m, c = source(negative.template)
    assert compile_grid(c, negative, m).limits[0] < -3
    negative.params.pop("uncertainty")
    c["value"] = [0.0, 0.0]
    assert compile_grid(c, negative, m).limits == (0.0, 1.0)


@pytest.mark.parametrize(
    "defect", ["kind", "overlap", "dependency", "duplicate", "extra", "hold", "anchor"]
)
def test_invalid_action_requests_block_draft_validation(defect: str) -> None:
    value = example("bar_compare@1")["params"]
    if defect == "kind":
        value["actions"][0]["kind"] = "invent_motion"
    elif defect == "overlap":
        value["actions"][1]["start"] = 0.3
    elif defect == "dependency":
        value["actions"][0]["after"] = ["compare"]
    elif defect == "duplicate":
        value["actions"][1]["id"] = "show"
    elif defect == "extra":
        value["render_code"] = "arbitrary code"
    elif defect == "hold":
        value["actions"][1]["end"] = 1.0
    else:
        value["actions"][1]["narration_anchor"] = "Not in the script"
    if defect != "anchor":
        with pytest.raises(ValueError):
            parse("bar_compare@1", value)
    checked = validate(
        proposal(scenes=[scene(template="bar_compare@1", params=value, narration=NARRATION)])
    )
    assert checked.blocking


def test_prompt_schema_factoring_preserves_every_constraint() -> None:
    catalog = stub_catalog()
    payload = catalog_prompt(catalog)

    def expand(value: Any) -> Any:
        if isinstance(value, dict):
            if "$ref" in value:
                return expand(payload["$defs"][value["$ref"].split("/")[-1]])
            return {key: expand(v) for key, v in value.items()}
        if isinstance(value, list):
            return [expand(v) for v in value]
        return value

    assert payload["$defs"]
    for item in payload["templates"]:
        original = catalog.get(item["name"])
        assert original and expand(item["params_schema"]) == original.params_schema
        if item["adapter"] == "matplotlib" and original.data == "dataset":
            # Omitted chart fields are restored by the stated matplotlib default.
            assert not {"chart", "data", "allowed_labels"} & set(item)
            assert original.chart
            assert list(original.allowed_labels) == ["recorded_data", "model_output"]
        elif item["adapter"] == "matplotlib":
            # Non-default fields (ode_trace: equation data, model_output only) stay explicit.
            assert item["data"] == original.data and item["allowed_labels"] == list(
                original.allowed_labels
            )


def test_source_checks_understand_categorical_axes_and_reject_duplicate_pairs() -> None:
    from menumotion_api.planner.source_checks import source_issues

    from menumotion_specs.models import EvidencePack, Narration, SceneSpec, Visual

    value = example("heatmap_reveal@1")
    dataset = DatasetEvidence(
        id="fixture",
        description="Synthetic matrix",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "a" * 64, columns=list(value["units"])),
        units=value["units"],
    )
    shot = SceneSpec(
        id="matrix",
        title="Matrix",
        evidence_label="recorded_data",
        narration=Narration(source="script", start=0, end=10, text=NARRATION),
        sources=[],
        visual=Visual(adapter="matplotlib", template="heatmap_reveal@1", params=value["params"]),
    )
    evidence = EvidencePack(items=[dataset])
    issues = source_issues([shot], evidence, lambda _: value["rows"])
    assert not any(
        i.code in {"source_missing_values", "source_conditions_mixed", "chart_source_contract"}
        for i in issues
    )
    issues = source_issues([shot], evidence, lambda _: value["rows"] + [value["rows"][0]])
    assert any(i.code == "chart_source_contract" and i.severity == "error" for i in issues)


def test_preflight_rejects_bad_source_before_production() -> None:
    import io
    from types import SimpleNamespace
    from uuid import uuid4

    from menumotion_agent.adapters.reference import digest
    from menumotion_api.previews import bind_visual_inputs
    from menumotion_api.revision_rules import checked_document
    from scripts.check_local_revisions import fixture_document

    from menumotion_specs.models import ArtifactRef, Narration, SceneSpec, SourceRef, Visual

    value = example("bar_compare@1")
    dataset = DatasetEvidence(
        id="fixture",
        description="Synthetic bars",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "b" * 64, columns=list(value["units"])),
        units=value["units"],
    )
    bad_rows = value["rows"] + [value["rows"][0]]
    raw = build_result(dataset, bad_rows)

    class Stream(io.BytesIO):
        def release_conn(self) -> None:
            pass

    class Connection:
        def execute(self, *args: Any) -> Any:
            return self

        def fetchone(self) -> Any:
            return {
                "object_key": "fixture",
                "size_bytes": len(raw),
                "dataset_hash": dataset.source.dataset_hash,
                "builder_version": "canonical-csv-v2",
            }

    store: Any = SimpleNamespace(
        settings=SimpleNamespace(s3_bucket="fixture"),
        store=SimpleNamespace(get_object=lambda *args: Stream(raw)),
    )
    shot = SceneSpec(
        id="bars",
        title="Bars",
        evidence_label="recorded_data",
        sources=[SourceRef(evidence_id=dataset.id, anchor=dataset.source)],
        narration=Narration(source="script", start=0, end=10, text=NARRATION),
        visual=Visual(
            adapter="matplotlib",
            template="bar_compare@1",
            params=value["params"],
            results_ref=ArtifactRef(name="result", sha256=digest(raw)),
        ),
    )
    document = checked_document(fixture_document(uuid4()))
    document.evidence.items.append(dataset)
    with pytest.raises(ValueError, match="Duplicate"):
        bind_visual_inputs(Connection(), store, uuid4(), shot, document)
    raw = build_result(dataset, value["rows"])
    assert shot.visual and shot.visual.results_ref
    shot.visual.results_ref.sha256 = digest(raw)
    assert bind_visual_inputs(Connection(), store, uuid4(), shot, document) == shot
    altered_dataset = dataset.model_copy(update={"units": {**dataset.units, "value": "seconds"}})
    document.evidence.items[-1] = altered_dataset
    with pytest.raises(ValueError, match="units, columns or evidence label"):
        bind_visual_inputs(Connection(), store, uuid4(), shot, document)
    document.evidence.items[-1] = dataset.model_copy(
        update={"source": dataset.source.model_copy(update={"dataset_hash": "sha256:" + "c" * 64})}
    )
    with pytest.raises(ValueError, match="frozen dataset or row filter"):
        bind_visual_inputs(Connection(), store, uuid4(), shot, document)
    from menumotion_specs.models import RowFilter

    document.evidence.items[-1] = dataset.model_copy(
        update={
            "source": dataset.source.model_copy(
                update={"row_filter": RowFilter(column="category", values=["A"])}
            )
        }
    )
    with pytest.raises(ValueError, match="frozen dataset or row filter"):
        bind_visual_inputs(Connection(), store, uuid4(), shot, document)
    document.evidence.items[-1] = dataset
    uncited = shot.model_copy(update={"sources": []})
    with pytest.raises(ValueError, match="cite"):
        bind_visual_inputs(Connection(), store, uuid4(), uncited, document)
