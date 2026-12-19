"""Exact batch schemas, bounded retries and cache migration for evidence responses."""

import json
import os
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api.evidence.local import (
    SYSTEM_PUBLISHED,
    PageExtraction,
    page_extraction_model,
    selection_schema,
)
from menumotion_api.evidence.loopback import AgentModel, AuditedModel
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import (
    Prompt,
    ProviderRequest,
    ProviderResponse,
    Stage,
    Usage,
    content_hash,
)
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectStore
from pydantic import ValidationError

SPANS = {"s0": "A synthetic background statement.", "s7": "A synthetic model finding."}
COMPLETE = {"selections": {"s0": "b", "s7": "f"}}
INCOMPLETE = {"selections": {"s0": "b"}}


@pytest.mark.parametrize(
    "value",
    [
        INCOMPLETE,
        {"selections": {}},
        {"selections": {"s0": "b", "s7": "f", "s99": "x"}},
        {"selections": {"s0": "b", "s7": "invalid"}},
    ],
)
def test_gateway_contract_rejects_missing_foreign_or_invalid_classifications(
    value: dict[str, Any],
) -> None:
    contract = page_extraction_model(SPANS)
    assert contract.model_config["extra"] == "forbid"
    assert contract.model_json_schema() == selection_schema(SPANS)
    with pytest.raises(ValidationError):
        contract.model_validate_json(json.dumps(value), strict=True)


def test_contracts_are_scoped_to_their_batches_and_preserve_output_shape() -> None:
    first = page_extraction_model(SPANS)
    other = page_extraction_model({"s90": "Another synthetic page."})
    assert first.model_validate_json(json.dumps(COMPLETE), strict=True).model_dump() == COMPLETE
    with pytest.raises(ValidationError):
        other.model_validate_json(json.dumps(COMPLETE), strict=True)


def test_evidence_passes_exact_batch_contract_to_gateway() -> None:
    gateway = MagicMock()
    gateway.config.routes = {Stage.EVIDENCE: MagicMock()}
    gateway.run.return_value = {"status": "succeeded", "id": str(uuid4()), "result": COMPLETE}
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = {"inputs": 10, "outputs": 5, "duration": 1}
    model = AuditedModel(
        AgentModel(), store, uuid4(), LOCAL_USER_ID, "sha256:synthetic", [], {}, gateway=gateway
    )
    context = (
        "<<<UNTRUSTED_PAGE_JSON>>>\n"
        + json.dumps({"candidate_spans": SPANS})
        + "\n<<<END_UNTRUSTED_PAGE_JSON>>>"
    )
    result = model.chat(SYSTEM_PUBLISHED, context, selection_schema(SPANS))
    contract = gateway.run.call_args.args[-1]
    assert contract.model_json_schema() == selection_schema(SPANS)
    # The gateway renders this schema once as OUTPUT_SCHEMA_JSON; the context must not
    # repeat it in every batch (token plan Phase 5, 2026-11-26).
    payload = gateway.run.call_args.args[-2]
    assert "selection_schema" not in payload and payload["page_request"] == context
    assert gateway.run.call_args.args[-3].version == "evidence-published-v3-single-schema"
    with pytest.raises(ValidationError):
        contract.model_validate_json(json.dumps(INCOMPLETE), strict=True)
    assert json.loads(result["message"]["content"]) == COMPLETE


class EvidenceReplies:
    network = False

    def __init__(self, replies: list[dict[str, Any]]):
        self.replies = iter(replies)
        self.calls: list[ProviderRequest] = []

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls.append(request)
        return ProviderResponse(
            stop_reason="stop",
            output=json.dumps(next(self.replies)),
            usage=Usage(input_tokens=10, output_tokens=5),
        )


@pytest.mark.skipif(os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration")
@pytest.mark.parametrize("recover", [True, False])
def test_incomplete_evidence_retries_before_caching(core: ProjectStore, recover: bool) -> None:
    project = core.create("Synthetic exact span validation", is_fixture=True)
    provider = EvidenceReplies([INCOMPLETE, COMPLETE if recover else INCOMPLETE])
    gateway = Gateway(core, {"fixture": provider})
    result = gateway.run(
        project.id,
        LOCAL_USER_ID,
        "synthetic-span-contract",
        Stage.EVIDENCE,
        Prompt(version="exact-spans-test-v1", system="Classify each synthetic span."),
        {"candidate_spans": SPANS},
        page_extraction_model(SPANS),
    )
    assert len(provider.calls) == 2
    assert provider.calls[0].output_schema == selection_schema(SPANS)
    with core.connection() as conn:
        rows = conn.execute(
            "SELECT status FROM llm_calls WHERE project_id=%s ORDER BY attempt", (project.id,)
        ).fetchall()
        cached = conn.execute(
            "SELECT result FROM llm_cache WHERE project_id=%s", (project.id,)
        ).fetchall()
    assert rows[0]["status"] == "invalid_output"
    if recover:
        assert result["status"] == "succeeded" and result["result"] == COMPLETE
        assert [row["result"] for row in cached] == [COMPLETE]
    else:
        assert result["status"] == "failed" and result["error_code"] == "invalid_output"
        assert not cached


@pytest.mark.skipif(os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration")
def test_old_incomplete_cache_is_bypassed_without_request_key_conflicts(core: ProjectStore) -> None:
    project = core.create("Synthetic evidence cache migration", is_fixture=True)
    provider = EvidenceReplies([INCOMPLETE, COMPLETE])
    gateway = Gateway(core, {"fixture": provider})
    model = AuditedModel(
        AgentModel(), core, project.id, LOCAL_USER_ID, "sha256:synthetic", [], {}, gateway=gateway
    )
    context = (
        "<<<UNTRUSTED_PAGE_JSON>>>\n"
        + json.dumps({"candidate_spans": SPANS})
        + "\n<<<END_UNTRUSTED_PAGE_JSON>>>"
    )
    old_payload = {
        "page_request": context,
        "selection_schema": selection_schema(SPANS),
        "seed": 42,
        "model_digest": model.digest,
        "context_tokens": model.context_tokens,
        "intake_hash": model.intake_hash,
        "selected_images": [],
    }
    old_key = (
        "local-evidence-" + content_hash({"payload": old_payload, "system": SYSTEM_PUBLISHED})[7:]
    )
    legacy = gateway.run(
        project.id,
        LOCAL_USER_ID,
        old_key,
        Stage.EVIDENCE,
        Prompt(version="evidence-published-v1", system=SYSTEM_PUBLISHED),
        old_payload,
        PageExtraction,
    )
    assert legacy["status"] == "succeeded" and legacy["result"] == INCOMPLETE
    result = model.chat(SYSTEM_PUBLISHED, context, selection_schema(SPANS))
    assert json.loads(result["message"]["content"]) == COMPLETE
    assert len(provider.calls) == 2
    model.chat(SYSTEM_PUBLISHED, context, selection_schema(SPANS))
    assert len(provider.calls) == 2
