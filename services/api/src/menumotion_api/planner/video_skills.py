"""Versioned cinematic guidance for scientific video production.

The guidance rules were originally adapted from an external AI-video skill set
(ai-video-generator) but are now maintained directly in ai_video_skills.json.
The external skill directory has been removed; sources is intentionally empty.
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from menumotion_api.llm.types import content_hash


@lru_cache(maxsize=1)
def skill_pack() -> dict[str, Any]:
    result: dict[str, Any] = json.loads(
        (Path(__file__).parent / "resources" / "ai_video_skills.json").read_text()
    )
    return result


def skill_provenance() -> dict[str, Any]:
    pack = skill_pack()
    return {"version": pack["version"], "digest": content_hash(pack), "sources": pack["sources"]}


def cinematic_instructions() -> str:
    pack = skill_pack()
    return (
        "\n\nScientific AI-video skill directives ("
        + str(pack["version"])
        + "):\n"
        + "\n".join("- " + rule for rule in pack["guidance"])
    )


def code_instructions() -> str:
    """Carry generic cinematic guidance into code without imposing Basic templates."""
    pack = skill_pack()
    rules = [
        rule
        for rule in pack["guidance"]
        if not rule.startswith(("Blender:", "Manim:", "Translate camera and action language"))
    ]
    return "\n\nGenerated animation skill directives:\n" + "\n".join("- " + r for r in rules)
