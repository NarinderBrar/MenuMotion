"""Owned scene versions and generated review media; selecting a version never calls a model."""

import json
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Response

from menumotion_api.audio_response import media_response
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectStore, ProjectStoreDep
from menumotion_api.revisions import DraftPatch, Preconditions, draft, mutate, owned, revision
from menumotion_api.scene_outcome import NOT_GENERATED, choice_fingerprint, scene_outcome
from menumotion_specs.canonical import content_hash
from menumotion_specs.models import ArtifactRef, GenerationRecord, SceneSpec, Visual

Presentation = Literal["text", "manim", "blender_shaded", "blender_realistic"]
router = APIRouter(tags=["Scene presentations"])


def binding(scene: dict[str, Any]) -> str:
    narration = scene["narration"]
    return content_hash(
        {
            "id": scene["id"],
            "title": scene["title"],
            "sources": scene["sources"],
            "text": narration["text"],
            "duration": round(narration["end"] - narration["start"], 6),
        }
    )


def save_version(
    store: ProjectStore, project: UUID, owner: UUID, scene: dict[str, Any], mode: Presentation
) -> ArtifactRef:
    raw = json.dumps(
        {
            "scene_id": scene["id"],
            "binding": binding(scene),
            "presentation": mode,
            "visual": scene["visual"],
            "generation": scene.get("generation"),
            "evidence_label": scene["evidence_label"],
        }
    ).encode()
    artifact = store.put_artifact(
        project,
        raw,
        owner_id=owner,
        mime="application/json",
        kind="derived",
        classification="private",
        producer="scene-version-v1",
    )
    return ArtifactRef(name=mode, sha256=artifact.sha256)


def read_owned(
    conn: Any,
    store: ProjectStore,
    project: UUID,
    *,
    sha: str | None = None,
    artifact_id: UUID | None = None,
    producer: str | tuple[str, ...],
    maximum: int,
) -> tuple[bytes, dict[str, Any]]:
    row = conn.execute(
        "SELECT id,sha256,object_key,size_bytes,mime FROM artifacts WHERE project_id=%s "
        "AND classification='private' AND producer=ANY(%s) AND (sha256=%s OR id=%s)",
        (project, [producer] if isinstance(producer, str) else list(producer), sha, artifact_id),
    ).fetchone()
    if not row or not 0 < row["size_bytes"] <= maximum:
        raise HTTPException(404, "Scene review artifact is unavailable")
    response = store.store.get_object(store.settings.s3_bucket, row["object_key"])
    try:
        raw = response.read(maximum + 1)
    finally:
        response.close()
        response.release_conn()
    from menumotion_agent.adapters.reference import digest

    if len(raw) != row["size_bytes"] or digest(raw) != row["sha256"]:
        raise HTTPException(409, "Scene review artifact identity differs")
    return raw, row


class Selection(Preconditions):
    presentation: Presentation


@router.post("/v1/projects/{project_id}/scenes/{scene_id}/presentation")
def select_presentation(
    project_id: UUID,
    scene_id: str,
    body: Selection,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    with store.connection() as conn:
        owned(conn, store, project_id, profile.user_id)
        current = draft(conn, project_id, revision(conn, project_id))
        if (
            current["version"] != body.expected_version
            or current["base_revision"] != body.base_revision
        ):
            raise HTTPException(409, "Draft changed; reload scene versions")
        scenes = current["document"]["storyboard"]["scenes"]
        scene = next((s for s in scenes if s["id"] == scene_id), None)
        if scene is None:
            raise HTTPException(404, "Scene not found")
        selected = dict(scene)
        if body.presentation == "text":
            selected.update(
                visual={
                    "adapter": "manim",
                    "template": "title_card@1",
                    "params": {"title": scene["title"]},
                },
                evidence_label="illustration",
            )
        else:
            reference = scene.get("versions", {}).get(body.presentation)
            if reference is None:
                raise HTTPException(409, "Generate this scene version before selecting it")
            raw, _ = read_owned(
                conn,
                store,
                project_id,
                sha=reference["sha256"],
                producer="scene-version-v1",
                maximum=512 * 1024,
            )
            version = json.loads(raw)
            if (
                version.get("scene_id") != scene_id
                or version.get("binding") != binding(scene)
                or version.get("presentation") != body.presentation
            ):
                raise HTTPException(
                    409, "This version predates the scene's content or timing; regenerate it"
                )
            visual = Visual.model_validate(version["visual"])
            generation = (
                GenerationRecord.model_validate(version["generation"])
                if version.get("generation")
                else None
            )
            selected.update(
                visual=visual.model_dump(mode="json"),
                generation=generation.model_dump(mode="json") if generation else None,
                evidence_label=version["evidence_label"],
            )
        selected["presentation"] = body.presentation
        selected = select_alternative(selected)
        unchecked = {k: v for k, v in selected.items() if k != "alternative_choice"}
        outcome = scene_outcome(
            unchecked,
            detailed=current["document"]["storyboard"].get("production_style") == "detailed",
        )
        if not outcome["render_blocked"] and outcome["status"] != "fallback":
            selected = unchecked
    return mutate(
        project_id,
        profile.user_id,
        store,
        str(uuid4()),
        DraftPatch(
            base_revision=body.base_revision,
            expected_version=body.expected_version,
            patch={
                "storyboard": {"scenes": [selected if s["id"] == scene_id else s for s in scenes]}
            },
        ),
        "patch",
    )


def select_alternative(scene: dict[str, Any]) -> dict[str, Any]:
    """Preserve generation history; record only this exact author-selected visual."""
    scene = {
        **scene,
        "unresolved": [i for i in scene.get("unresolved", []) if i.get("code") != NOT_GENERATED],
    }
    scene.pop("alternative_choice", None)
    scene = SceneSpec.model_validate(scene).model_dump(mode="json")
    scene["alternative_choice"] = choice_fingerprint(scene)
    return scene


class AlternativeSelection(Preconditions):
    use_template: bool = False


@router.post("/v1/projects/{project_id}/scenes/{scene_id}/alternative")
def accept_alternative(
    project_id: UUID,
    scene_id: str,
    body: AlternativeSelection,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    from menumotion_api.previews import bind_visual_inputs, still_chunk
    from menumotion_specs.models import CodeScene, ProjectSpec

    with store.connection() as conn:
        owned(conn, store, project_id, profile.user_id)
        current = draft(conn, project_id, revision(conn, project_id))
        from menumotion_api.revisions import precondition

        precondition(conn, project_id, body, current)
        scenes = current["document"]["storyboard"]["scenes"]
        selected = next((dict(s) for s in scenes if s["id"] == scene_id), None)
        if selected is None:
            raise HTTPException(404, "Scene not found")
        visual = selected.get("visual")
        if visual is None:
            raise HTTPException(409, "This scene has no available alternative")
        if body.use_template:
            if visual["adapter"] not in {"manim_code", "blender_code"}:
                raise HTTPException(
                    409, "The selected visual has no generated template alternative"
                )
            selected["visual"] = CodeScene.model_validate(visual["params"]).fallback.model_dump(
                mode="json"
            )
        selected = select_alternative(selected)
        document = ProjectSpec.model_validate(current["document"])
        if selected["visual"]["adapter"] in {"manim_code", "blender_code"}:
            from menumotion_api.planner.generated_video import facts_match

            if not facts_match(
                CodeScene.model_validate(selected["visual"]["params"]).facts,
                SceneSpec.model_validate(selected),
                document.evidence,
            ):
                raise HTTPException(
                    409, "Generated facts no longer match the scene's locked evidence"
                )
        # Validate the real adapter and owned inputs; never approve invalid code or
        # an unavailable renderer merely because the author chose an alternative.
        try:
            still_chunk(
                conn,
                project_id,
                bind_visual_inputs(
                    conn, store, project_id, SceneSpec.model_validate(selected), document
                ),
                production=True,
            )
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
    return mutate(
        project_id,
        profile.user_id,
        store,
        str(uuid4()),
        DraftPatch(
            base_revision=body.base_revision,
            expected_version=body.expected_version,
            patch={
                "storyboard": {"scenes": [selected if s["id"] == scene_id else s for s in scenes]}
            },
        ),
        "patch",
    )


@router.get("/v1/projects/{project_id}/scene-review/{artifact_id}")
def review_media(
    project_id: UUID,
    artifact_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    with store.connection() as conn:
        owned(conn, store, project_id, profile.user_id)
        raw, row = read_owned(
            conn,
            store,
            project_id,
            artifact_id=artifact_id,
            producer=(
                "generated-animation-preview-v1",
                "generated-manim-qa-v1",
                "generated-blender-qa-v1",
            ),
            maximum=16 * 1024 * 1024,
        )
    return media_response(raw, range_header, media_type=row["mime"])


@router.get("/v1/projects/{project_id}/scene-source/{artifact_id}")
def review_source(
    project_id: UUID, artifact_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> Response:
    with store.connection() as conn:
        owned(conn, store, project_id, profile.user_id)
        raw, _ = read_owned(
            conn,
            store,
            project_id,
            artifact_id=artifact_id,
            producer="generated-animation-source-v1",
            maximum=65536,
        )
    return media_response(raw, None, media_type="text/plain")


@router.get("/v1/projects/{project_id}/scene-review/by-hash/{sha}")
def review_media_by_hash(
    project_id: UUID,
    sha: str,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    with store.connection() as conn:
        owned(conn, store, project_id, profile.user_id)
        raw, row = read_owned(
            conn,
            store,
            project_id,
            sha=sha,
            producer=(
                "generated-animation-preview-v1",
                "generated-manim-qa-v1",
                "generated-blender-qa-v1",
                "figure-inventory-v1",
                "asset-inspection-v1",  # Reusable asset views (plan Phase 7).
            ),
            maximum=16 * 1024 * 1024,
        )
    return media_response(raw, range_header, media_type=row["mime"])


@router.get("/v1/projects/{project_id}/scene-source/by-hash/{sha}")
def review_source_by_hash(
    project_id: UUID, sha: str, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> Response:
    with store.connection() as conn:
        owned(conn, store, project_id, profile.user_id)
        raw, _ = read_owned(
            conn,
            store,
            project_id,
            sha=sha,
            producer="generated-animation-source-v1",
            maximum=65536,
        )
    return media_response(raw, None, media_type="text/plain")
