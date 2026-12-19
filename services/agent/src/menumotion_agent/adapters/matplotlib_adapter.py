"""Reviewed canonical-data charts; scientific dependencies are imported only to render."""

import hashlib
import importlib
import json
import math
import platform
import re
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

from menumotion_api.results.npz import MAX_BYTES, Array, read_result

from menumotion_agent.adapters.chart_check import (
    arrays_hash,
    compare_plotted,
    extract_artists,
    grouped_rows,
    selected_series,
)
from menumotion_agent.adapters.layout import chunk_frames, tier_settings
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Chunk, OutputFile, RenderResult, TemplateDef
from menumotion_specs.models import AdapterName, Check, Estimate, Issue, RenderSpec

MATPLOTLIB_VERSION = "3.11.2"
# Fixed Okabe–Ito palette; dash patterns distinguish additional groups.
PALETTE = ("#0072B2", "#E69F00", "#009E73", "#CC79A7", "#D55E00", "#56B4E9", "#000000", "#F0E442")
LEGEND_LIMIT = 12


def chart_caption(metadata: dict[str, Any], columns: dict[str, Array], spec: RenderSpec) -> str:
    caption = caption_for(metadata, columns)
    from menumotion_agent.adapters.priority_charts import TEMPLATES
    from menumotion_agent.adapters.priority_charts import caption as priority_caption

    if spec.template in TEMPLATES:
        return priority_caption(
            {
                **metadata,
                "evidence_label": "recorded_data"
                if caption == "Recorded data"
                else "model_output"
                if caption == "Model output"
                else None,
            },
            spec,
            columns,
        )
    count = len(grouped_rows(columns, spec))
    if "group_by" in spec.params and count > LEGEND_LIMIT:
        caption += f"\n{count} groups plotted, first {LEGEND_LIMIT} in legend"
    return caption


def draw_series(ax: Any, columns: dict[str, Array], spec: RenderSpec, frame: int) -> Any:
    """Draw all groups; polygon geometry is inspected by extract_artists."""
    expected = selected_series(columns, spec, frame)
    stride = 1 + (2 if "band" in spec.params else 0) + int(spec.params.get("fit", "none") != "none")
    handles, labels = [], []
    for index, (_, indices) in enumerate(grouped_rows(columns, spec)):
        points = expected[index * stride]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        colour = PALETTE[index % len(PALETTE)]
        label = (
            str(columns[str(spec.params["group_by"])][indices[0]])
            if "group_by" in spec.params and index < LEGEND_LIMIT
            else None
        )
        style = ("-", "--", "-.", ":")[(index // len(PALETTE)) % 4]
        if spec.template == "scatter_fit@1":
            handle = ax.scatter(xs, ys, s=16, color=colour, label=label)
        else:
            handle = ax.plot(xs, ys, linewidth=1.8, color=colour, linestyle=style, label=label)[0]
        if label is not None:
            handles.append(handle)
            labels.append(label)
        if "band" in spec.params:
            low, high = expected[index * stride + 1 : index * stride + 3]
            ax.fill_between(
                xs,
                [p[1] for p in low],
                [p[1] for p in high],
                color=colour,
                alpha=0.2,
                gid="menumotion-band",
            )
        if spec.params.get("fit", "none") != "none":
            fit = expected[(index + 1) * stride - 1]
            ax.plot([p[0] for p in fit], [p[1] for p in fit], color=colour, linewidth=1.8)
    if "group_by" in spec.params:
        legend = ax.legend(
            handles,
            labels,
            loc="upper left",
            bbox_to_anchor=(1.02, 1),
            borderaxespad=0,
            fontsize=9,
            title=str(spec.params["group_by"]),
        )
        for text in [legend.get_title(), *legend.get_texts()]:
            text.set_parse_math(False)
        return legend
    return None


def template_catalog() -> list[TemplateDef]:
    string = {"type": "string"}
    scalar = {"anyOf": [string, {"type": "number"}]}
    common = {
        "dataset_id": string,
        "x": string,
        "y": string,
        "band": {"type": "array", "items": string, "minItems": 2, "maxItems": 2},
    }
    definitions = [
        (
            "line_reveal@1",
            {
                **common,
                "group_by": string,
                "filter": {
                    "type": "object",
                    "additionalProperties": {
                        "anyOf": [string, {"type": "number"}, {"type": "array", "items": scalar}]
                    },
                },
                "reveal": {"enum": ["left_to_right", "by_series"]},
            },
            ["dataset_id", "x", "y"],
        ),
        (
            "scatter_fit@1",
            {**common, "fit": {"enum": ["none", "linear", "saturating"]}},
            ["dataset_id", "x", "y", "fit"],
        ),
    ]
    from menumotion_agent.adapters.priority_charts import templates

    return templates() + [
        TemplateDef.model_validate(
            {
                "name": name,
                "data": "dataset",
                "chart": True,
                "allowed_labels": ("recorded_data", "model_output"),
                "description": "Render selected canonical source rows as a deterministic chart.",
                "representative_time": 1.0,
                "representative_frame": "Fully drawn chart with all selected data.",
                "params_schema": {
                    "type": "object",
                    "properties": props,
                    "required": required,
                    "additionalProperties": False,
                },
            }
        )
        for name, props, required in definitions
    ]


def input_name(template: str) -> str:
    """Equation-simulation charts bind the cited equation; all others bind a dataset."""
    return "equation" if template == "ode_trace@1" else "results"


def accepts(value: object, schema: dict[str, Any]) -> bool:
    if "anyOf" in schema:
        return any(accepts(value, s) for s in schema["anyOf"])
    if "enum" in schema:
        return value in schema["enum"]
    kind = schema["type"]
    if kind == "null":
        return value is None
    if kind == "string":
        return isinstance(value, str) and schema.get("minLength", 0) <= len(value) <= schema.get(
            "maxLength", len(value)
        )
    if kind == "integer":
        return type(value) is int and schema.get("minimum", -math.inf) <= value <= schema.get(
            "maximum", math.inf
        )
    if kind == "number":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf)
        )
    if kind == "array":
        return (
            isinstance(value, list)
            and schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value))
            and all(accepts(v, schema["items"]) for v in value)
        )
    if kind == "object" and isinstance(value, dict):
        if "properties" not in schema:
            return all(accepts(v, schema["additionalProperties"]) for v in value.values())
        return set(schema["required"]) <= set(value) <= set(schema["properties"]) and all(
            accepts(v, schema["properties"][k]) for k, v in value.items()
        )
    return False


def png_matches(data: bytes, spec: RenderSpec) -> bool:
    return (
        len(data) >= 33
        and data[:8] == b"\x89PNG\r\n\x1a\n"
        and data[8:16] == b"\x00\x00\x00\rIHDR"
        and list(struct.unpack("!II", data[16:24])) == spec.resolution
        and data[24:29] == bytes((8, 6 if spec.alpha else 2, 0, 0, 0))
    )


def caption_for(metadata: dict[str, Any], columns: dict[str, Array]) -> str:
    label = metadata.get("evidence_label")
    if "evidence_label" in columns:
        labels = set(columns["evidence_label"])
        if len(labels) != 1:
            raise ValueError("Evidence label must be uniform")
        label = next(iter(labels))
    if label is None:
        return "Data"
    captions = {
        "recorded_data": "Recorded data",
        "model_output": "Model output",
    }
    if label not in captions:
        raise ValueError("Unsupported chart evidence label")
    return captions[label]


class MatplotlibAdapter:
    name: AdapterName = "matplotlib"

    def __init__(self, inputs: Path | None = None) -> None:
        self._inputs = inputs
        self._output: Path | None = None
        self._range: tuple[int, int] | None = None

    @property
    def version(self) -> str:
        directory = Path(__file__).parent
        paths = [
            directory / name
            for name in (
                "matplotlib_adapter.py",
                "chart_check.py",
                "priority_charts.py",
                "distribution_charts.py",
                "field_templates.py",
                "sdk.py",
                "harness.py",
                "layout.py",
                "reference.py",
            )
        ]
        # Include the canonical reader and deterministic fitter used by the adapter.
        for module in (
            "menumotion_api.results.npz",
            "menumotion_api.evidence.derived",
            "menumotion_api.planner.numeric_check",
        ):
            filename = importlib.import_module(module).__file__
            assert filename is not None
            paths.append(Path(filename))
        source = MATPLOTLIB_VERSION.encode() + b"".join(
            p.name.encode() + p.read_bytes() for p in paths
        )
        return "matplotlib-" + MATPLOTLIB_VERSION + "+" + hashlib.sha256(source).hexdigest()

    def catalog(self) -> list[TemplateDef]:
        return template_catalog()

    def validate(self, spec: RenderSpec) -> list[Issue]:
        template = next((t for t in self.catalog() if t.name == spec.template), None)
        tier = tier_settings(spec.quality)
        valid = (
            spec.adapter == self.name
            and spec.adapter_version == self.version
            and template is not None
            and spec.results_ref is None
            and spec.resolution == list(tier.resolution)
            and spec.timing.fps == tier.fps
            and 1 <= spec.timing.frames <= 1800
            and (spec.quality != "still" or spec.timing.frames == 1)
            and len(spec.inputs) == 1
            and spec.inputs[0].name == input_name(spec.template)
            and spec.inputs[0].visibility == "private"
        )
        if template is not None:
            valid = valid and accepts(spec.params, template.params_schema)
        from menumotion_agent.adapters.priority_charts import TEMPLATES, action_errors

        if valid and spec.template in TEMPLATES:
            try:
                if action_errors(spec):
                    valid = False
            except ValueError:
                valid = False
        return (
            []
            if valid
            else [
                Issue(
                    code="matplotlib_spec",
                    severity="error",
                    message="Unsupported chart specification or input binding",
                )
            ]
        )

    def read_inputs(
        self, spec: RenderSpec, inputs: Path
    ) -> tuple[dict[str, Any], dict[str, Array]]:
        if self.validate(spec):
            raise ValueError("Invalid Matplotlib specification")
        name = input_name(spec.template)
        if {p.name for p in inputs.iterdir()} - {"request.json"} != {name}:
            raise ValueError("Undeclared or missing input files")
        path = inputs / name
        if (
            path.is_symlink()
            or not path.is_file()
            or not 0 < path.stat().st_size <= MAX_BYTES + 65536
        ):
            raise ValueError("Input must be a bounded regular canonical NPZ")
        raw = path.read_bytes()
        if digest(raw) != spec.inputs[0].sha256:
            raise ValueError("Input digest differs")
        if name == "equation":
            # The cited equation binds the scene to its source; curves come from params.
            metadata: dict[str, Any] = {}
            columns: dict[str, Array] = {}
            from menumotion_agent.adapters.priority_charts import compile_grid as compile_source

            compile_source(columns, spec, metadata)
            selected_series(columns, spec, spec.timing.frames - 1)
            return metadata, columns
        metadata, columns = read_result(raw)
        from menumotion_agent.adapters.priority_charts import TEMPLATES, compile_grid

        if spec.template in TEMPLATES:
            compile_grid(columns, spec, metadata)
        selected_series(columns, spec, spec.timing.frames - 1)
        caption_for(metadata, columns)
        return metadata, columns

    def estimate(self, spec: RenderSpec) -> Estimate:
        return Estimate(
            seconds=5.0 + spec.timing.frames * 0.5,
            frames=spec.timing.frames,
            pool="cpu",
            cost_usd=0.0,
        )

    def plan(self, spec: RenderSpec) -> list[Chunk]:
        if self.validate(spec):
            raise ValueError("Invalid Matplotlib specification")
        return [
            Chunk(
                spec=spec,
                start_frame=i,
                end_frame=min(i + chunk_frames(spec.resolution), spec.timing.frames),
            )
            for i in range(0, spec.timing.frames, chunk_frames(spec.resolution))
        ]

    def render(
        self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
    ) -> RenderResult:
        if chunk.end_frame - chunk.start_frame > chunk_frames(chunk.spec.resolution):
            raise ValueError("Chart chunk exceeds frame limit")
        from menumotion_agent.adapters import field_templates, priority_charts

        spec = chunk.spec
        priority = spec.template in priority_charts.TEMPLATES
        metadata, columns = self.read_inputs(spec, inputs)
        mpl = importlib.import_module("matplotlib")
        if mpl.__version__ != MATPLOTLIB_VERSION:
            raise ValueError("Matplotlib runtime differs from pinned version")
        mpl.use("Agg", force=True)
        plt = importlib.import_module("matplotlib.pyplot")
        image_module = importlib.import_module("PIL.Image")
        caption = chart_caption(metadata, columns, spec)
        files: list[OutputFile] = []
        hashes: dict[str, str] = {}
        out.mkdir(parents=True, exist_ok=True)
        with mpl.rc_context(
            {
                "font.family": "DejaVu Sans",
                "svg.hashsalt": "menumotion",
                "text.usetex": False,
                "font.size": 11,
                "text.parse_math": not priority,
                "figure.dpi": 100,
                "savefig.dpi": 100,
                "axes.formatter.useoffset": False,
            }
        ):
            for frame in range(chunk.start_frame, chunk.end_frame):
                expected = selected_series(columns, spec, frame)
                fig, ax = plt.subplots(figsize=(spec.resolution[0] / 100, spec.resolution[1] / 100))
                try:
                    if priority:
                        scale = spec.resolution[0] / 640
                        fig.subplots_adjust(left=0.18, right=0.94, bottom=0.34, top=0.94)
                        if spec.template == "benchmark_compare@1":
                            fig.subplots_adjust(right=0.70)
                        if spec.template in field_templates.TEMPLATES:
                            # Legends sit outside the axes; colour bars need their own margin.
                            legend_templates = {
                                "trajectory_playback@1",
                                "ode_trace@1",
                                "volcano_plot@1",
                            }
                            fig.subplots_adjust(
                                left=0.14,
                                right=0.72
                                if spec.template in legend_templates
                                or spec.params.get("value_kind") == "categorical"
                                else 0.90,
                                # ODE and volcano captions have two lines.
                                bottom=0.34
                                if spec.template in {"ode_trace@1", "volcano_plot@1"}
                                else 0.24,
                            )
                        priority_charts.draw(ax, metadata, columns, spec, frame)
                        if spec.template in priority_charts.DISTRIBUTIONS:
                            # Reserve the caption, axis label and every tick-label line.
                            lines = max(
                                (t.get_text().count("\n") + 1 for t in ax.get_xticklabels()),
                                default=1,
                            )
                            fig.subplots_adjust(bottom=0.29 + 0.062 * lines)
                        legend = ax.get_legend()
                        fig.text(0.04, 0.02, caption, fontsize=12 * scale, parse_math=False)
                    else:
                        fig.subplots_adjust(left=0.15, right=0.95, bottom=0.24, top=0.92)
                        if "group_by" in spec.params:
                            fig.subplots_adjust(right=0.70)
                        legend = draw_series(ax, columns, spec, frame)
                        ax.set_xlabel(str(spec.params["x"]), parse_math=False)
                        ax.set_ylabel(str(spec.params["y"]), parse_math=False)
                        fig.text(0.15, 0.05, caption, fontsize=10, parse_math=False)
                    fig.canvas.draw()
                    # Inspect all data artists on the axes, so extra artists cannot
                    # escape verification by being omitted from a manually kept list.
                    artists = [
                        a
                        for a in ax.get_children()
                        if hasattr(a, "get_offsets") or hasattr(a, "get_xdata")
                    ]
                    measured = (
                        priority_charts.measure(ax, columns, spec, frame)
                        if priority
                        else extract_artists(artists)
                    )
                    check = compare_plotted(measured, expected)
                    if not check.passed:
                        raise ValueError("Artist values differ from source rows")
                    # Measure after rendering: labels must stay within the image.
                    renderer = fig.canvas.get_renderer()

                    # Tick label lists also hold ticks beyond the view limits; those are
                    # never drawn, so only ticks inside the visible interval are measured.
                    def drawn_ticks(axis: Any) -> list[Any]:
                        low, high = sorted(axis.get_view_interval())
                        return [
                            tick.label1
                            for tick in axis.get_major_ticks()
                            if low <= tick.get_loc() <= high and tick.label1.get_text()
                        ]

                    extra_text = (
                        [
                            text
                            for axis in fig.axes
                            for text in [
                                axis.xaxis.label,
                                axis.yaxis.label,
                                axis.yaxis.get_offset_text(),
                                *axis.texts,
                                *drawn_ticks(axis.xaxis),
                                *drawn_ticks(axis.yaxis),
                            ]
                        ]
                        if priority
                        else []
                    )
                    for text in [
                        *extra_text,
                        ax.xaxis.label,
                        ax.yaxis.label,
                        *fig.texts,
                        *([legend] if legend is not None else []),
                        *drawn_ticks(ax.xaxis),
                        *drawn_ticks(ax.yaxis),
                    ]:
                        bounds = text.get_window_extent(renderer)
                        if (
                            bounds.x0 < 0
                            or bounds.y0 < 0
                            or bounds.x1 > spec.resolution[0]
                            or bounds.y1 > spec.resolution[1]
                        ):
                            raise ValueError("Chart text exceeds frame bounds")
                    if priority:
                        for axis in (ax.xaxis, ax.yaxis):
                            boxes = [text.get_window_extent(renderer) for text in drawn_ticks(axis)]
                            if any(
                                a.overlaps(b) for i, a in enumerate(boxes) for b in boxes[i + 1 :]
                            ):
                                raise ValueError("Chart category/tick labels overlap")
                        captions = [text.get_window_extent(renderer) for text in fig.texts]
                        axis_text = [
                            text.get_window_extent(renderer)
                            for text in [ax.xaxis.label, *drawn_ticks(ax.xaxis)]
                            if text.get_text()
                        ]
                        if any(c.overlaps(a) for c in captions for a in axis_text):
                            raise ValueError("Chart caption overlaps axis labels")
                        annotations = [text.get_window_extent(renderer) for text in ax.texts]
                        ticks = [text.get_window_extent(renderer) for text in drawn_ticks(ax.xaxis)]
                        if any(a.overlaps(t) for a in annotations for t in ticks) or any(
                            a.overlaps(b)
                            for i, a in enumerate(annotations)
                            for b in annotations[i + 1 :]
                        ):
                            raise ValueError(
                                "Chart value annotations overlap each other or category labels"
                            )
                        if spec.template == "heatmap_reveal@1":
                            for text in ax.texts:
                                if (
                                    text.get_window_extent(renderer).width
                                    > ax.bbox.width
                                    / len(priority_charts.compile_grid(columns, spec).xs)
                                    * 0.9
                                ):
                                    raise ValueError("Heatmap value annotations exceed cell width")
                    hashes[str(frame)] = arrays_hash(measured)
                    name = f"frame-{frame:06}.png"
                    fig.savefig(out / name, metadata={"Software": None}, transparent=spec.alpha)
                    # Matplotlib PNGs are RGBA; the SDK requires RGB when alpha is false.
                    with image_module.open(out / name) as image:
                        image.convert("RGBA" if spec.alpha else "RGB").save(
                            out / name, compress_level=9
                        )
                    raw = (out / name).read_bytes()
                    files.append(
                        OutputFile(
                            name=f"frame-{frame}",
                            path=name,
                            sha256=digest(raw),
                            size_bytes=len(raw),
                        )
                    )
                finally:
                    plt.close(fig)
                on_progress((frame - chunk.start_frame + 1) / (chunk.end_frame - chunk.start_frame))
        self._inputs, self._output = inputs, out
        self._range = (chunk.start_frame, chunk.end_frame)
        encoded = json.dumps(hashes, sort_keys=True)
        return RenderResult(
            files=files,
            logs_digest=digest(b""),
            tool_versions={
                "adapter": self.version,
                "matplotlib": mpl.__version__,
                "python": platform.python_version(),
                "numpy": importlib.import_module("numpy").__version__,
                "pillow": importlib.import_module("PIL").__version__,
                "caption": caption,
                "source_sha256": spec.inputs[0].sha256,
                "plotted_arrays": encoded,
                "plotted_arrays_sha256": digest(encoded.encode()),
            },
        )

    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]:
        indices = [
            int(item.path[6:-4])
            for item in result.files
            if re.fullmatch(r"frame-[0-9]{6}\.png", item.path)
        ]
        valid = (
            not self.validate(spec)
            and 0 < len(indices) == len(result.files) <= chunk_frames(spec.resolution)
            and indices == list(range(indices[0], indices[0] + len(indices)))
            and indices[-1] < spec.timing.frames
            and result.tool_versions.get("adapter") == self.version
            and result.tool_versions.get("matplotlib") == MATPLOTLIB_VERSION
        )
        if self._range is not None:
            valid = valid and indices == list(range(*self._range))
        if self._output is not None:
            for item in result.files:
                path = self._output / item.path
                if Path(item.path).name != item.path or path.is_symlink() or not path.is_file():
                    valid = False
                    continue
                raw = path.read_bytes()
                valid = (
                    valid
                    and png_matches(raw, spec)
                    and digest(raw) == item.sha256
                    and len(raw) == item.size_bytes
                )
        plotted = False
        try:
            encoded = result.tool_versions["plotted_arrays"]
            hashes = json.loads(encoded)
            plotted = (
                set(hashes) == {str(i) for i in indices}
                and digest(encoded.encode()) == result.tool_versions["plotted_arrays_sha256"]
                and all(re.fullmatch(r"sha256:[0-9a-f]{64}", v) for v in hashes.values())
            )
            if self._inputs is not None:
                # Deliberately read the current source again; a changed row must fail,
                # even if a caller has updated the spec's input hash for a recheck.
                metadata, columns = self.read_inputs(spec, self._inputs)
                plotted = (
                    plotted
                    and result.tool_versions.get("source_sha256") == spec.inputs[0].sha256
                    and all(
                        hashes[str(i)] == arrays_hash(selected_series(columns, spec, i))
                        for i in indices
                    )
                    and chart_caption(metadata, columns, spec)
                    == result.tool_versions.get("caption")
                )
        except (ValueError, KeyError, TypeError, OSError, AttributeError):
            plotted = False
        return [
            Check(
                code="matplotlib_outputs",
                passed=bool(valid),
                message="Chart frame identity, count, dimensions and signatures checked",
            ),
            Check(
                code="plotted_values",
                passed=bool(plotted),
                message="Plotted array hashes compared with canonical source when mounted",
            ),
        ]
