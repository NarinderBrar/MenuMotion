"""Owned saved scene versions and private review media, without model calls."""

from copy import deepcopy
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectNotFound, ProjectStore
from menumotion_api.revisions import DraftPatch, mutate, read_draft
from menumotion_api.scene_versions import (
    Selection,
    binding,
    review_media,
    save_version,
    select_presentation,
)
from scripts.check_local_revisions import seed_review_fixture

PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic scene reviewer")


def setup_version(core: ProjectStore) -> tuple[UUID, dict[str, Any], dict[str, Any]]:
    project = core.create("Synthetic scene versions", is_fixture=True)
    seed_review_fixture(core, project.id)
    initial = read_draft(project.id, PROFILE, core)
    scenes = deepcopy(initial["document"]["storyboard"]["scenes"])
    saved = deepcopy(scenes[0])
    saved["visual"] = {
        "adapter": "manim",
        "template": "title_card@1",
        "params": {"title": "Saved scene version"},
    }
    reference = save_version(core, project.id, LOCAL_USER_ID, saved, "manim")
    scenes[0]["versions"] = {"manim": reference.model_dump(mode="json")}
    current = mutate(
        project.id,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=1,
            expected_version=initial["version"],
            patch={"storyboard": {"scenes": scenes}},
        ),
        "patch",
    )
    return project.id, current, saved


def test_selecting_text_and_saved_animation_preserves_both_versions(core: ProjectStore) -> None:
    project, current, saved = setup_version(core)
    scene = current["document"]["storyboard"]["scenes"][0]
    text = select_presentation(
        project,
        scene["id"],
        Selection(
            base_revision=1,
            expected_version=current["version"],
            presentation="text",
        ),
        PROFILE,
        core,
    )
    assert text["document"]["storyboard"]["scenes"][0]["presentation"] == "text"
    restored = select_presentation(
        project,
        scene["id"],
        Selection(
            base_revision=1,
            expected_version=text["version"],
            presentation="manim",
        ),
        PROFILE,
        core,
    )
    active = restored["document"]["storyboard"]["scenes"][0]
    assert active["visual"]["params"] == saved["visual"]["params"]
    assert active["versions"] == scene["versions"]
    assert active["narration"] == scene["narration"]


def test_saved_version_cannot_override_changed_content_or_stale_edits(core: ProjectStore) -> None:
    project, current, _ = setup_version(core)
    scenes = deepcopy(current["document"]["storyboard"]["scenes"])
    scenes[0]["narration"]["text"] = "Changed scientific explanation"
    changed = mutate(
        project,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=1,
            expected_version=current["version"],
            patch={"storyboard": {"scenes": scenes}},
        ),
        "patch",
    )
    with pytest.raises(HTTPException) as stale:
        select_presentation(
            project,
            scenes[0]["id"],
            Selection(
                base_revision=1,
                expected_version=current["version"],
                presentation="manim",
            ),
            PROFILE,
            core,
        )
    assert stale.value.status_code == 409
    with pytest.raises(HTTPException) as incompatible:
        select_presentation(
            project,
            scenes[0]["id"],
            Selection(
                base_revision=1,
                expected_version=changed["version"],
                presentation="manim",
            ),
            PROFILE,
            core,
        )
    assert incompatible.value.status_code == 409


def test_review_video_is_private_and_supports_seeking(core: ProjectStore) -> None:
    project = core.create("Synthetic review media", is_fixture=True)
    raw = b"\x00\x00\x00\x18ftypisom" + b"synthetic-media" * 5
    artifact = core.put_artifact(
        project.id, raw, mime="video/mp4", kind="derived", producer="generated-animation-preview-v1"
    )
    response = review_media(project.id, artifact.id, PROFILE, core, "bytes=4-11")
    assert response.status_code == 206 and response.body == raw[4:12]
    outsider = LocalProfile(user_id=uuid4(), reviewer_name="Other owner")
    with pytest.raises(ProjectNotFound):
        review_media(project.id, artifact.id, outsider, core)


def test_scene_binding_ignores_position_but_tracks_duration_and_content() -> None:
    scene: dict[str, Any] = {
        "id": "one",
        "title": "Example",
        "sources": [],
        "narration": {"text": "Source", "start": 0, "end": 5},
    }
    shifted = {**scene, "narration": {**scene["narration"], "start": 10, "end": 15}}
    assert binding(scene) == binding(shifted)
    shifted["narration"]["end"] = 16
    assert binding(scene) != binding(shifted)


def test_generated_video_preview_matches_exact_code_style_and_narration(core: ProjectStore) -> None:
    from menumotion_api.planner.generated_video import ReviewRender, generate_video
    from menumotion_api.previews import listing
    from menumotion_api.revision_rules import checked_document, sealed_document
    from test_generated_video import FakeGateway, document, frames

    project = core.create("Synthetic generated video binding", is_fixture=True)
    doc = document()
    doc["project_id"] = str(project.id)
    generate_video(
        doc,
        store=core,
        project=project.id,
        owner=LOCAL_USER_ID,
        gateway=FakeGateway(),  # type: ignore[arg-type]
        key="review-preview",
        detailed=True,
        treatments={},
        render=lambda *_: ReviewRender(frames(), b"\x00\x00\x00\x18ftypisom"),
    )
    model = checked_document(sealed_document(doc, 1, None))
    with core.connection() as conn:
        previews = listing(conn, project.id, model)
        assert previews["previews"][0]["video_url"]
        assert previews["timeline"]["clips"][0]["video_url"]
        assert model.storyboard.scenes[0].visual is not None
        model.storyboard.scenes[0].visual.params["render_style"] = "realistic"
        assert listing(conn, project.id, model)["previews"][0]["video_url"] is None


def test_repair_gateway_accepts_four_sources_plus_four_review_frames(core: ProjectStore) -> None:
    from menumotion_api.llm.fixture import CheckOutput, FixtureProvider
    from menumotion_api.llm.gateway import Gateway
    from menumotion_api.llm.types import Prompt, Stage
    from test_generated_video import frames

    class ImageProvider(FixtureProvider):
        supports_images = True

    provider = ImageProvider()
    project = core.create("Synthetic repair attachments", is_fixture=True)
    gateway = Gateway(core, {"fixture": provider})
    images = frames() + frames()
    result = gateway.run(
        project.id,
        LOCAL_USER_ID,
        "eight-images",
        Stage.EVIDENCE,
        Prompt(version="test-repair-images", system="Return fixed synthetic output"),
        {"fixture": "repair"},
        CheckOutput,
        images=images,
    )
    assert result["status"] == "succeeded"
    assert len(provider.calls[0].images) == 8
    with pytest.raises(ValueError, match="eight"):
        gateway.run(
            project.id,
            LOCAL_USER_ID,
            "too-many-images",
            Stage.EVIDENCE,
            Prompt(version="test-repair-images", system="Return fixed synthetic output"),
            {},
            CheckOutput,
            images=(*images, images[0]),
        )
