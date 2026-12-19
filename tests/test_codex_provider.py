"""Codex JSONL protocol, isolation and shared stage routing without model calls."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from menumotion_api.llm.codex_provider import (
    ENVELOPE_SCHEMA,
    MODEL,
    CodexProvider,
    normalize,
    run_cli,
)
from menumotion_api.llm.runtime import ProviderConfig, RuntimeConfig
from menumotion_api.llm.types import ProviderFailure, ProviderRequest, Stage


def request() -> ProviderRequest:
    return ProviderRequest(
        stage=Stage.PLAN,
        model=MODEL,
        effort="low",
        prompt="Return synthetic JSON\n<<<UNTRUSTED_CONTEXT_JSON>>>\n{}",
        output_schema={"type": "object"},
        max_input_tokens=120000,
        max_output_tokens=100,
        timeout_seconds=30,
    )


def stream(*events: dict[str, Any]) -> bytes:
    return b"\n".join(json.dumps(event).encode() for event in events)


def message(text: str = '{"json_output":"{\\"ok\\":true}"}') -> dict[str, Any]:
    return {"type": "item.completed", "item": {"type": "agent_message", "text": text}}


def completed(**counts: Any) -> dict[str, Any]:
    return {
        "type": "turn.completed",
        "usage": {"input_tokens": 80, "cached_input_tokens": 20, "output_tokens": 10, **counts},
    }


def test_codex_normalizes_final_json_and_disjoint_cache_usage() -> None:
    response = CodexProvider(
        lambda _: stream(
            {"type": "thread.started", "thread_id": "synthetic"},
            {"type": "turn.started"},
            message("Working on the response"),
            {"type": "item.completed", "item": {"type": "reasoning", "text": "Synthetic"}},
            message(),
            completed(),
        )
    ).generate(request())
    assert response.stop_reason == "stop" and json.loads(response.output or "") == {"ok": True}
    assert response.usage is not None
    assert response.usage.input_tokens == 60 and response.usage.cache_read_input_tokens == 20
    assert response.usage.output_tokens == 10


def test_codex_unknown_usage_output_limit_and_missing_answer() -> None:
    assert normalize(stream(message(), {"type": "turn.completed"}), request()).usage is None
    assert normalize(stream(message(), completed(output_tokens=101)), request()).stop_reason == (
        "max_tokens"
    )
    assert normalize(stream(completed()), request()).stop_reason == "refusal"


@pytest.mark.parametrize(
    "kind", ["command_execution", "file_change", "mcp_tool_call", "web_search", "future_tool"]
)
def test_codex_rejects_observed_tools_even_before_completion(kind: str) -> None:
    response = normalize(
        stream({"type": "item.started", "item": {"type": kind}}, message(), completed()), request()
    )
    assert response.stop_reason == "tool_use" and response.tool_calls == (kind,)


@pytest.mark.parametrize(
    "raw",
    [
        b"garbage",
        b"[]",
        stream(message()),
        stream(message(), completed(), completed()),
        stream({"type": "turn.failed"}),
        stream({"type": "error"}, message(), completed()),
        stream(message("[]"), completed()),
        stream(message('{"json_output":"[]"}'), completed()),
        stream(message('{"json_output":{}}'), completed()),
        stream(message('{"json_output":"not JSON"}'), completed()),
        stream(message('{"ok":true}'), completed()),
        stream(message("not JSON"), completed()),
        stream(message(), completed(input_tokens=-1)),
        stream(message(), completed(cached_input_tokens=81)),
        stream(message(), completed(output_tokens=True)),
        stream({"type": "item.completed", "item": None}),
        stream({"type": "unknown"}),
    ],
)
def test_codex_fails_closed_on_invalid_and_failed_streams(raw: bytes) -> None:
    with pytest.raises(ProviderFailure) as failure:
        normalize(raw, request())
    assert failure.value.sent


def test_codex_cli_passes_schema_system_and_large_context_without_argv_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "menumotion_api.llm.codex_provider.shutil.which", lambda _: "/usr/bin/codex"
    )
    value = request().model_copy(
        update={
            "prompt": request().prompt + "x" * 120001,
            "model": "custom-model",
            "effort": "high",
        }
    )

    def transport(command: tuple[str, ...], payload: bytes, timeout: int, cwd: str) -> bytes:
        assert command[:2] == ("/usr/bin/codex", "exec")
        assert command[-1] == "-" and "x" * 120001 in payload.decode()
        assert timeout == value.timeout_seconds
        assert Path(cwd).name.startswith("menumotion-codex-")
        assert command[command.index("--model") + 1] == "custom-model"
        assert command[command.index("--sandbox") + 1] == "read-only"
        for flag in ("--ignore-user-config", "--ignore-rules", "--ephemeral", "--json"):
            assert flag in command
        schema = Path(command[command.index("--output-schema") + 1])
        assert json.loads(schema.read_text()) == ENVELOPE_SCHEMA
        settings = {
            command[i + 1].split("=", 1)[0]: json.loads(command[i + 1].split("=", 1)[1])
            for i, arg in enumerate(command)
            if arg == "-c"
        }
        assert settings["model_reasoning_effort"] == "high"
        assert "Return synthetic JSON" in Path(settings["model_instructions_file"]).read_text()
        assert (
            json.dumps(value.output_schema) in Path(settings["model_instructions_file"]).read_text()
        )
        assert settings["web_search"] == "disabled" and settings["mcp_servers"] == {}
        assert settings["project_doc_max_bytes"] == 0
        assert settings["approval_policy"] == "never"
        assert not any(value for key, value in settings.items() if key.startswith("features."))
        return stream(message(), completed())

    monkeypatch.setattr("menumotion_api.llm.codex_provider.run_command", transport)
    assert run_cli(value) == stream(message(), completed())


def test_missing_cli_is_not_a_sent_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("menumotion_api.llm.codex_provider.shutil.which", lambda _: None)
    with pytest.raises(ProviderFailure) as failure:
        run_cli(request())
    assert not failure.value.sent


def test_all_example_stages_use_codex_without_implicit_fallbacks() -> None:
    runtime = RuntimeConfig.load(Path("services/api/llm-routing.example.json"))
    gateway = runtime.build_gateway(MagicMock())
    assert isinstance(gateway.providers["codex"], CodexProvider)
    assert len(gateway.config.routes) == 8
    for config in gateway.config.routes.values():
        assert config.primary.provider == "codex" and config.primary.model == MODEL
        assert config.primary.effort == "low" and not config.fallbacks
    scenes = gateway.config.routes[Stage.PLAN]
    assert scenes.timeout_seconds == 600 and scenes.attempt_timeout_seconds == 300
    assert all(
        config.timeout_seconds == 120 and config.attempt_timeout_seconds is None
        for stage, config in gateway.config.routes.items()
        if stage not in {Stage.PLAN, Stage.FIGURE_ANALYSIS}
    )
    figures = gateway.config.routes[Stage.FIGURE_ANALYSIS]
    assert figures.timeout_seconds == 180 and figures.attempt_timeout_seconds == 90
    with pytest.raises(ValueError, match="network=true"):
        ProviderConfig(adapter="codex", network=False)
