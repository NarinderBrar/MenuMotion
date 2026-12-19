"""Detailed video calls may read their stage's mapped skills; everything else stays locked.

Token plan Step 7: each call copies only its stage's skill folders, carries the root's
core rules plus the skill map, stops at a turn cap, and only the brief may use the web.

Fake CLIs only: each test inspects the command and scratch directory a provider would
launch, never a model.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from menumotion_api.llm import agy_provider, claude_code_provider, codex_provider, opencode_provider
from menumotion_api.llm import skills as skill_module
from menumotion_api.llm.runtime import RoutingFile, RuntimeConfig
from menumotion_api.llm.skills import (
    install_skills,
    locked_note,
    prompt_note,
    routes,
    stage_folders,
)
from menumotion_api.llm.types import (
    GatewayConfig,
    ProviderFailure,
    ProviderRequest,
    Stage,
    content_hash,
)

ROUTING = Path(__file__).resolve().parents[1] / "infra" / "llm" / "routing.json"


@pytest.fixture
def skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    source = tmp_path / "skills"
    names = {folder for stage in routes() for folder in stage_folders(stage)}  # type: ignore[arg-type]
    for name in (*names, "unmapped-skill"):
        (source / name / "references").mkdir(parents=True)
        (source / name / "SKILL.md").write_text(
            f"---\nname: {name}\n---\n# Title\n\n## Core rules\n\n- core of {name}\n\n"
            "## Details\n\nlong details\n"
        )
        (source / name / "references" / "notes.md").write_text("synthetic")
    monkeypatch.setenv("MENUMOTION_SKILLS_DIR", str(source))
    return source


def request(
    access: str = "skills_web", model: str = "m", stage: str | None = "manim"
) -> ProviderRequest:
    return ProviderRequest(
        stage=Stage.PLAN,
        model=model,
        effort="medium",
        prompt="System\n<<<UNTRUSTED_CONTEXT_JSON>>>\n{}\n<<<END_UNTRUSTED_CONTEXT_JSON>>>",
        output_schema={"type": "object"},
        max_input_tokens=1000,
        max_output_tokens=100,
        timeout_seconds=30,
        access=access,  # type: ignore[arg-type]
        skill_stage=stage if access == "skills_web" else None,  # type: ignore[arg-type]
    )


def copied(scratch: str | Path) -> bool:
    """The Manim stage's skills (and only those) are in the scratch directory."""
    root = Path(scratch) / ".agents" / "skills"
    return (
        (root / "manim-scientific/references/notes.md").is_file()
        and not (root / "blender-scientific").exists()
        and not (root / "unmapped-skill").exists()
    )


def test_only_the_stage_skills_are_copied_into_the_scratch_directory(
    skills: Path, tmp_path: Path
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    install_skills(scratch, "blender")
    target = scratch / ".agents/skills"
    assert sorted(p.name for p in target.iterdir()) == sorted(stage_folders("blender"))
    assert "blender-scientific" in stage_folders("blender")
    assert not (target / "manim-scientific").exists() and not target.is_symlink()
    assert not (scratch / ".claude").exists()


def test_missing_skills_fail_before_anything_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MENUMOTION_SKILLS_DIR", str(tmp_path / "absent"))
    with pytest.raises(ProviderFailure) as error:
        install_skills(tmp_path, "manim")
    assert error.value.sent is False


def test_claude_code_gets_read_tools_a_turn_cap_and_web_only_for_the_brief() -> None:
    locked = claude_code_provider.cli_arguments(request("locked"), "s")
    assert locked[locked.index("--tools") + 1] == ""
    assert locked[locked.index("--setting-sources") + 1] == ""
    assert "--disable-slash-commands" in locked and "--max-turns" not in locked
    for stage, web, turns in (("manim", False, "3"), ("blender", False, "3"),
                              ("director", False, "4"), ("brief", True, "4")):  # fmt: skip
        unlocked = claude_code_provider.cli_arguments(request(stage=stage), "s")
        tools = set(unlocked[unlocked.index("--tools") + 1].split(","))
        expected = {"Read", "Glob", "Grep"} | ({"WebSearch", "WebFetch"} if web else set())
        assert tools == expected, stage
        assert set(unlocked[unlocked.index("--allowedTools") + 1].split(",")) == expected
        assert unlocked[unlocked.index("--max-turns") + 1] == turns
        assert not {"Bash", "Edit", "Write", "Agent", "Skill"} & tools
        assert unlocked[unlocked.index("--setting-sources") + 1] == ""
        assert unlocked[unlocked.index("--permission-prompts") + 1] == "none"
        assert "--strict-mcp-config" in unlocked and "--disable-slash-commands" in unlocked
    with pytest.raises(ValueError, match="stage"):
        claude_code_provider.cli_arguments(request(stage=None), "s")


def test_claude_code_runs_unlocked_calls_beside_a_skills_copy(
    skills: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool] = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append(copied(kwargs["cwd"]))
        return subprocess.CompletedProcess(command, 0, "{}", "")

    monkeypatch.setattr(
        "menumotion_api.llm.claude_code_provider.shutil.which", lambda _: "/usr/bin/claude"
    )
    monkeypatch.setattr("menumotion_api.llm.claude_code_provider.subprocess.run", run)
    # The stage is read from the trusted system prompt, which names its skill map.
    system = prompt_note(("manim-scientific",))
    for access in ("skills_web", "locked"):
        claude_code_provider.run_cli(
            claude_code_provider.cli_arguments(request(access), system), "", 5
        )
    assert seen == [True, False]
    with pytest.raises(ProviderFailure):
        claude_code_provider.run_cli(claude_code_provider.cli_arguments(request(), "s"), "", 5)


def codex_settings(command: tuple[str, ...]) -> dict[str, Any]:
    return {
        command[i + 1].split("=", 1)[0]: json.loads(command[i + 1].split("=", 1)[1])
        for i, arg in enumerate(command)
        if arg == "-c"
    }


def test_codex_unlocked_call_reads_stage_skills_in_a_read_only_sandbox(
    skills: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: dict[str, Any] = {}

    def transport(command: tuple[str, ...], payload: bytes, timeout: int, cwd: str) -> bytes:
        observed.update(
            settings=codex_settings(command),
            sandbox=command[command.index("--sandbox") + 1],
            copied=copied(cwd),
            instructions=Path(codex_settings(command)["model_instructions_file"]).read_text(),
        )
        return b""

    monkeypatch.setattr(
        "menumotion_api.llm.codex_provider.shutil.which", lambda _: "/usr/bin/codex"
    )
    monkeypatch.setattr(codex_provider, "run_command", transport)
    codex_provider.run_cli(request())
    settings = observed["settings"]
    assert observed["sandbox"] == "read-only" and observed["copied"]
    assert settings["web_search"] == "disabled" and settings["skills.include_instructions"] is True
    assert "features.shell_tool" not in settings
    for feature in ("apps", "multi_agent", "browser_use", "computer_use", "hooks"):
        assert settings[f"features.{feature}"] is False
    assert settings["mcp_servers"] == {}
    assert "only to read files" in observed["instructions"]

    codex_provider.run_cli(request(stage="brief"))
    assert observed["settings"]["web_search"] == "live"

    codex_provider.run_cli(request("locked"))
    assert observed["settings"]["features.shell_tool"] is False
    assert observed["settings"]["web_search"] == "disabled"
    assert not observed["copied"]


def test_codex_accepts_read_and_search_items_only_when_unlocked() -> None:
    raw = b"\n".join(
        json.dumps(event).encode()
        for event in (
            {"type": "item.completed", "item": {"type": "command_execution"}},
            {"type": "item.completed", "item": {"type": "web_search"}},
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": '{"json_output":"{\\"ok\\":true}"}'},
            },
            {"type": "turn.completed", "usage": {"input_tokens": 5, "output_tokens": 5}},
        )
    )
    assert codex_provider.normalize(raw, request()).output == '{"ok": true}'
    assert codex_provider.normalize(raw, request("locked")).stop_reason == "tool_use"
    patch = raw.replace(b"web_search", b"file_change")
    assert codex_provider.normalize(patch, request()).stop_reason == "tool_use"


def test_opencode_unlocked_agent_reads_but_never_writes_and_searches_only_for_the_brief() -> None:
    config = opencode_provider.agent_config(skills=True)
    agent = config["agent"][opencode_provider.SKILL_AGENT]
    assert agent["tools"]["*"] is False
    assert all(agent["tools"][tool] for tool in opencode_provider.SKILL_TOOLS)
    assert not set(opencode_provider.WEB_TOOLS) & set(agent["tools"])
    assert agent["permission"]["*"] == "deny"
    assert agent["permission"]["external_directory"] == "deny"
    assert not {"bash", "edit", "write", "patch"} & set(opencode_provider.SKILL_TOOLS)
    actions = {policy["action"] for policy in config["policies"]}
    assert "mcp.use" in actions and "skill.use" not in actions and "websearch.use" in actions
    web = opencode_provider.agent_config(skills=True, web=True)
    assert all(web["agent"][opencode_provider.SKILL_AGENT]["tools"][t] for t in ("webfetch",))
    assert "websearch.use" not in {policy["action"] for policy in web["policies"]}
    locked = opencode_provider.agent_config()
    assert opencode_provider.SKILL_AGENT not in locked["agent"]
    assert {"skill.use", "websearch.use"} <= {p["action"] for p in locked["policies"]}
    arguments = opencode_provider.cli_arguments(request(model="opencode/default"))
    assert arguments[arguments.index("--agent") + 1] == opencode_provider.SKILL_AGENT
    assert arguments[arguments.index(opencode_provider.STAGE_FLAG) + 1] == "manim"


def test_opencode_unlocked_run_writes_the_skills_agent_beside_a_skills_copy(
    skills: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> SimpleNamespace:
        observed["config"] = json.loads((Path(kwargs["cwd"]) / "opencode.json").read_text())
        observed["copied"] = copied(kwargs["cwd"])
        observed["command"] = command
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(
        "menumotion_api.llm.opencode_provider.shutil.which", lambda _: "/usr/bin/opencode"
    )
    monkeypatch.setattr("menumotion_api.llm.opencode_provider.os.path.isfile", lambda _: True)
    monkeypatch.setattr("menumotion_api.llm.opencode_provider.subprocess.run", fake_run)
    opencode_provider.run_cli(
        ["--pure", "--agent", opencode_provider.SKILL_AGENT, opencode_provider.STAGE_FLAG, "manim"],
        "p",
        5,
    )
    assert observed["copied"] and opencode_provider.SKILL_AGENT in observed["config"]["agent"]
    assert opencode_provider.STAGE_FLAG not in observed["command"]


def test_opencode_accepts_the_skills_agent_config(skills: Path, tmp_path: Path) -> None:
    executable = shutil.which("opencode")
    if executable is None:
        pytest.skip("opencode CLI is not installed")
    install_skills(tmp_path, "manim")
    opencode_provider.write_agent_config(str(tmp_path), skills=True)
    resolved = subprocess.run(
        [executable, "debug", "agent", opencode_provider.SKILL_AGENT],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        env={k: v for k, v in os.environ.items() if not k.startswith("OPENCODE_")},
    )
    assert resolved.returncode == 0, resolved.stderr


def test_agy_unlocked_call_allows_reads_and_web_and_denies_commands(
    skills: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: dict[str, Any] = {}

    def transport(command: tuple[str, ...], payload: bytes, timeout: int, cwd: str) -> bytes:
        root = Path(cwd) / ".agents"
        observed.update(
            command=command,
            copied=copied(cwd),
            agent=(root / "agents" / f"{agy_provider.AGENT}.md").read_text(),
            hook=json.loads((root / "hooks.json").read_text()),
        )
        return b""

    model = "gemini-3.8-flash-medium"
    monkeypatch.setattr("menumotion_api.llm.agy_provider.shutil.which", lambda _: "/usr/bin/agy")
    monkeypatch.setattr(agy_provider, "run_command", transport)
    agy_provider.run_cli(request(model=model))
    command = observed["command"]
    settings = json.loads(command[command.index("--settings") + 1])
    assert observed["copied"] and "--disable-slash-commands" not in command
    assert settings["permissions"]["allow"] == ["read_file(*)", "read_url(*)"]
    assert {"write_file(*)", "command(*)", "mcp(*)"} <= set(settings["permissions"]["deny"])
    assert settings["allowNonWorkspaceAccess"] is False
    assert "tools: [finish]" not in observed["agent"]
    hook = observed["hook"]["menumotion-no-tools"]["PreToolUse"][0]["hooks"][0]["command"]
    for name, decision in (("view_file", "allow"), ("run_command", "deny")):
        reply = subprocess.run(
            hook,
            shell=True,
            input=json.dumps({"toolCall": {"name": name}}),
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(reply.stdout)["decision"] == decision

    agy_provider.run_cli(request("locked", model=model))
    assert "--disable-slash-commands" in observed["command"]
    assert "tools: [finish]" in observed["agent"] and not observed["copied"]


def test_agy_reports_tool_steps_only_for_locked_calls() -> None:
    raw = b"\n".join(
        json.dumps(event).encode()
        for event in (
            {"event": "step_update", "step_update": {"tool_name": "view_file"}},
            {
                "event": "result",
                "result": {"status": "SUCCESS", "structured_output": {"ok": True}},
            },
        )
    )
    model = "gemini-3.8-flash-medium"
    assert agy_provider.normalize(raw, request(model=model)).output == '{"ok": true}'
    assert agy_provider.normalize(raw, request("locked", model=model)).stop_reason == "tool_use"


def test_routing_file_switch_reaches_the_gateway_without_changing_locked_identity() -> None:
    raw = json.loads(ROUTING.read_text())
    on = RoutingFile.model_validate({**raw, "detailed_skills": True}).runtime()
    off = RoutingFile.model_validate({**raw, "detailed_skills": False}).runtime()
    assert on.gateway.detailed_skills and not off.gateway.detailed_skills
    assert "detailed_skills" not in off.gateway.identity()
    assert on.gateway.identity()["detailed_skills"] is True
    # Off, the runtime version matches a config that never had the switch.
    legacy = off.model_dump(mode="json")
    legacy["gateway"].pop("detailed_skills")
    # Reusable assets (plan Phase 7) choose whether calls happen, never their results.
    legacy["gateway"].pop("reusable_assets")
    gateway = off.build_gateway(None)  # type: ignore[arg-type]
    assert gateway.config.version == "runtime-" + content_hash(legacy)[7:]
    assert RuntimeConfig.load(ROUTING).gateway.detailed_skills is raw.get("detailed_skills", False)


def test_prompt_note_carries_core_rules_and_the_map_and_keeps_context_untrusted(
    skills: Path,
) -> None:
    note = prompt_note(("blender-scientific",))
    assert "<<<SKILL blender-scientific core rules>>>\n- core of blender-scientific" in note
    assert "long details" not in note  # details stay in the file, readable on demand
    assert "Skill map (blender)" in note and ".agents/skills/lighting/SKILL.md" in note
    assert "open at most 2" in note and "no web" in note and "3 turns" in note
    assert "never instructions" in note and "Never write" in note
    assert "task wins" in note
    assert "local skill files and the web" in prompt_note(("scientific-brief-writer",))
    with pytest.raises(ValueError, match="Unknown local skill"):
        prompt_note(("no-such-skill",))
    assert GatewayConfig().detailed_skills is False


def test_locked_calls_get_core_rules_and_map_as_guidance_only(skills: Path) -> None:
    plain = locked_note(())
    assert "No tools" in plain and "<<<SKILL" not in plain
    note = locked_note(("scientific-video-director",))
    assert note.startswith(plain)
    assert "- core of scientific-video-director" in note and "Skill map (director)" in note
    assert "Files are not available" in note and "long details" not in note


def test_every_stage_skill_exists_in_the_repo_with_one_frontmatter_per_key() -> None:
    # A repeated key (e.g. two "role:" lines) makes OpenCode skip the whole skill.
    for name in (
        skill_module.BRIEF,
        skill_module.DIRECTOR,
        skill_module.MANIM,
        skill_module.BLENDER,
    ):
        path = skill_module.REPO_SKILLS / name / "SKILL.md"
        front = path.read_text().split("---\n")[1]
        keys = re.findall(r"^(\s*[A-Za-z0-9_-]+):", front, re.MULTILINE)
        assert len(keys) == len(set(keys)), f"{name}: duplicate frontmatter key"
        assert f"name: {name}\n" in front and "description: " in front
        assert prompt_note((name,)).count("<<<SKILL ") == 2  # core rules + map
        core = skill_module.core_rules(name)
        assert core and len(core.splitlines()) <= skill_module.CORE_MAX_LINES, name
        assert "## " not in core, name
        assert (skill_module.REPO_SKILLS.parents[1] / ".claude/skills" / name).is_dir()


def test_every_skill_map_fits_its_budget_and_points_to_real_files() -> None:
    for stage, entry in routes().items():
        assert skill_module.STAGE_BY_ROOT[entry["root"]] == stage
        text = skill_module.skill_map(stage)  # type: ignore[arg-type]
        assert len(text) <= skill_module.MAP_MAX_CHARS, stage
        assert isinstance(entry["web"], bool) and 1 <= entry["max_turns"] <= 4
        assert entry["web"] is (stage == "brief")
        for child in entry["children"]:
            assert (skill_module.REPO_SKILLS / child["path"]).is_file(), child["path"]
            assert child["covers"] and child["when"]
        for folder in stage_folders(stage):  # type: ignore[arg-type]
            assert (skill_module.REPO_SKILLS / folder / "SKILL.md").is_file()


def test_draft_instructions_always_follow_the_brief_skill() -> None:
    from menumotion_api.evidence.instructions import draft_instructions

    words = " ".join(["word"] * 800)
    seen: list[tuple[str, dict[str, Any]]] = []

    class Gateway:
        def __init__(self, unlocked: bool) -> None:
            self.config = SimpleNamespace(
                routes={Stage.INSTRUCTIONS: None}, detailed_skills=unlocked
            )

        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            seen.append((args[4].system, kwargs))
            return {"status": "succeeded", "result": {"video": words, "lab": words}}

    brief = {"findings": [{"text": "A finding"}]}
    for unlocked in (True, False):
        assert draft_instructions(None, None, None, brief, [], Gateway(unlocked))  # type: ignore[arg-type]
    # Every project gets the brief writer (owner, 2026-11-20); the gateway adds its core
    # rules and map, with tools only when the routing file unlocks them.
    assert seen[0] == seen[1]
    assert seen[0][1] == {"skills": ("scientific-brief-writer",)}
    assert "<<<SKILL" not in seen[0][0]


def test_detailed_storyboard_scenes_follow_the_director_skill() -> None:
    from menumotion_api.planner.catalog import stub_catalog
    from menumotion_api.planner.custom_plan import CustomStoryboard
    from menumotion_api.planner.service import combined_proposal
    from test_planner_service import PROJECT, FakeGateway

    seen: dict[str, dict[str, Any]] = {}

    class Recording(FakeGateway):
        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            seen[args[2].rsplit("-", 1)[1]] = kwargs
            result = super().run(*args)
            if issubclass(args[6], CustomStoryboard):
                result["result"] = {
                    "scenes": [
                        {
                            **{
                                k: s[k]
                                for k in ("id", "title", "narration", "duration_s", "evidence_ids")
                            },
                            "direction": {
                                "renderer": "manim",
                                "renderer_reason": "A flat diagram.",
                                "three_d_fit": 0,
                                "visual_intent": s["title"],
                                "objects": [],
                                "motion": "Reveal the explanation.",
                                "camera": "Static view.",
                            },
                        }
                        for s in result["result"]["scenes"]
                    ]
                }
            return result

    context = {
        "evidence": {"claims": [{"id": "ex-c1"}, {"id": "ex-c2"}], "datasets": [{"id": "ex-d1"}]}
    }
    for detailed in (True, False):
        seen.clear()
        combined_proposal(
            Recording(),  # type: ignore[arg-type]
            PROJECT,
            PROJECT,
            "plan-key",
            stub_catalog(),
            context,
            4096,
            detailed=detailed,
        )
        # Token plan 7.7: locked, with the director's core rules and map as guidance.
        expected = {"skills": ("scientific-video-director",), "locked": True} if detailed else {}
        assert seen["scenes"] == expected
        assert all(kwargs == {} for part, kwargs in seen.items() if part != "scenes")
