"""Reviewed scientific guidance for tool-free, stage-specific planning requests."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field

from menumotion_api.llm.types import ClosedModel, content_hash


class SkillSource(ClosedModel):
    path: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ScientificSkill(ClosedModel):
    name: str
    sources: list[SkillSource] = Field(min_length=1)
    guidance: str = Field(min_length=1, max_length=400)


class ScientificSkills(ClosedModel):
    version: str
    attribution: str
    skills: list[ScientificSkill] = Field(min_length=1)


SCOPES = {
    "key_topics": ("scientific-critical-thinking", "statistical-analysis"),
    "figure_analysis": (
        "scientific-critical-thinking",
        "scientific-visualization",
        "statistical-analysis",
        "uncertainty-and-units",
    ),
    "shot_list": ("scientific-critical-thinking", "scientific-visualization", "scientific-writing"),
    "scenes": (
        "scientific-critical-thinking",
        "scientific-visualization",
        "statistical-analysis",
        "uncertainty-and-units",
        "scientific-writing",
    ),
    "lab": (
        "scientific-critical-thinking",
        "scientific-visualization",
        "statistical-analysis",
        "uncertainty-and-units",
    ),
    "page": ("scientific-critical-thinking", "scientific-writing"),
    "layout_repair": ("scientific-writing", "uncertainty-and-units"),
    "scene_repair": (
        "scientific-critical-thinking",
        "scientific-visualization",
        "uncertainty-and-units",
    ),
    "combined": (
        "scientific-critical-thinking",
        "scientific-visualization",
        "statistical-analysis",
        "uncertainty-and-units",
        "scientific-writing",
    ),
}


@lru_cache(maxsize=1)
def skill_pack() -> ScientificSkills:
    resource = Path(__file__).parent / "resources" / "scientific_skills.json"
    pack = ScientificSkills.model_validate(json.loads(resource.read_text()))
    names = [skill.name for skill in pack.skills]
    if len(names) != len(set(names)) or set(names) != {s for ids in SCOPES.values() for s in ids}:
        raise ValueError("Scientific guidance must define each selected skill exactly once")
    return pack


def skill_provenance(scope: str) -> dict[str, Any]:
    selected = SCOPES[scope]
    pack = skill_pack()
    skills = {skill.name: skill for skill in pack.skills}
    payload = {
        "version": pack.version,
        "scope": scope,
        "skills": [skills[name].model_dump(mode="json") for name in selected],
    }
    return {**payload, "digest": content_hash(payload)}


def scientific_instructions(scope: str) -> str:
    provenance = skill_provenance(scope)
    return (
        f"\n\nScientific guidance [{scope}; {provenance['digest']}]:\n"
        "Evidence governs facts; author choices govern treatment; cinematic direction "
        "governs presentation. No tools or scientific approval are granted.\n"
        + "\n".join(f"- {s['name']}: {s['guidance']}" for s in provenance["skills"])
    )
