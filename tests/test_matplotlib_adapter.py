"""Offline chart contracts and exact comparisons, with optional native rendering."""

import importlib
import json
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import pytest
from menumotion_agent.adapters.chart_check import (
    arrays_hash,
    compare_plotted,
    extract_artists,
    selected_series,
)
from menumotion_agent.adapters.harness import execute_chunk
from menumotion_agent.adapters.layout import chunk_frames, tier_settings
from menumotion_agent.adapters.matplotlib_adapter import (
    MATPLOTLIB_VERSION,
    MatplotlibAdapter,
    caption_for,
)
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sandbox import SANDBOX_IMAGES, get_adapter
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.render_jobs import resolve_inputs
from menumotion_api.results.npz import Array, write_result
from menumotion_pipeline.queue import JobConflict

from menumotion_specs.models import ArtifactRef, RenderSpec, Timing


def canonical(
    columns: dict[str, Array] | None = None, label: str | None = "recorded_data"
) -> bytes:
    columns = columns if columns is not None else {"x": [0.0, 1.0, 2.0], "y": [0.0, 2.0, 3.0]}
    metadata: dict[str, Any] = {
        "format": "menumotion-result-npz",
        "format_version": 1,
        "dataset_hash": digest(b"fixture"),
        "builder_version": "canonical-csv-v1",
        "row_count": len(next(iter(columns.values()))),
        "columns": {
            name: {
                "kind": "text" if values and isinstance(values[0], str) else "number",
                "unit": "1",
            }
            for name, values in columns.items()
        },
        "parameters": {},
        "reference_checks": [],
        "model_version": None,
        "seed": None,
    }
    if label is not None:
        metadata["evidence_label"] = label
    return write_result(metadata, columns)


def chart_spec(
    data: bytes | None = None,
    template: str = "line_reveal@1",
    quality: Literal["still", "preview", "final"] = "still",
) -> RenderSpec:
    tier = tier_settings(quality)
    params: dict[str, Any] = {"dataset_id": "fixture", "x": "x", "y": "y"}
    from menumotion_agent.adapters.priority_charts import TEMPLATES

    if template in TEMPLATES:
        params = json.loads(Path("adapters/matplotlib/examples/priority_charts.json").read_text())[
            template
        ]["params"]
    if template == "scatter_fit@1":
        params["fit"] = "saturating"
    return RenderSpec(
        adapter="matplotlib",
        adapter_version=MatplotlibAdapter().version,
        template=template,
        params=params,
        inputs=[ArtifactRef(name="results", sha256=digest(data or canonical()))],
        timing=Timing(fps=tier.fps, frames=tier.frames),
        quality=quality,
        resolution=list(tier.resolution),
        alpha=False,
        seed=42,
    )


def test_catalog_schema_and_chart_only() -> None:
    expected = {t.name: t for t in stub_catalog().templates if t.adapter == "matplotlib"}
    assert len(expected) == 14
    from menumotion_agent.adapters.field_templates import TEMPLATES as FIELDS

    for template in MatplotlibAdapter().catalog():
        assert template.params_schema == expected[template.name].params_schema
        if template.name in FIELDS:
            continue  # covered with real fixtures in tests/test_field_templates.py
        assert template.allowed_labels == ("recorded_data", "model_output")
        assert template.chart and template.data == "dataset"
        assert not MatplotlibAdapter().validate(chart_spec(template=template.name))
    assert isinstance(get_adapter("matplotlib"), MatplotlibAdapter)
    assert SANDBOX_IMAGES["matplotlib"] == "menumotion-matplotlib:local"


@pytest.mark.parametrize(
    "updates",
    [
        {"inputs": []},
        {"inputs": [ArtifactRef(name="other", sha256=digest(b"x"))]},
        {"template": "title_card@1"},
        {"adapter_version": "stale"},
        {"params": {"dataset_id": "fixture", "x": "x", "y": "y", "label": "recorded_data"}},
        {"params": {"dataset_id": "fixture", "x": "x", "y": "y", "reveal": "unknown"}},
        {"params": {"dataset_id": "fixture", "x": "x", "y": "y", "filter": {"x": True}}},
    ],
)
def test_reject_specs(updates: dict[str, Any]) -> None:
    assert MatplotlibAdapter().validate(chart_spec().model_copy(update=updates))


def test_inputs(tmp_path: Path) -> None:
    adapter = MatplotlibAdapter()
    data = canonical()
    spec = chart_spec(data)
    path = tmp_path / "results"
    path.write_bytes(data)
    assert adapter.read_inputs(spec, tmp_path)[1]["y"] == [0.0, 2.0, 3.0]
    for raw in (b"not an npz", b"PKbad"):
        path.write_bytes(raw)
        spec.inputs[0].sha256 = digest(raw)
        with pytest.raises(ValueError):
            adapter.read_inputs(spec, tmp_path)
    path.write_bytes(data)
    spec = chart_spec(data)
    spec.params["y"] = "unknown"
    with pytest.raises(ValueError, match="Unknown"):
        adapter.read_inputs(spec, tmp_path)
    spec = chart_spec(data)
    (tmp_path / "extra").touch()
    with pytest.raises(ValueError, match="Undeclared"):
        adapter.read_inputs(spec, tmp_path)
    (tmp_path / "extra").unlink()
    path.unlink()
    path.symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError):
        adapter.read_inputs(spec, tmp_path)


@pytest.mark.parametrize(
    "actual,passed",
    [
        ([(0.0, 0.0), (1.0, 2.0)], True),
        ([(0.0, 0.0), (1.0, 2.1)], False),
        ([(0.0, 0.0)], False),
        ([(0.0, 0.0), (1.0, 2.0), (2.0, 3.0)], False),
    ],
)
def test_exact_comparison(actual: list[tuple[float, float]], passed: bool) -> None:
    check = compare_plotted([actual], [[(0.0, 0.0), (1.0, 2.0)]])
    assert check.code == "plotted_values" and check.passed is passed


def test_artist_extraction_and_hash() -> None:
    class Line:
        def get_xdata(self) -> list[float]:
            return [0.0, 1.0]

        def get_ydata(self) -> list[float]:
            return [2.0, 3.0]

    class Scatter:
        def get_offsets(self) -> list[tuple[float, float]]:
            return [(0.0, 2.0), (1.0, 3.0)]

    assert extract_artists([Line()]) == extract_artists([Scatter()])
    assert arrays_hash(extract_artists([Line()])) == arrays_hash([[(0.0, 2.0), (1.0, 3.0)]])
    assert arrays_hash([[(0.0, 2.0)]]) != arrays_hash([[(0.0, 3.0)]])


def test_filter_group_sort_band_and_reveal() -> None:
    columns: dict[str, Array] = {
        "x": [2.0, 1.0, 0.0],
        "y": [4.0, 2.0, 0.0],
        "g": ["a", "a", "b"],
        "lo": [3.0, 1.0, -1.0],
        "hi": [5.0, 3.0, 1.0],
    }
    spec = chart_spec()
    spec.params.update(group_by="g", filter={"g": ["a"]}, band=["lo", "hi"])
    assert selected_series(columns, spec, 0) == [
        [(1.0, 2.0), (2.0, 4.0)],
        [(1.0, 1.0), (2.0, 3.0)],
        [(1.0, 3.0), (2.0, 5.0)],
    ]
    spec = chart_spec(quality="preview")
    assert selected_series(columns, spec, 0) == [[(0.0, 0.0)]]
    assert len(selected_series(columns, spec, 29)[0]) == 3


def test_labels_and_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    assert caption_for({}, {}) == "Data"
    assert caption_for({"evidence_label": "recorded_data"}, {}) == "Recorded data"
    assert caption_for({}, {"evidence_label": ["model_output"]}) == "Model output"
    with pytest.raises(ValueError):
        caption_for({}, {"evidence_label": ["illustration"]})
    original = MatplotlibAdapter().version
    monkeypatch.setattr("platform.python_version", lambda: "changed")
    assert MatplotlibAdapter().version == original
    assert original.startswith("matplotlib-" + MATPLOTLIB_VERSION + "+")
    read = Path.read_bytes
    monkeypatch.setattr(
        Path, "read_bytes", lambda p: read(p) + (b"changed" if p.name == "chart_check.py" else b"")
    )
    assert MatplotlibAdapter().version != original


def test_results_must_be_project_canonical() -> None:
    calls: list[Any] = []

    class Connection:
        row: dict[str, Any] | None = None

        def execute(self, sql: str, params: object) -> Any:
            calls.append((sql, params))
            return self

        def fetchone(self) -> Any:
            return self.row

    conn = Connection()
    project_id = uuid4()
    chunk = MatplotlibAdapter().plan(chart_spec())[0]
    with pytest.raises(JobConflict, match="canonical"):
        resolve_inputs(conn, project_id, chunk)
    assert "canonical_results" in calls[0][0] and "a.project_id=c.project_id" in calls[0][0]
    assert calls[0][1] == (project_id, chunk.spec.inputs[0].sha256)
    conn.row = {"object_key": "private/key", "mime": "application/x-npz", "size_bytes": 100}
    assert resolve_inputs(conn, project_id, chunk)[0]["name"] == "results"


def available() -> bool:
    try:
        importlib.import_module("matplotlib")
    except (ImportError, OSError):
        return False
    return True


@pytest.mark.skipif(not available(), reason="Matplotlib is installed only in its image")
@pytest.mark.parametrize("template", ["line_reveal@1", "scatter_fit@1"])
def test_native_still_and_changed_source(template: str, tmp_path: Path) -> None:
    inputs, out = tmp_path / "input", tmp_path / "out"
    inputs.mkdir()
    data = canonical()
    (inputs / "results").write_bytes(data)
    spec = chart_spec(data, template)
    adapter = MatplotlibAdapter()
    chunk = adapter.plan(spec)[0]
    result = execute_chunk(adapter, chunk, inputs, out)
    assert execute_chunk(adapter, chunk, inputs, out).files == result.files
    changed = canonical({"x": [0.0, 1.0, 2.0], "y": [0.0, 2.1, 3.0]})
    (inputs / "results").write_bytes(changed)
    spec.inputs[0].sha256 = digest(changed)
    assert any(c.code == "plotted_values" and not c.passed for c in adapter.verify(result, spec))
    assert json.loads(result.tool_versions["plotted_arrays"])


@pytest.mark.parametrize("changed_column", ["y", "lo", "hi"])
def test_verify_rereads_source_without_matplotlib(tmp_path: Path, changed_column: str) -> None:
    from menumotion_agent.adapters.sdk import OutputFile, RenderResult
    from menumotion_api.results.npz import read_result

    columns: dict[str, Array] = {
        "x": [0.0, 1.0, 2.0],
        "y": [0.0, 2.0, 3.0],
        "lo": [-1.0, 1.0, 2.0],
        "hi": [1.0, 3.0, 4.0],
    }
    raw = canonical(columns)
    spec = chart_spec(raw)
    spec.params["band"] = ["lo", "hi"]
    (tmp_path / "results").write_bytes(raw)
    _, columns = read_result(raw)
    encoded = json.dumps({"0": arrays_hash(selected_series(columns, spec, 0))}, sort_keys=True)
    result = RenderResult(
        files=[
            OutputFile(name="frame-0", path="frame-000000.png", sha256=digest(b"png"), size_bytes=3)
        ],
        logs_digest=digest(b""),
        tool_versions={
            "adapter": MatplotlibAdapter().version,
            "matplotlib": MATPLOTLIB_VERSION,
            "caption": "Recorded data",
            "source_sha256": digest(raw),
            "plotted_arrays": encoded,
            "plotted_arrays_sha256": digest(encoded.encode()),
        },
    )
    adapter = MatplotlibAdapter(tmp_path)
    assert all(c.passed for c in adapter.verify(result, spec))
    columns[changed_column] = [
        float(columns[changed_column][i]) + (0.125 if i == 1 else 0)
        for i in range(len(columns[changed_column]))
    ]
    changed = canonical(columns)
    (tmp_path / "results").write_bytes(changed)
    assert not next(c for c in adapter.verify(result, spec) if c.code == "plotted_values").passed
    spec.inputs[0].sha256 = digest(changed)
    result.tool_versions["source_sha256"] = digest(changed)
    assert not next(c for c in adapter.verify(result, spec) if c.code == "plotted_values").passed


@pytest.mark.parametrize("quality", ["still", "preview", "final"])
def test_tier_planning(quality: Literal["still", "preview", "final"]) -> None:
    spec = chart_spec(quality=quality)
    adapter = MatplotlibAdapter()
    chunks = adapter.plan(spec)
    assert chunks[0].start_frame == 0 and chunks[-1].end_frame == spec.timing.frames
    assert all(c.end_frame - c.start_frame <= chunk_frames(spec.resolution) for c in chunks)
    assert adapter.estimate(spec).frames == spec.timing.frames


def test_linear_fit_none_and_series_reveal() -> None:
    columns: dict[str, Array] = {"x": [2.0, 0.0, 1.0], "y": [5.0, 1.0, 3.0]}
    spec = chart_spec(template="scatter_fit@1")
    spec.params["fit"] = "linear"
    source, fit = selected_series(columns, spec, 0)
    assert source == [(0.0, 1.0), (1.0, 3.0), (2.0, 5.0)]
    assert fit[0] == (0.0, 1.0) and fit[-1] == (2.0, 5.0)
    assert all(y == 1.0 + 2.0 * x for x, y in fit)
    spec.params["fit"] = "none"
    assert selected_series(columns, spec, 0) == [source]
    spec = chart_spec(quality="preview")
    spec.params.update(group_by="g", reveal="by_series")
    columns["g"] = ["a", "a", "b"]
    assert selected_series(columns, spec, 0) == [[(0.0, 1.0), (2.0, 5.0)], []]
    assert selected_series(columns, spec, 29) == [[(0.0, 1.0), (2.0, 5.0)], [(1.0, 3.0)]]


def test_band_polygon_exact_values_and_changed_row() -> None:
    from types import SimpleNamespace

    class Band:
        def get_gid(self) -> str:
            return "menumotion-band"

        def get_paths(self) -> list[Any]:
            return [
                SimpleNamespace(vertices=[(0, 3), (0, 1), (1, 2), (1, 4), (1, 4), (0, 3), (0, 3)])
            ]

    columns: dict[str, Array] = {
        "x": [0.0, 1.0],
        "y": [2.0, 3.0],
        "lo": [1.0, 2.0],
        "hi": [3.0, 4.0],
    }
    spec = chart_spec()
    spec.params["band"] = ["lo", "hi"]
    actual = extract_artists([Band()])
    expected = selected_series(columns, spec, 0)[1:]
    assert compare_plotted(actual, expected).passed
    columns["hi"] = [3.0, 4.125]
    assert not compare_plotted(actual, selected_series(columns, spec, 0)[1:]).passed
    assert arrays_hash(actual) != arrays_hash(selected_series(columns, spec, 0)[1:])


def test_group_legend_bound_and_all_data_drawn() -> None:
    from unittest.mock import MagicMock

    from menumotion_agent.adapters.matplotlib_adapter import (
        LEGEND_LIMIT,
        chart_caption,
        draw_series,
    )

    count = LEGEND_LIMIT + 2
    columns: dict[str, Array] = {
        "x": [0.0] * count,
        "y": [1.0] * count,
        "g": [f"group-{i:02}" for i in range(count)],
    }
    spec = chart_spec()
    spec.params["group_by"] = "g"
    ax = MagicMock()
    legend = draw_series(ax, columns, spec, 0)
    assert legend is ax.legend.return_value
    assert ax.plot.call_count == count
    assert ax.legend.call_args.args[1] == columns["g"][:LEGEND_LIMIT]
    spec.params["band"] = ["y", "y"]
    draw_series(ax, columns, spec, 0)
    assert ax.fill_between.call_count == count
    assert all(call.kwargs["gid"] == "menumotion-band" for call in ax.fill_between.call_args_list)
    labels = [call.kwargs["label"] for call in ax.plot.call_args_list[:count]]
    assert labels[:LEGEND_LIMIT] == columns["g"][:LEGEND_LIMIT]
    assert labels[LEGEND_LIMIT:] == [None, None]
    assert f"{count} groups plotted" in chart_caption({}, columns, spec)
    assert f"first {LEGEND_LIMIT} in legend" in chart_caption({}, columns, spec)


@pytest.mark.skipif(not available(), reason="Matplotlib is installed only in its image")
@pytest.mark.parametrize("quality", ["still", "preview", "final"])
def test_native_grouped_bands(
    quality: Literal["still", "preview", "final"], tmp_path: Path
) -> None:
    from menumotion_agent.adapters.matplotlib_adapter import draw_series

    plt = importlib.import_module("matplotlib.pyplot")
    columns: dict[str, Array] = {
        "x": [0.0, 1.0] * 9,
        "y": [2.0, 3.0] * 9,
        "lo": [1.0, 2.0] * 9,
        "hi": [3.0, 4.0] * 9,
        "g": [f"group-{i}" for i in range(9) for _ in range(2)],
    }
    data = canonical(columns)
    spec = chart_spec(data, quality=quality)
    spec.params.update(group_by="g", band=["lo", "hi"], reveal="by_series")
    fig, ax = plt.subplots()
    try:
        legend = draw_series(ax, columns, spec, 0)
        assert [t.get_text() for t in legend.get_texts()] == [f"group-{i}" for i in range(9)]
        assert len(ax.collections) == 9
        assert extract_artists(
            [a for a in ax.get_children() if hasattr(a, "get_offsets") or hasattr(a, "get_xdata")]
        ) == selected_series(columns, spec, 0)
    finally:
        plt.close(fig)
    inputs = tmp_path / "input"
    inputs.mkdir()
    (inputs / "results").write_bytes(data)
    adapter = MatplotlibAdapter()
    result = execute_chunk(adapter, adapter.plan(spec)[0], inputs, tmp_path / "out")
    assert all(c.passed for c in result.checks)
