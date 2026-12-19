"""Text that does not fit on screen goes back to the model; only same-shaped text changes."""

from typing import Any
from uuid import UUID

from menumotion_api.llm.types import Prompt, Stage
from menumotion_api.planner.contracts import PlanProposal
from menumotion_api.planner.layout_repair import failed_fields, repair_layout
from menumotion_api.planner.prompt import EXAMPLE_OUTPUT
from pydantic import BaseModel

from menumotion_specs.models import Issue

PROJECT = UUID("00000000-0000-4000-8000-0000000000cc")
LONG = "A very long callout sentence that cannot possibly fit beside the figure"


def proposal() -> PlanProposal:
    plan = PlanProposal.model_validate(EXAMPLE_OUTPUT)
    first = plan.scenes[0].model_copy(
        update={
            "template": "figure_callout@1",
            "params": {"figure_id": "ex-f1", "callouts": [LONG, LONG], "title": "Keep"},
        }
    )
    return plan.model_copy(update={"scenes": [first, *plan.scenes[1:]]})


def fit_issue(index: int, code: str = "callout_fit") -> Issue:
    return Issue(
        code="render_layout",
        severity="error",
        message=f"Scene: {code}: Text does not fit the safe frame",
        field_path=f"scenes/{index}/params",
    )


def too_long(plan: PlanProposal) -> tuple[Issue, ...]:
    callouts = plan.scenes[0].params["callouts"]
    return (fit_issue(0),) if any(len(text) > 32 for text in callouts) else ()


class Gateway:
    def __init__(self, replies: list[dict[str, Any]]):
        self.replies = replies
        self.contexts: list[dict[str, Any]] = []

    def run(
        self,
        project_id: UUID,
        owner_id: UUID,
        key: str,
        stage: Stage,
        prompt: Prompt,
        context: dict[str, Any],
        output: type[BaseModel],
    ) -> dict[str, Any]:
        assert stage is Stage.PLAN and output.model_config.get("extra") == "forbid"
        self.contexts.append(context)
        reply = self.replies.pop(0)
        return {"status": "succeeded", "result": reply, "id": f"id-{len(self.contexts)}"}


def run(gateway: Gateway, plan: PlanProposal) -> tuple[PlanProposal, list[str]]:
    return repair_layout(
        gateway,  # type: ignore[arg-type]
        PROJECT,
        PROJECT,
        "k",
        plan,
        too_long,
        too_long(plan),
    )


def test_failed_fields_map_check_codes_to_scene_params() -> None:
    issues = (
        fit_issue(3),
        fit_issue(3),
        fit_issue(1, "stage_label_fit"),
        Issue(code="invalid_params", severity="error", message="x", field_path="scenes/0/params"),
    )
    assert failed_fields(issues) == [(3, "callouts"), (1, "stages")]


def test_model_shortens_only_the_failed_field() -> None:
    gateway = Gateway(
        [
            {
                "fixes": [
                    {"scene_index": 0, "param": "callouts", "values": ["Speed rises", "Slows"]},
                    {"scene_index": 0, "param": "figure_id", "values": ["invented"]},
                    {"scene_index": 0, "param": "title", "values": ["Changed"]},
                ]
            }
        ]
    )
    fixed, ids = run(gateway, proposal())
    params = fixed.scenes[0].params
    assert params == {"figure_id": "ex-f1", "callouts": ["Speed rises", "Slows"], "title": "Keep"}
    assert ids == ["id-1"]
    assert gateway.contexts[0]["fields"] == [
        {
            "scene_index": 0,
            "scene_title": proposal().scenes[0].title,
            "param": "callouts",
            "current": [LONG, LONG],
            "target_chars": 32,
        }
    ]


def test_wrong_shape_or_no_progress_keeps_the_original_text() -> None:
    wrong_length = {"fixes": [{"scene_index": 0, "param": "callouts", "values": ["One"]}]}
    still_long = {"fixes": [{"scene_index": 0, "param": "callouts", "values": [LONG, LONG]}]}
    gateway = Gateway([wrong_length, still_long])
    fixed, ids = run(gateway, proposal())
    assert fixed.scenes[0].params["callouts"] == [LONG, LONG]
    assert ids == ["id-1"]  # no progress after round one: stop, keep the plan as it was


def test_layout_check_names_limits_and_repair_passes_them_on() -> None:
    from menumotion_agent.adapters.layout import layout_checks
    from menumotion_api.planner.layout_repair import field_limits

    from menumotion_specs.models import RenderSpec, Timing

    def stage_spec(stages: list[Any]) -> RenderSpec:
        return RenderSpec(
            adapter="manim",
            adapter_version="test",
            template="stage_sequence@1",
            params={"title": "Controllers", "stages": stages},
            inputs=[],
            quality="still",
            resolution=[960, 540],
            timing=Timing(fps=30, frames=1),
            alpha=False,
            seed=42,
        )

    # The 2026-11-19 failure: five stages leave 11 characters per line, and a
    # hyphenated word longer than that now wraps after its hyphen instead of failing.
    fits = stage_spec(["PID: manual", "MPC: bio-realistic", "RL: trial/error", "Deep RL", "SNN"])
    assert all(check.passed for check in layout_checks(fits) if check.code == "stage_label_fit")

    blocked = stage_spec(["Electroencephalography", "MPC", "RL", "Deep RL", "SNN"])
    label = next(c for c in layout_checks(blocked) if c.code == "stage_label_fit")
    assert not label.passed
    assert "(11 characters per line, at most 5 lines" in label.message
    assert "'Electroencephalography'" in label.message

    issue = Issue(
        code="render_layout",
        severity="error",
        message=f"Prior controllers: stage_label_fit: {label.message}",
        field_path="scenes/1/params",
    )
    assert failed_fields((issue,)) == [(1, "stages")]
    assert field_limits((issue,)) == {
        (1, "stages"): {
            "chars_per_line": 11,
            "max_lines": 5,
            "too_long_words": ["Electroencephalography"],
        }
    }


def test_repair_context_carries_line_limits() -> None:
    limited = Issue(
        code="render_layout",
        severity="error",
        message="Scene: callout_fit: Text does not fit the safe frame (12 characters per line, "
        "at most 2 lines; too long for one line: 'possibly')",
        field_path="scenes/0/params",
    )
    gateway = Gateway([{"fixes": [{"scene_index": 0, "param": "callouts", "values": ["A", "B"]}]}])
    repair_layout(
        gateway,  # type: ignore[arg-type]
        PROJECT,
        PROJECT,
        "k",
        proposal(),
        too_long,
        (limited,),
    )
    field = gateway.contexts[0]["fields"][0]
    assert field["chars_per_line"] == 12 and field["max_lines"] == 2
    assert field["too_long_words"] == ["possibly"]
