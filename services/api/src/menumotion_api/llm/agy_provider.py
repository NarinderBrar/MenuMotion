"""Antigravity CLI structured inference with only the internal response tool enabled."""

import base64
import json
import shlex
import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from menumotion_api.llm.claude_code_provider import cli_schema
from menumotion_api.llm.command_provider import run_command
from menumotion_api.llm.openai_provider import split_prompt
from menumotion_api.llm.skills import install_skills
from menumotion_api.llm.types import ProviderFailure, ProviderRequest, ProviderResponse, Usage

MODEL = "gemini-3.8-flash-low"
AGENT = "menumotion-json"
SETTINGS = {
    "allowNonWorkspaceAccess": False,
    "toolPermission": "strict",
    "permissions": {
        "allow": [],
        "ask": [],
        "deny": [
            "read_file(*)",
            "write_file(*)",
            "command(*)",
            "read_url(*)",
            "execute_url(*)",
            "mcp(*)",
        ],
    },
}
# Detailed calls with skills on: workspace reads, skills and web pages are allowed;
# commands, writes and MCP stay denied, and a hook refuses any tool whose name says it
# runs, writes, edits, deletes or delegates (see llm/skills.py).
SKILL_SETTINGS = {
    "allowNonWorkspaceAccess": False,
    "toolPermission": "strict",
    "permissions": {
        "allow": ["read_file(*)", "read_url(*)"],
        "ask": [],
        "deny": ["write_file(*)", "command(*)", "execute_url(*)", "mcp(*)"],
    },
}
SKILL_DENY = (
    r"command|terminal|shell|write|edit|replace|delete|move|mcp|browser|subagent|delegate"
    r"|execute|run"
)
# Locked calls with images: print mode has no attachment flag, so the PNGs are written to
# the run's private scratch workspace and only the image viewer may open them there.
# Current CLIs open files with `read_file` (seen in a 2026-11-20 transcript); older ones
# called it `view_file`.
IMAGE_TOOLS = ("read_file", "view_file")


def image_settings(paths: list[str]) -> dict[str, Any]:
    """Allow reading exactly the attached images. Print mode cannot ask, and the CLI
    needs absolute paths that a bare ``*`` does not match (2026-11-20 transcript)."""
    return {
        "allowNonWorkspaceAccess": False,
        "toolPermission": "strict",
        "permissions": {
            "allow": [f"read_file({path})" for path in paths],
            "ask": [],
            "deny": ["write_file(*)", "command(*)", "read_url(*)", "execute_url(*)", "mcp(*)"],
        },
    }


Runner = Callable[[ProviderRequest], bytes]
GATE = """import json, os, re, sys

POLICY = json.loads(%r)
READS = {"read_file", "view_file"}


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if key != "name":
                yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


call = json.load(sys.stdin).get("toolCall", {})
name = str(call.get("name", ""))
found = [text.strip().strip('"').strip("'") for text in strings(call)]
if POLICY.get("root"):
    # Skills calls: no tool that runs, writes or delegates; every file path must
    # resolve inside the run's scratch folder (copied skills and attached images).
    root = os.path.realpath(POLICY["root"])
    allowed = not re.search(POLICY["deny"], name.lower())
    if allowed and name != "finish":
        for text in found:
            if "/" not in text or text.startswith(("http://", "https://")):
                continue
            path = os.path.realpath(os.path.join(root, os.path.expanduser(text)))
            if path != root and not path.startswith(root + os.sep):
                allowed = False
else:
    allowed = name in POLICY["names"]
    if allowed and name in READS:
        paths = [text for text in found if "/" in text]
        allowed = bool(paths) and all(path in POLICY["paths"] for path in paths)
print(json.dumps({
    "decision": "allow" if allowed else "deny",
    "reason": "MenuMotion allows only reading the attached images and the final response",
}))
"""


def locked_tools(request: ProviderRequest) -> set[str]:
    return {"finish", *IMAGE_TOOLS} if request.images else {"finish"}


def validate_model_effort(model: str, effort: str) -> None:
    tier = model.rsplit("-", 1)[-1]
    if model.startswith("gemini-") and tier in {"low", "medium", "high"} and tier != effort:
        raise ValueError(f"agy model {model} requires effort={tier}, received {effort}")


def run_cli(request: ProviderRequest) -> bytes:
    try:
        validate_model_effort(request.model, request.effort)
    except ValueError:
        raise ProviderFailure(sent=False) from None
    executable = shutil.which("agy")
    if executable is None:
        raise ProviderFailure(sent=False)
    system, _ = split_prompt(request.prompt)
    if len(request.prompt.encode()) > 120000:
        raise ProviderFailure(sent=False)
    skills = request.access == "skills_web"
    with tempfile.TemporaryDirectory(prefix="menumotion-agy-") as scratch:
        if skills:
            install_skills(scratch, request.skill_stage)
        image_note = ""
        paths: list[str] = []
        if request.images:
            folder = Path(scratch) / "images"
            folder.mkdir()
            for index, image in enumerate(request.images):
                path = folder / f"{index:02}-{image.name}.png"
                path.write_bytes(base64.b64decode(image.data_base64))
                paths.append(str(path.resolve()))
            image_note = (
                "\nAttached images, in order (open each with read_file before answering): "
                + ", ".join(paths)
                + ".\n"
            )
        allowed = sorted(locked_tools(request))
        declared = ["finish", IMAGE_TOOLS[0]] if request.images else ["finish"]
        agents = Path(scratch) / ".agents" / "agents"
        agents.mkdir(parents=True)
        (agents / f"{AGENT}.md").write_text(
            f"---\nname: {AGENT}\ndescription: MenuMotion structured inference\n"
            "mainAgent: true\nsubagent: false\n"
            # Declare each tool once: `view_file` is an alias of `read_file`, and listing
            # both stops the CLI ("tool name conflict"); the hook still accepts either.
            + ("" if skills else f"tools: [{', '.join(declared)}]\n")
            + "inheritMcp: false\ncommandExecutionPolicy: off\n---\n\n# System Prompt\n"
            + (
                "Return the requested structured JSON. Use tools only to read local skills "
                "and web references. Never change files, run commands or delegate tasks.\n"
                if skills
                else "Return the requested structured JSON. Use read_file only to open the "
                "attached images at their absolute paths; never use other tools or delegate "
                "tasks.\n"
                if request.images
                else "Return the requested structured JSON. Never use external tools or "
                "delegate tasks.\n"
            )
            + system
            + "\nUse only the internal finish response envelope to submit the final JSON result.\n",
            encoding="utf-8",
        )
        # Enforce the policy even when a CLI version advertises additional built-in
        # tools for custom primary agents: only the final response when locked, and no
        # tool that runs, writes or delegates when skills are on.
        deny = ""
        if skills:
            deny = (
                "import json,re,sys; name=str(json.load(sys.stdin).get('toolCall',{})"
                ".get('name','')); "
                f"bad=re.search({SKILL_DENY!r},name.lower()); "
                "print(json.dumps({'decision':'deny' if bad else 'allow',"
                "'reason':'MenuMotion allows only reading skills and web references'}))"
            )
        if skills and not request.images:
            hook_command = f"{shlex.quote(sys.executable)} -c {shlex.quote(deny)}"
        elif skills:
            # Image calls skip the CLI's permission prompts (print mode cannot answer
            # them), so this gate keeps file reads inside the scratch folder.
            gate = Path(scratch) / ".agents" / "gate.py"
            gate.write_text(GATE % json.dumps({"deny": SKILL_DENY, "root": scratch}))
            hook_command = f"{shlex.quote(sys.executable)} -I {shlex.quote(str(gate))}"
        else:
            # Locked calls: only the final response, plus reading exactly the attached
            # images. This gate is the guard that matters when image calls skip the
            # CLI's permission prompts: any other tool or path is denied (fail closed).
            gate = Path(scratch) / ".agents" / "gate.py"
            gate.write_text(GATE % json.dumps({"names": allowed, "paths": paths}))
            hook_command = f"{shlex.quote(sys.executable)} -I {shlex.quote(str(gate))}"
        (Path(scratch) / ".agents" / "hooks.json").write_text(
            json.dumps(
                {
                    "menumotion-no-tools": {
                        "PreToolUse": [
                            {"matcher": "*", "hooks": [{"command": hook_command, "timeout": 5}]}
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        schema = Path(scratch) / "output-schema.json"
        schema.write_text(json.dumps(cli_schema(request.output_schema)), encoding="utf-8")
        command = (
            executable,
            "-p",
            request.prompt
            + image_note
            + "\nSubmit the final JSON result using only the internal finish response envelope.",
            "--output-format",
            "stream-json",
            "--agent",
            AGENT,
            "--new-project",
            # Print mode cannot answer a permission prompt, and soft-denied the allowed
            # image reads (2026-11-20); the gate hook above enforces the policy instead.
            *(("--dangerously-skip-permissions",) if request.images else ()),
            # The images folder must be in the workspace: with non-workspace access off,
            # print mode denies reads outside it even for allowed paths (2026-11-20 log).
            *(("--add-dir", str((Path(scratch) / "images").resolve())) if request.images else ()),
            "--model",
            request.model,
            "--effort",
            request.effort,
            *(() if skills else ("--disable-slash-commands",)),
            "--settings",
            json.dumps(
                SKILL_SETTINGS if skills else image_settings(paths) if request.images else SETTINGS
            ),
            "--json-schema",
            str(schema),
            "--print-timeout",
            f"{request.timeout_seconds}s",
        )
        return run_command(command, b"", request.timeout_seconds, scratch)


def normalize(raw: bytes, request: ProviderRequest) -> ProviderResponse:
    result: dict[str, Any] | None = None
    tools: list[str] = []
    try:
        for line in raw.splitlines():
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError("Invalid event")
            if event.get("event") == "step_update":
                step = event.get("step_update", {})
                # With skills on, the settings and hook decide which tools may run.
                if (
                    step.get("tool_name")
                    and step["tool_name"] not in locked_tools(request)
                    and request.access != "skills_web"
                ):
                    tools.append(str(step["tool_name"]))
            if event.get("event") == "result":
                if result is not None or not isinstance(event.get("result"), dict):
                    raise ValueError("Expected exactly one result")
                result = event["result"]
        if result is None:
            raise ValueError("Missing result")
        counts = result.get("usage")
        usage = None
        if counts is not None:
            prompt, output, cached = (
                counts["input_tokens"],
                counts["output_tokens"],
                counts.get("cache_read_tokens", 0),
            )
            if any(type(count) is not int or count < 0 for count in (prompt, output, cached)):
                raise ValueError("Invalid usage")
            if cached > prompt:
                raise ValueError("Cache count exceeds total input")
            usage = Usage(
                input_tokens=prompt - cached, cache_read_input_tokens=cached, output_tokens=output
            )
        if tools:
            return ProviderResponse(stop_reason="tool_use", usage=usage, tool_calls=tuple(tools))
        if result.get("status") != "SUCCESS":
            raise ProviderFailure(sent=True, usage=usage)
        if usage is not None and usage.output_tokens > request.max_output_tokens:
            return ProviderResponse(stop_reason="max_tokens", usage=usage)
        structured = result.get("structured_output")
        if isinstance(structured, str):
            structured = json.loads(structured)
        if not isinstance(structured, dict):
            text = result.get("response")
            if isinstance(text, str):
                structured = json.loads(text)
        if not isinstance(structured, dict):
            return ProviderResponse(stop_reason="refusal", usage=usage)
        return ProviderResponse(stop_reason="stop", output=json.dumps(structured), usage=usage)
    except (ValueError, KeyError, TypeError, AttributeError, ValidationError):
        raise ProviderFailure(sent=True) from None


class AgyProvider:
    network = True
    supports_images = True

    def __init__(self, runner: Runner = run_cli):
        self.runner = runner

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.tools or request.tool_choice != "none":
            raise ValueError("Tools are disabled")
        return normalize(self.runner(request), request)
