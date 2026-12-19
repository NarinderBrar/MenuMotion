"""Phase D field, trajectory, mesh, structure and equation-simulation templates.

Every template draws only bound source values (or, for ``ode_trace@1``, values
computed deterministically from a cited equation system) and is checked the same
way as the priority charts: ``expected`` derives what must be on screen from the
source, ``measure`` reads the drawn artists back, and the adapter compares them.

Datasets flagged ``synthetic_fixture`` in their metadata are captioned as
synthetic fixtures; nothing here can turn fixture output into a measured result.
"""

from __future__ import annotations

import importlib
import math
import random
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from menumotion_api.results.npz import Array
from pydantic import Field, model_validator

from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.models import Contract, RenderSpec

SCALAR = "scalar_field_map@1"
TRAJECTORY = "trajectory_playback@1"
MESH = "mesh_field@1"
COMPARE = "masked_field_compare@1"
STRUCTURE = "structure_trace@1"
ODE = "ode_trace@1"
VOLCANO = "volcano_plot@1"
DATASET_TEMPLATES = {SCALAR, TRAJECTORY, MESH, COMPARE, STRUCTURE, VOLCANO}
TEMPLATES = DATASET_TEMPLATES | {ODE}

Name = Annotated[str, Field(min_length=1, max_length=128)]
Label = Annotated[str, Field(min_length=1, max_length=24)]
Text = Annotated[str, Field(min_length=1, max_length=60)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Finite = Annotated[float, Field(allow_inf_nan=False, ge=-1e12, le=1e12)]
Series = list[list[tuple[float, float]]]
CMAP = "cividis"
EMPHASIS = "#D55E00"
PALETTE = ("#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#000000")
CATEGORY_COLOURS = (
    "#0072B2",
    "#E69F00",
    "#009E73",
    "#CC79A7",
    "#56B4E9",
    "#D55E00",
    "#F0E442",
    "#000000",
    "#999999",
    "#882255",
)
MAX_GRID = 50_000
MAX_ROWS = 6_000


class Action(Contract):
    id: Annotated[str, Field(min_length=1, max_length=40)]
    kind: Literal["reveal", "emphasize"]
    start: Fraction
    end: Fraction
    after: list[Name] = Field(max_length=1)
    targets: list[Label] = Field(max_length=6)
    narration_anchor: Annotated[str, Field(min_length=1, max_length=160)]


def _ordered(actions: list[Action]) -> None:
    """Same timing grammar as chart-actions-v1: reveal first, then targeted emphasis."""
    first = actions[0]
    if first.kind != "reveal" or first.targets or first.after:
        raise ValueError("First action must reveal all source content without dependencies")
    if len({a.id for a in actions}) != len(actions) or len(
        {a.narration_anchor for a in actions}
    ) != len(actions):
        raise ValueError("Action IDs and narration anchors must be distinct")
    previous = 0.05
    for index, action in enumerate(actions):
        if action.start < previous or action.end - action.start < 0.05 or action.end > 0.95:
            raise ValueError("Ordered action windows require positive duration and reading holds")
        if index and (
            action.kind != "emphasize"
            or not action.targets
            or action.after != [first.id]
            or len(set(action.targets)) != len(action.targets)
        ):
            raise ValueError("Emphasis needs unique targets and depends on the reveal")
        previous = action.end


class DatasetPlan(Contract):
    version: Literal["field-actions-v1"]
    dataset_id: Name
    actions: list[Action] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        _ordered(self.actions)
        return self


class Region(Contract):
    id: Label
    x0: Finite
    x1: Finite
    y0: Finite
    y1: Finite

    @model_validator(mode="after")
    def positive(self) -> Self:
        if not (self.x0 < self.x1 and self.y0 < self.y1):
            raise ValueError("Regions need x0 < x1 and y0 < y1")
        return self


class ScalarParams(DatasetPlan):
    x: Name
    y: Name
    value: Name
    sweep: Literal["x", "y"] = "x"
    aspect: Literal["equal", "auto"] = "auto"
    regions: list[Region] = Field(default_factory=list, max_length=6)
    # Optional snapshot column: the reveal plays complete grids in time order.
    time: Name | None = None
    # Categorical maps (e.g. land-cover classes) use a discrete legend, not a colour bar.
    value_kind: Literal["numeric", "categorical"] = "numeric"


class TrajectoryParams(DatasetPlan):
    track: Name
    t: Name
    x: Name
    y: Name
    frame_label: Text
    sampling_interval: Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False)]


class MeshParams(DatasetPlan):
    vertices: list[Name] = Field(min_length=6, max_length=6)
    value: Name
    region: Name | None = None
    u: Name | None = None
    v: Name | None = None

    @model_validator(mode="after")
    def paired(self) -> Self:
        if (self.u is None) != (self.v is None):
            raise ValueError("Vector fields need both u and v columns")
        return self


class CompareParams(DatasetPlan):
    x: Name
    y: Name
    left: Name
    right: Name
    mask: Name | None = None
    left_label: Label
    right_label: Label


class VolcanoParams(DatasetPlan):
    x: Name  # log2 fold change
    p: Name  # adjusted p-value, plotted as -log10(p)
    label: Name | None = None
    fc_threshold: Annotated[float, Field(gt=0, le=20, allow_inf_nan=False)]
    p_threshold: Annotated[float, Field(gt=0, lt=1, allow_inf_nan=False)]
    # p = 0 cannot be plotted on a log scale; such rows are floored and counted.
    p_floor: Annotated[float, Field(gt=0, le=1e-3, allow_inf_nan=False)] = 1e-300
    top_labels: int = Field(default=0, ge=0, le=8)


class Highlight(Contract):
    id: Label
    chain: Annotated[str, Field(min_length=1, max_length=4)]
    start: int = Field(ge=-9999, le=99999)
    end: int = Field(ge=-9999, le=99999)


class StructureParams(DatasetPlan):
    pdb_id: Annotated[str, Field(pattern=r"^[0-9][A-Za-z0-9]{3}$")]
    chain: Name
    residue: Name
    x: Name
    y: Name
    z: Name
    rotation_degrees: Annotated[float, Field(ge=0, le=360)] = 0.0
    highlights: list[Highlight] = Field(default_factory=list, max_length=6)


class Factor(Contract):
    """A coefficient: a numeric factor times a product of named parameters."""

    factor: Finite = 1.0
    params: list[Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,15}$")]] = Field(
        default_factory=list, max_length=4
    )


class Term(Factor):
    powers: dict[str, Annotated[int, Field(ge=0, le=4)]] = Field(default_factory=dict)


class Variable(Contract):
    name: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,15}$")]
    unit: Annotated[str, Field(min_length=1, max_length=16)]
    initial: Finite
    rhs: list[Term] = Field(min_length=1, max_length=8)
    # Diffusion terms multiplying dW (method "euler_maruyama" only).
    noise: list[Term] = Field(default_factory=list, max_length=4)


class Parameter(Contract):
    name: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,15}$")]
    value: Finite


class Reset(Contract):
    variable: str
    threshold: Factor
    add: dict[str, Factor] = Field(min_length=1, max_length=4)


class OdeParams(Contract):
    version: Literal["ode-trace-v1"]
    equation_id: Name
    variables: list[Variable] = Field(min_length=1, max_length=4)
    parameters: list[Parameter] = Field(default_factory=list, max_length=12)
    reset: Reset | None = None
    t_end: Annotated[float, Field(gt=0, le=1e6, allow_inf_nan=False)]
    step: Annotated[float, Field(gt=0, le=1e3, allow_inf_nan=False)]
    time_unit: Annotated[str, Field(min_length=1, max_length=16)]
    # Simulate from t = 0 but show only t >= display_start (a declared, readable window).
    display_start: Annotated[float, Field(ge=0, le=1e6, allow_inf_nan=False)] = 0.0
    # "map" iterates x_{n+1} = rhs(x_n) (e.g. gradient descent); step must be 1.
    method: Literal["rk4", "map", "euler_maruyama"] = "rk4"
    # Stochastic runs are reproducible only with a declared seed; path k uses seed + k.
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    paths: int = Field(default=1, ge=1, le=8)
    plot: Literal["time_series", "phase_plane"] = "time_series"
    actions: list[Action] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        _ordered(self.actions)
        names = [v.name for v in self.variables]
        params = {p.name for p in self.parameters}
        if len(set(names)) != len(names) or len(params) != len(self.parameters):
            raise ValueError("Variable and parameter names must be unique")
        if set(names) & params or "t" in set(names) | params:
            raise ValueError("Variables and parameters need distinct names other than t")
        factors: list[Factor] = [term for v in self.variables for term in [*v.rhs, *v.noise]]
        if self.reset is not None:
            if self.reset.variable not in names or set(self.reset.add) - set(names):
                raise ValueError("Reset must name declared variables")
            factors += [self.reset.threshold, *self.reset.add.values()]
        for factor in factors:
            if set(factor.params) - params:
                raise ValueError("Coefficients may only use declared parameters")
            if isinstance(factor, Term) and set(factor.powers) - set(names):
                raise ValueError("Terms may only raise declared variables to powers")
        if self.display_start >= self.t_end:
            raise ValueError("display_start must be before t_end")
        noisy = any(v.noise for v in self.variables)
        if self.method == "euler_maruyama":
            if self.seed is None or not noisy:
                raise ValueError("Stochastic simulation needs a declared seed and noise terms")
        elif noisy or self.seed is not None or self.paths != 1:
            raise ValueError("Noise terms, seeds and multiple paths need method euler_maruyama")
        if self.method == "map" and (self.step != 1 or not float(self.t_end).is_integer()):
            raise ValueError("Iterated maps need step 1 and a whole number of iterations")
        if self.t_end / self.step > 20_000:
            raise ValueError("Simulation is limited to 20000 steps")
        if self.plot == "phase_plane" and len(names) < 2:
            raise ValueError("A phase plane needs two variables")
        targets = {t for a in self.actions for t in a.targets}
        if targets - set(names):
            raise ValueError("Emphasis targets must name declared variables")
        return self


MODELS: dict[str, type[Contract]] = {
    SCALAR: ScalarParams,
    TRAJECTORY: TrajectoryParams,
    MESH: MeshParams,
    COMPARE: CompareParams,
    STRUCTURE: StructureParams,
    ODE: OdeParams,
    VOLCANO: VolcanoParams,
}


def parse(template: str, params: object) -> Any:
    return MODELS[template].model_validate(params)


DESCRIPTIONS = {
    SCALAR: "Regular numeric x/y grid of source values on a fixed colour scale with units; "
    "sweep reveal, then emphasize declared rectangular regions. No interpolation.",
    TRAJECTORY: "Source tracks over time in a declared 2D frame; uniform declared sampling; "
    "a time cursor reveals points, then emphasize named tracks. Never conceptual motion.",
    MESH: "Triangle rows (x1..y3) with a per-triangle source value, optional region labels and "
    "u/v vectors at centroids; fixed colour scale; reveal, then emphasize regions.",
    COMPARE: "Two source fields on one regular grid with a binary mask outlined on both; shared "
    "colour scale and declared labels; reveal, then emphasize the mask.",
    STRUCTURE: "Deposited structure as a C-alpha trace from source coordinates (Å) with a "
    "projected rotation; gaps are not bridged; emphasize declared residue ranges.",
    VOLCANO: "Volcano plot of source log2 fold changes against -log10 adjusted p (declared floor "
    "for p = 0); declared thresholds colour up/down/not significant; emphasize up or down.",
    ODE: "Curves computed from a cited polynomial system (RK4 ODE, or iterated map such as "
    "gradient descent) with optional threshold reset; model output only; emphasize variables.",
}


def _closed(value: Any) -> Any:
    """Give every object schema an explicit required list (the adapter validator needs it)."""
    if isinstance(value, list):
        return [_closed(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: _closed(item) for key, item in value.items()}
    if "properties" in result:
        result.setdefault("required", [])
    return result


def templates() -> list[TemplateDef]:
    from menumotion_agent.adapters.priority_charts import schema

    result = []
    for name, model in MODELS.items():
        result.append(
            TemplateDef(
                name=name,
                data="equation" if name == ODE else "dataset",
                chart=True,
                allowed_labels=("model_output",)
                if name == ODE
                else ("recorded_data", "model_output"),
                params_schema=_closed(schema(model)),  # type: ignore[arg-type]
                representative_time=1.0,
                representative_frame="All source content visible on fixed axes and scales.",
                description=DESCRIPTIONS[name],
            )
        )
    return result


def column_roles(template: str, params: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Categorical and numeric source columns, shared with planner/source review."""
    plan = parse(template, params)
    if isinstance(plan, ScalarParams):
        numeric = [plan.x, plan.y] + ([plan.time] if plan.time else [])
        if plan.value_kind == "categorical":
            return [plan.value], numeric
        return [], [*numeric, plan.value]
    if isinstance(plan, TrajectoryParams):
        return [plan.track], [plan.t, plan.x, plan.y]
    if isinstance(plan, MeshParams):
        numeric = [*plan.vertices, plan.value] + ([plan.u, plan.v] if plan.u and plan.v else [])
        return ([plan.region] if plan.region else []), numeric
    if isinstance(plan, CompareParams):
        return [], [plan.x, plan.y, plan.left, plan.right] + ([plan.mask] if plan.mask else [])
    if isinstance(plan, StructureParams):
        return [plan.chain], [plan.residue, plan.x, plan.y, plan.z]
    if isinstance(plan, VolcanoParams):
        return ([plan.label] if plan.label else []), [plan.x, plan.p]
    return [], []


def actions(template: str, params: object) -> list[Action]:
    return list(parse(template, params).actions)


def progress(spec: RenderSpec, frame: int) -> float:
    """Reveal progress in [0, 1]; a still shows everything."""
    if spec.quality == "still":
        return 1.0
    action = actions(spec.template, spec.params)[0]
    at = frame / (spec.timing.frames - 1)
    return min(1.0, max(0.0, (at - action.start) / (action.end - action.start)))


def targets(spec: RenderSpec, frame: int) -> set[str]:
    if spec.quality == "still":
        return set()
    at = frame / (spec.timing.frames - 1)
    return {
        t
        for a in actions(spec.template, spec.params)
        if a.kind == "emphasize" and a.start <= at < a.end
        for t in a.targets
    }


# ---------------------------------------------------------------- compiled sources


def _numbers(columns: dict[str, Array], name: str) -> list[float]:
    if name not in columns:
        raise ValueError(f"Unknown source column: {name}")
    values = columns[name]
    if any(type(v) is not float or not math.isfinite(v) for v in values):
        raise ValueError(f"Column {name} must hold finite numbers")
    return [float(v) for v in values]


def _labels(columns: dict[str, Array], name: str) -> list[str]:
    if name not in columns:
        raise ValueError(f"Unknown source column: {name}")
    result = [format(v, ".12g") if isinstance(v, float) else str(v) for v in columns[name]]
    if any(not v.strip() or len(v) > 24 or not v.isprintable() for v in result):
        raise ValueError("Labels need 1–24 printable characters")
    return result


def _units(metadata: dict[str, Any] | None, names: list[str]) -> dict[str, str]:
    if metadata is None:
        return {}
    details = metadata["columns"]
    units = {name: str(details[name].get("unit") or "") for name in names}
    if any(not unit for unit in units.values()):
        raise ValueError("Every bound source column requires a unit")
    return units


def _same_unit(units: dict[str, str], names: list[str], what: str) -> None:
    if units:
        from menumotion_api.planner.numeric_check import normalize_unit

        if len({normalize_unit(units[n]) for n in names}) != 1:
            raise ValueError(f"{what} columns must share one unit")


def _axis(values: list[float], what: str) -> list[float]:
    """Distinct sorted coordinates with uniform spacing (declared regular geometry)."""
    axis = sorted(set(values))
    if len(axis) < 2 or len(axis) > 400:
        raise ValueError(f"{what} needs 2–400 distinct grid coordinates")
    steps = [b - a for a, b in zip(axis, axis[1:], strict=False)]
    if max(steps) - min(steps) > 1e-6 * max(abs(max(steps)), 1e-300):
        raise ValueError(f"{what} coordinates must be uniformly spaced; no resampling is done")
    return axis


@dataclass(frozen=True)
class GridField:
    xs: list[float]
    ys: list[float]
    layers: tuple[dict[int, float], ...]
    limits: tuple[float, float]
    units: dict[str, str]
    mask: dict[int, float]
    times: tuple[float, ...] = ()
    categories: tuple[str, ...] = ()


def _grid(
    columns: dict[str, Array], x: str, y: str, values: list[str], mask: str | None
) -> tuple[list[float], list[float], list[dict[int, float]], dict[int, float]]:
    xv, yv = _numbers(columns, x), _numbers(columns, y)
    if not 1 <= len(xv) <= MAX_GRID:
        raise ValueError("Grid fields are limited to 50000 cells")
    xs, ys = _axis(xv, "x"), _axis(yv, "y")
    layers: list[dict[int, float]] = [{} for _ in values]
    data = [_numbers(columns, name) for name in values]
    marks: dict[int, float] = {}
    mask_values = _numbers(columns, mask) if mask else []
    for row, (a, b) in enumerate(zip(xv, yv, strict=True)):
        slot = ys.index(b) * len(xs) + xs.index(a)
        if slot in layers[0]:
            raise ValueError("Duplicate grid coordinate; values are never averaged")
        for layer, column in zip(layers, data, strict=True):
            layer[slot] = column[row]
        if mask:
            if mask_values[row] not in (0.0, 1.0):
                raise ValueError("Masks must be binary 0/1")
            marks[slot] = mask_values[row]
    return xs, ys, layers, marks


def _limits(values: list[float]) -> tuple[float, float]:
    low, high = min(values), max(values)
    if low == high:
        low, high = low - 0.5, high + 0.5
    return low, high


@dataclass(frozen=True)
class Tracks:
    names: list[str]
    points: dict[str, list[tuple[float, float, float]]]
    span: tuple[float, float]
    units: dict[str, str]


@dataclass(frozen=True)
class Triangles:
    verts: list[tuple[tuple[float, float], ...]]
    values: list[float]
    regions: list[str]
    vectors: list[tuple[float, float, float, float]]
    limits: tuple[float, float]
    units: dict[str, str]


@dataclass(frozen=True)
class Backbone:
    segments: list[tuple[str, list[int], list[tuple[float, float, float]]]]
    centre: tuple[float, float, float]
    radius: float
    units: dict[str, str]


@dataclass(frozen=True)
class Volcano:
    points: list[tuple[float, float, str, str]]  # (log2FC, -log10 p, category, label)
    order: list[int]  # reveal order: least significant first
    floored: int
    threshold_y: float
    fc: float
    units: dict[str, str]


@dataclass(frozen=True)
class Simulation:
    times: list[float]
    states: dict[str, list[float]]
    resets: int
    reset_times: tuple[float, ...] = ()
    runs: tuple[dict[str, list[float]], ...] = ()  # every stochastic path (runs[0] == states)


def simulate(plan: OdeParams) -> Simulation:
    """Fixed-step RK4 with threshold resets located by bisection on the step."""
    params = {p.name: p.value for p in plan.parameters}
    names = [v.name for v in plan.variables]

    def coefficient(factor: Factor) -> float:
        value = factor.factor
        for name in factor.params:
            value *= params[name]
        return value

    rhs = {v.name: [(coefficient(t), dict(t.powers)) for t in v.rhs] for v in plan.variables}
    noise = {v.name: [(coefficient(t), dict(t.powers)) for t in v.noise] for v in plan.variables}

    def poly(terms: list[tuple[float, dict[str, int]]], state: dict[str, float]) -> float:
        total = 0.0
        for coef, powers in terms:
            term = coef
            for var, power in powers.items():
                term *= state[var] ** power
            total += term
        return total

    def derivative(state: dict[str, float]) -> dict[str, float]:
        out = {}
        for name in names:
            total = poly(rhs[name], state)
            out[name] = total
        return out

    def rk4(state: dict[str, float], h: float) -> dict[str, float]:
        k1 = derivative(state)
        k2 = derivative({n: state[n] + h / 2 * k1[n] for n in names})
        k3 = derivative({n: state[n] + h / 2 * k2[n] for n in names})
        k4 = derivative({n: state[n] + h * k3[n] for n in names})
        return {n: state[n] + h / 6 * (k1[n] + 2 * k2[n] + 2 * k3[n] + k4[n]) for n in names}

    reset = plan.reset
    threshold = coefficient(reset.threshold) if reset else 0.0
    jumps = {k: coefficient(v) for k, v in reset.add.items()} if reset else {}
    state = {v.name: v.initial for v in plan.variables}
    times, states = [0.0], {n: [state[n]] for n in names}
    t, resets, steps = 0.0, 0, round(plan.t_end / plan.step)
    reset_times: list[float] = []
    if plan.method == "euler_maruyama":
        assert plan.seed is not None
        h = plan.step
        runs: list[dict[str, list[float]]] = []
        for path in range(plan.paths):
            rng = random.Random(plan.seed + path)
            current = {v.name: v.initial for v in plan.variables}
            series = {n: [current[n]] for n in names}
            for _ in range(steps):
                drift = derivative(current)
                shocks = {n: rng.gauss(0.0, math.sqrt(h)) for n in names}
                new = {
                    n: current[n] + drift[n] * h + poly(noise[n], current) * shocks[n]
                    for n in names
                }
                if reset and current[reset.variable] < threshold <= new[reset.variable]:
                    new = {n: new[n] + jumps.get(n, 0.0) for n in names}
                    resets += 1
                current = new
                if not all(math.isfinite(current[n]) and abs(current[n]) < 1e12 for n in names):
                    raise ValueError("Stochastic simulation diverged; no curve is drawn")
                for n in names:
                    series[n].append(current[n])
            runs.append(series)
        grid = [i * h for i in range(steps + 1)]
        return Simulation(grid, runs[0], resets, (), tuple(runs))
    if plan.method == "map":
        for _ in range(steps):
            # Simultaneous update: every new value uses the previous state only.
            new = derivative(state)
            if reset and state[reset.variable] < threshold <= new[reset.variable]:
                new = {n: new[n] + jumps.get(n, 0.0) for n in names}
                resets += 1
                reset_times.append(t + 1)
            t += 1
            state = new
            if not all(math.isfinite(state[n]) and abs(state[n]) < 1e12 for n in names):
                raise ValueError("Iteration diverged; no curve is drawn")
            times.append(t)
            for n in names:
                states[n].append(state[n])
        return Simulation(times, states, resets, tuple(reset_times))
    for _ in range(steps):
        h = plan.step
        new = rk4(state, h)
        if reset and state[reset.variable] < threshold <= new[reset.variable]:
            low, high = 0.0, h
            for _ in range(40):
                middle = (low + high) / 2
                if rk4(state, middle)[reset.variable] >= threshold:
                    high = middle
                else:
                    low = middle
            hit = rk4(state, high)
            times.append(t + high)
            for n in names:
                states[n].append(hit[n])
            hit = {n: hit[n] + jumps.get(n, 0.0) for n in names}
            resets += 1
            reset_times.append(t + high)
            if resets > 2000:
                raise ValueError("Reset limit exceeded; check the declared threshold")
            new = rk4(hit, h - high)
        t += h
        state = new
        if not all(math.isfinite(state[n]) and abs(state[n]) < 1e9 for n in names):
            raise ValueError("Simulation diverged; no curve is drawn")
        times.append(t)
        for n in names:
            states[n].append(state[n])
    return Simulation(times, states, resets, tuple(reset_times))


def compile_source(
    columns: dict[str, Array], spec: RenderSpec, metadata: dict[str, Any] | None = None
) -> Any:
    """Validated, render-ready source; every template rejects what it cannot show honestly."""
    plan = parse(spec.template, spec.params)
    if isinstance(plan, OdeParams):
        return simulate(plan)
    categorical, numeric = column_roles(spec.template, dict(spec.params))
    names = categorical + numeric
    if len(set(names)) != len(names):
        raise ValueError("Template roles require distinct source columns")
    units = _units(metadata, names)
    wanted = {t for a in plan.actions for t in a.targets}
    if isinstance(plan, ScalarParams):
        if plan.aspect == "equal":
            _same_unit(units, [plan.x, plan.y], "Equal-aspect axis")
        if wanted - {r.id for r in plan.regions}:
            raise ValueError("Emphasis targets must name declared regions")
        xv, yv = _numbers(columns, plan.x), _numbers(columns, plan.y)
        if not 1 <= len(xv) <= MAX_GRID:
            raise ValueError("Grid fields are limited to 50000 cells")
        categories: tuple[str, ...] = ()
        if plan.value_kind == "categorical":
            labels = _labels(columns, plan.value)
            categories = tuple(sorted(set(labels)))
            if not 2 <= len(categories) <= len(CATEGORY_COLOURS):
                raise ValueError("Categorical maps need 2–10 source categories")
            codes = [float(categories.index(label)) for label in labels]
        else:
            codes = _numbers(columns, plan.value)
        stamps = _numbers(columns, plan.time) if plan.time else [0.0] * len(xv)
        xs, ys = _axis(xv, "x"), _axis(yv, "y")
        snapshots = sorted(set(stamps))
        if len(snapshots) > 60:
            raise ValueError("Field sequences are limited to 60 snapshots")
        layers: list[dict[int, float]] = [{} for _ in snapshots]
        for row, (a, b) in enumerate(zip(xv, yv, strict=True)):
            slot = ys.index(b) * len(xs) + xs.index(a)
            layer = layers[snapshots.index(stamps[row])]
            if slot in layer:
                raise ValueError("Duplicate grid coordinate; values are never averaged")
            layer[slot] = codes[row]
        if plan.time and any(len(layer) != len(xs) * len(ys) for layer in layers):
            raise ValueError("Every snapshot needs a complete grid; nothing is interpolated")
        limits = (
            (-0.5, len(categories) - 0.5)
            if categories
            else _limits([v for layer in layers for v in layer.values()])
        )
        snapshot_times = tuple(snapshots) if plan.time else ()
        return GridField(xs, ys, tuple(layers), limits, units, {}, snapshot_times, categories)
    if isinstance(plan, CompareParams):
        xs, ys, layers, mask = _grid(columns, plan.x, plan.y, [plan.left, plan.right], plan.mask)
        _same_unit(units, [plan.left, plan.right], "Compared field")
        if wanted - ({"mask"} if plan.mask else set()):
            raise ValueError("The only emphasis target is 'mask', and only when a mask is bound")
        if len(layers[0]) != len(xs) * len(ys):
            raise ValueError("Compared fields need a complete grid")
        values = list(layers[0].values()) + list(layers[1].values())
        return GridField(xs, ys, tuple(layers), _limits(values), units, mask)
    if isinstance(plan, TrajectoryParams):
        track, t = _labels(columns, plan.track), _numbers(columns, plan.t)
        x, y = _numbers(columns, plan.x), _numbers(columns, plan.y)
        if not 2 <= len(t) <= MAX_ROWS:
            raise ValueError("Trajectories need 2–6000 rows")
        _same_unit(units, [plan.x, plan.y], "Position")
        points: dict[str, list[tuple[float, float, float]]] = {}
        for row, name in enumerate(track):
            points.setdefault(name, []).append((t[row], x[row], y[row]))
        if len(points) > 6:
            raise ValueError("Readable limit: 6 tracks")
        for name, series in points.items():
            series.sort()
            times = [p[0] for p in series]
            if len(times) < 2 or any(
                not math.isclose(b - a, plan.sampling_interval, rel_tol=1e-6, abs_tol=1e-12)
                for a, b in zip(times, times[1:], strict=False)
            ):
                raise ValueError(
                    f"Track {name} is not sampled at the declared interval; no resampling is done"
                )
        if wanted - set(points):
            raise ValueError("Emphasis targets must name source tracks")
        names_sorted = sorted(points)
        return Tracks(names_sorted, points, (min(t), max(t)), units)
    if isinstance(plan, MeshParams):
        coords = [_numbers(columns, n) for n in plan.vertices]
        values = _numbers(columns, plan.value)
        if not 1 <= len(values) <= MAX_ROWS:
            raise ValueError("Meshes are limited to 6000 triangles")
        _same_unit(units, list(plan.vertices), "Vertex coordinate")
        verts: list[tuple[tuple[float, float], ...]] = []
        for row in range(len(values)):
            (ax_, ay, bx, by, cx, cy) = (c[row] for c in coords)
            if abs((bx - ax_) * (cy - ay) - (cx - ax_) * (by - ay)) <= 1e-12:
                raise ValueError("Degenerate triangle; mesh rows need positive area")
            verts.append(((ax_, ay), (bx, by), (cx, cy)))
        regions = _labels(columns, plan.region) if plan.region else [""] * len(values)
        vectors = []
        if plan.u and plan.v:
            _same_unit(units, [plan.u, plan.v], "Vector component")
            us, vs = _numbers(columns, plan.u), _numbers(columns, plan.v)
            for row, tri in enumerate(verts):
                vectors.append(
                    (sum(p[0] for p in tri) / 3, sum(p[1] for p in tri) / 3, us[row], vs[row])
                )
        if wanted - set(regions):
            raise ValueError("Emphasis targets must name source regions")
        return Triangles(verts, values, regions, vectors, _limits(values), units)
    if isinstance(plan, VolcanoParams):
        fold, pvalues = _numbers(columns, plan.x), _numbers(columns, plan.p)
        if not 2 <= len(fold) <= MAX_GRID:
            raise ValueError("Volcano plots need 2–50000 rows")
        if any(not 0 <= v <= 1 for v in pvalues):
            raise ValueError("Adjusted p-values must lie in [0, 1]")
        if units and units[plan.p] != "1":
            raise ValueError("Adjusted p-values must be dimensionless (unit 1)")
        names = _labels(columns, plan.label) if plan.label else [""] * len(fold)
        if wanted - {"up", "down"}:
            raise ValueError("Volcano emphasis targets are 'up' and/or 'down'")
        volcano_points: list[tuple[float, float, str, str]] = []
        for f, value, name in zip(fold, pvalues, names, strict=True):
            # Strict inequalities, the usual reporting convention (p < a, |log2FC| > b).
            significant = value < plan.p_threshold
            kind = (
                "up"
                if significant and f > plan.fc_threshold
                else "down"
                if significant and f < -plan.fc_threshold
                else "ns"
            )
            volcano_points.append((f, -math.log10(max(value, plan.p_floor)), kind, name))
        order = sorted(range(len(volcano_points)), key=lambda i: (volcano_points[i][1], i))
        floored = sum(1 for v in pvalues if v < plan.p_floor)
        return Volcano(
            volcano_points, order, floored, -math.log10(plan.p_threshold), plan.fc_threshold, units
        )
    assert isinstance(plan, StructureParams)
    chain = _labels(columns, plan.chain)
    residue = _numbers(columns, plan.residue)
    xyz = [_numbers(columns, n) for n in (plan.x, plan.y, plan.z)]
    if not 2 <= len(chain) <= MAX_ROWS:
        raise ValueError("Structures are limited to 2–6000 C-alpha atoms")
    _same_unit(units, [plan.x, plan.y, plan.z], "Coordinate")
    if units and units[plan.x] not in ("Å", "angstrom", "A"):
        raise ValueError("Structure coordinates must be in ångströms")
    chains: dict[str, list[tuple[int, tuple[float, float, float]]]] = {}
    for row, name in enumerate(chain):
        if not residue[row].is_integer():
            raise ValueError("Residue numbers must be integers")
        chains.setdefault(name, []).append(
            (int(residue[row]), (xyz[0][row], xyz[1][row], xyz[2][row]))
        )
    segments = []
    for name in sorted(chains):
        rows = chains[name]
        numbers = [r for r, _ in rows]
        if numbers != sorted(numbers) or len(set(numbers)) != len(numbers):
            raise ValueError("Residues must be unique and ordered within each chain")
        current: list[tuple[int, tuple[float, float, float]]] = []
        for item in rows:
            if current and item[0] != current[-1][0] + 1:  # numbering gap: never bridged
                segments.append((name, [r for r, _ in current], [p for _, p in current]))
                current = []
            current.append(item)
        segments.append((name, [r for r, _ in current], [p for _, p in current]))
    for h in plan.highlights:
        if h.chain not in chains or h.start > h.end:
            raise ValueError("Highlights must name an existing chain and an ordered range")
        present = {r for r, _ in chains[h.chain]}
        if not {h.start, h.end} <= present:
            raise ValueError("Highlight ends must be residues present in the source")
    if wanted - {h.id for h in plan.highlights}:
        raise ValueError("Emphasis targets must name declared highlights")
    all_points = [p for _, _, pts in segments for p in pts]
    centre = tuple(sum(p[i] for p in all_points) / len(all_points) for i in range(3))
    radius = max(math.dist(p, centre) for p in all_points) or 1.0
    return Backbone(segments, centre, radius, units)  # type: ignore[arg-type]


# ---------------------------------------------------------------- expected traces


def _shown(count: int, spec: RenderSpec, frame: int) -> int:
    return min(count, math.floor(progress(spec, frame) * count + 1e-9))


def _project(
    point: tuple[float, float, float], centre: tuple[float, ...], angle: float
) -> tuple[float, float]:
    """Orthographic view after rotating about the vertical (y) axis."""
    x, y, z = (point[i] - centre[i] for i in range(3))
    return (x * math.cos(angle) + z * math.sin(angle), y)


def angle(spec: RenderSpec, frame: int) -> float:
    plan = parse(spec.template, spec.params)
    at = 1.0 if spec.quality == "still" else frame / (spec.timing.frames - 1)
    return math.radians(plan.rotation_degrees * at)


def expected(columns: dict[str, Array], spec: RenderSpec, frame: int) -> Series:
    source = compile_source(columns, spec)
    if isinstance(source, GridField) and source.times:
        count = len(source.times)
        index = count - 1 if spec.quality == "still" else min(count - 1, _shown(count, spec, frame))
        layer = source.layers[index]
        return [
            [(float(slot), layer[slot]) for slot in sorted(layer)],
            [(float(index), source.times[index])],
        ]
    if isinstance(source, GridField):
        plan = parse(spec.template, spec.params)
        sweep = getattr(plan, "sweep", "x")
        count = len(source.xs) if sweep == "x" else len(source.ys)
        shown = _shown(count, spec, frame)
        result: Series = []
        for layer in source.layers:
            visible, hidden = [], []
            for slot in range(len(source.xs) * len(source.ys)):
                row, column = divmod(slot, len(source.xs))
                reached = (column if sweep == "x" else row) < shown
                if reached and slot in layer:
                    visible.append((float(slot), layer[slot]))
                else:
                    hidden.append((float(slot), 1.0))
            result += [visible, hidden]
        if source.mask:
            result.append(sorted(mask_edges(source)))
        return result
    if isinstance(source, Tracks):
        cursor = source.span[0] + (source.span[1] - source.span[0]) * progress(spec, frame)
        return [
            [(x, y) for t, x, y in source.points[name] if t <= cursor + 1e-12]
            for name in source.names
        ]
    if isinstance(source, Triangles):
        order = sorted(range(len(source.values)), key=lambda i: (centroid(source.verts[i]), i))
        shown_set = set(order[: _shown(len(order), spec, frame)])
        tris = [(float(i), source.values[i]) for i in range(len(source.values)) if i in shown_set]
        arrows = [
            (float(i), math.hypot(*source.vectors[i][2:]))
            for i in range(len(source.vectors))
            if i in shown_set
        ]
        return [tris, arrows]
    if isinstance(source, Volcano):
        revealed = set(source.order[: _shown(len(source.order), spec, frame)])
        groups: Series = []
        for kind in ("ns", "up", "down"):
            groups.append(
                [
                    (p[0], p[1])
                    for i, p in enumerate(source.points)
                    if i in revealed and p[2] == kind
                ]
            )
        lines = [(-source.fc, source.threshold_y), (source.fc, source.threshold_y)]
        return [*groups, lines, labelled(source, spec, revealed)]
    if isinstance(source, Backbone):
        view = angle(spec, frame)
        total = sum(len(points) for _, _, points in source.segments)
        remaining = _shown(total, spec, frame)
        result = []
        for _, _, points in source.segments:
            take = min(len(points), remaining)
            remaining -= take
            result.append([_project(p, source.centre, view) for p in points[:take]])
        return result
    assert isinstance(source, Simulation)
    plan = parse(spec.template, spec.params)
    window = [i for i, t in enumerate(source.times) if t >= plan.display_start]
    indices = window[: _shown(len(window), spec, frame)]
    names = [v.name for v in plan.variables]
    runs = source.runs or (source.states,)
    if plan.plot == "phase_plane":
        a, b = names[0], names[1]
        return [[(run[a][i], run[b][i]) for i in indices] for run in runs]
    return [[(source.times[i], run[n][i]) for i in indices] for run in runs for n in names]


def _triangle(path: Any) -> tuple[tuple[float, float], ...]:
    """The three drawn vertices of a mesh polygon, as source-comparable tuples."""
    return tuple((float(p[0]), float(p[1])) for p in path.vertices[:3])


def labelled(source: Volcano, spec: RenderSpec, shown: set[int]) -> list[tuple[float, float]]:
    """Top significant points to annotate, only once every point is revealed."""
    plan = parse(spec.template, spec.params)
    if not plan.label or len(shown) < len(source.points):
        return []
    ranked = sorted(
        (i for i, p in enumerate(source.points) if p[2] != "ns"),
        key=lambda i: (-source.points[i][1], i),
    )
    # Labels are stacked: each must sit at least 12% of the y range away from every
    # label already placed, so text never overlaps whatever the x positions are.
    ys = [p[1] for p in source.points]
    gap = (max(ys) - min(ys)) * 0.12 or 1.0
    chosen: list[int] = []
    for i in ranked:
        if all(abs(source.points[i][1] - source.points[j][1]) > gap for j in chosen):
            chosen.append(i)
        if len(chosen) == plan.top_labels:
            break
    return [(float(i), source.points[i][1]) for i in chosen]


def centroid(tri: tuple[tuple[float, float], ...]) -> float:
    return sum(p[0] for p in tri) / 3


def mask_edges(source: GridField) -> set[tuple[float, float]]:
    """Cell-edge segment midpoints where the mask changes; shared by draw and measure."""
    nx, ny = len(source.xs), len(source.ys)
    dx = source.xs[1] - source.xs[0]
    dy = source.ys[1] - source.ys[0]
    edges = set()
    for slot, value in source.mask.items():
        if value != 1.0:
            continue
        row, column = divmod(slot, nx)
        x, y = source.xs[column], source.ys[row]
        for drow, dcol, mid in (
            (0, 1, (x + dx / 2, y)),
            (0, -1, (x - dx / 2, y)),
            (1, 0, (x, y + dy / 2)),
            (-1, 0, (x, y - dy / 2)),
        ):
            r, c = row + drow, column + dcol
            neighbour = source.mask.get(r * nx + c, 0.0) if 0 <= r < ny and 0 <= c < nx else 0.0
            if neighbour != 1.0:
                edges.add((round(mid[0], 9), round(mid[1], 9)))
    return edges


# ---------------------------------------------------------------- captions


def caption(metadata: dict[str, Any], spec: RenderSpec, columns: dict[str, Array]) -> str:
    from menumotion_agent.adapters.priority_charts import evidence_caption

    if spec.template == ODE:
        plan = parse(spec.template, spec.params)
        method = (
            f"iterated update rule, {plan.t_end:g} {plan.time_unit}"
            if plan.method == "map"
            else f"Euler-Maruyama, seed {plan.seed}, {plan.paths} path(s): one seeded realisation"
            if plan.method == "euler_maruyama"
            else f"RK4, fixed step {plan.step:g} {plan.time_unit}"
        )
        return f"Model output computed from the cited equations; not measured data\n{method}"
    text = evidence_caption(metadata)
    if spec.template == TRAJECTORY:
        plan = parse(spec.template, spec.params)
        return (
            f"{text}; frame: {plan.frame_label}; sampled every "
            f"{plan.sampling_interval:g} {_units(metadata, [plan.t])[plan.t]}"
        )
    if spec.template == STRUCTURE:
        plan = parse(spec.template, spec.params)
        return f"{text}; PDB {plan.pdb_id.upper()} C-alpha trace; numbering gaps not bridged"
    if spec.template == VOLCANO:
        plan = parse(spec.template, spec.params)
        source = compile_source(columns, spec, metadata)
        floored = f"; {source.floored} p = 0 floored at {plan.p_floor:g}" if source.floored else ""
        return (
            f"{text}; y = -log10 {plan.p}{floored}\n"
            f"thresholds |{plan.x}| > {plan.fc_threshold:g}, {plan.p} < {plan.p_threshold:g}"
        )
    if spec.template == SCALAR and spec.params.get("value_kind") == "categorical":
        return text + "; source categories, no interpolation"
    return text + "; source values on a fixed colour scale, no interpolation"


# ---------------------------------------------------------------- drawing


def _unit(units: dict[str, str], name: str) -> str:
    return f"{name} ({units[name]})" if name in units else name


def draw(
    ax: Any, metadata: dict[str, Any], columns: dict[str, Array], spec: RenderSpec, frame: int
) -> None:
    np = importlib.import_module("numpy")
    mpl = importlib.import_module("matplotlib")
    patches = importlib.import_module("matplotlib.patches")
    collections = importlib.import_module("matplotlib.collections")
    plan = parse(spec.template, spec.params)
    source = compile_source(columns, spec, metadata if spec.template != ODE else None)
    trace = expected(columns, spec, frame)
    emphasis = targets(spec, frame)
    scale = spec.resolution[0] / 640
    font = 11 * scale

    def colourbar(mappable: Any, label: str) -> None:
        bar = ax.figure.colorbar(mappable, ax=ax, fraction=0.05, pad=0.03)
        bar.set_label(label, fontsize=font)
        bar.ax.tick_params(labelsize=font)
        bar.ax.yaxis.get_offset_text().set_fontsize(font)

    if isinstance(source, GridField):
        nx, ny = len(source.xs), len(source.ys)
        dx, dy = source.xs[1] - source.xs[0], source.ys[1] - source.ys[0]
        width = nx * dx
        gap = width * 0.08
        image = None
        drawn_sets = [trace[0]] if source.times else trace[0 : 2 * len(source.layers) : 2]
        palette = (
            mpl.colors.ListedColormap(CATEGORY_COLOURS[: len(source.categories)])
            if source.categories
            else mpl.colormaps[CMAP]
        )
        for index, visible in enumerate(drawn_sets):
            data = np.ma.masked_all((ny, nx))
            for slot, value in visible:
                data[int(slot) // nx, int(slot) % nx] = value
            offset = index * (width + gap)
            image = ax.imshow(
                data,
                cmap=palette.with_extremes(bad="#eeeeee"),
                vmin=source.limits[0],
                vmax=source.limits[1],
                interpolation="nearest",
                origin="lower",
                extent=(
                    source.xs[0] - dx / 2 + offset,
                    source.xs[-1] + dx / 2 + offset,
                    source.ys[0] - dy / 2,
                    source.ys[-1] + dy / 2,
                ),
                aspect="equal" if getattr(plan, "aspect", "auto") == "equal" else "auto",
            )
            image.set_gid(f"field-{index}")
        assert image is not None
        if isinstance(plan, CompareParams):
            unit = source.units.get(plan.left, "")
            colourbar(image, f"shared scale ({unit})" if unit else "shared scale")
            ax.set_xlim(source.xs[0] - dx / 2, source.xs[-1] + dx / 2 + width + gap)
            # Both panels share source coordinates: label the right panel's ticks with
            # the same x values instead of the drawing offset.
            ticks = [source.xs[0], source.xs[len(source.xs) // 2], source.xs[-1]]
            ax.set_xticks(
                [*ticks, *(t + width + gap for t in ticks)],
                [f"{t:g}" for t in ticks] * 2,
            )
            for index, label in enumerate((plan.left_label, plan.right_label)):
                ax.text(
                    source.xs[0] - dx / 2 + index * (width + gap) + width / 2,
                    source.ys[-1] + dy / 2,
                    label,
                    ha="center",
                    va="bottom",
                    fontsize=font,
                    gid="panel-label",
                )
            segments = []
            for index in range(2 if plan.mask else 0):
                offset = index * (width + gap)
                for mx, my in trace[-1]:
                    # A midpoint on a cell-centre column lies on a horizontal cell edge.
                    if any(math.isclose(mx, x, abs_tol=1e-9) for x in source.xs):
                        segments.append([(mx - dx / 2 + offset, my), (mx + dx / 2 + offset, my)])
                    else:
                        segments.append([(mx + offset, my - dy / 2), (mx + offset, my + dy / 2)])
            outline = collections.LineCollection(
                segments if plan.mask else [],
                colors=EMPHASIS if "mask" in emphasis else "white",
                linewidths=(3.0 if "mask" in emphasis else 1.4) * scale,
            )
            outline.set_gid("mask-outline")
            ax.add_collection(outline)
            ax.set_xlabel(_unit(source.units, plan.x), fontsize=font, parse_math=False)
            ax.set_ylabel(_unit(source.units, plan.y), fontsize=font, parse_math=False)
        else:
            assert isinstance(plan, ScalarParams)
            if source.categories:
                handles = [
                    patches.Patch(facecolor=CATEGORY_COLOURS[i], edgecolor="black", label=name)
                    for i, name in enumerate(source.categories)
                ]
                legend = ax.legend(
                    handles=handles,
                    loc="upper left",
                    bbox_to_anchor=(1.01, 1),
                    fontsize=font * 0.85,
                    title=plan.value,
                    title_fontsize=font * 0.85,
                )
                for text in [legend.get_title(), *legend.get_texts()]:
                    text.set_parse_math(False)
            else:
                colourbar(image, _unit(source.units, plan.value))
            if source.times:
                index = int(trace[1][0][0])
                unit = source.units.get(plan.time or "", "")
                ax.text(
                    0.02,
                    0.97,
                    f"t = {source.times[index]:g} {unit}".rstrip(),
                    transform=ax.transAxes,
                    fontsize=font,
                    va="top",
                    color="white",
                    gid="time-label",
                    bbox={"facecolor": "black", "alpha": 0.55, "edgecolor": "none"},
                )
            for region in plan.regions:
                if region.id in emphasis:
                    ax.add_patch(
                        patches.Rectangle(
                            (region.x0, region.y0),
                            region.x1 - region.x0,
                            region.y1 - region.y0,
                            fill=False,
                            edgecolor=EMPHASIS,
                            linewidth=3 * scale,
                            gid=f"region-{region.id}",
                        )
                    )
            ax.set_xlabel(_unit(source.units, plan.x), fontsize=font, parse_math=False)
            ax.set_ylabel(_unit(source.units, plan.y), fontsize=font, parse_math=False)
    elif isinstance(source, Tracks):
        assert isinstance(plan, TrajectoryParams)
        every = [p for name in source.names for p in source.points[name]]
        xs_all, ys_all = [p[1] for p in every], [p[2] for p in every]
        pad_x = (max(xs_all) - min(xs_all)) * 0.08 or 1.0
        pad_y = (max(ys_all) - min(ys_all)) * 0.08 or 1.0
        for index, (name, points) in enumerate(zip(source.names, trace, strict=True)):
            selected = name in emphasis
            line = ax.plot(
                [p[0] for p in points],
                [p[1] for p in points],
                color=PALETTE[index % len(PALETTE)],
                linewidth=(3.2 if selected else 1.6) * scale,
                label=name,
            )[0]
            line.set_gid(f"track-{index}")
        ax.set_xlim(min(xs_all) - pad_x, max(xs_all) + pad_x)
        ax.set_ylim(min(ys_all) - pad_y, max(ys_all) + pad_y)
        ax.set_aspect("equal", adjustable="box")
        ax.set_xlabel(_unit(source.units, plan.x), fontsize=font, parse_math=False)
        ax.set_ylabel(_unit(source.units, plan.y), fontsize=font, parse_math=False)
        legend = ax.legend(
            loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=font, title=plan.track
        )
        for text in [legend.get_title(), *legend.get_texts()]:
            text.set_parse_math(False)
    elif isinstance(source, Triangles):
        assert isinstance(plan, MeshParams)
        shown = [int(slot) for slot, _ in trace[0]]
        mesh = collections.PolyCollection(
            [source.verts[i] for i in shown],
            array=np.array([source.values[i] for i in shown], dtype=float),
            cmap=mpl.colormaps[CMAP],
            edgecolors="#555555",
            linewidths=0.3 * scale,
        )
        mesh.set_clim(*source.limits)
        mesh.set_gid("mesh")
        ax.add_collection(mesh)
        colourbar(mesh, _unit(source.units, plan.value))
        emphasized = [i for i in shown if source.regions[i] in emphasis]
        outline = collections.PolyCollection(
            [source.verts[i] for i in emphasized],
            facecolors="none",
            edgecolors=EMPHASIS,
            linewidths=2.4 * scale,
        )
        outline.set_gid("mesh-emphasis")
        ax.add_collection(outline)
        if source.vectors:
            arrows = [int(slot) for slot, _ in trace[1]]
            if arrows:
                quiver = ax.quiver(
                    [source.vectors[i][0] for i in arrows],
                    [source.vectors[i][1] for i in arrows],
                    [source.vectors[i][2] for i in arrows],
                    [source.vectors[i][3] for i in arrows],
                    color="white",
                    edgecolor="black",
                    linewidth=0.4,
                )
                quiver.set_gid("vectors")
        xs = [p[0] for tri in source.verts for p in tri]
        ys = [p[1] for tri in source.verts for p in tri]
        ax.set_xlim(min(xs), max(xs))
        ax.set_ylim(min(ys), max(ys))
        ax.set_aspect("equal", adjustable="box")
        unit = source.units.get(plan.vertices[0], "")
        ax.set_xlabel(f"x ({unit})" if unit else "x", fontsize=font, parse_math=False)
        ax.set_ylabel(f"y ({unit})" if unit else "y", fontsize=font, parse_math=False)
    elif isinstance(source, Volcano):
        assert isinstance(plan, VolcanoParams)
        colours = {"ns": "#999999", "up": "#D55E00", "down": "#0072B2"}
        for kind, points in zip(("ns", "up", "down"), trace[:3], strict=True):
            big = kind in emphasis
            dots = ax.scatter(
                [p[0] for p in points],
                [p[1] for p in points],
                s=(26 if big else 9) * scale,
                color=colours[kind],
                alpha=0.55 if kind == "ns" else 0.9,
                linewidths=0,
                label=f"{'n.s.' if kind == 'ns' else kind} ({len(points)})",
            )
            dots.set_gid(f"volcano-{kind}")
        for x in (-source.fc, source.fc):
            ax.axvline(x, color="#333333", linestyle="--", linewidth=0.8 * scale, gid="fc-line")
        ax.axhline(
            source.threshold_y, color="#333333", linestyle="--", linewidth=0.8 * scale, gid="p-line"
        )
        for slot, y in trace[4]:
            point = source.points[int(slot)]
            ax.annotate(
                point[3],
                (point[0], y),
                xytext=(4, 4),
                textcoords="offset points",
                fontsize=font * 0.8,
                gid=f"label-{int(slot)}",
            )
        xs = [p[0] for p in source.points]
        ys = [p[1] for p in source.points]
        span = max(abs(min(xs)), abs(max(xs)), source.fc) * 1.08
        ax.set_xlim(-span, span)
        ax.set_ylim(0, max(max(ys), source.threshold_y) * 1.08)
        unit = source.units.get(plan.x, "")
        ax.set_xlabel(f"{plan.x} ({unit})" if unit else plan.x, fontsize=font, parse_math=False)
        ax.set_ylabel(f"-log10 {plan.p}", fontsize=font, parse_math=False)
        legend = ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=font * 0.85)
        for text in legend.get_texts():
            text.set_parse_math(False)
    elif isinstance(source, Backbone):
        assert isinstance(plan, StructureParams)
        view = angle(spec, frame)
        limit = source.radius * 1.08
        highlighted = [h for h in plan.highlights if h.id in emphasis]
        for index, ((chain, residues, _), points) in enumerate(
            zip(source.segments, trace, strict=True)
        ):
            line = ax.plot(
                [p[0] for p in points],
                [p[1] for p in points],
                color=PALETTE[
                    sorted({c for c, _, _ in source.segments}).index(chain) % len(PALETTE)
                ],
                linewidth=1.4 * scale,
            )[0]
            line.set_gid(f"segment-{index}")
            for h in highlighted:
                if h.chain != chain:
                    continue
                chosen = [
                    p for r, p in zip(residues, points, strict=False) if h.start <= r <= h.end
                ]
                if chosen:
                    mark = ax.plot(
                        [p[0] for p in chosen],
                        [p[1] for p in chosen],
                        color=EMPHASIS,
                        linewidth=4 * scale,
                    )[0]
                    mark.set_gid(f"highlight-{h.id}-{index}")
        ax.set_xlim(-limit, limit)
        ax.set_ylim(-limit, limit)
        ax.set_aspect("equal", adjustable="box")
        unit = source.units.get(plan.x, "Å")
        ax.set_xlabel(f"projected x ({unit})", fontsize=font, parse_math=False)
        ax.set_ylabel(f"y ({unit})", fontsize=font, parse_math=False)
        ax.text(
            0.02,
            0.97,
            f"rotation {math.degrees(view):.0f}°",
            transform=ax.transAxes,
            fontsize=font,
            va="top",
            gid="rotation",
        )
    else:
        assert isinstance(plan, OdeParams) and isinstance(source, Simulation)
        names = [v.name for v in plan.variables]
        units = {v.name: v.unit for v in plan.variables}
        if plan.plot == "phase_plane":
            a, b = names[0], names[1]
            for index, points in enumerate(trace):
                line = ax.plot(
                    [p[0] for p in points],
                    [p[1] for p in points],
                    color=PALETTE[index % len(PALETTE)],
                    alpha=1.0 if index == 0 else 0.6,
                    linewidth=(3 if emphasis else 1.6) * scale,
                )[0]
                line.set_gid(f"trace-{index}")
            window = [i for i, t in enumerate(source.times) if t >= plan.display_start]
            runs = source.runs or (source.states,)
            values_x = [run[a][i] for run in runs for i in window]
            values_y = [run[b][i] for run in runs for i in window]
            ax.set_xlabel(f"{a} ({units[a]})", fontsize=font, parse_math=False)
            ax.set_ylabel(f"{b} ({units[b]})", fontsize=font, parse_math=False)
        else:
            for index, points in enumerate(trace):
                name, path = names[index % len(names)], index // len(names)
                line = ax.plot(
                    [p[0] for p in points],
                    [p[1] for p in points],
                    color=PALETTE[(index % len(names)) % len(PALETTE)],
                    alpha=1.0 if path == 0 else 0.55,
                    linewidth=(3 if name in emphasis else 1.6) * scale,
                    label=f"{name} ({units[name]})" if path == 0 else None,
                )[0]
                line.set_gid(f"trace-{index}")
            window = [i for i, t in enumerate(source.times) if t >= plan.display_start]
            runs = source.runs or (source.states,)
            values_x = [source.times[i] for i in window]
            values_y = [run[n][i] for run in runs for n in names for i in window]
            ax.set_xlabel(f"t ({plan.time_unit})", fontsize=font, parse_math=False)
            ax.set_ylabel(", ".join(names), fontsize=font, parse_math=False)
            legend = ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=font)
            for text in legend.get_texts():
                text.set_parse_math(False)
        pad = (max(values_y) - min(values_y)) * 0.06 or 1.0
        ax.set_xlim(min(values_x), max(values_x))
        ax.set_ylim(min(values_y) - pad, max(values_y) + pad)
    ax.tick_params(labelsize=font)
    ax.xaxis.get_offset_text().set_fontsize(font)
    ax.yaxis.get_offset_text().set_fontsize(font)


# ---------------------------------------------------------------- measurement


def measure(ax: Any, columns: dict[str, Array], spec: RenderSpec, frame: int) -> Series:
    """Read the drawn artists back so the adapter can compare them with ``expected``."""
    np = importlib.import_module("numpy")
    source = compile_source(columns, spec)
    emphasis = targets(spec, frame)
    scale = spec.resolution[0] / 640
    if isinstance(source, GridField):
        plan = parse(spec.template, spec.params)
        expected_images = 1 if source.times else len(source.layers)
        if len(ax.images) != expected_images:
            raise ValueError("Field image count differs")
        result: Series = []
        for image in ax.images:
            if tuple(image.get_clim()) != source.limits:
                raise ValueError("Field colour scale differs")
            array = image.get_array()
            if array.shape != (len(source.ys), len(source.xs)):
                raise ValueError("Field geometry differs")
            mask = np.ma.getmaskarray(array)
            visible, hidden = [], []
            for slot in range(len(source.xs) * len(source.ys)):
                row, column = divmod(slot, len(source.xs))
                if bool(mask[row, column]):
                    hidden.append((float(slot), 1.0))
                else:
                    visible.append((float(slot), float(array[row, column])))
            result += [visible] if source.times else [visible, hidden]
        if source.times:
            # Units come from metadata, which measure does not receive; match the value.
            labels = [t.get_text() for t in ax.texts if t.get_gid() == "time-label"]
            labelled = [
                (float(i), t)
                for i, t in enumerate(source.times)
                if len(labels) == 1
                and (labels[0] == f"t = {t:g}" or labels[0].startswith(f"t = {t:g} "))
            ]
            if len(labelled) != 1:
                raise ValueError("Snapshot time label differs")
            result.append(labelled)
        if isinstance(plan, CompareParams) and not plan.mask:
            if any(c.get_segments() for c in ax.collections if c.get_gid() == "mask-outline"):
                raise ValueError("No mask is bound, so none may be drawn")
        elif source.mask:
            outlines = [c for c in ax.collections if c.get_gid() == "mask-outline"]
            if len(outlines) != 1:
                raise ValueError("Mask outline missing")
            outline = outlines[0]
            width = 3.0 if "mask" in emphasis else 1.4
            if not math.isclose(float(outline.get_linewidths()[0]), width * scale):
                raise ValueError("Mask emphasis differs from the approved action")
            nx = len(source.xs)
            dx = source.xs[1] - source.xs[0]
            span = nx * dx * 1.08
            if len(outline.get_segments()) != 2 * len(mask_edges(source)):
                raise ValueError("Mask outline must appear on both panels")
            mids = set()
            for segment in outline.get_segments():
                (x0, y0), (x1, y1) = segment
                mx, my = (x0 + x1) / 2, (y0 + y1) / 2
                if mx > source.xs[-1] + dx / 2 + 1e-9:
                    mx -= span
                mids.add((round(mx, 9), round(my, 9)))
            result.append(sorted(mids))
        else:
            drawn = {p.get_gid() for p in ax.patches}
            wanted = {f"region-{r.id}" for r in plan.regions if r.id in emphasis}
            if drawn != wanted:
                raise ValueError("Region emphasis differs from the approved action")
        return result
    if isinstance(source, Tracks):
        lines = sorted(
            (line for line in ax.lines if (line.get_gid() or "").startswith("track-")),
            key=lambda line: int(line.get_gid().split("-")[1]),
        )
        if len(lines) != len(source.names):
            raise ValueError("Track count differs")
        result = []
        for name, line in zip(source.names, lines, strict=True):
            width = (3.2 if name in emphasis else 1.6) * scale
            if not math.isclose(line.get_linewidth(), width):
                raise ValueError("Track emphasis differs from the approved action")
            result.append(
                [
                    (float(a), float(b))
                    for a, b in zip(line.get_xdata(), line.get_ydata(), strict=True)
                ]
            )
        return result
    if isinstance(source, Triangles):
        meshes = [c for c in ax.collections if c.get_gid() == "mesh"]
        if len(meshes) != 1:
            raise ValueError("Mesh collection missing")
        values = [float(v) for v in meshes[0].get_array()]
        paths = meshes[0].get_paths()
        tris = []
        for path, value in zip(paths, values, strict=True):
            index = source.verts.index(_triangle(path))
            tris.append((float(index), value))
        if tuple(meshes[0].get_clim()) != source.limits:
            raise ValueError("Mesh colour scale differs")
        outline = [c for c in ax.collections if c.get_gid() == "mesh-emphasis"]
        emphasized = {
            source.verts.index(_triangle(path))
            for path in (outline[0].get_paths() if outline else [])
        }
        shown = {int(i) for i, _ in tris}
        if emphasized != {i for i in shown if source.regions[i] in emphasis}:
            raise ValueError("Mesh emphasis differs from the approved action")
        arrows = []
        quivers = [c for c in ax.collections if c.get_gid() == "vectors"]
        for quiver in quivers:
            for (x, y), u, v in zip(quiver.get_offsets(), quiver.U, quiver.V, strict=True):
                index = next(
                    i
                    for i, vec in enumerate(source.vectors)
                    if math.isclose(vec[0], x) and math.isclose(vec[1], y)
                )
                arrows.append((float(index), math.hypot(float(u), float(v))))
        return [sorted(tris), sorted(arrows)]
    if isinstance(source, Volcano):
        emphasis_set = emphasis
        result = []
        for kind in ("ns", "up", "down"):
            found = [c for c in ax.collections if c.get_gid() == f"volcano-{kind}"]
            if len(found) != 1:
                raise ValueError("Volcano category layer missing")
            size = (26 if kind in emphasis_set else 9) * scale
            offsets = found[0].get_offsets()
            if len(offsets) and not math.isclose(float(found[0].get_sizes()[0]), size):
                raise ValueError("Volcano emphasis differs from the approved action")
            result.append([(float(x), float(y)) for x, y in offsets])
        verticals = sorted(
            float(line.get_xdata()[0]) for line in ax.lines if line.get_gid() == "fc-line"
        )
        horizontal = [float(line.get_ydata()[0]) for line in ax.lines if line.get_gid() == "p-line"]
        if len(verticals) != 2 or len(horizontal) != 1:
            raise ValueError("Volcano threshold lines differ")
        result.append([(verticals[0], horizontal[0]), (verticals[1], horizontal[0])])
        labels = []
        for text in ax.texts:
            gid = text.get_gid() or ""
            if gid.startswith("label-"):
                index = int(gid.split("-")[1])
                if text.get_text() != source.points[index][3]:
                    raise ValueError("Volcano label text differs from the source")
                labels.append((float(index), float(text.xy[1])))
        result.append(labels)
        return result
    if isinstance(source, Backbone):
        segments = sorted(
            (line for line in ax.lines if (line.get_gid() or "").startswith("segment-")),
            key=lambda line: int(line.get_gid().split("-")[1]),
        )
        if len(segments) != len(source.segments):
            raise ValueError("Backbone segment count differs")
        plan = parse(spec.template, spec.params)
        marks = {
            line.get_gid().split("-")[1]
            for line in ax.lines
            if (line.get_gid() or "").startswith("highlight-")
        }
        expected_marks = {h.id for h in plan.highlights if h.id in emphasis}
        if not marks <= expected_marks:
            raise ValueError("Highlights differ from the approved action")
        return [
            [(float(a), float(b)) for a, b in zip(line.get_xdata(), line.get_ydata(), strict=True)]
            for line in segments
        ]
    lines = sorted(
        (line for line in ax.lines if (line.get_gid() or "").startswith("trace-")),
        key=lambda line: int(line.get_gid().split("-")[1]),
    )
    return [
        [(float(a), float(b)) for a, b in zip(line.get_xdata(), line.get_ydata(), strict=True)]
        for line in lines
    ]
