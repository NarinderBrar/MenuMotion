"""Cited equations explained term by term: one plan drives still, preview and final.

The planner splits the cited expression into ordered terms. Their concatenation must
equal the cited expression (ignoring whitespace), so no term can be invented, dropped
or reordered. Highlight labels must be quoted verbatim from the narration, so the
screen never states an explanation the narration does not. Times are shot fractions;
narration anchors identify intended beats, not word-level forced alignment.
"""

from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from pydantic import Field, ValidationError, model_validator

from menumotion_agent.adapters.layout import equation_checks, text_fit, tier_settings
from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.models import Check, Contract, RenderSpec

TEMPLATE = "equation_explain@1"
Id = Annotated[str, Field(min_length=1, max_length=40)]
Fraction = Annotated[float, Field(ge=0, le=1)]
ACCENT, DIM = "#fbbf24", 0.35


class Term(Contract):
    id: Id
    latex: Annotated[str, Field(min_length=1, max_length=400)]


class EquationAction(Contract):
    id: Id
    kind: Literal["reveal", "highlight"]
    targets: list[Id] = Field(max_length=1)
    label: Annotated[str, Field(max_length=40)]
    start: Fraction
    end: Fraction
    after: list[Id] = Field(max_length=1)
    narration_anchor: Annotated[str, Field(min_length=1, max_length=160)]


class EquationPlan(Contract):
    version: Literal["equation-actions-v1"]
    equation_id: Annotated[str, Field(min_length=1, max_length=128)]
    terms: list[Term] = Field(min_length=2, max_length=6)
    actions: list[EquationAction] = Field(min_length=2, max_length=4)

    @model_validator(mode="after")
    def executable(self) -> Self:
        terms = [t.id for t in self.terms]
        ids = [a.id for a in self.actions]
        if len(set(terms)) != len(terms) or len(set(ids)) != len(ids):
            raise ValueError("Term and action IDs must be unique")
        if len({a.narration_anchor for a in self.actions}) != len(self.actions):
            raise ValueError("Each action requires a distinct narration anchor")
        first = self.actions[0]
        if first.kind != "reveal" or first.targets or first.after or first.label:
            raise ValueError("First action reveals every term, without targets or label")
        previous = 0.05
        for index, action in enumerate(self.actions):
            if index and (
                action.kind != "highlight"
                or len(action.targets) != 1
                or action.targets[0] not in terms
                or not action.label.strip()
                or action.after != [ids[index - 1]]
            ):
                raise ValueError(
                    "Highlights name one existing term, a label, and the preceding action"
                )
            if action.start < previous or action.end - action.start < 0.05:
                raise ValueError("Actions need ordered, non-overlapping positive windows")
            previous = action.end
        if previous > 0.95:
            raise ValueError("Reserve an initial and final reading hold of at least five percent")
        return self


def normalized(text: str) -> str:
    return "".join(text.split())


def term_errors(plan: EquationPlan, expression: str) -> list[str]:
    """The terms must reproduce the cited expression and each be a safe LaTeX group."""
    errors = []
    if normalized("".join(t.latex for t in plan.terms)) != normalized(expression):
        errors.append("Terms must split the cited expression exactly, in order")
    for term in plan.terms:
        depth = 0
        for char in term.latex:
            depth += {"{": 1, "}": -1}.get(char, 0)
            if depth < 0:
                break
        if depth != 0 or not all(c.passed for c in equation_checks(term.latex)):
            errors.append(f"Term {term.id} must be balanced, bounded math-only LaTeX")
    return errors


def narration_errors(plan: EquationPlan, narration: str) -> list[str]:
    errors = []
    previous = -1
    for action in plan.actions:
        position = narration.find(action.narration_anchor)
        if narration.count(action.narration_anchor) != 1 or position <= previous:
            errors.append(f"Action {action.id} needs an exact, unique narration anchor in order")
        previous = position
        if action.label and action.label not in narration:
            errors.append(f"Highlight label for {action.id} must be quoted from the narration")
    return errors


def template() -> TemplateDef:
    from menumotion_agent.adapters.cargo_actions import params_schema

    return TemplateDef(
        name=TEMPLATE,
        data="equation",
        description="Reveal a cited equation's terms, then highlight one term at a time with a "
        "label quoted from the narration. Terms must split the cited expression exactly.",
        params_schema=params_schema(EquationPlan),
        allowed_labels=("model_output", "illustration"),
        representative_time=1.0,
        representative_frame="Complete equation, every term visible, no highlight.",
    )


def checks(spec: RenderSpec) -> list[Check]:
    try:
        plan = EquationPlan.model_validate(spec.params)
        width, height = spec.resolution
        minimum = tier_settings(spec.quality).min_font
        font = 34 * 1.81 * width / 1920
        for action in plan.actions[1:]:
            if not text_fit(action.label, width * 0.8, height * 0.12, font, minimum, 1):
                raise ValueError("Highlight label does not fit its readable box")
        if spec.quality != "still":
            n = spec.timing.frames - 1
            if n < 1 or any((a.end - a.start) * n < 2 for a in plan.actions):
                raise ValueError("Action windows require at least two frame intervals")
            if plan.actions[0].start * n < 1 or (1 - plan.actions[-1].end) * n < 1:
                raise ValueError("Initial and final holds require visible frames")
    except (ValueError, ValidationError) as error:
        return [
            Check(code="equation_action_plan", passed=False, message=str(error).splitlines()[0])
        ]
    return [
        Check(
            code="equation_action_plan",
            passed=True,
            message="Ordered reveal/highlight windows, term targets, labels and holds validated",
        )
    ]


@dataclass(frozen=True)
class State:
    visible: tuple[float, ...]  # per-term opacity, 0..1
    highlighted: str | None
    label: str


def state_at(plan: EquationPlan, at: float) -> State:
    reveal = plan.actions[0]
    count = len(plan.terms)
    p = min(1.0, max(0.0, (at - reveal.start) / (reveal.end - reveal.start)))
    # Terms enter left to right; each fades in over its share of the reveal window.
    visible = tuple(min(1.0, max(0.0, p * count - index)) for index in range(count))
    active = next(
        (a for a in plan.actions[1:] if a.start <= at < a.end),
        None,
    )
    return State(
        visible,
        active.targets[0] if active else None,
        active.label if active else "",
    )


def frame(m: Any, spec: RenderSpec, at: float) -> list[Any]:
    plan = EquationPlan.model_validate(spec.params)
    state = state_at(plan, at)
    pixels = tier_settings(spec.quality).min_font
    font = pixels * (1080 / spec.resolution[1]) / 1.81
    equation = m.MathTex(*(t.latex for t in plan.terms), font_size=font)
    if equation.width > 13.5 or equation.height > 4.5:
        raise ValueError("Equation does not fit at minimum legible size")
    equation.scale(min(4.5, 12.0 / equation.width, 3.2 / equation.height)).move_to([0, 0.7, 0])
    shown: list[Any] = []
    for index, term in enumerate(plan.terms):
        alpha = state.visible[index]
        if alpha <= 0:
            continue
        part = equation[index].copy()
        if state.highlighted is not None and term.id != state.highlighted:
            alpha *= DIM
        if term.id == state.highlighted:
            part.set_color(ACCENT)
        shown.append(part.set_opacity(alpha))
        if term.id == state.highlighted:
            shown.append(m.SurroundingRectangle(part, color=ACCENT, buff=0.08, stroke_width=4))
    if state.label:
        label = m.Text(state.label, font="DejaVu Sans", font_size=34, color=ACCENT)
        if label.width > 12.8:
            raise ValueError("Highlight label does not fit its readable box")
        shown.append(label.move_to([0, -2.4, 0]))
    return shown
