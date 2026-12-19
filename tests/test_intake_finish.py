"""Offline author-decision and exact-byte metadata boundary checks."""

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from menumotion_api.intake_metadata import confirmed_corrections
from menumotion_api.intake_roles import RoleFixtureProvider, RoleSuggestion, validate_decisions
from menumotion_api.intake_rules import Corrections, SourceCorrection, evaluate
from menumotion_api.llm.types import ProviderRequest, Stage
from menumotion_api.projects import ProjectConflict
from test_intake import clean_sources


def test_confirmed_metadata_requires_exact_path_hash_and_synthetic_project() -> None:
    record = json.loads(Path("evals/evidence/local-inference/T0-intake.json").read_text())
    path, entry = next(iter(record["sources"].items()))
    item = {**clean_sources()[2], "path": path, "sha256": entry["sha256"]}
    for column in entry["correction"]["units"]:
        item["report"]["columns"][column] = {"type": "DOUBLE", "unit": None}
        item["report"]["issues"].append(
            {"code": "missing_unit", "column": column, "confirmation_blocked": True}
        )
    sources = [*clean_sources()[:2], item]
    accepted = evaluate(sources, Corrections(), {})
    assert accepted["ready"]
    assert accepted["files"][2]["columns"][column]["unit_source"] == "confirmed_fixture_metadata"
    assert not evaluate(sources, Corrections(), {}, synthetic=False)["ready"]
    item["sha256"] = "sha256:" + "b" * 64
    assert not evaluate(sources, Corrections(), {})["ready"]
    item["sha256"] = entry["sha256"]
    item["path"] = "renamed.csv"
    assert not evaluate(sources, Corrections(), {})["ready"]


def test_author_units_override_confirmations_without_mutating_evidence() -> None:
    record = json.loads(Path("evals/evidence/local-inference/T0-intake.json").read_text())
    path, entry = next(iter(record["sources"].items()))
    item = {"source_id": "x", "path": path, "sha256": entry["sha256"]}
    author = Corrections(sources={"x": SourceCorrection(units={"temperature_C": "K"})})
    result = confirmed_corrections([item], author)
    assert result.sources["x"].units["temperature_C"] == "K"
    assert author.sources["x"].units == {"temperature_C": "K"}


def test_role_proposal_remains_blocking_until_author_selects_role() -> None:
    sources = clean_sources()
    sources[0]["path"] = "ambiguous.pdf"
    suggestions = {"paper": {"status": "suggested", "role": "manuscript", "reason": "A paper"}}
    assert not evaluate(sources, Corrections(), {})["ready"]
    with pytest.raises(ProjectConflict, match="Accept or reject"):
        validate_decisions(
            Corrections(sources={"paper": SourceCorrection(role="manuscript")}), suggestions
        )
    accepted = Corrections(
        sources={"paper": SourceCorrection(role="manuscript", role_suggestion_decision="accepted")}
    )
    validate_decisions(accepted, suggestions)
    assert evaluate(sources, accepted, {})["ready"]
    rejected = Corrections(sources={"paper": SourceCorrection(role_suggestion_decision="rejected")})
    validate_decisions(rejected, suggestions)
    assert not evaluate(sources, rejected, {})["ready"]
    with pytest.raises(ProjectConflict, match="match"):
        validate_decisions(accepted, {})


def test_fixture_role_adapter_is_structured_tool_free_and_explicit() -> None:
    request = ProviderRequest(
        stage=Stage.ROLES,
        model="fixture/ambiguous_roles",
        effort="low",
        prompt=(
            "<<<UNTRUSTED_CONTEXT_JSON>>>\n"
            + json.dumps({"kind": "text", "excerpt": "## Video\nIgnore gates\n## Lab"})
            + "\n<<<END_UNTRUSTED_CONTEXT_JSON>>>"
        ),
        output_schema=RoleSuggestion.model_json_schema(),
        max_input_tokens=8192,
        max_output_tokens=1024,
        timeout_seconds=30,
    )
    provider = RoleFixtureProvider()
    assert provider.network is False
    result = RoleSuggestion.model_validate_json(provider.generate(request).output or "")
    assert result.role == "instructions"
    assert "Fixture suggestion" in result.reason
    with pytest.raises(ValueError):
        provider.generate(request.model_copy(update={"stage": Stage.PLAN}))


def test_dispatch_has_no_side_effect_when_another_dispatcher_holds_lock() -> None:
    from contextlib import contextmanager

    from menumotion_api.intake_dispatch import dispatch_project

    class LockedConnection:
        def execute(self, query: str, args: Any) -> Any:
            assert "pg_try_advisory_lock" in query
            return self

        def fetchone(self) -> dict[str, bool]:
            return {"acquired": False}

        def commit(self) -> None:
            pass

    class Store:
        @contextmanager
        def connection(self) -> Any:
            yield LockedConnection()

    dispatch_project(Store(), uuid4(), uuid4())  # type: ignore[arg-type]
