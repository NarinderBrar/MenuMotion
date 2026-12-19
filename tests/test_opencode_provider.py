"""OpenCode planner and evidence provider, tested with a fake CLI."""

import base64
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from menumotion_api.llm.opencode_provider import (
    AGENT,
    MODEL,
    MODEL_ENV,
    OLLAMA_ENV,
    OpencodeProvider,
    agent_config,
    cli_arguments,
    extract_json_block,
    run_cli,
    write_agent_config,
)
from menumotion_api.llm.types import ProviderFailure, ProviderRequest, Stage
from menumotion_api.planner.remote import opencode_gateway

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


def ndjson_reply(text: str = '{"a": 1}', input_tok: int = 10, output_tok: int = 20) -> str:
    lines = [
        json.dumps({"type": "step_start", "timestamp": 1234, "part": {"type": "step-start"}}),
        json.dumps({"type": "text", "timestamp": 1235, "part": {"type": "text", "text": text}}),
        json.dumps(
            {
                "type": "step_finish",
                "timestamp": 1236,
                "part": {
                    "type": "step-finish",
                    "tokens": {"input": input_tok, "output": output_tok, "cache": {"read": 5}},
                },
            }
        ),
    ]
    return "\n".join(lines)


class FakeCli:
    def __init__(self, code: int = 0, stdout: str | None = None):
        self.code, self.stdout = code, ndjson_reply() if stdout is None else stdout
        self.calls: list[tuple[list[str], str, int]] = []

    def __call__(self, arguments: list[str], stdin: str, timeout: int) -> tuple[int, str]:
        self.calls.append((arguments, stdin, timeout))
        return self.code, self.stdout


def test_opencode_generate_success() -> None:
    cli = FakeCli()
    response = OpencodeProvider(cli).generate(request())
    assert response.stop_reason == "stop"
    assert response.output is not None and response.usage is not None
    assert json.loads(response.output) == {"a": 1}
    assert response.usage.input_tokens == 10
    assert response.usage.output_tokens == 20
    assert response.usage.cache_read_input_tokens == 5


def test_opencode_extracts_json_fenced_block() -> None:
    fenced = 'Here is the result:\n```json\n{"scenes": [{"id": "s1"}]}\n```'
    parsed = extract_json_block(fenced)
    assert parsed == {"scenes": [{"id": "s1"}]}


def test_opencode_handles_non_zero_exit() -> None:
    cli = FakeCli(code=1, stdout="Some error")
    with pytest.raises(ProviderFailure):
        OpencodeProvider(cli).generate(request())


def test_opencode_gateway_setup() -> None:
    gateway = opencode_gateway(store=None, provider=OpencodeProvider(FakeCli()))  # type: ignore[arg-type]
    config = gateway.config
    assert config.version == "opencode-plan-v1"
    assert config.allow_network is True
    assert config.routes[Stage.PLAN].primary.provider == "opencode"


def test_opencode_cli_is_pure_and_uses_a_tool_free_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(MODEL_ENV, raising=False)
    arguments = cli_arguments(request())
    assert arguments[:3] == ["--pure", "--agent", AGENT]
    assert "--model" not in arguments
    write_agent_config(str(tmp_path))
    config = json.loads((tmp_path / "opencode.json").read_text(encoding="utf-8"))
    agent = config["agent"][AGENT]
    assert agent["tools"] == {"*": False}
    assert agent["permission"] == {"*": "deny"}
    assert agent["prompt"].startswith("Return only JSON")
    assert "steps" not in agent
    assert "provider" not in config
    assert {rule["action"] for rule in config["policies"]} >= {
        "mcp.use",
        "skill.use",
        "plugin.use",
        "websearch.use",
    }


def test_opencode_ollama_model_registers_an_isolated_local_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(MODEL_ENV, "ollama/qwen3:4b-instruct")
    monkeypatch.setenv(OLLAMA_ENV, "http://127.0.0.1:11434/v1")
    config = agent_config()
    assert config["small_model"] == "ollama/qwen3:4b-instruct"
    provider = config["provider"]["ollama"]
    assert provider["npm"] == "@ai-sdk/openai-compatible"
    assert provider["options"]["baseURL"] == "http://127.0.0.1:11434/v1"
    assert list(provider["models"]) == ["qwen3:4b-instruct"]


def test_opencode_config_is_accepted_with_every_tool_disabled(tmp_path: Path) -> None:
    executable = shutil.which("opencode")
    if executable is None:
        pytest.skip("opencode CLI is not installed")
    write_agent_config(str(tmp_path))
    listed = subprocess.run(
        [executable, "agent", "list"], cwd=tmp_path, capture_output=True, text=True, timeout=60
    )
    assert listed.returncode == 0, listed.stderr
    assert AGENT in listed.stdout
    resolved = subprocess.run(
        [executable, "debug", "agent", AGENT],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert resolved.returncode == 0, resolved.stderr
    agent = json.loads(resolved.stdout)
    assert agent.get("steps") is None
    assert agent["tools"] and all(value is False for value in agent["tools"].values())


def test_opencode_model_can_be_pinned_by_request_or_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(MODEL_ENV, "anthropic/claude-sonnet-5-5")
    assert cli_arguments(request())[-2:] == ["--model", "anthropic/claude-sonnet-5-5"]
    assert cli_arguments(request(model="opencode/anthropic/claude-opus-4-1"))[-2:] == [
        "--model",
        "anthropic/claude-opus-4-1",
    ]


def test_opencode_generate_passes_the_isolation_flags() -> None:
    cli = FakeCli()
    OpencodeProvider(cli).generate(request())
    arguments, _, _ = cli.calls[0]
    assert "--pure" in arguments
    assert arguments[arguments.index("--agent") + 1] == AGENT


def test_opencode_data_and_revision_gateways_share_the_agent_contract() -> None:
    from menumotion_api.change_requests import opencode_revision_gateway
    from menumotion_api.intake_data import opencode_data_gateway

    data = opencode_data_gateway(store=None)  # type: ignore[arg-type]
    revision = opencode_revision_gateway(store=None)  # type: ignore[arg-type]
    assert data.config.version == "opencode-data-v1"
    assert data.config.routes[Stage.DATA].primary.provider == "opencode"
    assert revision.config.version == "opencode-revision-v2"
    assert revision.config.routes[Stage.REVISION].primary.provider == "opencode"
    assert revision.config.routes[Stage.PLAN].primary.provider == "opencode"


def test_opencode_cli_runs_in_an_isolated_project_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> SimpleNamespace:
        observed["command"] = command
        observed["kwargs"] = kwargs
        observed["config"] = json.loads(
            (Path(kwargs["cwd"]) / "opencode.json").read_text(encoding="utf-8")
        )
        return SimpleNamespace(returncode=0, stdout=ndjson_reply())

    monkeypatch.setattr(
        "menumotion_api.llm.opencode_provider.shutil.which", lambda name: "/usr/bin/opencode"
    )
    monkeypatch.setattr("menumotion_api.llm.opencode_provider.os.path.isfile", lambda path: True)
    monkeypatch.setattr("menumotion_api.llm.opencode_provider.subprocess.run", fake_run)
    monkeypatch.setenv("OPENCODE_CONFIG", "/tmp/injected.json")
    monkeypatch.setenv("OPENCODE_PERMISSION", '{"*": "allow"}')
    monkeypatch.setenv("MENUMOTION_TEST_ENV", "kept")

    code, _ = run_cli(["--pure", "--agent", AGENT], "prompt", 5)
    assert code == 0
    environment = observed["kwargs"]["env"]
    assert environment["PWD"] == observed["kwargs"]["cwd"]
    assert "OPENCODE_CONFIG" not in environment
    assert "OPENCODE_PERMISSION" not in environment
    assert environment["MENUMOTION_TEST_ENV"] == "kept"
    assert observed["config"]["agent"][AGENT]["tools"] == {"*": False}


def test_opencode_cli_registers_the_ollama_model_it_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> SimpleNamespace:
        observed["config"] = json.loads(
            (Path(kwargs["cwd"]) / "opencode.json").read_text(encoding="utf-8")
        )
        return SimpleNamespace(returncode=0, stdout=ndjson_reply())

    monkeypatch.setattr(
        "menumotion_api.llm.opencode_provider.shutil.which", lambda name: "/usr/bin/opencode"
    )
    monkeypatch.setattr("menumotion_api.llm.opencode_provider.os.path.isfile", lambda path: True)
    monkeypatch.setattr("menumotion_api.llm.opencode_provider.subprocess.run", fake_run)

    code, _ = run_cli(
        ["--pure", "--agent", AGENT, "--model", "ollama/qwen3:4b-instruct"], "prompt", 5
    )
    assert code == 0
    assert observed["config"]["small_model"] == "ollama/qwen3:4b-instruct"
    assert list(observed["config"]["provider"]["ollama"]["models"]) == ["qwen3:4b-instruct"]


def test_opencode_attaches_images_as_message_files(monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib
    import io

    from menumotion_api.llm.types import ImageInput
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (4, 3), "white").save(buffer, format="PNG")
    raw = buffer.getvalue()
    image = ImageInput(
        name="sample-0",
        sha256="sha256:" + hashlib.sha256(raw).hexdigest(),
        data_base64=base64.b64encode(raw).decode(),
    )
    observed: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> SimpleNamespace:
        files = [command[i + 1] for i, part in enumerate(command) if part == "--file"]
        observed["files"] = [Path(f).read_bytes() for f in files]
        observed["inside"] = all(f.startswith(kwargs["cwd"]) for f in files)
        observed["tools"] = json.loads((Path(kwargs["cwd"]) / "opencode.json").read_text())[
            "agent"
        ][AGENT]["tools"]
        observed["prompt"] = kwargs["input"]
        return SimpleNamespace(returncode=0, stdout=ndjson_reply())

    monkeypatch.setattr(
        "menumotion_api.llm.opencode_provider.shutil.which", lambda name: "/usr/bin/opencode"
    )
    monkeypatch.setattr("menumotion_api.llm.opencode_provider.os.path.isfile", lambda path: True)
    monkeypatch.setattr("menumotion_api.llm.opencode_provider.subprocess.run", fake_run)

    response = OpencodeProvider().generate(request(images=[image.model_dump()]))
    assert response.stop_reason == "stop"
    assert observed["files"] == [base64.b64decode(image.data_base64)]
    assert observed["inside"]
    # Attachments need no tool: the locked agent keeps every tool off.
    assert observed["tools"] == {"*": False}
    assert "Attached images, in order: sample-0." in observed["prompt"]
    assert OpencodeProvider.supports_images is True
