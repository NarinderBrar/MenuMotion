"""Owned alternative selection and stored draft/preview consistency; no model calls."""

import os
from copy import deepcopy
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from menumotion_api import previews
from menumotion_api.planner.generated_video import locked_facts
from menumotion_api.production import graph_estimate
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectNotFound, ProjectStore
from menumotion_api.revision_rules import checked_document
from menumotion_api.revisions import DraftPatch, mutate, read_draft
from menumotion_api.scene_outcome import scene_outcome
from menumotion_api.scene_versions import AlternativeSelection, accept_alternative
from menumotion_pipeline.queue import JobConflict
from scripts.check_local_revisions import seed_review_fixture
from test_generated_video import payload
from test_scene_outcome import failed

from menumotion_specs.models import EvidencePack, SceneSpec

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic outcome reviewer")


def setup(core: ProjectStore) -> tuple[UUID, dict[str, Any]]:
    project = core.create("Synthetic explicit visual choice", is_fixture=True)
    seed_review_fixture(core, project.id)
    current = read_draft(project.id, PROFILE, core)
    current = mutate(
        project.id,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=1,
            expected_version=current["version"],
            patch={"storyboard": {"production_style": "detailed", "scenes": [failed()]}},
        ),
        "patch",
    )
    return project.id, current


def choice(current: dict[str, Any], *, template: bool = False) -> AlternativeSelection:
    return AlternativeSelection(
        base_revision=current["base_revision"],
        expected_version=current["version"],
        use_template=template,
    )


def test_author_can_choose_retained_fallback_without_losing_failure_history(
    core: ProjectStore,
) -> None:
    project, current = setup(core)
    scene = current["document"]["storyboard"]["scenes"][0]
    with core.connection() as conn:
        with pytest.raises(JobConflict, match="fallback"):
            graph_estimate(conn, core, project, checked_document(current["document"]))
        pending = previews.listing(conn, project, checked_document(current["document"]))
        assert pending["previews"][0]["outcome"]["render_blocked"]
    accepted = accept_alternative(project, scene["id"], choice(current), PROFILE, core)
    selected = accepted["document"]["storyboard"]["scenes"][0]
    assert selected["visual"] == scene["visual"]
    assert selected["generation"] == scene["generation"]
    assert selected["direction"] == scene["direction"]
    assert selected["narration"] == scene["narration"]
    assert scene_outcome(selected, detailed=True)["status"] == "alternative"
    with core.connection() as conn:
        result = graph_estimate(conn, core, project, checked_document(accepted["document"]))
        chunk = result["graph"][scene["id"]]["chunks"][0]
        assert chunk["spec"]["adapter"] == "manim"
        listing = previews.listing(conn, project, checked_document(accepted["document"]))
        assert listing["previews"][0]["outcome"]["alternative_selected"]
    original = read_draft(project, PROFILE, core)
    scenes = deepcopy(original["document"]["storyboard"]["scenes"])
    scenes[0]["narration"]["text"] = "Changed narration."
    changed = mutate(
        project,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=1,
            expected_version=original["version"],
            patch={"storyboard": {"scenes": scenes}},
        ),
        "patch",
    )
    assert scene_outcome(changed["document"]["storyboard"]["scenes"][0], detailed=True)[
        "render_blocked"
    ]
    assert current["document"]["storyboard"]["scenes"][0] == scene


def test_selection_rejects_foreign_owner_stale_draft_and_missing_visual(core: ProjectStore) -> None:
    project, current = setup(core)
    scene = current["document"]["storyboard"]["scenes"][0]
    foreign = LocalProfile(user_id=uuid4(), reviewer_name="Other owner")
    with pytest.raises(ProjectNotFound):
        accept_alternative(project, scene["id"], choice(current), foreign, core)
    stale = choice(current).model_copy(update={"expected_version": current["version"] - 1})
    with pytest.raises(HTTPException) as error:
        accept_alternative(project, scene["id"], stale, PROFILE, core)
    assert error.value.status_code == 409
    scenes = deepcopy(current["document"]["storyboard"]["scenes"])
    scenes[0].update(
        visual=None,
        unresolved=[{"code": "scene_not_generated", "severity": "error", "message": "No visual"}],
    )
    missing = mutate(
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
    with pytest.raises(HTTPException, match="409"):
        accept_alternative(project, scene["id"], choice(missing), PROFILE, core)


def test_alternative_selection_cannot_approve_invalid_generated_code(core: ProjectStore) -> None:
    project, current = setup(core)
    scenes = deepcopy(current["document"]["storyboard"]["scenes"])
    bad = payload("import os")
    bad = bad.model_copy(
        update={
            "facts": locked_facts(
                SceneSpec.model_validate(scenes[0]),
                EvidencePack.model_validate(current["document"]["evidence"]),
            )
        }
    )
    scenes[0]["visual"] = {
        "adapter": "manim_code",
        "template": "generated_manim@1",
        "params": bad.model_dump(mode="json"),
    }
    invalid = mutate(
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
    with pytest.raises(HTTPException) as error:
        accept_alternative(project, scenes[0]["id"], choice(invalid), PROFILE, core)
    assert error.value.status_code == 409
    assert read_draft(project, PROFILE, core) == invalid
    selected = accept_alternative(
        project, scenes[0]["id"], choice(invalid, template=True), PROFILE, core
    )
    after = selected["document"]["storyboard"]["scenes"][0]
    assert after["visual"]["template"] == "title_card@1"
    assert after["generation"] == invalid["document"]["storyboard"]["scenes"][0]["generation"]
