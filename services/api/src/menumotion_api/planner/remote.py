"""Explicit host-only combined planning through OpenAI (Task 3.3 option 1, owner-approved).

Only this command enables network transport (``GatewayConfig.allow_network=True``);
the HTTP API never does. The gateway reserves the priced maximum before each call,
records real charges (``is_simulated = false``) and keeps the per-project cap (D8:
$3, still provisional). Gateway rules still restrict calls to synthetic projects.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from menumotion_api.llm.claude_code_provider import FREE, ClaudeCodeProvider
from menumotion_api.llm.claude_code_provider import MODEL as CLAUDE_CODE_MODEL
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.openai_provider import RATES, OpenAIProvider
from menumotion_api.llm.opencode_provider import MODEL as OPENCODE_MODEL
from menumotion_api.llm.opencode_provider import OpencodeProvider
from menumotion_api.llm.types import GatewayConfig, Route, Stage, StageConfig
from menumotion_api.planner.service import plan_project
from menumotion_api.projects import ProjectStore

MODEL = "gpt-5.4-2026-03-05"
CONTEXT_BYTES = 100_000
OUTPUT_TOKENS = {
    Stage.KEY_CLAIMS: 8000,
    Stage.PLAN: 16000,
    Stage.LAB: 12000,
    Stage.PAGE: 8000,
}
# Figure image analysis (Recreate & animate needs the image, not only the caption).
# Added only for providers that accept images.
FIGURE_ANALYSIS_TOKENS = 4096
# Agent CLIs write the whole storyboard in one answer; like the routing example
# (llm-routing.example.json), the plan gets 600 s in total and 300 s per attempt.
# 120 s stopped a 13-page paper with 8 figures (2026-11-16).
AGENT_PLAN_TIMEOUTS = (600, 300)
# An agent CLI reports usage summed over its whole session (every internal turn), so
# per-call bounds are too small for the storyboard. A full storyboard used ~35k input
# and 15,319 output tokens (2026-11-16); one just over 16k output was discarded as
# "usage_limit".
AGENT_PLAN_INPUT_TOKENS = 262144
AGENT_PLAN_OUTPUT_TOKENS = 32000


def openai_gateway(store: ProjectStore, provider: OpenAIProvider | None = None) -> Gateway:
    route = Route(provider="openai", model=MODEL, effort="medium", rates=RATES[MODEL])
    return remote_gateway(store, "openai", provider or OpenAIProvider(), route, "openai-plan-v1")


def claude_code_gateway(store: ProjectStore, provider: ClaudeCodeProvider | None = None) -> Gateway:
    """TEMPORARY: plan through the local Claude Code CLI until a provider key exists."""
    route = Route(provider="claude-code", model=CLAUDE_CODE_MODEL, effort="medium", rates=FREE)
    return remote_gateway(
        store,
        "claude-code",
        provider or ClaudeCodeProvider(),
        route,
        "claude-code-plan-v1",
        plan_timeouts=AGENT_PLAN_TIMEOUTS,
    )


def opencode_gateway(store: ProjectStore, provider: OpencodeProvider | None = None) -> Gateway:
    """Plan through the local OpenCode CLI agent."""
    route = Route(provider="opencode", model=OPENCODE_MODEL, effort="medium", rates=FREE)
    return remote_gateway(
        store,
        "opencode",
        provider or OpencodeProvider(),
        route,
        "opencode-plan-v1",
        plan_timeouts=AGENT_PLAN_TIMEOUTS,
    )


def remote_gateway(
    store: ProjectStore,
    name: str,
    provider: Any,
    route: Route,
    version: str,
    *,
    timeout_seconds: int = 120,
    plan_timeouts: tuple[int, int] | None = None,
) -> Gateway:
    return Gateway(
        store,
        {name: provider},
        GatewayConfig(
            version=version,
            allow_network=True,
            routes={
                stage: StageConfig(
                    primary=route,
                    max_attempts=2,
                    fallback_on=("unavailable",),
                    timeout_seconds=(
                        plan_timeouts[0]
                        if plan_timeouts and stage == Stage.PLAN
                        else timeout_seconds
                    ),
                    attempt_timeout_seconds=(
                        plan_timeouts[1] if plan_timeouts and stage == Stage.PLAN else None
                    ),
                    # Agent CLIs sum usage over the whole session, so every stage on
                    # an agent route gets the session-sized bounds, not only the plan.
                    # The page stage used 8,318 of 8,000 output tokens (2026-11-18).
                    max_input_tokens=(
                        AGENT_PLAN_INPUT_TOKENS if plan_timeouts else CONTEXT_BYTES + 20000
                    ),
                    max_output_tokens=AGENT_PLAN_OUTPUT_TOKENS if plan_timeouts else tokens,
                    request_cap_microusd=1_200_000,
                )
                for stage, tokens in {
                    **OUTPUT_TOKENS,
                    **(
                        {Stage.FIGURE_ANALYSIS: FIGURE_ANALYSIS_TOKENS}
                        if getattr(provider, "supports_images", False)
                        else {}
                    ),
                }.items()
            },
        ),
    )


def create_remote_plan(
    project_id: UUID,
    owner_id: UUID,
    pack_id: UUID,
    store: ProjectStore,
    key: str,
    *,
    dry_run: bool = False,
    provider: str = "openai",
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    gateways: dict[str, Callable[[ProjectStore], Gateway]] = {
        "openai": openai_gateway,
        "claude-code": claude_code_gateway,
        "opencode": opencode_gateway,
    }
    return plan_project(
        project_id,
        owner_id,
        pack_id,
        store,
        gateways[provider](store),
        key,
        context_bytes=CONTEXT_BYTES,
        dry_run=dry_run,
        progress=progress,
    )
