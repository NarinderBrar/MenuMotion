"""Cited process pipelines with intermediate outputs and an executable trace.

Stages appear in source order, a token travels along consecutive stages, and one stage
can be highlighted. Every frame is labelled illustrative: the token shows the order of
steps described by cited evidence, never measured timing, throughput or data values.
"""

from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from pydantic import Field, ValidationError, model_validator

from menumotion_agent.adapters.layout import text_fit, tier_settings
from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.models import Check, Contract, RenderSpec

TEMPLATE = "pipeline_trace@1"
Id = Annotated[str, Field(min_length=1, max_length=40)]
Fraction = Annotated[float, Field(ge=0, le=1)]
ACCENT, TOKEN, STAGE = "#fbbf24", "#E69F00", "#56B4E9"
ROW_WIDTH = 14.0  # scene units of the 16-wide frame used by stages


class Stage(Contract):
    id: Id
    label: Annotated[str, Field(min_length=1, max_length=28)]
    output: Annotated[str, Field(max_length=24)]


class PipelineAction(Contract):
    id: Id
    kind: Literal["reveal", "trace", "highlight"]
    targets: list[Id] = Field(max_length=2)
    start: Fraction
    end: Fraction
    after: list[Id] = Field(max_length=1)
    narration_anchor: Annotated[str, Field(min_length=1, max_length=160)]


class PipelinePlan(Contract):
    version: Literal["pipeline-actions-v1"]
    title: Annotated[str, Field(min_length=1, max_length=60)]
    source_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=16
    )
    stages: list[Stage] = Field(min_length=2, max_length=6)
    actions: list[PipelineAction] = Field(min_length=2, max_length=4)

    @model_validator(mode="after")
    def executable(self) -> Self:
        stages = [s.id for s in self.stages]
        ids = [a.id for a in self.actions]
        if len(set(stages)) != len(stages) or len(set(ids)) != len(ids):
            raise ValueError("Stage and action IDs must be unique")
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("Source IDs must be unique")
        if self.stages[-1].output:
            raise ValueError("The final stage has no downstream output")
        if len({a.narration_anchor for a in self.actions}) != len(self.actions):
            raise ValueError("Each action requires a distinct narration anchor")
        first = self.actions[0]
        if first.kind != "reveal" or first.targets or first.after:
            raise ValueError("First action reveals every stage without targets")
        previous = 0.05
        for index, action in enumerate(self.actions):
            if index:
                if action.after != [ids[index - 1]]:
                    raise ValueError("Each action must depend on the preceding action")
                if any(t not in stages for t in action.targets):
                    raise ValueError("Action targets must name existing stages")
                if action.kind == "trace" and (
                    len(action.targets) != 2
                    or stages.index(action.targets[0]) >= stages.index(action.targets[1])
                ):
                    raise ValueError("A trace moves forward from one stage to a later stage")
                if action.kind == "highlight" and len(action.targets) != 1:
                    raise ValueError("A highlight names one stage")
                if action.kind == "reveal":
                    raise ValueError("Only the first action reveals stages")
            if action.start < previous or action.end - action.start < 0.05:
                raise ValueError("Actions need ordered, non-overlapping positive windows")
            previous = action.end
        if previous > 0.95:
            raise ValueError("Reserve an initial and final reading hold of at least five percent")
        return self


def source_errors(plan: PipelinePlan, evidence_ids: list[str], narration: str) -> list[str]:
    errors = []
    if not set(plan.source_ids) <= set(evidence_ids):
        errors.append("Pipeline sources must be cited by this scene")
    previous = -1
    for action in plan.actions:
        position = narration.find(action.narration_anchor)
        if narration.count(action.narration_anchor) != 1 or position <= previous:
            errors.append(f"Action {action.id} needs an exact, unique narration anchor in order")
        previous = position
    return errors


def template() -> TemplateDef:
    from menumotion_agent.adapters.cargo_actions import params_schema

    return TemplateDef(
        name=TEMPLATE,
        description="Cited process stages with optional outputs passed between them. Reveal, "
        "trace a token forward along consecutive stages, highlight one stage. Illustrative.",
        params_schema=params_schema(PipelinePlan),
        allowed_labels=("illustration",),
        representative_time=1.0,
        representative_frame="Every stage, arrow and output label visible; no token or highlight.",
    )


def x_of(index: float, count: int) -> float:
    step = ROW_WIDTH / count
    return -ROW_WIDTH / 2 + step * (index + 0.5)


def checks(spec: RenderSpec) -> list[Check]:
    try:
        plan = PipelinePlan.model_validate(spec.params)
        width, height = spec.resolution
        minimum = tier_settings(spec.quality).min_font
        font = 30 * 1.81 * width / 1920
        count = len(plan.stages)
        if not text_fit(plan.title, width * 0.86, height * 0.12, font, minimum, 1):
            raise ValueError("Pipeline title does not fit the safe frame")
        box = width * (ROW_WIDTH / 16) / count
        for stage in plan.stages:
            if not text_fit(stage.label, box * 0.82, height * 0.2, font, minimum, 3):
                raise ValueError(f"Stage {stage.id} label does not fit its box")
            if stage.output and not text_fit(stage.output, box, height * 0.1, font, minimum, 2):
                raise ValueError(f"Stage {stage.id} output label does not fit")
        if spec.quality != "still":
            n = spec.timing.frames - 1
            if n < 1 or any((a.end - a.start) * n < 2 for a in plan.actions):
                raise ValueError("Action windows require at least two frame intervals")
            if plan.actions[0].start * n < 1 or (1 - plan.actions[-1].end) * n < 1:
                raise ValueError("Initial and final holds require visible frames")
    except (ValueError, ValidationError) as error:
        return [
            Check(code="pipeline_action_plan", passed=False, message=str(error).splitlines()[0])
        ]
    return [
        Check(
            code="pipeline_action_plan",
            passed=True,
            message="Ordered reveal/trace/highlight windows, stage targets and holds validated; "
            "motion is illustrative",
        )
    ]


@dataclass(frozen=True)
class State:
    visible: tuple[float, ...]  # per-stage opacity, 0..1
    token: float | None  # stage index position of the travelling token
    highlighted: str | None


def state_at(plan: PipelinePlan, at: float) -> State:
    def progress(action: PipelineAction) -> float:
        p = min(1.0, max(0.0, (at - action.start) / (action.end - action.start)))
        return p * p * (3 - 2 * p)

    stages = [s.id for s in plan.stages]
    reveal = plan.actions[0]
    raw = min(1.0, max(0.0, (at - reveal.start) / (reveal.end - reveal.start)))
    visible = tuple(min(1.0, max(0.0, raw * len(stages) - i)) for i in range(len(stages)))
    token = None
    for action in plan.actions[1:]:
        if action.kind == "trace" and action.start <= at < action.end:
            a, b = (stages.index(t) for t in action.targets)
            token = a + (b - a) * progress(action)
    highlighted = next(
        (a.targets[0] for a in plan.actions[1:] if a.kind == "highlight" and a.start <= at < a.end),
        None,
    )
    return State(visible, token, highlighted)


def frame(m: Any, spec: RenderSpec, at: float) -> list[Any]:
    plan = PipelinePlan.model_validate(spec.params)
    state = state_at(plan, at)
    count = len(plan.stages)
    step = ROW_WIDTH / count
    shown: list[Any] = []

    def text(value: str, size: int, width: float, colour: str = "#e6edf5") -> Any:
        words, lines, line = value.split(), [], ""
        for word in words:
            candidate = f"{line} {word}".strip()
            if line and m.Text(candidate, font="DejaVu Sans", font_size=size).width > width:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
        result = m.Text("\n".join(lines), font="DejaVu Sans", font_size=size, color=colour)
        if result.width > width + 0.05:
            raise ValueError("Pipeline text does not fit its readable box")
        return result

    shown.append(text(plan.title, 34, 13.8).move_to([0, 3.4, 0]))
    for index, stage in enumerate(plan.stages):
        alpha = state.visible[index]
        if alpha <= 0:
            continue
        x = x_of(index, count)
        selected = stage.id == state.highlighted
        box = m.RoundedRectangle(
            width=step * 0.78,
            height=1.9,
            corner_radius=0.2,
            color=ACCENT if selected else STAGE,
            stroke_width=6 if selected else 3,
            fill_color="#173750",
            fill_opacity=1,
        ).move_to([x, 0, 0])
        label = text(stage.label, 28, step * 0.68).move_to([x, 0, 0])
        shown.extend(item.set_opacity(alpha) for item in (box, label))
        if index + 1 < count and state.visible[index + 1] > 0:
            arrow = m.Arrow(
                [x + step * 0.39, 0, 0],
                [x_of(index + 1, count) - step * 0.39, 0, 0],
                buff=0.02,
                stroke_width=3,
                color="#b0c8dc",
            )
            shown.append(arrow.set_opacity(state.visible[index + 1]))
            if stage.output:
                output = text(stage.output, 22, step * 0.95, "#b0c8dc")
                shown.append(
                    output.move_to([x + step / 2, 1.45, 0]).set_opacity(state.visible[index + 1])
                )
    if state.token is not None:
        shown.append(m.Dot([x_of(state.token, count), -1.35, 0], radius=0.22, color=TOKEN))
    shown.append(
        m.Text(
            "Illustrative process order", font="DejaVu Sans", font_size=26, color="#94a3b8"
        ).move_to([0, -3.4, 0])
    )
    return shown
