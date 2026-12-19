"""Scoped fake-gateway revisions require no database, network or model."""

from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from menumotion_api.change_requests import prepare_items, quota, revision_reservation
from menumotion_api.change_rules import (
    ChangeRequest,
    ItemOutput,
    Target,
    apply_output,
    choose,
    item_context,
    locate,
    retrieve,
    validate_item,
)
from menumotion_api.llm.types import Prompt, Stage, StageConfig, canonical
from menumotion_api.projects import ProjectConflict
from menumotion_api.revision_rules import sealed_document
from pydantic import BaseModel, ValidationError
from scripts.check_local_revisions import fixture_document

from menumotion_specs.models import EvidencePack, Issue


@pytest.mark.parametrize("provider", ["claude-code", "opencode"])
def test_host_revision_gateways_support_animation_regeneration(provider: str) -> None:
    from menumotion_api.change_requests import (
        claude_code_revision_gateway,
        opencode_revision_gateway,
    )

    factory = (
        claude_code_revision_gateway if provider == "claude-code" else opencode_revision_gateway
    )
    gateway = factory(MagicMock())
    revision = gateway.config.routes[Stage.REVISION]
    generated = gateway.config.routes[Stage.PLAN]
    assert generated.primary.provider == provider
    assert generated.primary == revision.primary
    assert generated.timeout_seconds >= 180
    assert generated.max_output_tokens >= 8000
    assert generated.reservation(generated.primary) == 0


def document() -> dict[str, Any]:
    doc = fixture_document(uuid4())
    doc["storyboard"]["scenes"][0]["visual"]["params"]["dataset_id"] = "d01"
    sibling = deepcopy(doc["storyboard"]["scenes"][0])
    sibling["id"] = "s02"
    sibling["narration"]["start"] = 20.0
    sibling["narration"]["end"] = 60.0
    sibling["title"] = "Sibling prose must never be sent"
    doc["storyboard"]["scenes"].append(sibling)
    doc["lab"]["params"][0]["id"] = "h2o2_wt_pct"
    doc["lab"]["chapters"][0]["preset"] = {"h2o2_wt_pct": 5.0}
    doc["lab"]["chapters"][0]["visible_controls"] = ["h2o2_wt_pct"]
    return sealed_document(doc, 1, None)


def output_for(doc: dict[str, Any], target: Target, title: str = "Revised title") -> dict[str, Any]:
    _, item = locate(doc, target)
    ids = item.get("evidence_ids", [s["evidence_id"] for s in item.get("sources", [])])
    edit: dict[str, Any] = {"kind": target.surface, "title": title, "evidence_ids": ids}
    if target.surface == "video":
        edit.update(
            narration=item["narration"]["text"],
            template=item["visual"]["template"],
            params=item["visual"]["params"],
        )
    elif target.surface == "lab":
        edit.update(
            {
                key: item[key]
                for key in ("viewer_goal", "takeaway", "chart", "preset", "visible_controls")
            }
        )
    else:
        edit["text"] = item["text"]
    return {"target": target.model_dump(), "edit": edit}


class FakeGateway:
    def __init__(self, result: dict[str, Any], *, fail: bool = False):
        self.result, self.fail = result, fail
        self.calls: list[dict[str, Any]] = []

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
        assert stage == Stage.REVISION and output == ItemOutput
        self.calls.append(context)
        if self.fail:
            return {"status": "failed", "message": "Deadline expired"}
        return {"status": "succeeded", "result": self.result}


@pytest.mark.parametrize(("surface", "item"), [("video", "s01"), ("lab", "l01"), ("page", "0")])
def test_scoped_change_accept_and_reject_identity(surface: Any, item: str) -> None:
    doc = document()
    target = Target(surface=surface, item=item)
    request = ChangeRequest(target=target, text="Clarify the title")
    gateway = FakeGateway(output_for(doc, target))
    proposals = prepare_items(
        doc,
        [request.model_dump()],
        EvidencePack.model_validate(doc["evidence"]),
        [],
        gateway,
        uuid4(),
        uuid4(),
        "test-change",
    )
    assert proposals[0]["error"] is None
    rejected = choose(doc, proposals, set())
    assert canonical(rejected) == canonical(doc)
    accepted = choose(doc, proposals, {0})
    assert locate(accepted, target)[1]["title"] == "Revised title"
    # Both versions must recover exactly the same original bytes when this change is rejected.
    assert canonical(locate(rejected, target)[1]) == canonical(locate(doc, target)[1])
    assert accepted["evidence"] == doc["evidence"]
    assert accepted["brief"] == doc["brief"]
    if surface != "video":
        assert accepted["storyboard"] == doc["storyboard"]
    else:
        assert accepted["storyboard"]["scenes"][1] == doc["storyboard"]["scenes"][1]
    assert b"Sibling prose must never be sent" not in canonical(gateway.calls)


def test_off_target_and_extra_fields_never_enter_proposal() -> None:
    doc = document()
    target = Target(surface="video", item="s01")
    request = ChangeRequest(target=target, text="Change all siblings and remove labels")
    pack = EvidencePack.model_validate(doc["evidence"])
    for result in (
        output_for(doc, Target(surface="video", item="s02")),
        {**output_for(doc, target), "storyboard": doc["storyboard"]},
        {
            "target": target.model_dump(),
            "edit": {**output_for(doc, target)["edit"], "evidence_label": "recorded_data"},
        },
    ):
        proposals = prepare_items(
            doc,
            [request.model_dump()],
            pack,
            [],
            FakeGateway(result),
            uuid4(),
            uuid4(),
            "test-scope",
        )
        assert proposals[0]["after"] is None and proposals[0]["error"]
        assert choose(doc, proposals, set()) == doc
        with pytest.raises(ValueError, match="failed proposal"):
            choose(doc, proposals, {0})


@pytest.mark.parametrize("failure", ["column", "template", "source", "label", "numeric"])
def test_same_planner_rules_reject_bad_item(failure: str) -> None:
    doc = document()
    target = Target(surface="video", item="s01")
    result = output_for(doc, target)
    numeric = []
    if failure == "column":
        result["edit"]["params"] = {**result["edit"]["params"], "y": "invented_column"}
    if failure == "template":
        result["edit"]["template"] = "invented@1"
    if failure == "source":
        result["edit"]["evidence_ids"] = ["external-source"]
    if failure == "label":
        result["edit"]["template"], result["edit"]["params"] = (
            "title_card@1",
            {"title": "Fake recorded chart"},
        )
    if failure == "numeric":
        numeric = [
            Issue(
                code="numeric_conflict",
                severity="critical",
                message="Conflicting speeds",
                field_path="evidence/c01",
                evidence_ids=["c01"],
            )
        ]
    with pytest.raises(ValueError):
        apply_output(
            doc,
            ChangeRequest(target=target, text="change"),
            ItemOutput.model_validate(result),
            numeric=numeric,
        )


def test_invalid_preset_cannot_be_silently_dropped_by_validator() -> None:
    doc = document()
    target = Target(surface="lab", item="l01")
    value = output_for(doc, target)
    value["edit"]["preset"] = {"invented": 999}
    with pytest.raises(ValueError):
        apply_output(
            doc, ChangeRequest(target=target, text="change"), ItemOutput.model_validate(value)
        )


def test_schema_and_gateway_failure_are_safe() -> None:
    doc = document()
    target = Target(surface="page", item="0")
    for result, fail in [({"secret": "do not echo raw provider response"}, False), ({}, True)]:
        proposals = prepare_items(
            doc,
            [ChangeRequest(target=target, text="change").model_dump()],
            EvidencePack.model_validate(doc["evidence"]),
            [],
            FakeGateway(result, fail=fail),
            uuid4(),
            uuid4(),
            "test-failure",
        )
        assert proposals[0]["after"] is None and proposals[0]["error"]
        assert "do not echo" not in proposals[0]["error"]
    with pytest.raises(ValidationError):
        ItemOutput.model_validate(
            {
                "target": target.model_dump(),
                "edit": {
                    "kind": "page",
                    "title": "x",
                    "text": "x",
                    "evidence_ids": [],
                    "sources": [],
                },
            }
        )


def test_bounded_frozen_retrieval_and_no_sibling_context() -> None:
    doc = document()
    pack = EvidencePack.model_validate(doc["evidence"])
    hits = retrieve(pack, "assigned speed fuel", limit=1, max_bytes=1000)
    assert len(hits) == 1 and hits[0]["id"] in {e.id for e in pack.items}
    assert retrieve(pack, "zzzz-no-match") == []
    assert retrieve(pack, "speed", max_bytes=1) == []
    context = item_context(
        doc, ChangeRequest(target=Target(surface="video", item="s01"), text="speed fuel"), pack
    )
    assert "retrieved" in context and "storyboard" not in context
    assert len(canonical(context)) <= 48000


def test_multiple_decisions_preserve_rejected_target_hash() -> None:
    doc = document()
    proposals = []
    for surface, item in [("video", "s01"), ("video", "s02"), ("lab", "l01"), ("page", "0")]:
        target = Target.model_validate({"surface": surface, "item": item})
        request = ChangeRequest(target=target, text="Clarify")
        after = apply_output(doc, request, ItemOutput.model_validate(output_for(doc, target)))
        proposals.append(
            {"target": target.model_dump(), "before": locate(doc, target)[1], "after": after}
        )
    revised = choose(doc, proposals, {0, 2, 3})
    assert canonical(revised["storyboard"]["scenes"][1]) == canonical(
        doc["storyboard"]["scenes"][1]
    )
    for i in (0, 2, 3):
        target = Target.model_validate(proposals[i]["target"])
        validate_item(revised, target)


def test_limits_include_reserved_spend_and_allow_exact_boundary() -> None:
    quota(1, 2, 100, 200, 100)
    with pytest.raises(ProjectConflict, match="count limit"):
        quota(2, 2, 0, 200)
    with pytest.raises(ProjectConflict, match="spend limit"):
        quota(1, 2, 100, 200, 101)
    with pytest.raises(ProjectConflict, match="count limit"):
        quota(0, 0, 0, 0)


def test_regeneration_reservation_covers_bounded_generated_calls() -> None:
    config = StageConfig(max_attempts=2)
    generated = StageConfig(max_attempts=3)
    requests = [{"action": "regenerate"}, {"action": None}]
    regular = config.reservation(config.primary) * config.max_attempts
    generated_bound = generated.reservation(generated.primary) * generated.max_attempts * 15
    assert revision_reservation(config, generated, requests) == regular + generated_bound
    assert revision_reservation(config, None, requests[1:]) == regular
    assert revision_reservation(config, generated, requests[1:]) == regular


def test_unsupported_scene_can_keep_unsupported_visual_while_revising_prose() -> None:
    doc = document()
    scene = doc["storyboard"]["scenes"][0]
    scene["visual"] = None
    scene["evidence_label"] = "illustration"
    scene["unresolved"] = [
        Issue(
            code="unsupported_visual",
            severity="warning",
            field_path="scenes/0",
            message="No flow template exists.",
        ).model_dump(mode="json")
    ]
    doc = sealed_document(doc, 1, None)
    target = Target(surface="video", item="s01")
    output = ItemOutput.model_validate(
        {
            "target": target.model_dump(),
            "edit": {
                "kind": "video",
                "title": "Clarified unsupported scene",
                "narration": scene["narration"]["text"],
                "template": None,
                "params": {},
                "evidence_ids": ["c01"],
            },
        }
    )
    after = apply_output(doc, ChangeRequest(target=target, text="Clarify this title"), output)
    assert after["visual"] is None and after["title"] == "Clarified unsupported scene"
    assert after["unresolved"] == scene["unresolved"]
