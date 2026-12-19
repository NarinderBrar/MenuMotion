"""The OpenAI adapter is tool-free, private-keyed and normalizes usage; no network here."""

import os
from pathlib import Path
from typing import Any

import pytest
from menumotion_api.llm.openai_provider import OpenAIProvider, normalize, read_key
from menumotion_api.llm.types import ProviderFailure, ProviderRequest, Stage

MODEL = "gpt-5.4-2026-03-05"


def request(**changes: Any) -> ProviderRequest:
    values: dict[str, Any] = {
        "stage": Stage.PLAN,
        "model": MODEL,
        "effort": "medium",
        "prompt": "RULES\nUse only the output schema.\n<<<UNTRUSTED_CONTEXT_JSON>>>\n{}\n<<<END>>>",
        "output_schema": {"type": "object"},
        "max_input_tokens": 1000,
        "max_output_tokens": 500,
        "timeout_seconds": 30,
    }
    return ProviderRequest.model_validate({**values, **changes})


def reply(content: str = '{"a":1}', finish: str = "stop", **message: Any) -> dict[str, Any]:
    return {
        "choices": [{"finish_reason": finish, "message": {"content": content, **message}}],
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "prompt_tokens_details": {"cached_tokens": 30},
        },
    }


def test_request_shape_is_tool_free_structured_and_unstored() -> None:
    sent: dict[str, Any] = {}

    def transport(body: dict[str, Any], headers: dict[str, str], timeout: int) -> dict[str, Any]:
        sent.update(body=body, headers=headers, timeout=timeout)
        return reply()

    result = OpenAIProvider(transport, key="sk-test").generate(request())
    body = sent["body"]
    assert body["model"] == MODEL and body["store"] is False
    assert "tools" not in body and body["response_format"]["type"] == "json_schema"
    assert (
        body["messages"][0]["role"] == "developer"
        and "UNTRUSTED" not in body["messages"][0]["content"]
    )
    assert body["messages"][1]["content"].startswith("<<<UNTRUSTED_CONTEXT_JSON>>>")
    assert body["max_completion_tokens"] == 500 and sent["timeout"] == 30
    assert sent["headers"]["Authorization"] == "Bearer sk-test"
    assert result.output == '{"a":1}' and result.usage is not None
    assert (result.usage.input_tokens, result.usage.cache_read_input_tokens) == (70, 30)


@pytest.mark.parametrize(
    "value,stop",
    [
        (reply(finish="length"), "max_tokens"),
        (reply(finish="content_filter"), "refusal"),
        (reply(refusal="I can't"), "refusal"),
        (reply(tool_calls=[{"id": "x"}]), "tool_use"),
    ],
)
def test_stop_reasons_are_normalized_without_output(value: dict[str, Any], stop: str) -> None:
    result = normalize(value, request())
    assert result.stop_reason == stop and result.output is None


def test_missing_usage_is_unknown_and_unpriced_models_are_refused() -> None:
    with pytest.raises(ProviderFailure):
        normalize({"choices": []}, request())
    with pytest.raises(ValueError, match="Unpriced"):
        OpenAIProvider(lambda *_: reply(), key="sk-x").generate(request(model="gpt-unknown"))


def test_key_file_must_be_private(tmp_path: Path) -> None:
    key = tmp_path / "key"
    key.write_text("sk-test\n")
    os.chmod(key, 0o644)
    with pytest.raises(PermissionError):
        read_key(key)
    os.chmod(key, 0o600)
    assert read_key(key) == "sk-test"
