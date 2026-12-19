"""Evidence through the local agent CLI route (owner decision 2026-11-12)."""

from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

from menumotion_api.evidence.local import batches
from menumotion_api.evidence.loopback import (
    AGENT_MODEL,
    OPENCODE_AGENT_MODEL,
    AgentModel,
    AuditedModel,
    is_agent,
)
from menumotion_api.llm.types import Stage


def test_agent_route_reads_a_whole_page_per_call() -> None:
    spans = {
        f"s{i}": "A sentence from the paper of roughly sixty characters long." for i in range(120)
    }
    source: dict[str, Any] = {"sha256": "sha256:" + "a" * 64}
    assert len(batches(spans, source, 1)) > 1
    assert len(batches(spans, source, 1, AgentModel().batch_bytes)) == 1


def test_agent_model_uses_the_claude_code_provider_with_network_allowed() -> None:
    assert is_agent(AGENT_MODEL) and not is_agent("qwen3:4b-instruct")
    model = AuditedModel(AgentModel(), MagicMock(), uuid4(), uuid4(), "sha256:x", [], {})
    config = model.gateway.config
    assert config.allow_network is True
    route = config.routes[Stage.EVIDENCE].primary
    assert route.provider == "claude-code" and route.model == AGENT_MODEL
    assert model.batch_bytes == AgentModel().batch_bytes


def test_agent_model_can_route_evidence_through_the_opencode_provider() -> None:
    assert is_agent(OPENCODE_AGENT_MODEL)
    model = AuditedModel(
        AgentModel(
            name=OPENCODE_AGENT_MODEL,
            digest="agent-cli:" + OPENCODE_AGENT_MODEL,
            provider="opencode",
        ),
        MagicMock(),
        uuid4(),
        uuid4(),
        "sha256:x",
        [],
        {},
    )
    config = model.gateway.config
    assert config.allow_network is True
    assert config.version == "opencode-evidence-v1"
    route = config.routes[Stage.EVIDENCE].primary
    assert route.provider == "opencode" and route.model == OPENCODE_AGENT_MODEL


def test_a_full_agent_batch_fits_the_gateway_input_bound() -> None:
    import json

    from menumotion_api.evidence.local import SYSTEM, selection_schema
    from menumotion_api.llm.types import canonical

    spans = {
        f"s{i}": "Spans with “quotes”, µm·s⁻¹ and [12] citations, as on a real page."
        for i in range(400)
    }
    source: dict[str, Any] = {"sha256": "sha256:" + "a" * 64}
    model = AuditedModel(AgentModel(), MagicMock(), uuid4(), uuid4(), "sha256:x", [], {})
    limit = model.gateway.config.routes[Stage.EVIDENCE].max_input_tokens
    for batch in batches(spans, source, 1, AgentModel().batch_bytes):
        context = (
            "<<<UNTRUSTED_PAGE_JSON>>>\n"
            + json.dumps(batch, ensure_ascii=False)
            + "\n<<<END_UNTRUSTED_PAGE_JSON>>>"
        )
        schema = selection_schema(batch["candidate_spans"])
        payload = {"page_request": context, "selected_images": []}
        rendered = SYSTEM + canonical(schema).decode() + canonical(payload).decode()
        assert len(rendered.encode()) < limit


def test_agent_batches_never_exceed_the_answer_label_limit() -> None:
    from menumotion_api.evidence.local import MAX_SPANS

    spans = {f"s{i}": "Short span." for i in range(300)}
    source: dict[str, Any] = {"sha256": "sha256:" + "a" * 64}
    result = batches(spans, source, 1, AgentModel().batch_bytes)
    assert all(len(batch["candidate_spans"]) <= MAX_SPANS for batch in result)
    assert sum(len(batch["candidate_spans"]) for batch in result) == 300


def test_published_papers_label_reported_results_as_recorded_data() -> None:
    from menumotion_api.evidence.local import SYSTEM, SYSTEM_PUBLISHED, evidence_label

    assert evidence_label("f", published=True) == "recorded_data"
    assert evidence_label("F", published=True) == "model_output"
    # Synthetic manuscripts are unchanged: never recorded data.
    assert evidence_label("f", published=False) == "model_output"
    assert evidence_label("F", published=False) == "illustration"
    assert "synthetic" not in SYSTEM_PUBLISHED and "synthetic" in SYSTEM
