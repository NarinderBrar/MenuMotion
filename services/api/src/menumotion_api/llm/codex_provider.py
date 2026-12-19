"""Host-only structured inference through the locally authenticated Codex CLI."""

import base64
import json
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from menumotion_api.llm.command_provider import run_command
from menumotion_api.llm.openai_provider import split_prompt
from menumotion_api.llm.skills import install_skills, route
from menumotion_api.llm.types import ProviderFailure, ProviderRequest, ProviderResponse, Usage

MODEL = "gpt-6.1-sol"
Runner = Callable[[ProviderRequest], bytes]
# Items a Detailed call with skills on may produce: shell reads inside the read-only
# sandbox (Codex has no separate read tool), web searches and its own plan list.
SKILL_ITEMS = {"command_execution", "web_search", "todo_list"}
# Stage schemas include open dictionaries and optional fields that cannot be
# represented by the CLI's strict schema subset. Validate the decoded result in
# the gateway, just as the API adapter does with strict=False.
ENVELOPE_SCHEMA = {
    "type": "object",
    "properties": {"json_output": {"type": "string"}},
    "required": ["json_output"],
    "additionalProperties": False,
}


def run_cli(request: ProviderRequest) -> bytes:
    executable = shutil.which("codex")
    if executable is None:
        raise ProviderFailure(sent=False)
    system, context = split_prompt(request.prompt)
    skills = request.access == "skills_web"
    with tempfile.TemporaryDirectory(prefix="menumotion-codex-") as scratch:
        if skills:
            install_skills(scratch, request.skill_stage)
        schema = Path(scratch) / "output-schema.json"
        schema.write_text(json.dumps(ENVELOPE_SCHEMA), encoding="utf-8")
        instructions = Path(scratch) / "instructions.md"
        instructions.write_text(
            (
                "Use the shell only to read files in this directory. Do not delegate tasks.\n"
                if skills
                else "Do not use tools or delegate tasks.\n"
            )
            + system
            + "\nProduce a JSON object conforming to this stage schema:\n"
            + json.dumps(request.output_schema)
            + "\nEncode that object as a JSON string in the json_output field of the final "
            "response envelope. The envelope is transport only; the stage schema applies "
            "to the decoded json_output object.\n",
            encoding="utf-8",
        )
        command = [
            executable,
            "exec",
            "--ignore-user-config",
            "--ignore-rules",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--json",
            "--color",
            "never",
            "--model",
            request.model,
            "--output-schema",
            str(schema),
        ]
        for index, attachment in enumerate(request.images):
            path = Path(scratch) / f"figure-{index}.png"
            path.write_bytes(base64.b64decode(attachment.data_base64, validate=True))
            command.extend(("--image", str(path)))
        settings: dict[str, Any] = {
            "model_reasoning_effort": request.effort,
            "model_instructions_file": str(instructions),
            "approval_policy": "never",
            # Web only for stages that allow it (the brief; token plan Step 7).
            "web_search": "live"
            if skills and request.skill_stage and route(request.skill_stage)["web"]
            else "disabled",
            "project_doc_max_bytes": 0,
            "skills.include_instructions": skills,
            "mcp_servers": {},
            "history.persistence": "none",
        }
        # Ignore local integrations and turn off built-in execution surfaces.
        for feature in (
            *(() if skills else ("shell_tool",)),
            "shell_snapshot",
            "apps",
            "multi_agent",
            "multi_agent_v2",
            "view_image",
            "image_generation",
            "browser_use",
            "computer_use",
            "hooks",
        ):
            settings[f"features.{feature}"] = False
        for key, value in settings.items():
            # JSON scalar/table syntax here is also valid TOML (the table is empty).
            command.extend(("-c", f"{key}={json.dumps(value)}"))
        command.append("-")
        return run_command(tuple(command), context.encode(), request.timeout_seconds, scratch)


def normalize(raw: bytes, request: ProviderRequest) -> ProviderResponse:
    final: str | None = None
    completed = False
    failed = False
    tools: set[str] = set()
    usage = None
    try:
        for line in raw.splitlines():
            event = json.loads(line)
            if not isinstance(event, dict) or completed:
                raise ValueError("Invalid event sequence")
            kind = event.get("type")
            if kind in {"error", "turn.failed"}:
                failed = True
            elif kind == "turn.completed":
                completed = True
                counts = event.get("usage")
                if counts is not None:
                    prompt, cached, output = (
                        counts["input_tokens"],
                        counts.get("cached_input_tokens", 0),
                        counts["output_tokens"],
                    )
                    if any(type(n) is not int or n < 0 for n in (prompt, cached, output)):
                        raise ValueError("Invalid usage")
                    if cached > prompt:
                        raise ValueError("Cache count exceeds total input")
                    usage = Usage(
                        input_tokens=prompt - cached,
                        cache_read_input_tokens=cached,
                        output_tokens=output,
                    )
            elif kind in {"item.started", "item.updated", "item.completed"}:
                item = event["item"]
                item_type = item["type"]
                if item_type == "agent_message":
                    if kind == "item.completed":
                        final = item["text"]
                elif item_type != "reasoning" and not (
                    request.access == "skills_web" and item_type in SKILL_ITEMS
                ):
                    # Fail closed for new item types as well as known tool calls.
                    tools.add(str(item_type))
            elif kind not in {"thread.started", "turn.started"}:
                raise ValueError("Unknown event")
        if failed or not completed:
            raise ProviderFailure(sent=True, usage=usage)
        if tools:
            return ProviderResponse(
                stop_reason="tool_use", usage=usage, tool_calls=tuple(sorted(tools))
            )
        if usage is not None and usage.output_tokens > request.max_output_tokens:
            return ProviderResponse(stop_reason="max_tokens", usage=usage)
        if final is None:
            return ProviderResponse(stop_reason="refusal", usage=usage)
        envelope = json.loads(final)
        if not isinstance(envelope, dict) or set(envelope) != {"json_output"}:
            raise ValueError("Invalid response envelope")
        if not isinstance(envelope["json_output"], str):
            raise ValueError("Expected a JSON string")
        structured = json.loads(envelope["json_output"])
        if not isinstance(structured, dict):
            raise ValueError("Expected a JSON object")
        return ProviderResponse(stop_reason="stop", output=json.dumps(structured), usage=usage)
    except (ValueError, KeyError, TypeError, AttributeError, ValidationError):
        raise ProviderFailure(sent=True, usage=usage) from None


class CodexProvider:
    network = True
    supports_images = True

    def __init__(self, runner: Runner = run_cli):
        self.runner = runner

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.tools or request.tool_choice != "none":
            raise ValueError("Tools are disabled")
        return normalize(self.runner(request), request)
