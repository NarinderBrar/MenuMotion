"""A bounded cited affine model: rearrange algebraically, then reveal its computed curve.

No expression evaluator or generated code. The only supported source is y = a x + b
with finite numeric coefficients. Rearrangement is deterministic and a must be nonzero.
"""

import re
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from menumotion_agent.adapters.cargo_actions import params_schema
from menumotion_agent.adapters.equation_actions import normalized
from menumotion_agent.adapters.layout import equation_checks, text_fit, tier_settings
from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.models import Check, Contract, RenderSpec

TEMPLATE = "linear_model_explain@1"
Number = Annotated[float, Field(ge=-1e6, le=1e6)]


class ModelAction(Contract):
    id: Annotated[str, Field(min_length=1, max_length=40)]
    kind: Literal["rearrange", "plot"]
    targets: list[str] = Field(min_length=1, max_length=1)
    label: Literal[""]
    start: Annotated[float, Field(ge=0, le=1)]
    end: Annotated[float, Field(ge=0, le=1)]
    after: list[str] = Field(max_length=1)
    narration_anchor: Annotated[str, Field(min_length=1, max_length=160)]


def number_text(value: float) -> str:
    return format(Decimal(str(value)), "f")


class ModelPlan(Contract):
    version: Literal["linear-model-actions-v1"]
    equation_id: Annotated[str, Field(min_length=1, max_length=128)]
    slope: Number
    intercept: Number
    x_range: list[Number] = Field(min_length=2, max_length=2)
    x_unit: Annotated[str, Field(min_length=1, max_length=16)]
    y_unit: Annotated[str, Field(min_length=1, max_length=16)]
    actions: list[ModelAction] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def executable(self) -> Self:
        if abs(self.slope) < 1e-6 or self.x_range[1] - self.x_range[0] < 1e-6:
            raise ValueError("Use a nonzero slope and an increasing finite x domain")
        if any(len(number_text(v)) > 16 for v in (self.slope, self.intercept)):
            raise ValueError("Coefficients exceed the readable decimal representation")
        ys = [self.slope * x + self.intercept for x in self.x_range]
        if abs(ys[1] - ys[0]) < 1e-6 * max(1, *(abs(y) for y in ys)):
            raise ValueError("Model domain must yield a numerically readable y range")
        if [a.kind for a in self.actions] != ["rearrange", "plot"]:
            raise ValueError("Rearrange the cited equation, then plot its computed curve")
        first, last = self.actions
        if first.id == last.id or first.narration_anchor == last.narration_anchor:
            raise ValueError("Action IDs and narration anchors must be distinct")
        if first.after or last.after != [first.id]:
            raise ValueError("Plot depends on the preceding rearrangement")
        if first.targets != ["equation"] or last.targets != ["curve"]:
            raise ValueError("Model actions target the fixed equation and curve objects")
        previous = 0.05
        for action in self.actions:
            if action.start < previous or action.end - action.start < 0.1:
                raise ValueError("Actions require ordered windows and reading holds")
            previous = action.end
        if previous > 0.95:
            raise ValueError("Reserve a final reading hold")
        return self


def expression(plan: ModelPlan) -> str:
    return f"y = {number_text(plan.slope)} x + ({number_text(plan.intercept)})"


def source_errors(plan: ModelPlan, source: str, narration: str | None = None) -> list[str]:
    errors = []
    # A closed numeric grammar, not an evaluator. Decimal comparison prevents rounded
    # displayed coefficients from binding a different curve. No functions or symbols.
    number = r"[+-]?(?:[0-9]{1,16}(?:\.[0-9]{0,16})?|\.[0-9]{1,16})(?:[eE][+-]?[0-9]{1,3})?"
    match = re.fullmatch(rf"y=({number})x([+-])(?:\(({number})\)|({number}))", normalized(source))
    coefficients = None
    if match is not None:
        a, sign, wrapped, bare = match.groups()
        b = Decimal(wrapped or bare) * (-1 if sign == "-" else 1)
        coefficients = (Decimal(a), b)
    if coefficients != (Decimal(str(plan.slope)), Decimal(str(plan.intercept))):
        errors.append("Linear model coefficients must reproduce the cited equation exactly")
    if any(not c.passed for c in equation_checks(source)):
        errors.append("Invalid source equation")
    if narration is not None:
        previous = -1
        for action in plan.actions:
            index = narration.find(action.narration_anchor)
            if narration.count(action.narration_anchor) != 1 or index <= previous:
                errors.append("Model actions require exact, unique narration anchors in order")
            previous = index
    return errors


def template() -> TemplateDef:
    return TemplateDef(
        name=TEMPLATE,
        data="equation",
        description="Cited affine model y = a x + (b), numeric nonzero a. Show subtract-b "
        "then divide-by-a derivation of x; reveal a computed y(x) curve on fixed labelled "
        "axes. No fitted or measured data, arbitrary expressions or extrapolation claims.",
        params_schema=params_schema(ModelPlan),
        allowed_labels=("model_output",),
        representative_time=1.0,
        representative_frame="Cited equation, rearranged x and complete computed curve.",
    )


def checks(spec: RenderSpec) -> list[Check]:
    try:
        plan = ModelPlan.model_validate(spec.params)
        if any(not unit.isprintable() for unit in (plan.x_unit, plan.y_unit)):
            raise ValueError("Units must be printable")
        width, height = spec.resolution
        for unit in (plan.x_unit, plan.y_unit):
            if not text_fit(
                unit,
                width * 0.25,
                height * 0.1,
                28 * 1.81 * width / 1920,
                tier_settings(spec.quality).min_font,
                1,
            ):
                raise ValueError("Model unit label exceeds its readable box")
        if spec.quality != "still":
            n = spec.timing.frames - 1
            if any((a.end - a.start) * n < 3 for a in plan.actions):
                raise ValueError("Model actions need three frame intervals")
            if min(plan.actions[0].start, 1 - plan.actions[-1].end) * n < 1:
                raise ValueError("Model initial/final holds need visible frames")
    except ValueError as error:
        return [Check(code="linear_model_plan", passed=False, message=str(error).splitlines()[0])]
    return [
        Check(
            code="linear_model_plan",
            passed=True,
            message="Bounded affine derivation, fixed axes, action order and holds checked",
        )
    ]


def state_at(plan: ModelPlan, at: float) -> dict[str, Any]:
    derive, plot = plan.actions
    progress = min(1.0, max(0.0, (at - derive.start) / (derive.end - derive.start)))
    return {
        "step": 0 if progress < 0.5 else 1 if progress < 1 else 2,
        "curve": min(1.0, max(0.0, (at - plot.start) / (plot.end - plot.start))),
    }


def frame(m: Any, spec: RenderSpec, at: float) -> list[Any]:
    plan = ModelPlan.model_validate(spec.params)
    state = state_at(plan, at)
    result = []
    a, b = plan.slope, plan.intercept
    a_text, b_text = number_text(a), number_text(b)
    formulas = [
        expression(plan),
        f"y - ({b_text}) = {a_text} x",
        rf"x = \frac{{y - ({b_text})}}{{{a_text}}}",
    ]
    for index, formula in enumerate(formulas[: state["step"] + 1]):
        item = m.MathTex(formula, font_size=38).move_to([-4.4, 2.3 - index * 1.7, 0])
        if item.width > 6.2 or item.height > 1.4:
            raise ValueError("Model equation exceeds its readable box")
        result.append(item)
    x0, x1 = plan.x_range
    ys = [a * x0 + b, a * x1 + b]
    lo, hi = min(ys), max(ys)
    margin = (hi - lo) * 0.1
    axes = m.Axes(
        x_range=[x0, x1, (x1 - x0) / 4],
        y_range=[lo - margin, hi + margin, (hi - lo + 2 * margin) / 4],
        x_length=6,
        y_length=4.4,
        tips=False,
        axis_config={"include_numbers": True, "font_size": 24},
    )
    axes.move_to([3.5, 0.4, 0])
    result.append(axes)
    for label, x, y in ((f"x ({plan.x_unit})", 3.5, -2.4), (f"y ({plan.y_unit})", 3.5, 3.2)):
        result.append(m.Text(label, font_size=26).move_to([x, y, 0]))
    p = state["curve"]
    if p > 0:
        result.append(
            m.Line(
                axes.c2p(x0, a * x0 + b),
                axes.c2p(x0 + p * (x1 - x0), a * (x0 + p * (x1 - x0)) + b),
                color="#56B4E9",
                stroke_width=5,
            )
        )
    result.append(
        m.Text(
            "Computed model · selected domain · no measurements", font_size=26, color="#94a3b8"
        ).move_to([0, -3.9, 0])
    )
    return result
