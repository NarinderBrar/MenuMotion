"""TEMPORARY Claude Code planner provider, tested with a fake CLI (no real calls)."""

import json
import subprocess
from typing import Any

import pytest
from menumotion_api.llm.claude_code_provider import (
    FREE,
    MAX_ARGUMENT,
    MODEL,
    ClaudeCodeProvider,
    cli_arguments,
    cli_schema,
    run_cli,
)
from menumotion_api.llm.types import ProviderFailure, ProviderRequest, Stage
from menumotion_api.planner.remote import claude_code_gateway

SYSTEM = "RULES\nUse only the output schema."
CONTEXT = "<<<UNTRUSTED_CONTEXT_JSON>>>\n{}\n<<<END>>>"


def request(**changes: Any) -> ProviderRequest:
    values: dict[str, Any] = {
        "stage": Stage.PLAN,
        "model": MODEL,
        "effort": "medium",
        "prompt": f"{SYSTEM}\n{CONTEXT}",
        "output_schema": {"type": "object"},
        "max_input_tokens": 1000,
        "max_output_tokens": 500,
        "timeout_seconds": 30,
    }
    return ProviderRequest.model_validate({**values, **changes})


def reply(**changes: Any) -> str:
    value: dict[str, Any] = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "stop_reason": "tool_use",  # structured output travels through an internal tool
        "structured_output": {"a": 1},
        "result": '{"a":1}',
        "usage": {
            "input_tokens": 10,
            "cache_read_input_tokens": 20,
            "cache_creation_input_tokens": 30,
            "output_tokens": 40,
        },
        "total_cost_usd": 0.5,
    }
    value.update(changes)
    return json.dumps(value)


class FakeCli:
    def __init__(self, code: int = 0, stdout: str | None = None):
        self.code, self.stdout = code, reply() if stdout is None else stdout
        self.calls: list[tuple[list[str], str, int]] = []

    def __call__(self, arguments: list[str], stdin: str, timeout: int) -> tuple[int, str]:
        self.calls.append((arguments, stdin, timeout))
        return self.code, self.stdout


def test_cli_is_tool_free_isolated_and_splits_system_from_untrusted_context() -> None:
    cli = FakeCli()
    response = ClaudeCodeProvider(cli).generate(request())
    arguments, stdin, timeout = cli.calls[0]
    assert arguments[:1] == ["-p"] and timeout == 30
    for flag, value in (
        ("--tools", ""),
        ("--setting-sources", ""),
        ("--output-format", "json"),
        ("--system-prompt", SYSTEM),
        ("--json-schema", '{"type":"object"}'),
    ):
        assert arguments[arguments.index(flag) + 1] == value
    assert {"--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"} <= set(
        arguments
    )
    assert "--model" not in arguments
    assert stdin == CONTEXT and SYSTEM not in stdin
    assert response.stop_reason == "stop" and json.loads(response.output or "") == {"a": 1}
    assert response.usage is not None and response.usage.total_input == 60


def png_image() -> dict[str, str]:
    import base64
    import hashlib
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (4, 3), "white").save(buffer, format="PNG")
    raw = buffer.getvalue()
    return {
        "name": "figure-0",
        "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
        "data_base64": base64.b64encode(raw).decode(),
    }


def test_images_travel_inline_as_named_stream_json_blocks_with_tools_off() -> None:
    image = png_image()
    data = image["data_base64"]
    progress = json.dumps({"type": "system", "subtype": "init"})
    cli = FakeCli(stdout=progress + "\n" + reply() + "\n")
    response = ClaudeCodeProvider(cli).generate(
        request(stage=Stage.FIGURE_ANALYSIS, images=[image])
    )
    arguments, stdin, _ = cli.calls[0]
    assert arguments[arguments.index("--input-format") + 1] == "stream-json"
    assert arguments[arguments.index("--output-format") + 1] == "stream-json"
    assert arguments[arguments.index("--tools") + 1] == ""
    message = json.loads(stdin)
    content = message["message"]["content"]
    assert message["type"] == "user" and content[0] == {"type": "text", "text": CONTEXT}
    assert content[1] == {"type": "text", "text": "Image figure-0:"}
    assert content[2]["type"] == "image" and content[2]["source"]["data"] == data
    assert SYSTEM not in stdin
    assert response.stop_reason == "stop" and json.loads(response.output or "") == {"a": 1}


def test_stream_reply_without_a_result_event_is_a_failure() -> None:
    image = png_image()
    cli = FakeCli(stdout=json.dumps({"type": "system"}) + "\n")
    with pytest.raises(ProviderFailure):
        ClaudeCodeProvider(cli).generate(request(images=[image]))


def test_image_capable_agent_routes_include_figure_analysis() -> None:
    from menumotion_api.llm.opencode_provider import OpencodeProvider
    from menumotion_api.planner.remote import opencode_gateway

    claude = claude_code_gateway(store=None, provider=ClaudeCodeProvider(FakeCli()))  # type: ignore[arg-type]
    assert Stage.FIGURE_ANALYSIS in claude.config.routes
    # OpenCode attaches images as message files (`--file`), so it analyses figures too.
    opencode = opencode_gateway(store=None, provider=OpencodeProvider())  # type: ignore[arg-type]
    assert Stage.FIGURE_ANALYSIS in opencode.config.routes


def test_named_model_is_passed_through() -> None:
    arguments = cli_arguments(request(model="claude-code/sonnet"), SYSTEM)
    assert arguments[arguments.index("--model") + 1] == "sonnet"


@pytest.mark.parametrize(
    ("stdout", "code"),
    [
        (reply(is_error=True, subtype="error_during_execution"), 1),
        (reply(subtype="error_max_turns"), 0),
        ("not json", 1),
        (reply(usage={"input_tokens": -1}), 0),
        ("[]", 0),
    ],
)
def test_errors_never_return_output(stdout: str, code: int) -> None:
    with pytest.raises(ProviderFailure):
        ClaudeCodeProvider(FakeCli(code, stdout)).generate(request())


def test_missing_structured_output_or_token_overrun_returns_no_output() -> None:
    refused = ClaudeCodeProvider(FakeCli(stdout=reply(structured_output=None))).generate(request())
    assert refused.stop_reason == "refusal" and refused.output is None
    usage = {"input_tokens": 1, "output_tokens": 501}
    over = ClaudeCodeProvider(FakeCli(stdout=reply(usage=usage))).generate(request())
    assert over.stop_reason == "max_tokens" and over.output is None


def test_tools_and_oversized_prompts_are_refused() -> None:
    with pytest.raises(ValueError):
        cli_arguments(request(), "x" * (MAX_ARGUMENT + 1))
    with pytest.raises(ValueError):
        ClaudeCodeProvider(FakeCli()).generate(request(prompt="no context marker"))


def test_route_is_free_networked_and_opt_in() -> None:
    gateway = claude_code_gateway(store=None, provider=ClaudeCodeProvider(FakeCli()))  # type: ignore[arg-type]
    assert gateway.config.allow_network is True
    assert gateway.config.version == "claude-code-plan-v1"
    for name, stage in gateway.config.routes.items():
        assert stage.primary.provider == "claude-code"
        assert stage.primary.rates == FREE
        # The whole storyboard is one long answer; other stages keep the 120 s bound.
        # Usage is summed over the CLI session, so every stage gets agent token bounds.
        expected = (600, 300, 262144, 32000) if name == Stage.PLAN else (120, None, 262144, 32000)
        assert (
            stage.timeout_seconds,
            stage.attempt_timeout_seconds,
            stage.max_input_tokens,
            stage.max_output_tokens,
        ) == expected
    assert ClaudeCodeProvider.network is True


def test_openapi_discriminator_is_dropped_but_a_property_named_discriminator_is_kept() -> None:
    schema = {
        "oneOf": [{"$ref": "#/$defs/A"}],
        "discriminator": {"propertyName": "kind", "mapping": {"a": "#/$defs/A"}},
        "properties": {"discriminator": {"type": "string"}},
    }
    assert cli_schema(schema) == {
        "oneOf": [{"$ref": "#/$defs/A"}],
        "properties": {"discriminator": {"type": "string"}},
    }


def test_revision_schema_reaches_the_cli_without_openapi_keywords() -> None:
    # The CLI's strict JSON Schema check rejected ItemOutput's discriminator (exit 1).
    from menumotion_api.change_rules import ItemOutput

    raw = ItemOutput.model_json_schema()
    assert "discriminator" in json.dumps(raw)
    req = request(stage=Stage.REVISION, output_schema=raw)
    arguments = cli_arguments(req, "system")
    sent = arguments[arguments.index("--json-schema") + 1]
    assert '"propertyName"' not in sent


def test_missing_claude_never_selects_agy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MENUMOTION_MOCK_CLAUDE_CODE", raising=False)
    monkeypatch.setenv("MENUMOTION_CLAUDE_BACKEND", "agy")
    lookups: list[str] = []

    def which(name: str) -> str | None:
        lookups.append(name)
        return "/usr/bin/agy" if name == "agy" else None

    monkeypatch.setattr("menumotion_api.llm.claude_code_provider.shutil.which", which)
    with pytest.raises(ProviderFailure) as failure:
        run_cli([], "synthetic", 1)
    assert not failure.value.sent
    assert lookups == ["claude"]


def test_failed_claude_returns_its_failure_without_another_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MENUMOTION_MOCK_CLAUDE_CODE", raising=False)
    monkeypatch.setattr(
        "menumotion_api.llm.claude_code_provider.shutil.which", lambda _: "/usr/bin/claude"
    )
    calls: list[list[str]] = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, "unavailable", "usage limit error")

    monkeypatch.setattr("menumotion_api.llm.claude_code_provider.subprocess.run", run)
    assert run_cli(["-p"], "synthetic", 1) == (1, "unavailable")
    assert calls == [["/usr/bin/claude", "-p"]]
