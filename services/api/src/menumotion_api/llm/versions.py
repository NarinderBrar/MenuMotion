"""Identify the prompt, policy and adapter versions this process has loaded (plan Phase 1).

The host dispatcher records each call's prompt version. When a call made after this
API process started carries a different version for the same purpose, the dispatcher
is running older code than the API, and a comparison between runs is not valid until
it is restarted. This is reported, never corrected automatically.
"""

import time
from datetime import UTC, datetime
from functools import cache
from typing import Any

from menumotion_api.llm.attribution import purpose

STARTED_AT = datetime.fromtimestamp(time.time(), UTC)
# Purposes with exactly one current prompt. Planning is excluded: Basic and Detailed
# runs use different planner prompts, so an older-looking one is not proof of drift.
TRACKED = (
    "blender_generation",
    "manim_generation",
    "visual_qa",
    "style",
    "figure_inventory",
    "key_claims",
)


@cache
def prompt_versions() -> dict[str, str]:
    from menumotion_api.planner import custom_plan, generated_video

    return {
        "planning": custom_plan.PROMPT.version,
        "blender_generation": generated_video.BLENDER_CODE_PROMPT.version,
        "manim_generation": generated_video.CODE_PROMPT.version,
        "visual_qa": generated_video.QA_PROMPT.version,
        "style": generated_video.STYLE_PROMPT.version,
        "figure_inventory": generated_video.INVENTORY_PROMPT.version,
        "key_claims": custom_plan.TOPICS_PROMPT.version,
    }


@cache
def adapter_versions() -> dict[str, str]:
    """Source fingerprints; sandbox images refuse jobs whose own value differs."""
    from menumotion_agent.adapters.blender_code import BlenderCodeAdapter
    from menumotion_agent.adapters.manim_code import ManimCodeAdapter
    from menumotion_agent.composition import runtime_version

    return {
        "blender_code": BlenderCodeAdapter().version,
        "manim_code": ManimCodeAdapter().version,
        "composition": runtime_version(),
    }


def runtime_report() -> dict[str, Any]:
    from menumotion_api.planner.prompt import PROMPT_VERSION

    return {
        "api_started_at": STARTED_AT.isoformat(),
        "prompts": {**prompt_versions(), "combined_plan": PROMPT_VERSION},
        "adapters": adapter_versions(),
        "voice_timing_policy": "planned-holds-v1",
    }


def prompt_drift(
    calls: list[dict[str, Any]], started_at: datetime = STARTED_AT
) -> list[dict[str, Any]]:
    """Purposes whose calls since `started_at` used a version other than the loaded one."""
    current = prompt_versions()
    seen: dict[str, dict[str, Any]] = {}
    for call in calls:
        name = purpose(call["stage"], call["prompt_version"])
        if name not in TRACKED or call["created_at"] < started_at:
            continue
        if call["prompt_version"] != current[name]:
            seen[name] = {
                "purpose": name,
                "recorded": call["prompt_version"],
                "loaded": current[name],
                "at": call["created_at"].isoformat(),
            }
    return sorted(seen.values(), key=lambda row: row["purpose"])
