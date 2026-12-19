"""Offline Manim contracts and layout checks; rendering is explicitly optional."""

import base64
import importlib
import json
import struct
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from menumotion_agent.adapters.harness import execute_chunk
from menumotion_agent.adapters.layout import (
    MAX_EQUATION_LENGTH,
    chunk_frames,
    equation_checks,
    layout_checks,
    region_inside,
    text_fit,
    tier_settings,
)
from menumotion_agent.adapters.manim_adapter import (
    MANIM_VERSION,
    MAX_FIT_SCALE,
    REVEAL_FRACTION,
    ManimAdapter,
    fit_scale,
    png_matches,
    reveal_alpha,
)
from menumotion_agent.adapters.reference import ReferenceAdapter, digest
from menumotion_agent.adapters.sandbox import SANDBOX_IMAGES, get_adapter
from menumotion_agent.adapters.sdk import Adapter, OutputFile, RenderResult, catalog_entries
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.contracts import TemplateInfo
from menumotion_api.render_jobs import (
    reference_spec,
    resolve_inputs,
    validate_completion,
)
from menumotion_pipeline.queue import JobConflict

from menumotion_specs.models import ArtifactRef, RenderSpec, Timing

Quality = Literal["still", "preview", "final"]


def manim_spec(template: str = "title_card@1", quality: Quality = "still") -> RenderSpec:
    tier = tier_settings(quality)
    parameter_sets: dict[str, dict[str, Any]] = {
        "image_compare@1": json.loads(
            Path("adapters/manim/examples/image_compare.json").read_text()
        ),
        "cargo_transport@1": json.loads(
            Path("adapters/manim/examples/cargo_transport.json").read_text()
        ),
        "title_card@1": {"title": "A title", "subtitle": "A subtitle"},
        "mechanism_sequence@1": {
            "title": "Cargo transport",
            "mechanism": "transport",
            "stages": ["Capture", "Transport", "Release"],
        },
        "network_graph@1": {
            "title": "Relationship graph",
            "nodes": [{"id": "a", "label": "Input"}, {"id": "b", "label": "Output"}],
            "edges": [{"source": "a", "target": "b"}],
        },
        "concept_sketch@1": {
            "title": "Structure, propulsion and magnetic steering",
            "shot": "A tube motor moves through liquid.",
            "elements": ["Tube motor", "Bubbles"],
            "camera": "orbit",
        },
        "flow_chain@1": {"items": ["Input", "Model", "Output"]},
        "stage_sequence@1": {
            "title": "Bubble propulsion",
            "stages": ["Fluid enters", "Bubble forms", "Bubble migrates", "Bubble ejected"],
        },
        "native_microscopy@1": json.loads(
            Path("adapters/manim/examples/native_microscopy.json").read_text()
        ),
        "figure_callout@1": {
            "figure_id": str(uuid4()),
            "region": [0.1, 0.1, 0.4, 0.4],
            "callouts": ["Peak"],
        },
        "equation_build@1": {"equation_id": str(uuid4())},
        "equation_explain@1": json.loads(
            Path("adapters/manim/examples/equation_explain.json").read_text()
        ),
        "linear_model_explain@1": json.loads(
            Path("adapters/manim/examples/linear_model_explain.json").read_text()
        ),
        "pipeline_trace@1": json.loads(
            Path("adapters/manim/examples/pipeline_trace.json").read_text()
        ),
    }
    params = parameter_sets[template]
    if template == "native_microscopy@1":
        params = {**params, "source_artifact_id": str(uuid4())}
    name = {
        "figure_callout@1": "figure",
        "native_microscopy@1": "source",
        "equation_build@1": "equation",
        "equation_explain@1": "equation",
        "linear_model_explain@1": "equation",
    }.get(template)
    return RenderSpec(
        adapter="manim",
        adapter_version=ManimAdapter().version,
        template=template,
        params=params,
        inputs=(
            [ArtifactRef(name=n, sha256=digest(n.encode())) for n in ("figure", "comparison")]
            if template == "image_compare@1"
            else [ArtifactRef(name="source", sha256=params["source_sha256"], visibility="private")]
            if template == "native_microscopy@1"
            else []
            if name is None
            else [ArtifactRef(name=name, sha256=digest(b"x"))]
        ),
        timing=Timing(fps=tier.fps, frames=tier.frames),
        quality=quality,
        resolution=list(tier.resolution),
        alpha=False,
        seed=42,
    )


def test_catalog_matches_planner() -> None:
    adapter = ManimAdapter()
    assert isinstance(adapter, Adapter)
    expected = {t.name: t for t in stub_catalog().templates if t.adapter == "manim"}
    assert len(expected) == 14
    for entry in catalog_entries([adapter]):
        info = TemplateInfo.model_validate(entry)
        stub = expected[info.name]
        assert info.params_schema == stub.params_schema
        assert info.allowed_labels == stub.allowed_labels
        assert info.data == stub.data
        assert info.representative_frame.endswith(stub.representative_frame)
        assert info.status == "implemented"
        assert adapter.validate(manim_spec(info.name)) == []


def test_source_version_stable_and_runtime_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    version = ManimAdapter().version
    monkeypatch.setattr("platform.python_version", lambda: "different")
    assert get_adapter("manim").version == version
    assert version.startswith("manim-" + MANIM_VERSION + "+")
    assert len(version.rsplit("+", 1)[1]) == 64
    original = Path.read_bytes

    def changed(path: Path) -> bytes:
        return original(path) + (b"changed" if path.name == "layout.py" else b"")

    monkeypatch.setattr(Path, "read_bytes", changed)
    assert ManimAdapter().version != version


@pytest.mark.parametrize(
    "quality,resolution,fps,frames,font",
    [
        ("still", (960, 540), 30, 1, 24),
        ("storyboard", (640, 360), 5, 1, 16),
        ("preview", (640, 360), 30, 30, 16),
        ("final", (1920, 1080), 30, 60, 48),
    ],
)
def test_tiers(
    quality: Quality, resolution: tuple[int, int], fps: int, frames: int, font: int
) -> None:
    tier = tier_settings(quality)
    assert (tier.resolution, tier.fps, tier.frames, tier.min_font) == (
        resolution,
        fps,
        frames,
        font,
    )
    spec = manim_spec(quality=quality)
    chunks = ManimAdapter().plan(spec)
    assert chunks[0].start_frame == 0 and chunks[-1].end_frame == frames
    assert all(c.end_frame - c.start_frame <= chunk_frames(spec.resolution) for c in chunks)
    assert ManimAdapter().estimate(spec).frames == frames


@pytest.mark.parametrize(
    "updates",
    [
        {"adapter": "compositor"},
        {"adapter_version": "stale"},
        {"template": "unknown@1"},
        {"params": {}},
        {"params": {"title": "yes", "unknown": 1}},
        {"params": {"title": 1}},
        {"params": {"title": ""}},
        {"params": {"title": "x" * 121}},
        {"params": {"title": "x" * 70}},
        {"params": {"title": "ok", "subtitle": "x" * 160}},
        {"inputs": [ArtifactRef(name="figure", sha256=digest(b"x"))]},
        {"results_ref": ArtifactRef(name="results", sha256=digest(b"x"))},
        {"resolution": [640, 360]},
        {"timing": Timing(fps=30, frames=2)},
        {"timing": Timing(fps=15, frames=1)},
    ],
)
def test_invalid_specs(updates: dict[str, Any]) -> None:
    spec = manim_spec().model_copy(update=updates)
    assert ManimAdapter().validate(spec)
    with pytest.raises(ValueError):
        ManimAdapter().plan(spec)


@pytest.mark.parametrize("items", [["one"], ["x"] * 7, ["ok", "x" * 80], ["ok", ""], [1, 2]])
def test_flow_rejects_bad_layout(items: list[Any]) -> None:
    assert ManimAdapter().validate(
        manim_spec("flow_chain@1").model_copy(update={"params": {"items": items}})
    )


def test_layout_boundaries() -> None:
    assert text_fit("hello", 100, 30, 16, 16)
    assert not text_fit("hello", 100, 30, 15, 16)
    assert not text_fit("hello", 20, 30, 16, 16)
    assert not text_fit("a\nb\nc", 100, 30, 16, 16)
    assert region_inside([0, 0, 1, 1])
    regions: tuple[Any, ...] = (
        [0.8, 0, 0.3, 1],
        [0, 0, 0, 1],
        [0, -0.1, 1, 1],
        [True, 0, 1, 1],
        [float("nan"), 0, 1, 1],
    )
    for region in regions:
        assert not region_inside(region)
        spec = manim_spec("figure_callout@1")
        spec.params["region"] = region
        assert any(not c.passed for c in layout_checks(spec))
    assert equation_checks(r"E = mc^2 + \frac{a}{b}")[0].passed
    for value in (
        "",
        "x" * (MAX_EQUATION_LENGTH + 1),
        r"\input{/etc/passwd}",
        r"\write18{touch /tmp/pwned}",
        r"\csname input\endcsname",
        "^^41",
        "%foo",
    ):
        assert not equation_checks(value)[0].passed


def test_registry_allowlist() -> None:
    assert isinstance(get_adapter("compositor"), ReferenceAdapter)
    assert isinstance(get_adapter("manim"), ManimAdapter)
    assert SANDBOX_IMAGES == {
        "compositor": "menumotion-render:local",
        "manim": "menumotion-manim:local",
        "manim_code": "menumotion-manim:local",
        "matplotlib": "menumotion-matplotlib:local",
        "blender": "menumotion-blender:local",
        "blender_code": "menumotion-blender:local",
        "blender_asset": "menumotion-blender:local",
    }
    for name in ("reference", "os", "menumotion_agent.adapters.reference", "__import__"):
        with pytest.raises(ValueError):
            get_adapter(name)


def test_input_files_and_equations(tmp_path: Path) -> None:
    adapter = ManimAdapter()
    spec = manim_spec("equation_build@1")
    data = b"E=mc^2"
    spec.inputs[0].sha256 = digest(data)
    (tmp_path / "equation").write_bytes(data)
    assert adapter.read_inputs(spec, tmp_path) == {"equation": data}
    (tmp_path / "extra").write_text("x")
    with pytest.raises(ValueError, match="Undeclared"):
        adapter.read_inputs(spec, tmp_path)
    (tmp_path / "extra").unlink()
    for data in (b"bad digest", b"\xff", b"x" * (MAX_EQUATION_LENGTH + 1), b"\\input{file}"):
        (tmp_path / "equation").write_bytes(data)
        if data != b"bad digest":
            spec.inputs[0].sha256 = digest(data)
        with pytest.raises(ValueError):
            adapter.read_inputs(spec, tmp_path)
    (tmp_path / "equation").unlink()
    (tmp_path / "equation").symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError):
        adapter.read_inputs(spec, tmp_path)


def test_png_verification_and_completion(tmp_path: Path) -> None:
    spec = manim_spec()
    # Build a synthetic PNG for format checks without an imaging dependency.
    width, height = spec.resolution
    import zlib

    def block(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data))
        )

    png = (
        b"\x89PNG\r\n\x1a\n"
        + block(b"IHDR", struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + block(b"IDAT", zlib.compress((b"\0" + b"\xff\0\0" * width) * height))
        + block(b"IEND", b"")
    )
    assert png_matches(png, spec)
    assert not png_matches(png[:20], spec)
    result = RenderResult(
        files=[
            OutputFile(
                name="frame-0", path="frame-000000.png", sha256=digest(png), size_bytes=len(png)
            )
        ],
        tool_versions={"adapter": ManimAdapter().version, "manim": MANIM_VERSION},
        logs_digest=digest(b""),
    )
    result.checks = ManimAdapter().verify(result, spec)
    chunk = ManimAdapter().plan(spec)[0]
    envelope: dict[str, Any] = {
        "result": result.model_dump(mode="json"),
        "blobs": [{"sha256": digest(png), "data": base64.b64encode(png).decode()}],
    }
    assert validate_completion(json.dumps(envelope).encode(), chunk)[0] == result
    envelope["result"]["files"][0]["path"] = "frame-999999.png"
    with pytest.raises(JobConflict):
        validate_completion(json.dumps(envelope).encode(), chunk)
    adapter = ManimAdapter()
    adapter._output = tmp_path
    adapter._range = (0, 1)
    assert any(not c.passed for c in adapter.verify(result, spec))
    (tmp_path / "frame-000000.png").write_bytes(png)
    assert all(c.passed for c in adapter.verify(result, spec))
    (tmp_path / "frame-000000.png").write_bytes(b"corrupt")
    assert any(not c.passed for c in adapter.verify(result, spec))


def test_project_input_resolution() -> None:
    spec = manim_spec("equation_build@1")
    project_id = uuid4()
    calls: list[Any] = []

    class Connection:
        def execute(self, sql: str, params: object) -> Any:
            calls.append((sql, params))
            return self

        def fetchone(self) -> Any:
            return None

    with pytest.raises(JobConflict, match="missing"):
        resolve_inputs(Connection(), project_id, ManimAdapter().plan(spec)[0])
    assert calls[0][1] == (
        project_id,
        UUID(str(spec.params["equation_id"])),
        spec.inputs[0].sha256,
    )
    assert "classification='private'" in calls[0][0]


def manim_available() -> bool:
    try:
        importlib.import_module("manim")
    except (ImportError, OSError):
        return False
    return True


@pytest.mark.skipif(not manim_available(), reason="Manim is installed only in its render image")
@pytest.mark.parametrize(
    "template",
    [
        "title_card@1",
        "flow_chain@1",
        "figure_callout@1",
        "equation_build@1",
        "concept_sketch@1",
        "stage_sequence@1",
    ],
)
def test_real_manim_still(template: str, tmp_path: Path) -> None:
    adapter = ManimAdapter()
    spec = manim_spec(template)
    inputs, out = tmp_path / "input", tmp_path / "output"
    inputs.mkdir()
    out.mkdir()
    if spec.inputs:
        name = spec.inputs[0].name
        if name == "equation":
            data = b"E=mc^2"
        else:
            reference = ReferenceAdapter()
            result = execute_chunk(reference, reference.plan(reference_spec())[0], inputs, out)
            data = (out / result.files[0].path).read_bytes()
        (inputs / name).write_bytes(data)
        spec.inputs[0].sha256 = digest(data)
    chunk = adapter.plan(spec)[0]
    result = execute_chunk(adapter, chunk, inputs, out)
    again = execute_chunk(adapter, chunk, inputs, out)
    assert result.files == again.files
    assert all(c.passed for c in result.checks)


def test_figure_input_format_and_bindings(tmp_path: Path) -> None:
    adapter = ManimAdapter()
    spec = manim_spec("figure_callout@1")
    reference = ReferenceAdapter()
    result = execute_chunk(reference, reference.plan(reference_spec())[0], tmp_path, tmp_path)
    png = (tmp_path / result.files[0].path).read_bytes()
    (tmp_path / result.files[0].path).unlink()
    (tmp_path / "figure").write_bytes(png)
    spec.inputs[0].sha256 = digest(png)
    assert adapter.read_inputs(spec, tmp_path) == {"figure": png}
    for data in (b"not a PNG", png[:16] + struct.pack("!II", 100000, 100000) + png[24:]):
        (tmp_path / "figure").write_bytes(data)
        spec.inputs[0].sha256 = digest(data)
        with pytest.raises(ValueError):
            adapter.read_inputs(spec, tmp_path)
    for inputs in ([], [ArtifactRef(name="other", sha256=digest(png))], spec.inputs * 2):
        assert adapter.validate(spec.model_copy(update={"inputs": inputs}))


def test_realistic_titles_and_callouts_fit_after_wrapping() -> None:
    from menumotion_agent.adapters.layout import TEXT_SCALE, text_fit, wrap

    title = "How useful is delayed steering?"
    subtitle = "Synthetic model output, not experimental data"
    assert text_fit(title, 960 * 0.86, 540 * 0.35, 24 * TEXT_SCALE["title"], 24)
    assert not text_fit("x" * 120, 960 * 0.86, 540 * 0.35, 24 * TEXT_SCALE["title"], 24)
    assert text_fit(subtitle, 960 * 0.86, 540 * 0.25, 24, 24)
    assert text_fit("Zero-fuel clipping", 960 * 0.28, 540 * 0.15, 24, 24)
    lines = wrap(subtitle, 960 * 0.28, 24)
    assert lines is not None and all(len(line) <= 18 for line in lines)
    # An unbreakable word wider than the box, or too many lines, still fails.
    assert not text_fit("x" * 80, 960 * 0.28, 540 * 0.15, 24, 24)
    assert not text_fit(" ".join(["word"] * 40), 960 * 0.28, 540 * 0.15, 24, 24)
    # Flow items live in fixed-height boxes: one line only.
    assert not text_fit(subtitle + " " + subtitle, 960 * 0.7, 540 * 0.7 / 4, 24, 24, 1)
    still_spec = manim_spec("title_card@1", quality="still").model_copy(
        update={"params": {"title": title, "subtitle": subtitle}}
    )
    assert all(c.passed for c in layout_checks(still_spec))
    invalid_title_spec = manim_spec("title_card@1", quality="still").model_copy(
        update={"params": {"title": "x" * 120, "subtitle": subtitle}}
    )
    assert any(c.code == "title_fit" and not c.passed for c in layout_checks(invalid_title_spec))


@pytest.mark.parametrize("count", [1, 2, 3, 4])
@pytest.mark.parametrize("with_region", [False, True])
def test_callout_arrow_targets(count: int, with_region: bool, tmp_path: Path) -> None:
    from unittest.mock import MagicMock

    from menumotion_agent.adapters.layout import callout_edge_offsets

    offsets = callout_edge_offsets(count, 6)
    assert len(set(offsets)) == count
    assert offsets == sorted(offsets, reverse=True)
    assert all(-3 < value < 3 for value in offsets)
    m = MagicMock()
    m.config.frame_width = 16
    m.LEFT, m.RIGHT, m.UP, m.DOWN, m.UL = -1, 1, 1, -1, 0
    figure = m.ImageMobject.return_value
    figure.width, figure.height = 10, 6
    figure.get_right.return_value = 10
    figure.get_corner.return_value = 0
    m.Text.return_value.width = 1
    m.Rectangle.return_value.get_right.return_value = 99
    spec = manim_spec("figure_callout@1")
    spec.params["callouts"] = [f"Label {i}" for i in range(count)]
    if with_region:
        spec.params["region"] = [0.1, 0.1, 0.5, 0.5]
    else:
        spec.params.pop("region", None)
    ManimAdapter()._objects(m, spec, tmp_path, {})
    targets = [call.args[1] for call in m.Arrow.call_args_list]
    assert targets == ([99.0] * count if with_region else [10 + value for value in offsets])


@pytest.mark.parametrize("quality", ["still", "preview", "final"])
def test_concept_sketch_scientific_labels_fit_at_every_tier(quality: Quality) -> None:
    base = manim_spec("concept_sketch@1", quality)
    labels = [
        "H2O2 Concentration Curve",
        "Aggregated Polystyrene Beads",
        "Peak Speed Marker 275 um/s",
    ]
    spec = base.model_copy(update={"params": {**base.params, "elements": labels}})
    assert ManimAdapter().validate(spec) == []
    invalid = spec.model_copy(update={"params": {**spec.params, "elements": ["x" * 40]}})
    issues = ManimAdapter().validate(invalid)
    assert any(i.code == "sketch_element_fit" and "does not fit" in i.message for i in issues)


@pytest.mark.parametrize("count", [1, 2, 4, 7])
@pytest.mark.parametrize("duration", [2.0, 15.0, 30.0])
def test_every_group_is_fully_revealed_before_the_scene_ends(count: int, duration: float) -> None:
    hold = duration * REVEAL_FRACTION
    for index in range(count):
        assert reveal_alpha(index, count, 0.0, duration) == 0.0
        assert reveal_alpha(index, count, hold, duration) == 1.0
    # Entrances are ordered: an earlier group is never less visible than a later one.
    for step in range(int(duration * 15)):
        t = step / 15
        values = [reveal_alpha(i, count, t, duration) for i in range(count)]
        assert values == sorted(values, reverse=True)
        assert all(0.0 <= v <= 1.0 for v in values)


def test_fit_scale_grows_small_layouts_and_never_shrinks() -> None:
    assert fit_scale(7.2, 3.8) == MAX_FIT_SCALE
    assert fit_scale(12.0, 2.0) == pytest.approx(1.2)
    assert fit_scale(20.0, 10.0) == 1.0
    assert fit_scale(0.0, 1.0) == 1.0


def test_render_jobs_keep_a_pixel_budget_instead_of_a_fixed_frame_count() -> None:
    from menumotion_agent.adapters.layout import chunk_frames

    # 1080p keeps the original 4 frames per job; smaller frames get more, up to 32.
    assert chunk_frames((1920, 1080)) == 4
    assert chunk_frames((640, 360)) == 32
    assert chunk_frames([960, 540]) == 16
    assert chunk_frames((7680, 4320)) == 1


def test_generated_manim_preamble_and_failure_summary() -> None:
    """2026-11-27 owner run (s6): bare array(...) passed the checker but `from manim
    import *` does not export it, and the boxed traceback hid the NameError."""
    import ast

    from menumotion_agent.adapters.code_policy import CALLS
    from menumotion_agent.adapters.manim_code import (
        NUMPY_NAMES,
        PREAMBLE,
        PREAMBLE_LINES,
        failure_summary,
    )

    names = [n.strip() for n in NUMPY_NAMES.split(",")]
    assert all(n in CALLS for n in names)  # NumPy itself is checked in the image.
    preamble = PREAMBLE.format(seed=7)
    ast.parse(preamble)
    assert f"from numpy import {NUMPY_NAMES}" in preamble
    assert PREAMBLE_LINES == preamble.count("\n")

    stderr = (
        "╭──────── Traceback (most recent call last) ────────╮\n"
        f"│ /tmp/manim-code-x/scene.py:{24 + PREAMBLE_LINES} in construct      │\n"
        "│ ❱ 24 pts = [array([x, y, 0.0]) for x, y in zip(xs, ys)]         │\n"
        "╰───────────────────────────────────────────────────╯\n"
        "NameError: name 'array' is not defined\n"
    )
    summary = failure_summary(stderr)
    assert summary.startswith("NameError: name 'array' is not defined (generated code line 24) | ")
    assert "─" not in summary and "│" not in summary
    assert failure_summary("plain failure text") == "plain failure text"
