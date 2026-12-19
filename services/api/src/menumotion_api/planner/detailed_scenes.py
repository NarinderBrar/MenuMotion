"""A small shot list followed by independently cached, typed scene plans."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from pydantic import Field, create_model, model_validator

from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.skills import DIRECTOR
from menumotion_api.llm.types import ClosedModel, Prompt, Stage, content_hash
from menumotion_api.planner.animatic import MotionSketch
from menumotion_api.planner.contracts import AnimatedScene, Catalog, Ident, ScenesProposal
from menumotion_api.planner.coverage import CoverageClaim
from menumotion_api.planner.prompt import COVERAGE_TASK, PART_TASKS, system_prompt
from menumotion_api.planner.scientific_skills import scientific_instructions
from menumotion_api.planner.video_skills import cinematic_instructions
from menumotion_api.planning_failure import PlanningStageError


class Shot(ClosedModel):
    id: Ident
    title: str = Field(min_length=1, max_length=400)
    narration: str = Field(min_length=1, max_length=4000)
    duration_s: float = Field(gt=0, le=180)
    evidence_ids: list[str] = Field(min_length=1, max_length=16)
    visual_intent: str = Field(min_length=1, max_length=800)


class ShotList(ClosedModel):
    scenes: list[Shot] = Field(min_length=1, max_length=30)
    notes: list[str] = Field(default_factory=list, max_length=20)
    coverage: list[CoverageClaim] = Field(default_factory=list, max_length=12)


class DetailedScene(AnimatedScene):
    sketch: MotionSketch


class SceneDetail(ClosedModel):
    scene: DetailedScene


def matches_shot(scene: DetailedScene, shot: Shot) -> bool:
    return (
        scene.id == shot.id
        and scene.narration == shot.narration
        and abs(scene.duration_s - shot.duration_s) <= 0.001
        and set(scene.evidence_ids) == set(shot.evidence_ids)
    )


def scoped_detail(shot: Shot) -> type[SceneDetail]:
    # Validate before the gateway caches an answer, so semantic failures receive
    # bounded correction attempts and cannot poison every subsequent retry.
    @model_validator(mode="after")
    def preserve_shot(value: SceneDetail) -> SceneDetail:
        if not matches_shot(value.scene, shot):
            raise ValueError("Preserve the requested shot identity, narration, timing and evidence")
        return value

    validators: dict[str, Any] = {"preserve_shot": preserve_shot}
    return create_model(
        "RequestedSceneDetail",
        __base__=SceneDetail,
        __validators__=validators,
    )


def plan_detailed_scenes(
    gateway: Gateway,
    project_id: UUID,
    owner_id: UUID,
    key: str,
    catalog: Catalog,
    context: dict[str, Any],
    progress: Callable[[str], None] | None = None,
) -> tuple[ScenesProposal, dict[str, str]]:
    overview = gateway.run(
        project_id,
        owner_id,
        key + "-shot-list",
        Stage.PLAN,
        Prompt(
            version="production-shot-list-v4-renderer-choice",
            system=(
                "Plan a source-backed scientific video shot list from the "
                "evidence, figure analysis "
                "and author instructions. Return concise shots with exact narration, durations, "
                "source evidence IDs and specific visual intent. Match the "
                "requested total duration. "
                "Plan each shot's renderer by its content (manim for 2D, equations, charts, "
                "networks; blender_workbench for clean spatial 3D; blender_cycles for hero "
                "objects), aiming at about half manim and half blender; "
                "source-data charts for measured plots. Mixed figures can have multiple shots. "
                "Preserve all qualifications and source limitations. Do not write rendering code. "
                "Use the shot ids as coverage scene_ids. " + COVERAGE_TASK
            )
            + cinematic_instructions()
            + scientific_instructions("shot_list"),
        ),
        context,
        ShotList,
        skills=(DIRECTOR,),
    )
    if overview["status"] not in {"succeeded", "cached"}:
        raise PlanningStageError("scenes", overview)
    shots = ShotList.model_validate(overview["result"])
    if len({shot.id for shot in shots.scenes}) != len(shots.scenes):
        raise PlanningStageError("scenes", {"error_code": "invalid_output"})
    ids = {"scenes": str(overview["id"])}
    scenes: list[AnimatedScene] = []
    for index, shot in enumerate(shots.scenes):
        if progress:
            progress(f"Writing video scene {index + 1} of {len(shots.scenes)}")
        detail_context = {
            **context,
            "requested_shot": shot.model_dump(mode="json"),
            "shot_outline": [{"id": s.id, "title": s.title} for s in shots.scenes],
        }
        # One scene per call: the storyboard-wide task line (and its coverage report) does
        # not apply here, and dropping it keeps this prompt within the system limit.
        base = system_prompt(catalog, "scenes")
        base_system = base.system.removesuffix("\n\n" + PART_TASKS["scenes"])
        prompt = Prompt(
            version="production-scene-detail-v3-no-storyboard-task",
            system=base_system + "\nTASK: Return {scene} for requested_shot ONLY. Preserve its id, "
            "narration, duration "
            "and evidence_ids exactly. Produce detailed executable renderer parameters and a "
            "rough preview sketch. Use the visual analysis to choose the production renderer. "
            "Unsupported asset geometry must be explicit; do not replace 3D with concept_sketch.",
        )
        result = gateway.run(
            project_id,
            owner_id,
            f"{key}-scene-{content_hash(shot.id)[7:23]}",
            Stage.PLAN,
            prompt,
            detail_context,
            scoped_detail(shot),
            skills=(DIRECTOR,),
        )
        if result["status"] not in {"succeeded", "cached"}:
            raise PlanningStageError("scenes", result)
        scene = SceneDetail.model_validate(result["result"]).scene
        if not matches_shot(scene, shot):
            raise PlanningStageError(
                "scenes",
                {
                    "error_code": "invalid_output",
                    "validation_issues": [
                        {
                            "path": "/scene",
                            "code": "shot_identity",
                            "hint": "Preserve the shot list identity, narration, duration and "
                            "evidence IDs.",
                        }
                    ],
                },
            )
        scenes.append(scene)
        ids[f"scene:{scene.id}"] = str(result["id"])
    return ScenesProposal(scenes=scenes, notes=shots.notes, coverage=shots.coverage), ids
