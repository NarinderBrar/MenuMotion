"""Versioned, illustrative cargo kit: one plan drives preview and final geometry.

Times are fractions of the approved shot, including recording-adjusted duration.
Narration anchors identify the intended beat; they are not word-level forced alignment.
"""

from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from pydantic import Field, ValidationError, model_validator

from menumotion_agent.adapters.layout import text_fit, tier_settings
from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.models import Check, Contract, RenderSpec

TEMPLATE = "cargo_transport@1"
ASSET_VERSION = "cargo-kit-1"
Text = Annotated[str, Field(min_length=1, max_length=40)]
Fraction = Annotated[float, Field(ge=0, le=1)]


class Objects(Contract):
    carrier: Text
    cargo: Text
    destination: Text


class Action(Contract):
    id: Text
    kind: Literal["attach", "transport", "release"]
    target: Literal["cargo", "carrier"]
    start: Fraction
    end: Fraction
    after: list[Text] = Field(max_length=1)
    narration_anchor: Annotated[str, Field(min_length=1, max_length=160)]


class CargoPlan(Contract):
    version: Literal["cargo-actions-v1"]
    title: Text
    viewer_goal: Annotated[str, Field(min_length=1, max_length=240)]
    source_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=16
    )
    objects: Objects
    initial_state: Literal["separate_at_origin"]
    ending_state: Literal["released_at_destination"]
    actions: list[Action] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def executable(self) -> Self:
        ids = [a.id for a in self.actions]
        if len({a.narration_anchor for a in self.actions}) != 3:
            raise ValueError("Each action requires a distinct narration anchor")
        if len(set(ids)) != 3 or len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("Action and source IDs must be unique")
        previous_end = 0.05
        for index, (kind, target) in enumerate(
            (("attach", "cargo"), ("transport", "carrier"), ("release", "cargo"))
        ):
            action = self.actions[index]
            if (action.kind, action.target) != (kind, target):
                raise ValueError(
                    "Cargo kit requires attach cargo, transport carrier, release cargo"
                )
            if action.after != ([] if index == 0 else [ids[index - 1]]):
                raise ValueError("Each action must depend on the preceding action")
            if action.start < previous_end or action.end - action.start < 0.05:
                raise ValueError("Actions need ordered, non-overlapping positive windows")
            previous_end = action.end
        if previous_end > 0.95:
            raise ValueError("Reserve an initial and final reading hold of at least five percent")
        return self


def params_schema(model: type[Contract] | None = None) -> dict[str, Any]:
    """Inline a strict typed plan schema in the catalog's bounded JSON vocabulary."""
    schema = (model or CargoPlan).model_json_schema()
    definitions = schema.pop("$defs", {})

    def inline(value: Any) -> Any:
        if isinstance(value, list):
            return [inline(v) for v in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            return inline(definitions[value["$ref"].split("/")[-1]])
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key == "title":
                continue
            if key == "properties":
                result[key] = {name: inline(child) for name, child in item.items()}
            elif key == "const":
                result["enum"] = [item]
            else:
                result[key] = inline(item)
        return result

    return dict(inline(schema))


def template() -> TemplateDef:
    return TemplateDef(
        name=TEMPLATE,
        description="Illustrative cargo kit: attach, carry together, release. Explicit ordered "
        "fractional windows, dependencies and exact narration quotes. Sources must be cited. "
        "Fixed full view; preview simplifies carrier layers, preserving every action.",
        params_schema=params_schema(),
        allowed_labels=("illustration",),
        representative_time=1.0,
        representative_frame="Cargo released at destination; carrier remains separate.",
    )


def checks(spec: RenderSpec) -> list[Check]:
    try:
        plan = CargoPlan.model_validate(spec.params)
        width, height = spec.resolution
        minimum = tier_settings(spec.quality).min_font
        # Match the fixed 34-point Manim labels at each output resolution.
        font = 34 * 1.81 * width / 1920
        if not text_fit(plan.title, width * 0.86, height * 0.12, font, minimum, 1):
            raise ValueError("Cargo title does not fit the safe frame")
        for label in plan.objects.model_dump().values():
            if not text_fit(label, width * 0.25, height * 0.12, font, minimum, 1):
                raise ValueError("Object label does not fit its readable box")
        if spec.quality != "still":
            n = spec.timing.frames - 1
            if n < 1 or any((a.end - a.start) * n < 2 for a in plan.actions):
                raise ValueError("Action windows require at least two frame intervals")
            if plan.actions[0].start * n < 1 or (1 - plan.actions[-1].end) * n < 1:
                raise ValueError("Initial and final holds require visible frames")
    except (ValueError, ValidationError) as error:
        return [Check(code="cargo_action_plan", passed=False, message=str(error).splitlines()[0])]
    return [
        Check(
            code="cargo_action_plan",
            passed=True,
            message="Ordered actions, object targets, "
            "dependencies, holds and ending state validated; motion is illustrative",
        )
    ]


def source_errors(plan: CargoPlan, evidence_ids: list[str], narration: str) -> list[str]:
    errors = []
    if not set(plan.source_ids) <= set(evidence_ids):
        errors.append("Action sources must be cited by this scene")
    previous = -1
    for action in plan.actions:
        position = narration.find(action.narration_anchor)
        if narration.count(action.narration_anchor) != 1 or position <= previous:
            errors.append(
                f"Action {action.id} needs an exact, unique narration anchor in action order"
            )
        previous = position
    return errors


@dataclass(frozen=True)
class State:
    carrier_x: float
    cargo_x: float
    attached: bool
    stage: str


def state_at(plan: CargoPlan, at: float) -> State:
    def progress(action: Action) -> float:
        p = min(1.0, max(0.0, (at - action.start) / (action.end - action.start)))
        return p * p * (3 - 2 * p)

    attach, transport, release = plan.actions
    carrier = -3.0 + 5.0 * progress(transport)
    cargo = -5.0 + 2.9 * progress(attach) + 5.0 * progress(transport) + 1.6 * progress(release)
    stage = "Ready"
    for action in plan.actions:
        if at >= action.start:
            stage = action.kind.capitalize()
    return State(carrier, cargo, attach.end <= at <= release.start, stage)


def frame(m: Any, spec: RenderSpec, at: float) -> list[Any]:
    plan = CargoPlan.model_validate(spec.params)
    state = state_at(plan, at)

    def text(value: str, x: float, y: float, size: int = 34) -> Any:
        result = m.Text(value, font="DejaVu Sans", font_size=size, color="#e6edf5")
        if result.width > (13.8 if y > 3 else 4.0):
            raise ValueError("Cargo annotation does not fit its readable box")
        return result.move_to([x, y, 0])

    carrier = m.RoundedRectangle(
        width=2.5,
        height=1.6,
        corner_radius=0.25,
        color="#56B4E9",
        fill_color="#173750",
        fill_opacity=1,
    )
    result = [text(plan.title, 0, 3.5), carrier.move_to([state.carrier_x, 0, 0])]
    if spec.quality != "preview":
        result.append(
            m.RoundedRectangle(
                width=2.15, height=1.15, corner_radius=0.18, color="#b0c8dc", fill_opacity=0
            ).move_to([state.carrier_x, 0, 0])
        )
    result.extend(
        [
            m.Circle(radius=0.55, color="#009E73", stroke_width=4).move_to([4.5, 0, 0]),
            m.Dot([state.cargo_x, 0, 0], radius=0.23, color="#E69F00"),
            text(plan.objects.carrier, state.carrier_x, -1.4),
            text(plan.objects.cargo, state.cargo_x, 1.5),
            text(plan.objects.destination, 4.5, -2.2),
            text(state.stage, 0, 2.5),
            text("Illustrative motion", 0, -3.5, 30),
        ]
    )
    return result
