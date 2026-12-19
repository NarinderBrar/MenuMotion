"""Sketch plans contain bounded primitives and real changing actions, not code."""

from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api.planner.animatic import MotionSketch
from menumotion_api.planner.contracts import ScenesProposal
from menumotion_api.planner.prompt import EXAMPLE_OUTPUT
from pydantic import ValidationError


def sketch() -> dict[str, Any]:
    return deepcopy(EXAMPLE_OUTPUT["scenes"][0]["sketch"])


def test_new_scene_stage_requires_motion_and_old_saved_proposals_can_still_be_read() -> None:
    from menumotion_api.planner.contracts import PlanProposal

    old = deepcopy(EXAMPLE_OUTPUT)
    old["scenes"][0].pop("sketch")
    assert PlanProposal.model_validate(old).scenes[0].sketch is None
    with pytest.raises(ValidationError):
        ScenesProposal.model_validate({"scenes": old["scenes"]})


@pytest.mark.parametrize("fault", ["duplicate", "target", "order", "range", "static", "code"])
def test_invalid_or_static_sketches_are_rejected(fault: str) -> None:
    value = sketch()
    if fault == "duplicate":
        value["objects"].append(deepcopy(value["objects"][0]))
    elif fault == "target":
        value["tracks"][0]["target"] = "missing"
    elif fault == "order":
        value["tracks"][0]["keys"][1]["at"] = 0
    elif fault == "range":
        value["tracks"][0]["keys"][0]["value"] = 101
    elif fault == "static":
        for key in value["tracks"][0]["keys"]:
            key["value"] = 30
    elif fault == "code":
        value["objects"][0]["script"] = "arbitrary generated source"
    with pytest.raises(ValidationError):
        MotionSketch.model_validate(value)


def test_api_binds_sketch_to_the_planned_revision_scene_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api.planner import api
    from menumotion_api.profile import LOCAL_USER_ID, LocalProfile

    store = MagicMock()
    plan = {
        "blocking": False,
        "issues": [],
        "project_issues": [],
        "simulation": {},
        "validated_plan": {"scenes": [{"id": "s1", "sketch": sketch()}]},
    }
    row = {
        "id": uuid4(),
        "revision": 1,
        "created_at": "now",
        "document": plan,
        "prompt_version": "v6",
        "catalog_digest": "catalog",
    }
    monkeypatch.setattr(api, "read_plan", lambda *_: row)
    monkeypatch.setattr(
        api,
        "revision",
        lambda *_: {
            "document": {"storyboard": {"scenes": [{"id": "s1", "content_hash": "planned-hash"}]}}
        },
    )
    result = api.get_plan(
        uuid4(), LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic"), store, MagicMock()
    )
    assert result["animatic"] == {
        "fps": 5,
        "scenes": [
            {"scene_id": "s1", "scene_hash": "planned-hash", "sketch": sketch(), "figures": {}}
        ],
    }
    plan["validated_plan"] = {"scenes": [{"id": "s1"}]}
    assert (
        api.get_plan(
            uuid4(),
            LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic"),
            store,
            MagicMock(),
        )["animatic"]["scenes"]
        == []
    )


@pytest.mark.parametrize("figure_id", [None, "", "missing"])
def test_figure_objects_require_nonempty_source_binding(figure_id: str | None) -> None:
    value = sketch()
    value["objects"][0]["shape"] = "figure"
    if figure_id != "missing":
        value["objects"][0]["figure_id"] = figure_id
    with pytest.raises(ValidationError):
        MotionSketch.model_validate(value)


def test_source_figures_and_saved_null_primitives_still_validate() -> None:
    value = sketch()
    value["objects"][0].update(shape="figure", figure_id="source-figure-1")
    value["objects"][1]["figure_id"] = None
    result = MotionSketch.model_validate(value)
    assert result.objects[0].figure_id == "source-figure-1"
    assert result.objects[1].figure_id is None
    value["objects"][1]["figure_id"] = "source-figure-1"
    with pytest.raises(ValidationError):
        MotionSketch.model_validate(value)


def test_motion_binding_accepts_retiming_but_rejects_content_changes() -> None:
    from menumotion_api.motion_plans import compatible_motion_scene

    original: dict[str, Any] = {
        "id": "s1",
        "content_hash": "original",
        "title": "Equation",
        "narration": {"source": "script", "text": "Pitch error", "start": 0, "end": 20},
        "visual": {"template": "equation_explain@1", "params": {"equation_id": "eq1"}},
        "sources": [{"evidence_id": "eq1"}],
    }
    retimed = deepcopy(original)
    retimed["content_hash"] = "retimed"
    retimed["narration"].update(start=10, end=25)
    assert compatible_motion_scene(original, retimed)
    for field, value in (
        ("title", "Different equation"),
        ("visual", {"template": "equation_explain@1", "params": {"equation_id": "eq2"}}),
        ("sources", []),
        ("narration", {**retimed["narration"], "text": "New scientific claim"}),
    ):
        changed = {**retimed, field: value}
        assert not compatible_motion_scene(original, changed)


def test_plan_sketches_bind_only_compatible_current_draft_scenes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import HTTPException
    from menumotion_api.planner import api
    from menumotion_api.profile import LOCAL_USER_ID, LocalProfile

    original: dict[str, Any] = {
        "id": "s1",
        "content_hash": "original",
        "narration": {"text": "Equation", "start": 0, "end": 20},
    }
    current = deepcopy(original)
    current["content_hash"] = "retimed"
    current["narration"].update(start=10, end=25)
    plan = {
        "id": uuid4(),
        "revision": 1,
        "created_at": "now",
        "prompt_version": "v6",
        "catalog_digest": "catalog",
        "document": {
            "blocking": False,
            "issues": [],
            "project_issues": [],
            "simulation": {},
            "validated_plan": {"scenes": [{"id": "s1", "sketch": sketch()}]},
        },
    }
    saved = {"stale": False, "version": 2, "document": {"storyboard": {"scenes": [current]}}}
    monkeypatch.setattr(api, "read_plan", lambda *_: plan)
    monkeypatch.setattr(
        api, "revision", lambda *_: {"document": {"storyboard": {"scenes": [original]}}}
    )
    monkeypatch.setattr(api, "draft", lambda *_: saved)
    args = (
        uuid4(),
        LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic"),
        MagicMock(),
        MagicMock(),
    )
    assert api.get_plan(*args, draft_version=2)["animatic"]["scenes"][0]["scene_hash"] == "retimed"
    current["narration"]["text"] = "Changed content"
    assert api.get_plan(*args, draft_version=2)["animatic"]["scenes"][0]["scene_hash"] == "original"
    with pytest.raises(HTTPException) as error:
        api.get_plan(*args, draft_version=1)
    assert error.value.status_code == 409


def test_cli_scene_schema_requires_figure_id_only_on_source_figures() -> None:
    from menumotion_api.llm.claude_code_provider import cli_schema

    # Inspect exactly the schema sent to the structured-output provider, not just
    # Pydantic validation: the former schema allowed figure_id=null on a figure.
    schema = cli_schema(ScenesProposal.model_json_schema())
    objects = schema["$defs"]["MotionSketch"]["properties"]["objects"]["items"]
    branches = {branch["$ref"].rsplit("/", 1)[1] for branch in objects["oneOf"]}
    assert branches == {"PrimitiveObject", "FigureObject"}
    figure = schema["$defs"]["FigureObject"]
    assert figure["properties"]["shape"]["const"] == "figure"
    assert "figure_id" in figure["required"]
    assert figure["properties"]["figure_id"]["type"] == "string"
    assert figure["properties"]["figure_id"]["minLength"] == 1
    primitive = schema["$defs"]["PrimitiveObject"]
    assert "figure" not in primitive["properties"]["shape"]["enum"]
    assert primitive["properties"]["figure_id"]["type"] == "null"
