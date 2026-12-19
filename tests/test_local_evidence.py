"""Local inference boundaries and code-bound source selection, without a running model."""

import json
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent import local_model
from menumotion_agent.local_model import LocalModel
from menumotion_api.evidence.local import batches, extract_local, page_spans, validate_selection
from menumotion_api.evidence.rules import build, normalized, quote_matches

from menumotion_specs.models import EquationEvidence, EvidencePack

DIGEST = "a" * 64
NAME = "local:test"


def installed() -> dict[str, Any]:
    return {"name": NAME, "digest": DIGEST, "size": 2_000_000, "details": {"format": "gguf"}}


def reply(content: str = '{"claims":[]}') -> dict[str, Any]:
    return {
        "model": NAME,
        "done": True,
        "done_reason": "stop",
        "message": {"content": content},
        "prompt_eval_count": 100,
        "eval_count": 10,
        "total_duration": 1_000_000,
    }


@pytest.mark.parametrize("name", ["remote:cloud", "remote:CLOUD", "https://host/model", "../x"])
def test_cloud_and_external_model_names_are_rejected(name: str) -> None:
    with pytest.raises(ValueError):
        LocalModel(name, DIGEST)


@pytest.mark.parametrize(
    "change", [{"remote_host": "https://host"}, {"remote_model": "remote"}, {"size": 384}]
)
def test_installed_inventory_cannot_select_remote_alias(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    monkeypatch.setattr(
        local_model, "local_request", lambda *a: {"models": [{**installed(), **change}]}
    )
    with pytest.raises(ValueError):
        LocalModel.installed(NAME)


def test_digest_change_prevents_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def request(path: str, *args: Any) -> dict[str, Any]:
        calls.append(path)
        return {"models": [{**installed(), "digest": "b" * 64}]} if path == "/api/tags" else {}

    monkeypatch.setattr(local_model, "local_request", request)
    with pytest.raises(ValueError, match="changed"):
        LocalModel(NAME, DIGEST).chat("system", "page", {})
    assert "/api/chat" not in calls


@pytest.mark.parametrize(
    "change",
    [
        {"done_reason": "length"},
        {"message": {"content": "{}", "tool_calls": [{"function": {"name": "exec"}}]}},
        {"model": "other:test"},
        {"eval_count": -1},
        {"eval_count": True},
    ],
)
def test_incomplete_tool_or_invalid_usage_reply_is_rejected(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    def request(path: str, *args: Any) -> dict[str, Any]:
        if path == "/api/tags":
            return {"models": [installed()]}
        return {} if path == "/api/show" else {**reply(), **change}

    monkeypatch.setattr(local_model, "local_request", request)
    with pytest.raises(ValueError):
        LocalModel(NAME, DIGEST).chat("system", "page", {})


def test_local_request_omits_tools_and_uses_fixed_sampling(monkeypatch: pytest.MonkeyPatch) -> None:
    bodies = []

    def request(path: str, *args: Any) -> dict[str, Any]:
        if path == "/api/tags":
            return {"models": [installed()]}
        if path == "/api/show":
            return {}
        bodies.append(args[0])
        return reply()

    monkeypatch.setattr(local_model, "local_request", request)
    LocalModel(NAME, DIGEST).chat("system", "page", {"type": "object"})
    assert "tools" not in bodies[0]
    assert bodies[0]["options"]["seed"] == 42
    assert bodies[0]["options"]["temperature"] == 0
    assert bodies[0]["stream"] is False


def source() -> dict[str, Any]:
    return {
        "source_id": "00000000-0000-4000-8000-000000000001",
        "path": "paper.pdf",
        "role": "manuscript",
        "report": {
            "kind": "pdf",
            "extractable_text": True,
            "pages": 1,
            "chunks": [
                {
                    "text": "A result is uncertain. It does not establish causation.",
                    "anchor": {"page": 1},
                }
            ],
        },
    }


def test_spans_preserve_paragraph_qualifications_and_exact_source() -> None:
    item = source()
    paragraph = item["report"]["chunks"][0]["text"]
    spans = page_spans([paragraph])
    assert normalized(paragraph) in spans.values()
    assert "It does not establish causation." in spans.values()
    assert all(quote_matches(item, 1, span) for span in spans.values())


def test_foreign_span_is_rejected_before_caching(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    content = json.dumps({"selections": {"s999": "f"}})
    monkeypatch.setattr(LocalModel, "chat", lambda *a, **kw: reply(content))
    with pytest.raises(ValueError, match="does not belong"):
        extract_local([source()], LocalModel(NAME, DIGEST), cache_directory=tmp_path)
    assert not list(tmp_path.iterdir())


def test_selection_binds_source_and_reuses_only_matching_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = []

    def chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(args)
        identities = list(args[3]["properties"]["selections"]["properties"])
        return reply(
            json.dumps(
                {
                    "selections": {
                        identity: "f" if index == 0 else "x"
                        for index, identity in enumerate(identities)
                    }
                }
            )
        )

    monkeypatch.setattr(LocalModel, "chat", chat)
    item = source()
    model = LocalModel(NAME, DIGEST)
    proposal, usage = extract_local([item], model, cache_directory=tmp_path)
    candidate = proposal.candidates[0]
    assert str(candidate.source_id) == item["source_id"]
    assert candidate.page == 1 and quote_matches(item, 1, candidate.quote)
    assert proposal.findings == [0] and not usage[0]["reused_response"]
    _, usage = extract_local([item], model, cache_directory=tmp_path)
    assert usage[0]["reused_response"] and len(calls) == 1
    extract_local([item], model, seed=43, cache_directory=tmp_path)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "output",
    [
        '{"selections":{}}',
        '{"selections":{"s0":"f","s999":"l"}}',
        '{"selections":{"s0":"f","s0":"l"}}',
    ],
)
def test_classification_must_cover_each_supplied_id_once(output: str) -> None:
    with pytest.raises(ValueError):
        validate_selection(output, {"s0": "The model has limited scope."})


def test_batches_keep_all_spans_and_exclude_only_structural_references() -> None:
    text = "\n\n".join(
        f"Measurement {number} is an assigned fixture value." for number in range(150)
    )
    spans = page_spans([text])
    assert len(spans) == 150
    grouped = batches(spans, source(), 1)
    identities = [identity for batch in grouped for identity in batch["candidate_spans"]]
    assert len(identities) == len(set(identities)) == 150
    assert set(identities) == set(spans)
    assert page_spans(["Running header\n\nReferences (background)\n\n[1] Citation text."]) == {}
    assert (
        "References to past work do not validate this model."
        in page_spans(["References to past work do not validate this model."]).values()
    )


def brief_candidates(statements: list[str]) -> list[Any]:
    from uuid import UUID

    from menumotion_api.evidence.rules import Candidate

    return [
        Candidate(source_id=UUID(source()["source_id"]), page=1, quote=text, statement=text)
        for text in statements
    ]


def test_brief_follows_the_ai_labels_for_any_wording() -> None:
    from menumotion_api.evidence.local import brief_indices

    candidates = brief_candidates(
        [
            "We construct a reproducible fixture to study delayed steering information.",
            "In this work, we propose a way to balance a two-wheeled robot with spiking neurons.",
        ]
    )
    # The AI's label decides, even when another sentence has textbook purpose wording.
    assert brief_indices(candidates, ["background", "problem"], "problem", 1) == [1]


def test_brief_wording_fallback_runs_only_without_ai_labels() -> None:
    from menumotion_api.evidence.local import brief_indices

    candidates = brief_candidates(
        [
            "The robot carries an inertial sensor on its chassis.",
            "In this work, we propose a way to balance a two-wheeled robot with spiking neurons.",
        ]
    )
    roles = ["method", "background"]
    assert brief_indices(candidates, roles, "problem", 1) == []
    assert brief_indices(candidates, roles, "problem", 1, fallback=True) == [1]


def test_missing_ai_problem_label_uses_fallback_with_a_warning() -> None:
    class Classifier:
        name, digest, context_tokens = NAME, DIGEST, 8192

        def chat(
            self, system: str, context: str, schema: dict[str, Any], **kw: Any
        ) -> dict[str, Any]:
            ids = schema["properties"]["selections"]["properties"]
            return reply(json.dumps({"selections": dict.fromkeys(ids, "b")}))

    item = source()
    item["report"]["chunks"][0]["text"] = (
        "In this work, we propose a new controller for balancing robots."
    )
    proposal, _ = extract_local([item], Classifier())
    assert proposal.problem is not None
    assert proposal.roles[proposal.problem] == "background"
    assert any(
        issue.code == "brief_fallback" and issue.field_path == "brief/problem"
        for issue in proposal.extraction_warnings
    )


def test_incomplete_equation_fragment_is_flagged_without_entering_brief() -> None:
    class Classifier:
        name, digest, context_tokens = NAME, DIGEST, 8192

        def chat(
            self, system: str, context: str, schema: dict[str, Any], **kw: Any
        ) -> dict[str, Any]:
            ids = schema["properties"]["selections"]["properties"]
            return reply(json.dumps({"selections": dict.fromkeys(ids, "f")}))

    item = source()
    item["report"]["chunks"][0]["text"] = "The fitted coefficient increases by 2.\n\nG = 12345"
    proposal, _ = extract_local([item], Classifier())
    assert all(candidate.quote.endswith(".") for candidate in proposal.candidates)
    assert any(issue.code == "incomplete_source_span" for issue in proposal.extraction_warnings)


class EquationClassifier:
    name, digest, context_tokens = NAME, DIGEST, 8192

    def chat(self, system: str, context: str, schema: dict[str, Any], **kw: Any) -> dict[str, Any]:
        ids = schema["properties"]["selections"]["properties"]
        return reply(json.dumps({"selections": dict.fromkeys(ids, "e")}))


def test_equation_span_becomes_equation_candidate() -> None:
    expression = "y = a exp(-k t) + c (2)"
    item = source()
    item["report"]["chunks"][0]["text"] = expression
    proposal, _ = extract_local([item], EquationClassifier())
    assert len(proposal.candidates) == 1
    candidate = proposal.candidates[0]
    assert candidate.kind == "equation"
    assert candidate.evidence_label is None
    assert candidate.quote == expression
    assert candidate.statement == expression


def test_equation_candidate_builds_equation_evidence() -> None:
    expression = "y = a exp(-k t) + c (2)"
    item = source()
    item["sha256"] = "sha256:" + "b" * 64
    item["report"]["chunks"][0]["text"] = expression
    proposal, _ = extract_local([item], EquationClassifier())
    packed = build([item], proposal, mode="local_semantic_preview")
    pack = EvidencePack.model_validate(packed["pack"])
    equations = [item for item in pack.items if isinstance(item, EquationEvidence)]
    assert len(equations) == 1
    assert equations[0].expression == expression


def test_non_equation_span_without_punctuation_still_excluded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api.evidence import local as local_module

    monkeypatch.setattr(local_module, "page_spans", lambda parts: {"s0": "y grows"})
    proposal, _ = extract_local([source()], EquationClassifier())
    assert proposal.candidates == []
    assert any(issue.code == "incomplete_source_span" for issue in proposal.extraction_warnings)


def test_recorded_classifications_refuse_changed_wire_input() -> None:
    from menumotion_api.evidence.local import SYSTEM
    from menumotion_api.evidence.replay import RecordedModel
    from menumotion_api.projects import ProjectConflict

    trace = {
        "model": NAME,
        "model_digest": DIGEST,
        "request_ids": ["recorded"],
        "diagnostics": [{"context_tokens": 8192, "wire_input_hash": "sha256:old"}],
    }
    model = RecordedModel(trace, {})
    with pytest.raises(ProjectConflict, match="schema changed"):
        model.chat(SYSTEM, "<<<UNTRUSTED_PAGE_JSON>>>\n{}\n<<<END_UNTRUSTED_PAGE_JSON>>>", {})
    assert model.position == 0


def test_progress_reports_precounted_batch_total() -> None:
    class Classifier:
        name, digest, context_tokens = NAME, DIGEST, 8192
        batch_bytes = 3000  # small prompts force several batches

        def chat(
            self, system: str, context: str, schema: dict[str, Any], **kw: Any
        ) -> dict[str, Any]:
            ids = schema["properties"]["selections"]["properties"]
            return reply(json.dumps({"selections": dict.fromkeys(ids, "x")}))

    item = source()
    item["report"]["chunks"][0]["text"] = "\n\n".join(
        f"Sentence {index} reports a measured value of {index} units." for index in range(40)
    )
    seen: list[tuple[int, int]] = []
    _, usage = extract_local(
        [item], Classifier(), progress=lambda e: seen.append((e["completed"], e["total"]))
    )
    total = len(usage)
    assert total > 1
    assert seen == [(index, total) for index in range(1, total + 1)]


def test_instruction_drafts_outside_the_word_range_are_dropped() -> None:
    from unittest.mock import MagicMock

    from menumotion_api.evidence.instructions import draft_instructions
    from menumotion_api.llm.types import GatewayConfig

    brief = {"problem": None, "method": None, "findings": [{"text": "A.", "page": 1}]}
    gateway = MagicMock()
    gateway.config = GatewayConfig()
    for words, kept in ((100, False), (800, True), (2000, False)):
        text = " ".join(["word"] * words)
        gateway.run.return_value = {
            "status": "succeeded",
            "id": "x",
            "result": {"video": text, "lab": text},
        }
        result = draft_instructions(MagicMock(), MagicMock(), MagicMock(), brief, [], gateway)
        assert (result is not None) is kept
    # No findings: nothing to draft from, and no model call.
    gateway.run.reset_mock()
    assert (
        draft_instructions(MagicMock(), MagicMock(), MagicMock(), {"findings": []}, [], gateway)
        is None
    )
    gateway.run.assert_not_called()


def test_instruction_drafts_receive_preferences_and_cache_them_separately() -> None:
    from unittest.mock import MagicMock

    from menumotion_api.evidence.instructions import draft_instructions
    from menumotion_api.llm.types import GatewayConfig

    gateway = MagicMock()
    gateway.config = GatewayConfig()
    gateway.run.return_value = {
        "status": "succeeded",
        "result": {"video": "word " * 800, "lab": "word " * 800},
    }
    preferences: dict[str, Any] = {
        "duration_seconds": 300,
        "research_video": {
            "audience": "students",
            "technical_detail": "accessible",
            "narration": "silent",
            "sections": ["Results", "Limitations"],
        },
    }
    brief = {"findings": [{"text": "Observed finding."}]}
    assert draft_instructions(
        MagicMock(), MagicMock(), MagicMock(), brief, [], gateway, preferences=preferences
    )
    first = gateway.run.call_args.args
    assert first[5]["research_video_preferences"] == {
        **preferences["research_video"],
        "duration_seconds": 300,
    }
    preferences["duration_seconds"] = 120
    draft_instructions(
        MagicMock(), MagicMock(), MagicMock(), brief, [], gateway, preferences=preferences
    )
    assert first[2] != gateway.run.call_args.args[2]
