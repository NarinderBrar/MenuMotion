"""Native Antigravity protocol and stage registration checks."""

import base64
import hashlib
import io
import json
import shlex
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from menumotion_api.llm.agy_provider import AGENT, AgyProvider, normalize, run_cli
from menumotion_api.llm.runtime import RuntimeConfig
from menumotion_api.llm.types import ImageInput, ProviderFailure, ProviderRequest, Stage
from PIL import Image


def request() -> ProviderRequest:
    return ProviderRequest(
        stage=Stage.PLAN,
        model="gemini-3.8-flash-low",
        effort="low",
        prompt="Return synthetic JSON\n<<<UNTRUSTED_CONTEXT_JSON>>>\n{}",
        output_schema={"type": "object"},
        max_input_tokens=120000,
        max_output_tokens=100,
        timeout_seconds=30,
    )


def reply(**overrides: Any) -> bytes:
    result = {
        "status": "SUCCESS",
        "structured_output": {"ok": True},
        "usage": {"input_tokens": 80, "cache_read_tokens": 20, "output_tokens": 10},
        **overrides,
    }
    return json.dumps({"event": "result", "result": result}).encode()


def test_agy_normalizes_structured_output_and_cache_usage() -> None:
    response = AgyProvider(lambda _: reply()).generate(request())
    assert response.stop_reason == "stop" and json.loads(response.output or "") == {"ok": True}
    assert response.usage is not None and response.usage.input_tokens == 60
    assert response.usage.cache_read_input_tokens == 20


def test_agy_preserves_unknown_usage_and_rejects_output_limit_and_tools() -> None:
    assert normalize(reply(usage=None), request()).usage is None
    assert (
        normalize(reply(usage={"input_tokens": 10, "output_tokens": 101}), request()).stop_reason
        == "max_tokens"
    )
    tool = {"event": "step_update", "step_update": {"tool_name": "run_command"}}
    response = normalize(json.dumps(tool).encode() + b"\n" + reply(), request())
    assert response.stop_reason == "tool_use" and response.tool_calls == ("run_command",)


def test_agy_internal_finish_envelope_is_not_an_external_tool_call() -> None:
    finish = {"event": "step_update", "step_update": {"tool_name": "finish"}}
    response = normalize(json.dumps(finish).encode() + b"\n" + reply(), request())
    assert response.stop_reason == "stop" and not response.tool_calls


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"{}",
        reply() + b"\n" + reply(),
        reply(status="ERROR"),
        reply(usage={"input_tokens": 10, "cache_read_tokens": 11, "output_tokens": 1}),
        reply(usage={"input_tokens": True, "output_tokens": 1}),
    ],
)
def test_agy_fails_closed_on_invalid_or_failed_results(raw: bytes) -> None:
    with pytest.raises(ProviderFailure) as failure:
        normalize(raw, request())
    assert failure.value.sent


def test_agy_cli_uses_isolated_tool_free_agent_and_schema_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("menumotion_api.llm.agy_provider.shutil.which", lambda _: "/usr/bin/agy")

    def transport(command: tuple[str, ...], payload: bytes, timeout: int, directory: str) -> bytes:
        assert command[0] == "/usr/bin/agy"
        assert command[command.index("--model") + 1] == request().model
        assert command[command.index("--effort") + 1] == "low"
        assert command[command.index("--agent") + 1] == AGENT
        assert "--dangerously-skip-permissions" not in command  # Only for image reads.
        settings = json.loads(command[command.index("--settings") + 1])
        assert "command(*)" in settings["permissions"]["deny"]
        assert "mcp(*)" in settings["permissions"]["deny"]
        agent = (Path(directory) / ".agents" / "agents" / f"{AGENT}.md").read_text()
        assert "tools: [finish]" in agent and "inheritMcp: false" in agent
        assert "Return synthetic JSON" in agent
        assert "<<<UNTRUSTED_CONTEXT_JSON>>>" not in agent
        schema = Path(command[command.index("--json-schema") + 1])
        assert json.loads(schema.read_text()) == request().output_schema
        assert payload == b""
        assert command[command.index("-p") + 1].startswith(request().prompt)
        hooks = json.loads((Path(directory) / ".agents" / "hooks.json").read_text())
        gate = hooks["menumotion-no-tools"]["PreToolUse"][0]
        assert gate["matcher"] == "*"
        for tool, decision in (
            ("run_command", "deny"),
            ("manage_task", "deny"),
            ("finish", "allow"),
        ):
            hook = subprocess.run(
                shlex.split(gate["hooks"][0]["command"]),
                input=json.dumps({"toolCall": {"name": tool}}),
                capture_output=True,
                text=True,
                check=True,
            )
            assert json.loads(hook.stdout)["decision"] == decision
        assert timeout == 30
        return reply()

    monkeypatch.setattr("menumotion_api.llm.agy_provider.run_command", transport)
    assert run_cli(request()) == reply()


def test_agy_rejects_prompts_over_the_cli_argument_bound_before_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("menumotion_api.llm.agy_provider.shutil.which", lambda _: "/usr/bin/agy")
    value = request().model_copy(
        update={"prompt": "x" * 120001 + "\n<<<UNTRUSTED_CONTEXT_JSON>>>\n{}"}
    )
    with pytest.raises(ProviderFailure) as failure:
        run_cli(value)
    assert not failure.value.sent


def test_agy_model_effort_conflict_fails_at_startup_and_before_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic import ValidationError

    runtime = RuntimeConfig.load(Path("services/api/llm-routing.example.json"))
    config = runtime.model_dump(mode="json")
    config["providers"] = {"agy": {"adapter": "agy"}}
    for stage in config["gateway"]["routes"].values():
        stage["primary"].update(provider="agy", model=request().model)
    config["gateway"]["routes"]["evidence_pack"]["primary"]["effort"] = "medium"
    with pytest.raises(ValidationError, match="requires effort=low"):
        RuntimeConfig.model_validate(config)
    launch = MagicMock()
    monkeypatch.setattr("menumotion_api.llm.agy_provider.run_command", launch)
    with pytest.raises(ProviderFailure) as failure:
        run_cli(request().model_copy(update={"effort": "medium"}))
    assert not failure.value.sent
    launch.assert_not_called()


def png() -> ImageInput:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 3), "white").save(buffer, format="PNG")
    raw = buffer.getvalue()
    return ImageInput(
        name="sample-0",
        sha256="sha256:" + hashlib.sha256(raw).hexdigest(),
        data_base64=base64.b64encode(raw).decode(),
    )


def test_agy_images_are_viewable_only_inside_the_scratch_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("menumotion_api.llm.agy_provider.shutil.which", lambda _: "/usr/bin/agy")
    images = request().model_copy(update={"images": (png(),)})

    def transport(command: tuple[str, ...], payload: bytes, timeout: int, directory: str) -> bytes:
        attached = Path(directory) / "images" / "00-sample-0.png"
        assert attached.read_bytes() == base64.b64decode(images.images[0].data_base64)
        # Absolute path: the CLI's read_file rejects relative ones.
        assert str(attached.resolve()) in command[command.index("-p") + 1]
        settings = json.loads(command[command.index("--settings") + 1])
        assert settings["allowNonWorkspaceAccess"] is False
        assert command[command.index("--add-dir") + 1] == str(attached.parent.resolve())
        # Exactly the attached files; print mode cannot ask for anything else.
        assert settings["permissions"]["allow"] == [f"read_file({attached.resolve()})"]
        assert {"write_file(*)", "command(*)", "read_url(*)", "mcp(*)"} <= set(
            settings["permissions"]["deny"]
        )
        agent = (Path(directory) / ".agents" / "agents" / f"{AGENT}.md").read_text()
        assert "tools: [finish, read_file]" in agent
        gate = json.loads((Path(directory) / ".agents" / "hooks.json").read_text())
        command_line = gate["menumotion-no-tools"]["PreToolUse"][0]["hooks"][0]["command"]
        image = str(attached.resolve())
        # With permission prompts skipped, the gate is the guard: exact image paths only.
        assert "--dangerously-skip-permissions" in command
        for call, decision in (
            ({"name": "read_file", "args": {"Path": f'"{image}"'}}, "allow"),
            ({"name": "view_file", "args": {"path": image}}, "allow"),
            ({"name": "finish", "args": {"result": "{}"}}, "allow"),
            ({"name": "read_file", "args": {"Path": "/home/user/.ssh/id_rsa"}}, "deny"),
            ({"name": "read_file", "args": {"Path": image, "Other": "/etc/passwd"}}, "deny"),
            ({"name": "read_file", "args": {}}, "deny"),
            ({"name": "write_to_file", "args": {"Path": image}}, "deny"),
            ({"name": "run_command", "args": {"CommandLine": "ls"}}, "deny"),
        ):
            hook = subprocess.run(
                shlex.split(command_line),
                input=json.dumps({"toolCall": call}),
                capture_output=True,
                text=True,
                check=True,
            )
            assert json.loads(hook.stdout)["decision"] == decision, call
        return reply()

    monkeypatch.setattr("menumotion_api.llm.agy_provider.run_command", transport)
    assert run_cli(images) == reply()
    assert AgyProvider.supports_images is True
    # Viewing an attached image is part of the answer; any other tool still fails closed.
    viewed = b"\n".join(
        [
            json.dumps(
                {"event": "step_update", "step_update": {"tool_name": "read_file"}}
            ).encode(),
            reply(),
        ]
    )
    assert normalize(viewed, images).stop_reason == "stop"
    assert normalize(viewed, request()).stop_reason == "tool_use"


def test_agy_skill_image_calls_keep_reads_inside_scratch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("menumotion_api.llm.agy_provider.shutil.which", lambda _: "/usr/bin/agy")
    monkeypatch.setattr(
        "menumotion_api.llm.agy_provider.install_skills", lambda scratch, stage: None
    )
    skilled = request().model_copy(update={"images": (png(),), "access": "skills_web"})

    def transport(command: tuple[str, ...], payload: bytes, timeout: int, directory: str) -> bytes:
        assert "--dangerously-skip-permissions" in command
        image = str((Path(directory) / "images" / "00-sample-0.png").resolve())
        gate = json.loads((Path(directory) / ".agents" / "hooks.json").read_text())
        line = gate["menumotion-no-tools"]["PreToolUse"][0]["hooks"][0]["command"]
        skill = f"{directory}/.agents/skills/manim-scientific/SKILL.md"
        for call, decision in (
            ({"name": "read_file", "args": {"Path": f'"{image}"'}}, "allow"),
            ({"name": "read_file", "args": {"Path": skill}}, "allow"),
            (
                {"name": "read_url_content", "args": {"Url": "https://docs.manim.community/"}},
                "allow",
            ),
            ({"name": "finish", "args": {"code": "x = a / b"}}, "allow"),
            ({"name": "read_file", "args": {"Path": "/etc/passwd"}}, "deny"),
            ({"name": "read_file", "args": {"Path": "../../../etc/passwd"}}, "deny"),
            ({"name": "read_file", "args": {"Path": "~/.ssh/id_rsa"}}, "deny"),
            ({"name": "run_command", "args": {"CommandLine": "ls"}}, "deny"),
            ({"name": "write_to_file", "args": {"Path": image}}, "deny"),
        ):
            hook = subprocess.run(
                shlex.split(line),
                input=json.dumps({"toolCall": call}),
                capture_output=True,
                text=True,
                check=True,
            )
            assert json.loads(hook.stdout)["decision"] == decision, call
        return reply()

    monkeypatch.setattr("menumotion_api.llm.agy_provider.run_command", transport)
    assert run_cli(skilled) == reply()
