"""TEMPORARY host-only planner provider through the local Claude Code CLI.

Owner-approved stopgap (2026-11-11) while no OpenAI key is available. It runs
`claude -p` in an empty scratch directory with every tool, MCP server, setting source,
slash command and session file disabled (Detailed calls with skills on get read, skill
and web tools instead; see llm/skills.py), sends the system prompt as the system prompt
and the untrusted context on stdin, and asks for structured output against the stage
schema. Calls use the owner's Claude subscription, so the gateway records them at zero
virtual cost; the CLI's list-equivalent estimate is not stored. Like the OpenAI route,
it requires `GatewayConfig(allow_network=True)` and is enabled only by the host planning
script, never by the HTTP API. Remove this route once a provider key is configured, and
settle real routing in Task 3.8.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from menumotion_api.llm.openai_provider import split_prompt
from menumotion_api.llm.skills import SkillStage, install_skills, route
from menumotion_api.llm.types import (
    ProviderFailure,
    ProviderRequest,
    ProviderResponse,
    Rates,
    Usage,
)

MODEL = "claude-code/default"
FREE = Rates(input=0, output=0, cache_read=0, cache_creation=0)
MAX_ARGUMENT = 120_000  # Linux limits one argument to 128 KiB.
MAX_REPLY = 8 * 1024 * 1024

# Detailed calls with skills on: read tools for the stage's mapped skill files, and the
# web only for stages that allow it (the brief). No Bash, Edit, Write, Skill, agents or
# MCP. Reads outside the scratch directory would prompt, and with nobody to answer
# (--permission-prompts none) they are denied. Every such call stops at its stage's turn
# cap (token plan Step 7).
READ_TOOLS = "Read,Glob,Grep"
WEB_TOOLS = "WebSearch,WebFetch"
_STAGE = re.compile(r"Skill map \((brief|director|manim|blender)\)")

Runner = Callable[[list[str], str, int], tuple[int, str]]
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "claude_t0_proposal.json"


def mock_cli(arguments: list[str], stdin: str, timeout: int = 120) -> tuple[int, str]:
    """Offline mock runner for testing and local smoke checks without CLI calls or quota."""
    if not FIXTURE_PATH.is_file():
        raise ProviderFailure(sent=False)
    with open(FIXTURE_PATH, encoding="utf-8") as f:
        proposal = json.load(f)

    schema_idx = arguments.index("--json-schema") + 1
    schema = json.loads(arguments[schema_idx])
    context_str = stdin
    if "<<<UNTRUSTED_CONTEXT_JSON>>>\n" in context_str:
        context_str = context_str.split("<<<UNTRUSTED_CONTEXT_JSON>>>\n")[1].split(
            "\n<<<END_UNTRUSTED_CONTEXT_JSON>>>"
        )[0]
    context = json.loads(context_str) if context_str.strip().startswith("{") else {}
    props = schema.get("properties", {})

    if "topics" in props:
        claims = [c["id"] for c in context.get("evidence", {}).get("claims", [])] or ["c1"]
        out: dict[str, Any] = {
            "topics": [
                {
                    "id": f"t{i + 1}",
                    "title": f"Topic {i + 1}",
                    "kind": "question",
                    "claim_ids": [cid],
                    "dataset_ids": [],
                }
                for i, cid in enumerate(claims[:3])
            ]
        }
    elif "scenes" in props:
        out = {"scenes": proposal["scenes"], "notes": proposal.get("notes", [])}
    elif "lab" in props:
        out = {"lab": proposal["lab"]}
    elif "page" in props:
        out = {"page": proposal["page"]}
    elif "target" in props and "edit" in props:
        target = context.get("target", {"surface": "page", "item": "0"})
        item = context.get("item", {})
        ids = item.get(
            "evidence_ids",
            [s.get("evidence_id") for s in item.get("sources", []) if s.get("evidence_id")],
        )
        out = {
            "target": target,
            "edit": {
                "kind": target["surface"],
                "title": "Synthetic T0 scoped revision",
                "text": item.get("text", ""),
                "evidence_ids": ids,
            },
        }
        if target["surface"] == "video":
            out["edit"].update(
                narration=item.get("narration", {}).get("text", ""),
                template=item.get("visual", {}).get("template", ""),
                params=item.get("visual", {}).get("params", {}),
            )
        elif target["surface"] == "lab":
            out["edit"].update(
                {
                    k: item[k]
                    for k in (
                        "viewer_goal",
                        "takeaway",
                        "chart",
                        "preset",
                        "visible_controls",
                    )
                    if k in item
                }
            )
    else:
        out = {}

    reply = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "usage": {
            "input_tokens": 100,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "output_tokens": 50,
        },
        "structured_output": out,
    }
    return 0, json.dumps(reply)


def run_cli(arguments: list[str], stdin: str, timeout: int) -> tuple[int, str]:
    if os.environ.get("MENUMOTION_MOCK_CLAUDE_CODE"):
        return mock_cli(arguments, stdin, timeout)
    executable = shutil.which("claude")
    if executable is None:
        raise ProviderFailure(sent=False)
    with tempfile.TemporaryDirectory(prefix="menumotion-claude-") as scratch:
        stage = skill_stage(arguments)
        if stage is not None:
            install_skills(scratch, stage)
        try:
            completed = subprocess.run(
                [executable, *arguments],
                input=stdin,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=scratch,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ProviderFailure(sent=True, retryable=True) from None
    # stderr is discarded: it can echo prompt text.
    return completed.returncode, completed.stdout[: MAX_REPLY + 1]


def skill_stage(arguments: list[str]) -> SkillStage | None:
    """The skills stage of a tools call, read from its trusted system prompt (the
    gateway's skill map names it); None for locked calls."""
    if "--max-turns" not in arguments:
        return None
    system = arguments[arguments.index("--system-prompt") + 1]
    match = _STAGE.search(system)
    if match is None:
        raise ProviderFailure(sent=False)
    return cast(SkillStage, match.group(1))


def cli_schema(value: Any) -> Any:
    """Drop Pydantic's OpenAPI ``discriminator`` hints, which the CLI's strict check rejects.

    The tagged ``oneOf`` branches still constrain output, and the gateway validates the
    reply against the Pydantic model. A property that happens to be named
    ``discriminator`` is kept, because only the OpenAPI ``{"propertyName": ...}`` shape
    is removed.
    """
    if isinstance(value, list):
        return [cli_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    return {
        key: cli_schema(item)
        for key, item in value.items()
        if not (key == "discriminator" and isinstance(item, dict) and "propertyName" in item)
    }


def cli_arguments(request: ProviderRequest, system: str) -> list[str]:
    schema = json.dumps(cli_schema(request.output_schema), separators=(",", ":"))
    if len(system.encode()) > MAX_ARGUMENT or len(schema.encode()) > MAX_ARGUMENT:
        raise ValueError("System prompt or schema exceeds the CLI argument limit")
    # Images travel inline as base64 content blocks, which the CLI accepts only as a
    # stream-json user message, so no tool needs to read them from disk.
    output = (
        ["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
        if request.images
        else ["--output-format", "json"]
    )
    if request.access == "skills_web":
        if request.skill_stage is None:
            raise ValueError("A skills call needs its stage")
        stage = route(request.skill_stage)
        tools = READ_TOOLS + ("," + WEB_TOOLS if stage["web"] else "")
        access = [
            "--tools",
            tools,
            "--allowedTools",
            tools,
            "--max-turns",
            str(stage["max_turns"]),
            "--permission-prompts",
            "none",
            "--strict-mcp-config",
            "--setting-sources",
            "",
            "--no-session-persistence",
            "--disable-slash-commands",
        ]
    else:
        access = [
            "--tools",
            "",
            "--strict-mcp-config",
            "--setting-sources",
            "",
            "--no-session-persistence",
            "--disable-slash-commands",
        ]
    arguments = [
        "-p",
        *output,
        *access,
        "--system-prompt",
        system,
        "--json-schema",
        schema,
    ]
    if request.model != MODEL:
        arguments += ["--model", request.model.removeprefix("claude-code/")]
    return arguments


class ClaudeCodeProvider:
    network = True  # sends prompts to Anthropic; requires allow_network=True
    supports_images = True

    def __init__(self, runner: Runner | None = None):
        self.runner = runner or run_cli

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.tools or request.tool_choice != "none":
            raise ValueError("Tools are disabled")
        system, context = split_prompt(request.prompt)
        stdin = image_message(request, context) if request.images else context
        code, stdout = self.runner(cli_arguments(request, system), stdin, request.timeout_seconds)
        if len(stdout) > MAX_REPLY:
            raise ProviderFailure(sent=True)
        return normalize(code, result_line(stdout) if request.images else stdout, request)


def image_message(request: ProviderRequest, context: str) -> str:
    """One stream-json user message: the context, then each image under its name so the
    model can match images to the bindings that cite them (e.g. ``figure-0``)."""
    content: list[dict[str, Any]] = [{"type": "text", "text": context}]
    for image in request.images:
        content.append({"type": "text", "text": f"Image {image.name}:"})
        content.append(
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png", "data": image.data_base64},
            }
        )
    message = {"type": "user", "message": {"role": "user", "content": content}}
    return json.dumps(message, separators=(",", ":")) + "\n"


def result_line(stdout: str) -> str:
    """The final ``result`` event of a stream-json reply; earlier events are progress."""
    for line in reversed(stdout.splitlines()):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return line
    return ""


def normalize(code: int, stdout: str, request: ProviderRequest) -> ProviderResponse:
    try:
        reply: dict[str, Any] = json.loads(stdout)
    except json.JSONDecodeError:
        raise ProviderFailure(sent=True, retryable=code != 0) from None
    if not isinstance(reply, dict):
        raise ProviderFailure(sent=True)
    usage_value = reply.get("usage") or {}
    counts = [
        usage_value.get(key, 0)
        for key in (
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
            "output_tokens",
        )
    ]
    if any(type(value) is not int or value < 0 for value in counts):
        raise ProviderFailure(sent=True)
    usage = Usage(
        input_tokens=counts[0],
        cache_read_input_tokens=counts[1],
        cache_creation_input_tokens=counts[2],
        output_tokens=counts[3],
    )
    if reply.get("is_error") or reply.get("subtype") != "success":
        # Errors such as overload or auth carry no usable output.
        raise ProviderFailure(sent=True, retryable=True, usage=usage)
    if usage.output_tokens > request.max_output_tokens:
        return ProviderResponse(stop_reason="max_tokens", usage=usage)
    structured = reply.get("structured_output")
    if not isinstance(structured, dict):
        return ProviderResponse(stop_reason="refusal", usage=usage)
    return ProviderResponse(stop_reason="stop", output=json.dumps(structured), usage=usage)
