"""Remaining scene errors: shown figures are cited in code; the model fixes the rest."""

from typing import Any, cast
from uuid import UUID

import pytest
from menumotion_api.llm.types import Prompt, Stage
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.contracts import PlanProposal
from menumotion_api.planner.prompt import EXAMPLE_OUTPUT
from menumotion_api.planner.scene_repair import (
    cite_shown_figures,
    evidence_summary,
    repair_scenes,
    require_renderable_scenes,
    scene_errors,
)
from menumotion_api.planning_failure import PlanningStageError
from pydantic import BaseModel

from menumotion_specs.models import EvidencePack, Issue

PROJECT = UUID("00000000-0000-4000-8000-0000000000dd")


HASH = "sha256:" + "a" * 64
ANCHOR = {"artifact_hash": HASH, "page": 1, "quote": "Synthetic source."}


def pack(claims: int = 0) -> EvidencePack:
    items: list[dict[str, Any]] = [
        {
            "kind": "claim",
            "id": f"c{n}",
            "statement": "Synthetic claim.",
            "evidence_label": "illustration",
            "source": ANCHOR,
        }
        for n in range(claims)
    ]
    items.append(
        {
            "kind": "figure",
            "id": "fig1",
            "caption": "Synthetic figure.",
            "evidence_label": "illustration",
            "source": ANCHOR,
            "artifact": {"name": "figure", "sha256": HASH},
        }
    )
    return EvidencePack.model_validate({"items": items})


def proposal(figure: str | None = "fig1") -> PlanProposal:
    plan = PlanProposal.model_validate(EXAMPLE_OUTPUT)
    first = plan.scenes[0].model_copy(
        update={"params": {**plan.scenes[0].params, "figure_id": figure}, "evidence_ids": []}
    )
    return plan.model_copy(update={"scenes": [first, *plan.scenes[1:]]})


def uncited(plan: PlanProposal) -> tuple[Issue, ...]:
    scene = plan.scenes[0]
    if scene.params.get("figure_id") in scene.evidence_ids:
        return ()
    return (
        Issue(
            code="sketch_figure_binding",
            severity="error",
            message="cite it",
            field_path="scenes/0/sketch/objects/f",
        ),
    )


class Gateway:
    def __init__(self, reply: dict[str, Any]):
        self.reply = reply
        self.context: dict[str, Any] = {}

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
        self.context = context
        return {"status": "succeeded", "result": self.reply, "id": "r1"}


def test_shown_figures_are_cited_without_a_model_call() -> None:
    fixed = cite_shown_figures(proposal(), pack())
    assert fixed.scenes[0].evidence_ids == ["fig1"]
    unknown = cite_shown_figures(proposal("not-a-figure"), pack())
    assert unknown.scenes[0].evidence_ids == []


def test_figures_are_listed_before_a_long_tail_of_claims() -> None:
    rows = evidence_summary(pack(claims=400))
    assert rows[0]["id"] == "fig1" and len(rows) == 150


def test_model_fix_is_kept_only_when_it_helps_and_fixed_fields_stay() -> None:
    plan = proposal(figure="fig1")
    scene = plan.scenes[0].model_dump(mode="json")
    good = {**scene, "evidence_ids": ["fig1"], "title": "Renamed", "narration": "Changed"}
    gateway = Gateway({"fixes": [{"scene_index": 0, "scene": good}]})
    fixed, ids = repair_scenes(
        cast(Any, gateway),
        PROJECT,
        PROJECT,
        "k",
        plan,
        uncited,
        uncited(plan),
        pack(),
        stub_catalog(),
    )
    assert ids == ["r1"] and fixed.scenes[0].evidence_ids == ["fig1"]
    assert fixed.scenes[0].title == plan.scenes[0].title
    assert fixed.scenes[0].narration == plan.scenes[0].narration
    assert gateway.context["scenes"][0]["problems"][0]["code"] == "sketch_figure_binding"

    useless = Gateway({"fixes": [{"scene_index": 0, "scene": scene}]})
    kept, _ = repair_scenes(
        cast(Any, useless),
        PROJECT,
        PROJECT,
        "k",
        plan,
        uncited,
        uncited(plan),
        pack(),
        stub_catalog(),
    )
    assert kept is plan


def test_scene_errors_group_by_scene_and_skip_warnings() -> None:
    issues = (
        Issue(code="a", severity="error", message="m", field_path="scenes/2/params"),
        Issue(code="b", severity="warning", message="m", field_path="scenes/2"),
        Issue(code="c", severity="error", message="m", field_path="lab/charts/0"),
    )
    assert {k: [i.code for i in v] for k, v in scene_errors(issues).items()} == {2: ["a"]}


@pytest.mark.parametrize("code", ["render_layout", "invalid_action_plan"])
def test_unrepaired_render_errors_stop_the_ready_handoff(code: str) -> None:
    issue = Issue(
        code=code,
        severity="error",
        message="Stage label does not fit",
        field_path="scenes/1/params",
    )
    with pytest.raises(PlanningStageError) as caught:
        require_renderable_scenes((issue,))
    problem = caught.value.failure
    assert problem["stage"] == "checks" and problem["retryable"]
    assert problem["issues"] == [
        {"path": "scenes/1/params", "code": code, "hint": "Stage label does not fit"}
    ]
    require_renderable_scenes(())
    require_renderable_scenes((issue.model_copy(update={"severity": "warning"}),))
