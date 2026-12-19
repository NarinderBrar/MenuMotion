"""Three bounded stage calls form one proposal; prefixes stay shared; grammar keeps bounds."""

from typing import Any
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from menumotion_api.llm.types import PROMPT_SYSTEM_MAX, Prompt, Stage
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.contracts import PlanProposal
from menumotion_api.planner.local import grammar_schema
from menumotion_api.planner.prompt import EXAMPLE_OUTPUT, system_prompt, system_text
from menumotion_api.planner.service import combined_proposal
from menumotion_api.projects import ProjectConflict
from pydantic import BaseModel

PROJECT = UUID("00000000-0000-4000-8000-0000000000bb")


class FakeGateway:
    def __init__(self, fail: str | None = None):
        self.calls: list[tuple[str, Stage, str, dict[str, Any]]] = []
        self.fail = fail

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
        self.calls.append((key, stage, prompt.version, context))
        part = key.rsplit("-", 1)[1]
        if part == self.fail:
            return {"status": "failed", "message": "Deadline.", "id": "x"}
        result = {
            "key_topics": {
                "topics": [
                    {
                        "id": "t1",
                        "title": "Decay",
                        "kind": "result",
                        "dataset_ids": ["ex-d1", "unknown-d"],
                        "claim_ids": ["ex-c1", "invented"],
                    },
                    {"id": "t2", "title": "Gone", "kind": "result", "claim_ids": ["invented"]},
                ]
            },
            "scenes": {"scenes": EXAMPLE_OUTPUT["scenes"], "notes": ["n"]},
            "lab": {"lab": EXAMPLE_OUTPUT["lab"]},
            "page": {"page": EXAMPLE_OUTPUT["page"]},
        }[part]
        return {
            "status": "succeeded",
            "result": result,
            "id": f"00000000-0000-4000-8000-{len(self.calls):012d}",
        }


def test_three_stage_calls_combine_into_one_proposal_with_outline() -> None:
    gateway = FakeGateway()
    context = {"evidence": {"claims": [{"id": "ex-c1"}], "datasets": [{"id": "ex-d1"}]}}
    proposal, ids, topics = combined_proposal(
        gateway,  # type: ignore[arg-type]
        PROJECT,
        PROJECT,
        "plan-key",
        stub_catalog(),
        context,
        4096,
    )
    assert proposal == PlanProposal.model_validate({**EXAMPLE_OUTPUT, "notes": ["n"]})
    assert [(key, stage) for key, stage, _, _ in gateway.calls] == [
        ("plan-key-key_topics", Stage.KEY_CLAIMS),
        ("plan-key-scenes", Stage.PLAN),
        ("plan-key-lab", Stage.LAB),
        ("plan-key-page", Stage.PAGE),
    ]
    # Unknown IDs are dropped and empty topics removed before later calls see them.
    assert [(t.id, t.claim_ids, t.dataset_ids) for t in topics] == [("t1", ["ex-c1"], ["ex-d1"])]
    assert "key_topics" not in gateway.calls[0][3]
    assert gateway.calls[1][3]["key_topics"][0]["claim_ids"] == ["ex-c1"]
    assert "scene_outline" not in gateway.calls[1][3]
    outline = gateway.calls[2][3]["scene_outline"]
    assert [item["id"] for item in outline] == ["s1", "s2", "s3"]
    assert "narration" not in outline[0]
    assert set(ids) == {"key_topics", "scenes", "lab", "page"}


def test_failed_stage_stops_planning_with_a_clear_message() -> None:
    with pytest.raises(ProjectConflict, match="Interactive lab stopped"):
        combined_proposal(
            FakeGateway(fail="lab"),  # type: ignore[arg-type]
            PROJECT,
            PROJECT,
            "plan-key",
            stub_catalog(),
            {},
            4096,
        )


@pytest.mark.parametrize(("lab", "page"), [(False, False), (True, False), (False, True)])
def test_unselected_lab_and_page_are_not_dispatched_or_required(lab: bool, page: bool) -> None:
    gateway = FakeGateway(fail="lab" if not lab else "page")
    progress: list[str] = []
    proposal, ids, _ = combined_proposal(
        gateway,  # type: ignore[arg-type]
        PROJECT,
        PROJECT,
        "selected-plan",
        stub_catalog(),
        {"outputs": {"video": True, "lab": lab, "page": page}},
        4096,
        progress=progress.append,
    )
    expected = [Stage.KEY_CLAIMS, Stage.PLAN]
    if lab:
        expected.append(Stage.LAB)
    if page:
        expected.append(Stage.PAGE)
    assert [stage for _, stage, _, _ in gateway.calls] == expected
    assert ("lab" in ids) == lab and ("page" in ids) == page
    assert (proposal.lab is not None) == lab
    if not page:
        assert [section.kind for section in proposal.page.sections] == ["video"]
        assert all(not section.text for section in proposal.page.sections)
    # Versioned keys allow explicit retries of pre-fix runs without reusing
    # a key bound to context that did not include the selected outputs.
    assert all("-outputs-v2-" in key for key, _, _, _ in gateway.calls)
    assert all("-animatic-v3-" in key for key, _, _, _ in gateway.calls)
    expected_progress = ["Selecting key topics", "Writing video scenes"]
    if lab:
        expected_progress.append("Planning interactive lab")
    if page:
        expected_progress.append("Writing research page")
    assert progress == expected_progress


@pytest.mark.parametrize("narration", ["ai", "silent", "uploaded"])
@pytest.mark.parametrize("render_error", [None, "render_layout", "invalid_action_plan"])
def test_frozen_video_only_choices_control_planner_stages(
    monkeypatch: pytest.MonkeyPatch, narration: str, render_error: str | None
) -> None:
    from menumotion_api.planner import service
    from menumotion_api.planner.contracts import SimulationGate, ValidatedPlan

    from menumotion_specs.models import EvidencePack, Issue, ResearchBrief

    outputs = {"video": True, "lab": False, "page": False}
    data = {
        "pack": EvidencePack(items=[]),
        "brief": ResearchBrief(
            problem="Synthetic question", method="Synthetic method", findings=[], limitations=[]
        ),
        "instructions": "Describe the synthetic result.",
        "sources": [],
        "bundle": {"content_hash": "synthetic-bundle"},
        "intake": {"content_hash": "synthetic-intake"},
        "synthetic": True,
        "intake_report": {
            "instructions": {"video": "Describe the synthetic result."},
            "video": {"target_duration_s": 90},
            "outputs": outputs,
            "narration": {"mode": narration, "voice": "af_heart"},
        },
    }
    monkeypatch.setattr(service, "planning_inputs", lambda *args: data)
    monkeypatch.setattr(service, "frozen_rows", lambda *args: None)
    monkeypatch.setattr(service, "numeric_issues", lambda *args: [])
    monkeypatch.setattr(service, "assemble_document", lambda *args, **kwargs: {})
    append = MagicMock(return_value={"revision": 1, "document": {}})
    monkeypatch.setattr(service, "append_revision", append)
    enqueue = MagicMock()
    monkeypatch.setattr("menumotion_api.ai_voice.enqueue_voice", enqueue)
    monkeypatch.setattr(service, "resolve_in_connection", lambda *args, **kwargs: {})
    if render_error:
        # The model did not improve the rejected scene in its bounded repair rounds.
        monkeypatch.setattr(service, "repair_layout", lambda *args: (args[4], []))
        monkeypatch.setattr(service, "repair_scenes", lambda *args, **kwargs: (args[4], []))

    def validate(proposal: PlanProposal, **kwargs: Any) -> ValidatedPlan:
        assert not kwargs["report_readiness"] and not kwargs["instructions"].lab_requested
        # No evidence and no lab: only evidence-free video templates are offered.
        offered = kwargs["catalog"].templates
        assert offered and {(t.data, t.surface) for t in offered} == {("none", "video")}
        return ValidatedPlan(
            plan=proposal,
            issues=(
                Issue(
                    code=render_error,
                    severity="error",
                    field_path="scenes/0/params",
                    message="Scene: stage_label_fit: Text does not fit",
                ),
            )
            if render_error
            else (),
            blocking=bool(render_error),
            simulation=SimulationGate(supported=False),
        )

    monkeypatch.setattr(service, "validate_plan", validate)
    store = MagicMock()
    store.lock_project.return_value.status = "planning"
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = None
    gateway = FakeGateway(fail="lab")
    if render_error:
        from menumotion_api.planning_failure import PlanningStageError

        with pytest.raises(PlanningStageError) as caught:
            service.plan_project(
                PROJECT,
                PROJECT,
                PROJECT,
                store,
                gateway,  # type: ignore[arg-type]
                "invalid-video",
            )
        assert caught.value.failure["stage"] == "checks"
        append.assert_not_called()
        enqueue.assert_not_called()
        return
    result = service.plan_project(
        PROJECT,
        PROJECT,
        PROJECT,
        store,
        gateway,  # type: ignore[arg-type]
        "frozen-video-only",
    )
    assert result["summary"]["outputs"] == outputs
    assert set(result["summary"]["gateway_request_ids"]) == {"key_topics", "scenes"}
    guidance = result["summary"]["scientific_skills"]
    assert set(guidance) == {"key_topics", "scenes"}
    assert all(value["digest"].startswith("sha256:") for value in guidance.values())
    assert result["summary"]["proposal"]["lab"] is None
    assert not any(i["field_path"].startswith("page") for i in result["summary"]["issues"])
    assert all(context["outputs"] == outputs for _, _, _, context in gateway.calls)
    assert enqueue.call_count == (1 if narration == "ai" else 0)
    if narration == "ai":
        assert enqueue.call_args.args[2:] == (PROJECT, 1, {}, "af_heart")


def test_stage_prompts_share_the_cacheable_prefix() -> None:
    catalog = stub_catalog()
    prefix = system_text(catalog)
    versions = set()
    for part in ("key_topics", "scenes", "lab", "page"):
        prompt = system_prompt(catalog, part)
        assert prompt.system.startswith(prefix) and len(prompt.system) <= PROMPT_SYSTEM_MAX
        versions.add(prompt.version)
    assert len(versions) == 4


def test_grammar_schema_drops_only_string_lengths() -> None:
    schema = PlanProposal.model_json_schema()
    grammar = grammar_schema(schema)
    text = str(grammar)
    assert "maxLength" not in text and "minLength" not in text
    assert "maxItems" in text and "pattern" in text
    assert "maxLength" in str(schema)  # the validated schema is unchanged
