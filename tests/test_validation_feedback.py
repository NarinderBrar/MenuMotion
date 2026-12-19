"""Synthetic regressions for source-free, bounded structured-output correction."""

import json
from copy import deepcopy
from uuid import uuid4

import pytest
from menumotion_api.llm.fixture import CheckOutput
from menumotion_api.llm.validation import repair_prompt, validation_issues
from menumotion_api.planner.contracts import ScenesProposal
from menumotion_api.planner.prompt import EXAMPLE_OUTPUT
from pydantic import ValidationError


def test_missing_figure_binding_gets_a_precise_path_without_source_values() -> None:
    value = {"scenes": deepcopy(EXAMPLE_OUTPUT["scenes"])}
    value["scenes"][0]["sketch"]["objects"][0].update(shape="figure", figure_id=None)
    with pytest.raises(ValidationError) as caught:
        ScenesProposal.model_validate(value)
    issues = validation_issues(caught.value, ScenesProposal.model_json_schema())
    assert issues[0]["path"] == "/scenes/0/sketch/objects/0/figure/figure_id"
    assert issues[0]["code"] == "string_type"
    assert "input" not in issues[0] and "None" not in json.dumps(issues)


def test_unknown_field_names_and_private_values_never_enter_diagnostics() -> None:
    with pytest.raises(ValidationError) as caught:
        CheckOutput.model_validate(
            {"synthetic": True, "message": None, "PRIVATE_SOURCE_KEY": "PRIVATE_VALUE"}
        )
    issues = validation_issues(caught.value, CheckOutput.model_json_schema())
    assert "PRIVATE" not in json.dumps(issues)
    assert any(issue["path"] == "/field" for issue in issues)
    corrected = repair_prompt("original schema and context", issues, 2000)
    assert corrected and "VALIDATION_REPAIR_JSON" in corrected and "/message" in corrected
    assert "never invent" in corrected
    assert repair_prompt("x" * 1000, issues, 1000) is None


def test_malformed_json_gets_normalized_feedback_and_issue_counts_are_bounded() -> None:
    assert validation_issues(ValueError("PRIVATE_OUTPUT"), {})[0]["code"] == "json_invalid"
    with pytest.raises(ValidationError) as caught:
        CheckOutput.model_validate({f"secret-{i}": "PRIVATE" for i in range(100)})
    issues = validation_issues(caught.value, CheckOutput.model_json_schema())
    assert len(issues) == 12
    assert "PRIVATE" not in json.dumps(issues) and "secret" not in json.dumps(issues)


def test_cross_field_errors_get_specific_safe_correction_hints() -> None:
    value = {"scenes": deepcopy(EXAMPLE_OUTPUT["scenes"])}
    keys = value["scenes"][0]["sketch"]["tracks"][0]["keys"]
    keys[1]["at"] = keys[0]["at"]
    with pytest.raises(ValidationError) as caught:
        ScenesProposal.model_validate(value)
    issues = validation_issues(caught.value, ScenesProposal.model_json_schema())
    assert "strictly increasing" in issues[0]["hint"]
    assert "ctx" not in json.dumps(issues)


@pytest.mark.parametrize("code", ["unknown_usage", "budget_cap", "no_route", "tool_use"])
def test_unsafe_failures_are_not_offered_as_automatic_retries(code: str) -> None:
    from menumotion_api.planning_failure import failure

    assert failure("scenes", code)["retryable"] is False


def test_saved_storyboard_check_failure_becomes_retryable_without_requeueing() -> None:
    from menumotion_api.planning_failure import failure, planning_failure

    stored = {**failure("checks", "validation_failed"), "retryable": False}
    handoff = {"status": "not_started", "failure": stored}
    current = planning_failure(None, uuid4(), handoff)
    assert current == {**stored, "retryable": True}
    assert handoff["status"] == "not_started"
    assert stored["retryable"] is False
