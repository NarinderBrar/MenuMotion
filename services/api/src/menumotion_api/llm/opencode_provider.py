"""Planner and evidence provider through the local OpenCode CLI.

Runs `opencode run --format json` locally with the prompt, enforcing valid JSON output
conforming to the stage schema. Calls use the local OpenCode agent, recorded at zero
virtual cost like ClaudeCodeProvider.
"""

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from typing import Any, cast

from menumotion_api.llm.openai_provider import split_prompt
from menumotion_api.llm.skills import SkillStage, install_skills, route
from menumotion_api.llm.types import (
    ImageInput,
    ProviderFailure,
    ProviderRequest,
    ProviderResponse,
    Rates,
    Usage,
)

MODEL = "opencode/default"
FREE = Rates(input=0, output=0, cache_read=0, cache_creation=0)
MAX_REPLY = 8 * 1024 * 1024
AGENT = "menumotion-readonly"
# Detailed calls with skills on: read, skill and web tools only (see llm/skills.py).
SKILL_AGENT = "menumotion-skills"
SKILL_TOOLS = ("read", "glob", "grep", "list", "skill")
WEB_TOOLS = ("webfetch", "websearch")
# Private marker naming the skills stage; run_cli removes it before starting the CLI.
STAGE_FLAG = "--menumotion-skill-stage"
MODEL_ENV = "MENUMOTION_OPENCODE_MODEL"
VARIANT_ENV = "MENUMOTION_OPENCODE_VARIANT"
OLLAMA_ENV = "MENUMOTION_OPENCODE_OLLAMA_URL"
OLLAMA_URL = "http://127.0.0.1:11434/v1"
CONFIG_OVERRIDES = {
    "OPENCODE_CONFIG",
    "OPENCODE_CONFIG_CONTENT",
    "OPENCODE_CONFIG_DIR",
    "OPENCODE_DISABLE_PROJECT_CONFIG",
    "OPENCODE_PERMISSION",
}

Runner = Callable[..., tuple[int, str]]


def agent_config(
    model: str | None = None, *, skills: bool = False, web: bool = False
) -> dict[str, Any]:
    """A primary agent with every tool denied, so page text cannot trigger actions.

    Claude Code gets the same guarantee from ``--tools ""`` and an empty setting
    source. OpenCode has no equivalent single flag: ``--pure`` drops plugins and
    this generated project config disables every built-in and MCP tool. The V1
    ``agent``/``tools``/``permission`` keys are used because the installed CLI
    rejects V2 ``agents``/``permissions`` configurations.

    ``ollama/`` models are registered in the same scratch config, so the host can
    run the agent locally without an account or API quota. The V1 ``provider``
    block is paired with ``small_model`` to keep title generation local too.

    With ``skills`` the agent may also read files in its scratch directory (where
    the local skills are copied), load skills and search or fetch the web; writes,
    edits, shell, MCP, plugins and files outside the directory stay denied.
    """
    tools = SKILL_TOOLS + (WEB_TOOLS if web else ())
    config: dict[str, Any] = {
        "$schema": "https://opencode.ai/config.json",
        "agent": {
            SKILL_AGENT: {
                "description": "MenuMotion JSON writer: may read local skills and the web.",
                "mode": "primary",
                "prompt": "Return only JSON that matches the requested schema. Use tools "
                "only to read local skills and web references; never change anything.",
                "tools": {"*": False, **{tool: True for tool in tools}},
                "permission": {
                    "*": "deny",
                    **{tool: "allow" for tool in tools},
                    "external_directory": "deny",
                },
            }
        }
        if skills
        else {
            AGENT: {
                "description": "MenuMotion JSON extractor: never use tools.",
                "mode": "primary",
                "prompt": "Return only JSON that matches the requested schema. Do not use tools.",
                "tools": {"*": False},
                "permission": {"*": "deny"},
            }
        },
        "policies": [
            {"action": "mcp.use", "resource": "*", "effect": "deny"},
            *([] if skills else [{"action": "skill.use", "resource": "*", "effect": "deny"}]),
            {"action": "plugin.use", "resource": "*", "effect": "deny"},
            {"action": "integration.connect", "resource": "*", "effect": "deny"},
            {"action": "integration.use", "resource": "*", "effect": "deny"},
            *([] if web else [{"action": "websearch.use", "resource": "*", "effect": "deny"}]),
        ],
    }
    selected = model if model is not None else os.environ.get(MODEL_ENV, "")
    if selected.startswith("ollama/") and len(selected) > len("ollama/"):
        name = selected.removeprefix("ollama/")
        config["small_model"] = selected
        config["provider"] = {
            "ollama": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Ollama (local)",
                "options": {"baseURL": os.environ.get(OLLAMA_ENV, OLLAMA_URL)},
                "models": {name: {"name": name}},
            }
        }
    return config


def write_agent_config(
    directory: str, model: str | None = None, *, skills: bool = False, web: bool = False
) -> None:
    with open(os.path.join(directory, "opencode.json"), "w", encoding="utf-8") as handle:
        json.dump(agent_config(model, skills=skills, web=web), handle)


def argument_model(arguments: list[str]) -> str | None:
    if "--model" in arguments:
        index = arguments.index("--model") + 1
        if index < len(arguments):
            return arguments[index]
    return None


def cli_arguments(request: ProviderRequest) -> list[str]:
    agent = SKILL_AGENT if request.access == "skills_web" else AGENT
    arguments = ["--pure", "--agent", agent]
    if request.model and request.model != MODEL:
        selected = request.model.removeprefix("opencode/")
    else:
        selected = os.environ.get(MODEL_ENV, "")
    if selected:
        arguments += ["--model", selected]
    variant = os.environ.get(VARIANT_ENV, "")
    if variant:
        arguments += ["--variant", variant]
    if request.access == "skills_web" and request.skill_stage:
        arguments += [STAGE_FLAG, request.skill_stage]
    return arguments


def run_cli(
    arguments: list[str], stdin: str, timeout: int, images: tuple[ImageInput, ...] = ()
) -> tuple[int, str]:
    executable = shutil.which("opencode") or os.path.expanduser("~/.opencode/bin/opencode")
    if not os.path.isfile(executable):
        raise ProviderFailure(sent=False)
    with tempfile.TemporaryDirectory(prefix="menumotion-opencode-") as scratch:
        stage: SkillStage | None = None
        if STAGE_FLAG in arguments:
            index = arguments.index(STAGE_FLAG)
            stage = cast(SkillStage, arguments[index + 1])
            arguments = arguments[:index] + arguments[index + 2 :]
        skills = SKILL_AGENT in arguments
        if skills:
            install_skills(scratch, stage)
        write_agent_config(
            scratch,
            argument_model(arguments),
            skills=skills,
            web=bool(stage and route(stage)["web"]),
        )
        environment = {
            key: value for key, value in os.environ.items() if key not in CONFIG_OVERRIDES
        }
        environment["PWD"] = scratch
        # Images go in as message attachments (`-f`), so no tool has to read them.
        attachments: list[str] = []
        for index, image in enumerate(images):
            path = os.path.join(scratch, f"image-{index:02}-{image.name}.png")
            with open(path, "wb") as handle:
                handle.write(base64.b64decode(image.data_base64))
            attachments += ["--file", path]
        try:
            completed = subprocess.run(
                [executable, "run", "--format", "json", *arguments, *attachments],
                input=stdin,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=scratch,
                env=environment,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ProviderFailure(sent=True, retryable=True) from None
    return completed.returncode, completed.stdout[: MAX_REPLY + 1]


def extract_json_block(text: str) -> dict[str, Any] | None:
    text = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if fence_match:
        text = fence_match.group(1).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    brace_match = re.search(r"(\{[\s\S]*\})", text)
    if brace_match:
        try:
            parsed = json.loads(brace_match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return None


def parse_opencode_ndjson(stdout: str) -> tuple[dict[str, Any] | None, dict[str, int]]:
    text_chunks: list[str] = []
    tokens: dict[str, int] = {}
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        ev_type = event.get("type")
        part = event.get("part", {})
        if ev_type == "text":
            text_chunks.append(part.get("text", ""))
        elif ev_type == "step_finish":
            toks = part.get("tokens", {})
            if isinstance(toks, dict):
                tokens = {
                    "input": toks.get("input", 0),
                    "output": toks.get("output", 0),
                    "cache_read": toks.get("cache", {}).get("read", 0)
                    if isinstance(toks.get("cache"), dict)
                    else 0,
                }
    full_text = "".join(text_chunks)
    parsed = extract_json_block(full_text)
    return parsed, tokens


class OpencodeProvider:
    network = True
    supports_images = True

    def __init__(self, runner: Runner | None = None):
        self.runner = runner or run_cli

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.tools or request.tool_choice != "none":
            raise ValueError("Tools are disabled")
        system, context = split_prompt(request.prompt)
        schema_json = json.dumps(request.output_schema, separators=(",", ":"))
        full_prompt = (
            f"{system}\n\n"
            f"IMPORTANT: You MUST respond ONLY with valid JSON conforming to this schema:\n"
            f"{schema_json}\n\n"
            f"{context}"
        )
        arguments = cli_arguments(request)
        if request.images:
            names = ", ".join(image.name for image in request.images)
            full_prompt += f"\n\nAttached images, in order: {names}."
            code, stdout = self.runner(
                arguments, full_prompt, request.timeout_seconds, request.images
            )
        else:
            code, stdout = self.runner(arguments, full_prompt, request.timeout_seconds)
        if len(stdout) > MAX_REPLY:
            raise ProviderFailure(sent=True)

        parsed, tokens = parse_opencode_ndjson(stdout)
        usage = Usage(
            input_tokens=tokens.get("input", 0),
            cache_read_input_tokens=tokens.get("cache_read", 0),
            cache_creation_input_tokens=0,
            output_tokens=tokens.get("output", 0),
        )

        if code != 0 or parsed is None:
            raise ProviderFailure(sent=True, retryable=code != 0, usage=usage)

        if usage.output_tokens > request.max_output_tokens:
            return ProviderResponse(stop_reason="max_tokens", usage=usage)

        return ProviderResponse(stop_reason="stop", output=json.dumps(parsed), usage=usage)
