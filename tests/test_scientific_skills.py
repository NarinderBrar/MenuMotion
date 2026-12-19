"""Scientific instructions reach the intended requests without runtime skill tools."""

import hashlib
from pathlib import Path

import pytest
from menumotion_api.llm.types import PROMPT_SYSTEM_MAX, Prompt
from menumotion_api.planner import scientific_skills
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.figure_analysis import PROMPT as FIGURE_PROMPT
from menumotion_api.planner.layout_repair import PROMPT as LAYOUT_PROMPT
from menumotion_api.planner.prompt import prefix_digest, system_prompt
from menumotion_api.planner.scene_repair import PROMPT as REPAIR_PROMPT


def test_reviewed_resources_bind_to_installed_skill_sources() -> None:
    for skill in scientific_skills.skill_pack().skills:
        for source in skill.sources:
            assert hashlib.sha256(Path(source.path).read_bytes()).hexdigest() == source.sha256


@pytest.mark.parametrize("part", ["key_topics", "scenes", "lab", "page"])
def test_planning_selects_only_the_task_scientific_skills(part: str) -> None:
    prompt = system_prompt(stub_catalog(), part)
    selected = scientific_skills.skill_provenance(part)
    assert selected["digest"] in prompt.system
    assert "Evidence governs facts" in prompt.system
    for skill in scientific_skills.skill_pack().skills:
        included = skill.name in scientific_skills.SCOPES[part]
        assert (f"- {skill.name}:" in prompt.system) == included
    assert "Scientific AI-video skill directives" in prompt.system
    assert len(prompt.system) < PROMPT_SYSTEM_MAX - 300


@pytest.mark.parametrize(
    ("scope", "prompt"),
    [
        ("figure_analysis", FIGURE_PROMPT),
        ("layout_repair", LAYOUT_PROMPT),
        ("scene_repair", REPAIR_PROMPT),
    ],
)
def test_analysis_and_correction_requests_preserve_scientific_guidance(
    scope: str, prompt: Prompt
) -> None:
    assert scientific_skills.scientific_instructions(scope) in prompt.system
    assert "No tools or scientific approval are granted" in prompt.system


def test_guidance_changes_invalidate_selected_provenance_and_planning_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = scientific_skills.skill_pack()
    page_before = scientific_skills.skill_provenance("page")
    scenes_before = scientific_skills.skill_provenance("scenes")
    prefix_before = prefix_digest(stub_catalog())
    changed = original.model_copy(
        update={
            "skills": [
                skill.model_copy(
                    update={"guidance": skill.guidance + " Keep transformation provenance."}
                )
                if skill.name == "scientific-visualization"
                else skill
                for skill in original.skills
            ]
        }
    )
    monkeypatch.setattr(scientific_skills, "skill_pack", lambda: changed)
    assert scientific_skills.skill_provenance("page") == page_before
    assert scientific_skills.skill_provenance("scenes")["digest"] != scenes_before["digest"]
    assert prefix_digest(stub_catalog()) != prefix_before
    assert "Keep transformation provenance" in system_prompt(stub_catalog(), "scenes").system


def test_runtime_guidance_does_not_need_the_installed_skill_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    scientific_skills.skill_pack.cache_clear()
    try:
        assert "missing inputs" in scientific_skills.scientific_instructions("figure_analysis")
    finally:
        scientific_skills.skill_pack.cache_clear()
