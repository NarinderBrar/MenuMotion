"""Source-bound histograms and box/violin plots with declared statistical rules.

Every displayed quantity is a deterministic function of all bound source observations:
bin counts over declared edges, Hyndman–Fan type 7 quartiles, Tukey or range whiskers,
or a Gaussian kernel density with Scott's bandwidth. Nothing is filtered, resampled or
inferred; observations outside declared bins are refused rather than dropped.
"""

import bisect
import importlib
import math
import textwrap
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from menumotion_api.results.npz import Array
from pydantic import Field, model_validator

from menumotion_agent.adapters.priority_charts import (
    ActionPlan,
    ChartParams,
    Name,
    Series,
    category_labels,
    evidence_caption,
    schema,
)
from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.models import Contract, RenderSpec

GOLDEN = 0.6180339887498949
# Bounds keep every observation drawable and every summary statistically meaningful.
HISTOGRAM_ROWS = (5, 5000)
DISTRIBUTION_TOTAL = 600
MINIMUM_N = {"box_tukey": 5, "box_min_max": 5, "violin_scott": 10}
VIOLIN_SAMPLES = 64
BOX_HALF, VIOLIN_HALF, JITTER_HALF = 0.25, 0.4, 0.18


class Bins(Contract):
    start: float
    width: Annotated[float, Field(gt=0)]
    count: Annotated[int, Field(ge=2, le=30)]


class HistogramParams(ActionPlan):
    x: Name
    bins: Bins

    @model_validator(mode="after")
    def finite_edges(self) -> Self:
        edges = bin_edges(self.bins)
        if not all(math.isfinite(e) for e in edges) or any(
            b <= a for a, b in zip(edges, edges[1:], strict=False)
        ):
            raise ValueError("Bin edges must be finite and strictly increasing")
        return self


class DistributionParams(ChartParams):
    summary: Literal["box_tukey", "box_min_max", "violin_scott"]


def bin_edges(bins: Bins) -> list[float]:
    return [bins.start + i * bins.width for i in range(bins.count + 1)]


def parse(template: str, params: object) -> ActionPlan:
    if template == "histogram_reveal@1":
        return HistogramParams.model_validate(params)
    return DistributionParams.model_validate(params)


def templates() -> list[TemplateDef]:
    return [
        TemplateDef(
            name=name,
            data="dataset",
            chart=True,
            allowed_labels=("recorded_data", "model_output"),
            params_schema=schema(model),
            representative_time=1.0,
            representative_frame=frame,
            description=description,
        )
        for name, model, frame, description in (
            (
                "histogram_reveal@1",
                HistogramParams,
                "All bins drawn with source counts on fixed axes.",
                "Count every source observation of numeric x in declared left-closed bins "
                "(last bin closed); out-of-range values are refused, not dropped. Reveal bins, "
                "then emphasize bins named by left-edge label.",
            ),
            (
                "distribution_compare@1",
                DistributionParams,
                "All groups with observations and summaries on one fixed value axis.",
                "Group raw observations y by categorical x. Box: type-7 quartiles, median and "
                "Tukey or min/max whiskers; violin: Gaussian KDE with Scott bandwidth. All points "
                "shown; reveal groups, then emphasize groups.",
            ),
        )
    ]


def column_roles(template: str, params: dict[str, Any]) -> tuple[list[str], list[str]]:
    plan = parse(template, params)
    if isinstance(plan, HistogramParams):
        return [], [plan.x]
    assert isinstance(plan, DistributionParams)
    return [plan.x], [plan.y]


def quantile(ordered: list[float], p: float) -> float:
    """Hyndman–Fan type 7 (linear interpolation; NumPy's default) on sorted values."""
    h = (len(ordered) - 1) * p
    low = math.floor(h)
    if low + 1 >= len(ordered):
        return ordered[-1]
    return ordered[low] + (h - low) * (ordered[low + 1] - ordered[low])


@dataclass(frozen=True)
class Summary:
    n: int
    q1: float
    median: float
    q3: float
    whiskers: tuple[float, float]
    outline: list[tuple[float, float]]


@dataclass(frozen=True)
class Distribution:
    xs: list[str]
    observations: list[list[float]]
    limits: tuple[float, float]
    edges: list[float]
    counts: list[int]
    summaries: list[Summary]


def summarize(group: int, values: list[float], method: str) -> Summary:
    ordered = sorted(values)
    q1, median, q3 = (quantile(ordered, p) for p in (0.25, 0.5, 0.75))
    if method == "box_tukey":
        fence = 1.5 * (q3 - q1)
        whiskers = (
            min(v for v in ordered if v >= q1 - fence),
            max(v for v in ordered if v <= q3 + fence),
        )
    else:
        whiskers = (ordered[0], ordered[-1])
    if method == "violin_scott":
        outline: list[tuple[float, float]] = []
    else:
        outline = [
            (group - BOX_HALF, q1),
            (group + BOX_HALF, q1),
            (group + BOX_HALF, q3),
            (group - BOX_HALF, q3),
        ]
    return Summary(len(values), q1, median, q3, whiskers, outline)


def densities(values: list[float]) -> tuple[list[float], list[float]]:
    """Gaussian KDE (Scott bandwidth n^-1/5 · sample SD), cut at the observed range."""
    n = len(values)
    mean = math.fsum(values) / n
    sd = math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (n - 1))
    if not sd > 0:
        raise ValueError("A constant group has no density to smooth; use a box plot")
    bandwidth = sd * n ** (-1 / 5)
    low, high = min(values), max(values)
    grid = [low + (high - low) * i / (VIOLIN_SAMPLES - 1) for i in range(VIOLIN_SAMPLES)]
    norm = n * bandwidth * math.sqrt(2 * math.pi)
    return grid, [
        math.fsum(math.exp(-0.5 * ((y - v) / bandwidth) ** 2) for v in values) / norm for y in grid
    ]


def compile_distribution(
    columns: dict[str, Array], spec: RenderSpec, metadata: dict[str, Any] | None = None
) -> Distribution:
    plan = parse(spec.template, spec.params)
    categorical, numeric = column_roles(spec.template, dict(spec.params))
    names = categorical + numeric
    if len(set(names)) != len(names):
        raise ValueError("Chart roles require distinct source columns")
    if any(name not in columns for name in names):
        raise ValueError("Unknown chart source column")
    values = columns[numeric[0]]
    if any(type(v) is not float or not math.isfinite(v) for v in values):
        raise ValueError("Observations require a finite numeric source column")
    observations = [float(v) for v in values]
    if metadata is not None:
        details = metadata["columns"]
        if any(not details[name].get("unit") for name in names):
            raise ValueError("Every bound source column requires a unit")
    if isinstance(plan, HistogramParams):
        if not HISTOGRAM_ROWS[0] <= len(observations) <= HISTOGRAM_ROWS[1]:
            raise ValueError("Histograms use 5–5000 source observations")
        edges = bin_edges(plan.bins)
        labels = [format(e, ".12g") for e in edges[:-1]]
        if len(set(labels)) != len(labels) or any(len(label) > 24 for label in labels):
            raise ValueError("Bin edge labels lose precision; choose a reviewed bin width")
        counts = [0] * plan.bins.count
        for value in observations:
            if not edges[0] <= value <= edges[-1]:
                raise ValueError(
                    "Observations fall outside the declared bins; widen the bins, never drop data"
                )
            counts[min(bisect.bisect_right(edges, value) - 1, plan.bins.count - 1)] += 1
        if any(t not in labels for a in plan.actions for t in a.targets):
            raise ValueError("Emphasis targets must name bin left-edge labels")
        top = max(counts) * 1.15 if max(counts) else 1.0
        return Distribution(labels, [observations], (0.0, top), edges, counts, [])
    assert isinstance(plan, DistributionParams)
    groups = category_labels(columns, plan.x)
    xs = list(dict.fromkeys(groups))
    if len(xs) > 6:
        raise ValueError("Readable chart limit: 6 groups")
    if len(observations) > DISTRIBUTION_TOTAL:
        raise ValueError("Distribution plots show every point; use at most 600 observations")
    if any(t not in xs for a in plan.actions for t in a.targets):
        raise ValueError("Emphasis targets must name existing groups")
    members = [[v for g, v in zip(groups, observations, strict=True) if g == x] for x in xs]
    if any(len(m) < MINIMUM_N[plan.summary] for m in members):
        raise ValueError(
            f"Each group needs at least {MINIMUM_N[plan.summary]} observations for this summary"
        )
    summaries = [summarize(i, m, plan.summary) for i, m in enumerate(members)]
    if plan.summary == "violin_scott":
        curves = [densities(m) for m in members]
        peak = max(max(d) for _, d in curves)
        summaries = [
            Summary(
                s.n,
                s.q1,
                s.median,
                s.q3,
                s.whiskers,
                [(i - VIOLIN_HALF * d / peak, y) for y, d in zip(grid, ds, strict=True)]
                + [
                    (i + VIOLIN_HALF * d / peak, y)
                    for y, d in reversed(list(zip(grid, ds, strict=True)))
                ],
            )
            for i, (s, (grid, ds)) in enumerate(zip(summaries, curves, strict=True))
        ]
    low, high = min(observations), max(observations)
    margin = (high - low) * 0.08 or max(1.0, abs(low) * 0.1)
    limits = (low - margin, high + margin)
    if not all(math.isfinite(v) for v in limits) or limits[0] >= limits[1]:
        raise ValueError("Source range cannot be shown on finite axes")
    return Distribution(xs, members, limits, [], [], summaries)


def shown(spec: RenderSpec, total: int, frame: int) -> int:
    if spec.quality == "still":
        return total
    action = parse(spec.template, spec.params).actions[0]
    at = frame / (spec.timing.frames - 1)
    p = min(1.0, max(0.0, (at - action.start) / (action.end - action.start)))
    return min(total, math.floor(p * total))


def emphasis(spec: RenderSpec, frame: int) -> set[str]:
    from menumotion_agent.adapters.priority_charts import emphasis_targets

    return emphasis_targets(spec, frame)


def jittered(group: int, index: int) -> float:
    """Deterministic horizontal spread for visibility; it encodes no data."""
    return group + ((index * GOLDEN) % 1.0 - 0.5) * 2 * JITTER_HALF


def expected(columns: dict[str, Array], spec: RenderSpec, frame: int) -> Series:
    data = compile_distribution(columns, spec)
    count = shown(spec, len(data.xs), frame)
    if spec.template == "histogram_reveal@1":
        return [[(float(i), float(data.counts[i])) for i in range(count)]]
    plan = parse(spec.template, spec.params)
    violin = isinstance(plan, DistributionParams) and plan.summary == "violin_scott"
    points: list[tuple[float, float]] = []
    outline: list[tuple[float, float]] = []
    medians: list[tuple[float, float]] = []
    spread: list[tuple[float, float]] = []
    for g in range(count):
        s = data.summaries[g]
        points.extend((jittered(g, j), v) for j, v in enumerate(data.observations[g]))
        outline.extend(s.outline)
        half = 0.12 if violin else BOX_HALF
        medians.extend([(g - half, s.median), (g + half, s.median)])
        if violin:
            spread.extend([(float(g), s.q1), (float(g), s.q3)])
        else:
            spread.extend(
                [(float(g), s.q1), (float(g), s.whiskers[0])]
                + [(float(g), s.q3), (float(g), s.whiskers[1])]
            )
    return [points, outline, medians, spread]


def caption(metadata: dict[str, Any], spec: RenderSpec, columns: dict[str, Array]) -> str:
    plan = parse(spec.template, spec.params)
    data = compile_distribution(columns, spec)
    total = sum(len(group) for group in data.observations)
    head = f"{evidence_caption(metadata)}; all {total} source observations"
    if isinstance(plan, HistogramParams):
        return (
            f"{head}\nCounts per bin [a, b), last bin closed; width {plan.bins.width:.6g}"
            "\nBins are a display choice; no density scaling or smoothing"
        )
    assert isinstance(plan, DistributionParams)
    if plan.summary == "violin_scott":
        return (
            f"{head}\nViolin: Gaussian KDE, Scott bandwidth, cut at data range"
            "\nSmoothed estimate; bar: quartiles (type 7); line: median"
        )
    whiskers = "furthest within 1.5×IQR" if plan.summary == "box_tukey" else "minimum/maximum"
    return (
        f"{head}\nBox: quartiles (type 7); line: median; whiskers: {whiskers}"
        "\nPoints show every observation; horizontal spread is not data"
    )


def unit(metadata: dict[str, Any], name: str) -> str:
    return f"{name} ({metadata['columns'][name]['unit']})"


def draw(
    ax: Any, metadata: dict[str, Any], columns: dict[str, Array], spec: RenderSpec, frame: int
) -> None:
    plan = parse(spec.template, spec.params)
    data = compile_distribution(columns, spec, metadata)
    trace = expected(columns, spec, frame)
    targets = emphasis(spec, frame)
    scale = spec.resolution[0] / 640
    font = 12 * scale
    ticker = importlib.import_module("matplotlib.ticker")
    if isinstance(plan, HistogramParams):
        width = plan.bins.width
        for index, count in trace[0]:
            i = int(index)
            patch = ax.bar(
                data.edges[i],
                count,
                width=width,
                align="edge",
                color="#0072B2",
                edgecolor="black",
                linewidth=(2.5 if data.xs[i] in targets else 0.7) * scale,
            )[0]
            patch.set_gid("source-bin")
        ax.set_xlim(data.edges[0], data.edges[-1])
        ax.set_ylim(*data.limits)
        ax.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))
        ax.xaxis.set_major_locator(ticker.MaxNLocator(nbins=6))
        ax.set_xlabel(unit(metadata, plan.x), fontsize=font, parse_math=False)
        ax.set_ylabel("Count (observations per bin)", fontsize=font, parse_math=False)
    else:
        assert isinstance(plan, DistributionParams)
        Polygon = importlib.import_module("matplotlib.patches").Polygon
        violin = plan.summary == "violin_scott"
        points, outline, medians, spread = trace
        cursor = {"points": 0, "outline": 0, "spread": 0}
        for g in range(len(medians) // 2):
            s = data.summaries[g]
            emphasized = data.xs[g] in targets
            pts = points[cursor["points"] : cursor["points"] + s.n]
            cursor["points"] += s.n
            shape = outline[cursor["outline"] : cursor["outline"] + len(s.outline)]
            cursor["outline"] += len(s.outline)
            ax.add_patch(
                Polygon(
                    shape,
                    closed=True,
                    facecolor="#56B4E9",
                    alpha=0.55,
                    edgecolor="black",
                    linewidth=(2.5 if emphasized else 0.7) * scale,
                    gid=f"summary-{g}",
                    zorder=2,
                )
            )
            ax.scatter(
                [p[0] for p in pts],
                [p[1] for p in pts],
                s=(10 if violin else 14) * scale,
                color="#333333",
                alpha=0.75,
                linewidths=0,
                zorder=3,
                gid=f"observations-{g}",
            )
            line = medians[2 * g : 2 * g + 2]
            ax.plot(
                [p[0] for p in line],
                [p[1] for p in line],
                color="#D55E00",
                linewidth=2.5 * scale,
                zorder=4,
                gid=f"median-{g}",
            )
            segments = 1 if violin else 2
            for k in range(segments):
                seg = spread[cursor["spread"] : cursor["spread"] + 2]
                cursor["spread"] += 2
                ax.plot(
                    [p[0] for p in seg],
                    [p[1] for p in seg],
                    color="black",
                    linewidth=(5 if violin else 1.2) * scale,
                    zorder=3 if violin else 1,
                    gid=f"spread-{g}-{k}",
                )
        ax.set_xticks(
            range(len(data.xs)),
            [
                "\n".join(textwrap.wrap(x, width=9)) + f"\nn={s.n}"
                for x, s in zip(data.xs, data.summaries, strict=True)
            ],
            fontsize=font,
        )
        ax.set_xlim(-0.6, len(data.xs) - 0.4)
        ax.set_ylim(*data.limits)
        ax.set_xlabel(unit(metadata, plan.x), fontsize=font, parse_math=False)
        ax.set_ylabel(unit(metadata, plan.y), fontsize=font, parse_math=False)
    ax.tick_params(labelsize=font)
    ax.yaxis.get_offset_text().set_fontsize(font)


def measure(ax: Any, columns: dict[str, Array], spec: RenderSpec, frame: int) -> Series:
    """Read drawn bins, points, summary outlines, medians and whiskers from the axes."""
    data = compile_distribution(columns, spec)
    targets = emphasis(spec, frame)
    scale = spec.resolution[0] / 640
    if tuple(ax.get_ylim()) != data.limits or ax.images or ax.texts:
        raise ValueError("Distribution axes or extra content differs")
    if spec.template == "histogram_reveal@1":
        plan = parse(spec.template, spec.params)
        assert isinstance(plan, HistogramParams)
        if tuple(ax.get_xlim()) != (data.edges[0], data.edges[-1]) or ax.collections:
            raise ValueError("Histogram bin range differs")
        bars = []
        for patch in ax.patches:
            if (
                patch.get_gid() != "source-bin"
                or patch.get_y() != 0
                or patch.get_width() != plan.bins.width
                or patch.get_x() not in data.edges[:-1]
            ):
                raise ValueError("Unexpected histogram bin geometry")
            index = data.edges.index(patch.get_x())
            if not math.isclose(
                patch.get_linewidth(), (2.5 if data.xs[index] in targets else 0.7) * scale
            ):
                raise ValueError("Bin emphasis differs from approved action")
            bars.append((float(index), float(patch.get_height())))
        return [bars]
    points: list[tuple[float, float]] = []
    outline: list[tuple[float, float]] = []
    medians: list[tuple[float, float]] = []
    spread: list[tuple[float, float]] = []
    patches = {p.get_gid(): p for p in ax.patches}
    collections = {c.get_gid(): c for c in ax.collections}
    lines = {line.get_gid(): line for line in ax.lines}
    groups = len(patches)
    if (
        len(ax.patches) != groups
        or set(patches) != {f"summary-{g}" for g in range(groups)}
        or set(collections) != {f"observations-{g}" for g in range(groups)}
        or len(ax.collections) != groups
        or len(ax.lines) != len(lines)
    ):
        raise ValueError("Unexpected distribution artists")
    expected_lines = set()
    for g in range(groups):
        patch = patches[f"summary-{g}"]
        if not math.isclose(patch.get_linewidth(), (2.5 if data.xs[g] in targets else 0.7) * scale):
            raise ValueError("Group emphasis differs from approved action")
        vertices = patch.get_xy()
        if tuple(vertices[0]) != tuple(vertices[-1]):
            raise ValueError("Summary outline is not closed")
        outline.extend((float(x), float(y)) for x, y in vertices[:-1])
        points.extend(
            (float(x), float(y)) for x, y in collections[f"observations-{g}"].get_offsets()
        )
        names = [f"median-{g}"] + [n for n in (f"spread-{g}-0", f"spread-{g}-1") if n in lines]
        expected_lines.update(names)
        for name in names:
            line = lines[name]
            pairs = [
                (float(x), float(y))
                for x, y in zip(line.get_xdata(orig=True), line.get_ydata(orig=True), strict=True)
            ]
            (medians if name.startswith("median") else spread).extend(pairs)
    if set(lines) != expected_lines:
        raise ValueError("Unexpected distribution lines")
    return [points, outline, medians, spread]
