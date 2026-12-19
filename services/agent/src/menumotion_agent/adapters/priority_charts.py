"""Bounded categorical charts with source values and executable reveal/emphasis windows."""

import importlib
import math
import textwrap
from dataclasses import dataclass
from functools import partial
from typing import Annotated, Any, Literal, Self

from menumotion_api.results.npz import Array
from pydantic import Field, model_validator

from menumotion_agent.adapters import field_templates
from menumotion_agent.adapters.field_templates import TEMPLATES as FIELDS
from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.models import Contract, RenderSpec

CATEGORICAL = {"bar_compare@1", "benchmark_compare@1", "heatmap_reveal@1"}
# Implemented in distribution_charts; listed here so every chart entry point dispatches.
DISTRIBUTIONS = {"histogram_reveal@1", "distribution_compare@1"}
# Phase D field/trajectory/mesh/structure/ODE templates live in field_templates.
TEMPLATES = CATEGORICAL | DISTRIBUTIONS | FIELDS
Name = Annotated[str, Field(min_length=1, max_length=128)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Series = list[list[tuple[float, float]]]


class ChartAction(Contract):
    id: Annotated[str, Field(min_length=1, max_length=40)]
    kind: Literal["reveal", "emphasize"]
    start: Fraction
    end: Fraction
    after: list[Name] = Field(max_length=1)
    targets: list[Annotated[str, Field(min_length=1, max_length=24)]] = Field(max_length=6)
    narration_anchor: Annotated[str, Field(min_length=1, max_length=160)]


class Uncertainty(Contract):
    low: Name
    high: Name
    definition: Annotated[str, Field(min_length=1, max_length=40)]
    n: Name
    replicate_unit: Annotated[str, Field(min_length=1, max_length=24)]


class ActionPlan(Contract):
    version: Literal["chart-actions-v1"]
    dataset_id: Name
    actions: list[ChartAction] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        first = self.actions[0]
        if first.kind != "reveal" or first.targets or first.after:
            raise ValueError("First action must reveal all source categories without dependencies")
        ids = [a.id for a in self.actions]
        anchors = [a.narration_anchor for a in self.actions]
        if len(set(ids)) != len(ids) or len(set(anchors)) != len(anchors):
            raise ValueError("Action IDs and narration anchors must be distinct")
        previous = 0.05
        for index, action in enumerate(self.actions):
            if action.start < previous or action.end - action.start < 0.05 or action.end > 0.95:
                raise ValueError(
                    "Ordered action windows require positive duration and reading holds"
                )
            if index and (
                action.kind != "emphasize"
                or not action.targets
                or action.after != [first.id]
                or len(set(action.targets)) != len(action.targets)
            ):
                raise ValueError("Emphasis needs unique category targets and depends on the reveal")
            previous = action.end
        return self


class ChartParams(ActionPlan):
    x: Name
    y: Name


class BarParams(ChartParams):
    uncertainty: Uncertainty | None = None


class BenchmarkParams(BarParams):
    group_by: Name


class HeatmapParams(ChartParams):
    value: Name


def parse(template: str, params: object) -> Any:
    if template in FIELDS:
        return field_templates.parse(template, params)
    if template in DISTRIBUTIONS:
        from menumotion_agent.adapters import distribution_charts

        return distribution_charts.parse(template, params)
    models: dict[str, type[ChartParams]] = {
        "bar_compare@1": BarParams,
        "benchmark_compare@1": BenchmarkParams,
        "heatmap_reveal@1": HeatmapParams,
    }
    return models[template].model_validate(params)


def schema(model: type[ActionPlan]) -> dict[str, Any]:
    root = model.model_json_schema()
    definitions = root.pop("$defs", {})

    def expand(value: Any) -> Any:
        if isinstance(value, list):
            return [expand(v) for v in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            return expand(definitions[value["$ref"].split("/")[-1]])
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key in {"title", "default"}:
                continue
            if key == "properties":
                result[key] = {name: expand(child) for name, child in item.items()}
            elif key == "const":
                result["enum"] = [item]
            else:
                result[key] = expand(item)
        return result

    return dict(expand(root))


def templates() -> list[TemplateDef]:
    from menumotion_agent.adapters import distribution_charts

    builtin = [
        TemplateDef(
            name=name,
            data="dataset",
            chart=True,
            allowed_labels=("recorded_data", "model_output"),
            params_schema=schema(model),
            representative_time=1.0,
            representative_frame="All source values visible on fixed axes and colour limits.",
            description=description,
        )
        for name, model, description in (
            (
                "bar_compare@1",
                BarParams,
                "Reveal source values, then emphasize categories. Zero baseline; "
                "no aggregation. Source intervals require definition, n and replicate unit.",
            ),
            (
                "benchmark_compare@1",
                BenchmarkParams,
                "Grouped source benchmark values on one scale with named conditions. No ranking "
                "or aggregation. Missing combinations marked; timed reveal and category emphasis.",
            ),
            (
                "heatmap_reveal@1",
                HeatmapParams,
                "Long-form x/y categories and numeric values; fixed sequential colour scale. "
                "Missing pairs marked ×, duplicates rejected. Reveal and emphasize columns.",
            ),
        )
    ]
    return field_templates.templates() + distribution_charts.templates() + builtin


def action_errors(spec: RenderSpec, narration: str | None = None) -> list[str]:
    plan = parse(spec.template, spec.params)
    errors = []
    if spec.quality != "still":
        n = spec.timing.frames - 1
        if (
            any((a.end - a.start) * n < 2 for a in plan.actions)
            or plan.actions[0].start * n < 1
            or (1 - plan.actions[-1].end) * n < 1
        ):
            errors.append("Action windows need two frame intervals and visible initial/final holds")
    if narration is not None:
        previous = -1
        for action in plan.actions:
            position = narration.find(action.narration_anchor)
            if narration.count(action.narration_anchor) != 1 or position <= previous:
                errors.append("Chart actions need exact, unique narration quotes in action order")
            previous = position
    return errors


def column_roles(template: str, params: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Categorical and numeric bindings, shared with planner/source review."""
    if template in FIELDS:
        return field_templates.column_roles(template, params)
    if template in DISTRIBUTIONS:
        from menumotion_agent.adapters import distribution_charts

        return distribution_charts.column_roles(template, params)
    plan = parse(template, params)
    assert isinstance(plan, ChartParams)
    if isinstance(plan, HeatmapParams):
        return [plan.x, plan.y], [plan.value]
    categories = [plan.x] + ([plan.group_by] if isinstance(plan, BenchmarkParams) else [])
    numeric = [plan.y]
    if isinstance(plan, BarParams) and plan.uncertainty:
        u = plan.uncertainty
        numeric.extend([u.low, u.high, u.n])
    return categories, numeric


def category_labels(columns: dict[str, Array], name: str) -> list[str]:
    result = [format(v, ".12g") if isinstance(v, float) else v for v in columns[name]]
    if any(
        not v.strip() or v != " ".join(v.split()) or len(v) > 24 or not v.isprintable()
        for v in result
    ):
        raise ValueError("Category labels need 1–24 printable characters")
    # Numeric labels must not merge distinct source values through formatting.
    if len(set(result)) != len(set(columns[name])):
        raise ValueError("Category labels lose source precision")
    return result


@dataclass(frozen=True)
class Grid:
    xs: list[str]
    ys: list[str]
    cells: dict[int, float]
    intervals: dict[int, tuple[float, float, int]]
    limits: tuple[float, float]


def compile_grid(
    columns: dict[str, Array], spec: RenderSpec, metadata: dict[str, Any] | None = None
) -> Any:
    """Validated source layout: a categorical Grid or a distribution summary."""
    if spec.template in FIELDS:
        return field_templates.compile_source(columns, spec, metadata)
    if spec.template in DISTRIBUTIONS:
        from menumotion_agent.adapters import distribution_charts

        return distribution_charts.compile_distribution(columns, spec, metadata)
    plan = parse(spec.template, spec.params)
    assert isinstance(plan, ChartParams)
    categorical, numeric = column_roles(spec.template, dict(spec.params))
    names = categorical + numeric
    if len(set(names)) != len(names):
        raise ValueError("Chart roles require distinct source columns")
    if any(name not in columns for name in names):
        raise ValueError("Unknown chart source column")
    counts = {len(columns[name]) for name in names}
    if len(counts) != 1 or not 1 <= next(iter(counts)) <= 36:
        raise ValueError("Use 1–36 source rows; duplicates are not aggregated")
    if any(
        any(type(v) is not float or not math.isfinite(v) for v in columns[name]) for name in numeric
    ):
        raise ValueError("Values/intervals/sample sizes require finite numeric source columns")

    labels = partial(category_labels, columns)
    x_values = labels(plan.x)
    y_values = (
        labels(plan.y)
        if isinstance(plan, HeatmapParams)
        else (labels(plan.group_by) if isinstance(plan, BenchmarkParams) else [""] * len(x_values))
    )
    xs, ys = list(dict.fromkeys(x_values)), list(dict.fromkeys(y_values))
    if len(xs) > 6 or len(ys) > (6 if isinstance(plan, HeatmapParams) else 4):
        raise ValueError(
            "Readable chart limit: 6 categories; 4 benchmark conditions or 6 heatmap rows"
        )
    if any(target not in xs for action in plan.actions for target in action.targets):
        raise ValueError("Emphasis targets must name existing x categories")
    value_name = plan.value if isinstance(plan, HeatmapParams) else plan.y
    cells, intervals = {}, {}
    for row, (x, y) in enumerate(zip(x_values, y_values, strict=True)):
        slot = (
            ys.index(y) * len(xs) + xs.index(x)
            if isinstance(plan, HeatmapParams)
            else xs.index(x) * len(ys) + ys.index(y)
        )
        if slot in cells:
            raise ValueError(
                "Duplicate category/condition pair; supply a reviewed summary, "
                "not implicit averaging"
            )
        value = float(columns[value_name][row])
        cells[slot] = value
        if isinstance(plan, BarParams) and plan.uncertainty:
            u = plan.uncertainty
            low, high, n = (float(columns[name][row]) for name in (u.low, u.high, u.n))
            if not low <= value <= high or not 1 <= n <= 9007199254740991 or not n.is_integer():
                raise ValueError(
                    "Intervals must enclose the value; sample size must be a positive integer"
                )
            intervals[slot] = (low, high, int(n))
    values = list(cells.values()) + [v for lo, hi, _ in intervals.values() for v in (lo, hi)]
    low, high = min(values), max(values)
    if not isinstance(plan, HeatmapParams):
        low, high = min(0.0, low), max(0.0, high)
    margin = (high - low) * 0.20 or max(1.0, abs(low) * 0.1)
    limits = (
        low - margin if low < 0 or isinstance(plan, HeatmapParams) else 0.0,
        high + margin if high > 0 or isinstance(plan, HeatmapParams) else 0.0,
    )
    if low == high == 0 and not isinstance(plan, HeatmapParams):
        limits = (0.0, 1.0)
    if isinstance(plan, HeatmapParams) and low != high:
        limits = low, high
    if not all(math.isfinite(v) for v in limits) or limits[0] >= limits[1]:
        raise ValueError(
            "Source range cannot be shown on finite axes; supply reviewed transformed data"
        )
    if metadata is not None:
        details = metadata["columns"]
        for name in names:
            if not details[name].get("unit"):
                raise ValueError("Every bound source column requires a unit")
        if isinstance(plan, BarParams) and plan.uncertainty:
            from menumotion_api.planner.numeric_check import normalize_unit

            u = plan.uncertainty
            if (
                any(
                    normalize_unit(details[name]["unit"]) != normalize_unit(details[plan.y]["unit"])
                    for name in (u.low, u.high)
                )
                or normalize_unit(details[u.n]["unit"]) != "1"
            ):
                raise ValueError(
                    "Interval units must match values and sample size must be dimensionless"
                )
    return Grid(xs, ys, cells, intervals, limits)


def shown_columns(spec: RenderSpec, grid: Grid, frame: int) -> int:
    if spec.quality == "still":
        return len(grid.xs)
    action = parse(spec.template, spec.params).actions[0]
    at = frame / (spec.timing.frames - 1)
    p: float = min(1.0, max(0.0, (at - action.start) / (action.end - action.start)))
    return min(len(grid.xs), math.floor(p * len(grid.xs)))


def expected(columns: dict[str, Array], spec: RenderSpec, frame: int) -> Series:
    if spec.template in FIELDS:
        return field_templates.expected(columns, spec, frame)
    if spec.template in DISTRIBUTIONS:
        from menumotion_agent.adapters import distribution_charts

        return distribution_charts.expected(columns, spec, frame)
    grid = compile_grid(columns, spec)
    shown = shown_columns(spec, grid, frame)
    heatmap = spec.template == "heatmap_reveal@1"
    visible, missing, masked = [], [], []
    for slot in range(len(grid.xs) * len(grid.ys)):
        column = slot % len(grid.xs) if heatmap else slot // len(grid.ys)
        if column < shown and slot in grid.cells:
            visible.append((float(slot), grid.cells[slot]))
        else:
            masked.append((float(slot), 1.0))
            if column < shown:
                missing.append((float(slot), 1.0))
    if heatmap:
        return [visible, missing, masked]
    low = [
        (slot, grid.intervals[int(slot)][0]) for slot, _ in visible if int(slot) in grid.intervals
    ]
    high = [
        (slot, grid.intervals[int(slot)][1]) for slot, _ in visible if int(slot) in grid.intervals
    ]
    return [visible, low, high, missing]


def evidence_caption(metadata: dict[str, Any]) -> str:
    label = {"recorded_data": "Recorded data", "model_output": "Model output"}.get(
        str(metadata.get("evidence_label")), "Data"
    )
    return "Synthetic fixture" if metadata.get("synthetic_fixture") is True else label


def caption(metadata: dict[str, Any], spec: RenderSpec, columns: dict[str, Array]) -> str:
    if spec.template in FIELDS:
        return field_templates.caption(metadata, spec, columns)
    if spec.template in DISTRIBUTIONS:
        from menumotion_agent.adapters import distribution_charts

        return distribution_charts.caption(metadata, spec, columns)
    plan = parse(spec.template, spec.params)
    text = evidence_caption(metadata) + "; source values, no aggregation"
    if isinstance(plan, BarParams):
        u = plan.uncertainty
        text += (
            f"\n{u.definition}; sampling unit: {u.replicate_unit}"
            if u
            else "\nUncertainty not supplied"
        )
    return text + "\n× = missing; blank cells/categories may be awaiting reveal"


def emphasis_targets(spec: RenderSpec, frame: int) -> set[str]:
    if spec.quality == "still":
        return set()
    at = frame / (spec.timing.frames - 1)
    return {
        target
        for action in parse(spec.template, spec.params).actions
        if action.kind == "emphasize" and action.start <= at < action.end
        for target in action.targets
    }


def draw(
    ax: Any, metadata: dict[str, Any], columns: dict[str, Array], spec: RenderSpec, frame: int
) -> None:
    if spec.template in FIELDS:
        field_templates.draw(ax, metadata, columns, spec, frame)
        return
    if spec.template in DISTRIBUTIONS:
        from menumotion_agent.adapters import distribution_charts

        distribution_charts.draw(ax, metadata, columns, spec, frame)
        return
    plan = parse(spec.template, spec.params)
    assert isinstance(plan, ChartParams)
    grid = compile_grid(columns, spec, metadata)
    trace = expected(columns, spec, frame)
    targets = emphasis_targets(spec, frame)
    scale = spec.resolution[0] / 640
    font = 12 * scale

    def unit(name: str) -> str:
        return f"{name} ({metadata['columns'][name]['unit']})"

    def wrap(value: str) -> str:
        return "\n".join(textwrap.wrap(value, width=9))

    if isinstance(plan, HeatmapParams):
        np = importlib.import_module("numpy")
        colormaps = importlib.import_module("matplotlib").colormaps
        Rectangle = importlib.import_module("matplotlib.patches").Rectangle

        data = np.ma.masked_all((len(grid.ys), len(grid.xs)))
        for slot, value in trace[0]:
            data[int(slot) // len(grid.xs), int(slot) % len(grid.xs)] = value
        image = ax.imshow(
            data,
            cmap=colormaps["cividis"].with_extremes(bad="#eeeeee"),
            vmin=grid.limits[0],
            vmax=grid.limits[1],
            interpolation="nearest",
            aspect="auto",
        )
        colorbar = ax.figure.colorbar(image, ax=ax, fraction=0.06, pad=0.03)
        colorbar.set_label(unit(plan.value), fontsize=font)
        colorbar.ax.tick_params(labelsize=font)
        colorbar.ax.yaxis.get_offset_text().set_fontsize(font)
        ax.set_xticks(range(len(grid.xs)), [wrap(v) for v in grid.xs], fontsize=font)
        ax.set_yticks(range(len(grid.ys)), [wrap(v) for v in grid.ys], fontsize=font)
        for slot, value in trace[0]:
            colour = image.cmap(image.norm(value))
            ink = (
                "white"
                if sum(c * w for c, w in zip(colour[:3], (0.2126, 0.7152, 0.0722), strict=True))
                < 0.45
                else "black"
            )
            ax.text(
                int(slot) % len(grid.xs),
                int(slot) // len(grid.xs),
                f"{value:.4g}",
                ha="center",
                va="center",
                fontsize=font,
                color=ink,
            )
        for target in targets:
            ax.add_patch(
                Rectangle(
                    (grid.xs.index(target) - 0.48, -0.48),
                    0.96,
                    len(grid.ys) - 0.04,
                    fill=False,
                    edgecolor="#D55E00",
                    linewidth=3 * scale,
                )
            )
    else:
        colours = ("#0072B2", "#D55E00", "#009E73", "#CC79A7")
        hatches = ("", "//", "xx", "..")
        for slot, value in trace[0]:
            index = int(slot)
            group = index % len(grid.ys)
            patch = ax.bar(
                index,
                value,
                width=0.65,
                color=colours[group],
                hatch=hatches[group],
                edgecolor="black",
                linewidth=(2.5 if grid.xs[index // len(grid.ys)] in targets else 0.7) * scale,
            )[0]
            patch.set_gid("source-bar")
            label = f"{value:.4g}"
            if index in grid.intervals:
                low, high, n = grid.intervals[index]
                line = ax.vlines(index, low, high, color="black", linewidth=1.5 * scale)
                line.set_gid("source-interval")
                label += f" (n={n})"
            anchor = (
                grid.intervals[index][1 if value >= 0 else 0] if index in grid.intervals else value
            )
            ax.annotate(
                label,
                (index, anchor),
                xytext=(0, 5 if value >= 0 else -5),
                textcoords="offset points",
                ha="center",
                va="bottom" if value >= 0 else "top",
                fontsize=font,
            )
        ax.set_xticks(
            [i * len(grid.ys) + (len(grid.ys) - 1) / 2 for i in range(len(grid.xs))],
            [wrap(v) for v in grid.xs],
            fontsize=font,
        )
        ax.set_xlim(-0.65, len(grid.xs) * len(grid.ys) - 0.35)
        ax.set_ylim(*grid.limits)
        ax.axhline(0, color="#333333", linewidth=0.7 * scale).set_gid("baseline")
        if isinstance(plan, BenchmarkParams):
            Patch = importlib.import_module("matplotlib.patches").Patch

            ax.legend(
                handles=[
                    Patch(facecolor=colours[i], edgecolor="black", hatch=hatches[i], label=label)
                    for i, label in enumerate(grid.ys)
                ],
                loc="upper left",
                bbox_to_anchor=(1.01, 1),
                fontsize=font,
                title=plan.group_by,
                title_fontsize=font,
            )
    for slot, _ in trace[-2 if isinstance(plan, HeatmapParams) else -1]:
        x, y = (
            (int(slot) % len(grid.xs), int(slot) // len(grid.xs))
            if isinstance(plan, HeatmapParams)
            else (slot, 0)
        )
        text = ax.text(x, y, "×", ha="center", va="center", color="#333333", fontsize=font)
        text.set_gid(f"missing-{int(slot)}")
    ax.set_xlabel(unit(plan.x), fontsize=font, parse_math=False)
    ax.set_ylabel(unit(plan.y), fontsize=font, parse_math=False)
    ax.tick_params(labelsize=font)
    ax.yaxis.get_offset_text().set_fontsize(font)


def measure(ax: Any, columns: dict[str, Array], spec: RenderSpec, frame: int) -> Series:
    """Read actual bars, interval segments or the displayed image array, including masks."""
    if spec.template in FIELDS:
        return field_templates.measure(ax, columns, spec, frame)
    if spec.template in DISTRIBUTIONS:
        from menumotion_agent.adapters import distribution_charts

        return distribution_charts.measure(ax, columns, spec, frame)
    grid = compile_grid(columns, spec)
    targets = emphasis_targets(spec, frame)
    scale = spec.resolution[0] / 640
    missing = []
    for text in ax.texts:
        gid = text.get_gid() or ""
        if gid.startswith("missing-"):
            slot = int(gid.split("-")[1])
            expected_position = (
                (slot % len(grid.xs), slot // len(grid.xs))
                if spec.template == "heatmap_reveal@1"
                else (slot, 0)
            )
            if text.get_text() != "×" or text.get_position() != expected_position:
                raise ValueError("Missing-value marker differs")
            missing.append((float(slot), 1.0))
    if spec.template == "heatmap_reveal@1":
        highlighted = [
            grid.xs[int(round(p.get_x() + 0.48))]
            for p in ax.patches
            if math.isclose(p.get_width(), 0.96) and math.isclose(p.get_linewidth(), 3 * scale)
        ]
        if len(highlighted) != len(ax.patches) or set(highlighted) != targets:
            raise ValueError("Heatmap emphasis differs from approved action")
        if len(ax.images) != 1 or tuple(ax.images[0].get_clim()) != grid.limits:
            raise ValueError("Heatmap image or shared colour scale differs")
        array = ax.images[0].get_array()
        if array.shape != (len(grid.ys), len(grid.xs)):
            raise ValueError("Heatmap geometry differs")
        mask = importlib.import_module("numpy").ma.getmaskarray(array)
        values, masked = [], []
        for slot in range(len(grid.xs) * len(grid.ys)):
            row, column = divmod(slot, len(grid.xs))
            if bool(mask[row, column]):
                masked.append((float(slot), 1.0))
            else:
                values.append((float(slot), float(array[row, column])))
        return [values, missing, masked]
    bars, low, high = [], [], []
    if tuple(ax.get_ylim()) != grid.limits or ax.images:
        raise ValueError("Bar chart axes or image content differs")
    for patch in ax.patches:
        if patch.get_gid() != "source-bar" or patch.get_y() != 0:
            raise ValueError("Unexpected chart patch or nonzero baseline")
        x = patch.get_x() + patch.get_width() / 2
        if not math.isclose(x, round(x), abs_tol=1e-12):
            raise ValueError("Bar category position differs")
        selected = grid.xs[int(round(x)) // len(grid.ys)] in targets
        if not math.isclose(patch.get_linewidth(), (2.5 if selected else 0.7) * scale):
            raise ValueError("Bar emphasis differs from approved action")
        bars.append((float(round(x)), float(patch.get_height())))
    for collection in ax.collections:
        if collection.get_gid() != "source-interval":
            raise ValueError("Unexpected chart collection")
        segments = collection.get_segments()
        if len(segments) != 1 or segments[0][0][0] != segments[0][1][0]:
            raise ValueError("Unexpected interval geometry")
        lo, hi = segments[0]
        low.append((float(lo[0]), float(lo[1])))
        high.append((float(hi[0]), float(hi[1])))
    return [bars, low, high, missing]
