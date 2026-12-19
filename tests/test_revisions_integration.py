"""Real transaction races, draft history, revision ancestry and owned HTTP boundaries."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from typing import Any, cast
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore, project_store
from menumotion_api.revision_rules import checked_document
from menumotion_api.revisions import (
    DraftPatch,
    Preconditions,
    RestoreRequest,
    mutate,
    read_draft,
    read_revision,
)
from menumotion_pipeline.queue import JobConflict, Queue
from scripts.check_local_revisions import seed_review_fixture

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic revision reviewer")


def setup(core: ProjectStore) -> tuple[UUID, dict[str, Any]]:
    project = core.create("Synthetic revisions", is_fixture=True)
    seed_review_fixture(core, project.id)
    return project.id, read_draft(project.id, PROFILE, core)


def test_figure_proposals_refresh_on_autosave_and_freeze_in_production(
    core: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    import menumotion_api.production as production
    from menumotion_api.revisions import append_revision
    from test_figure_workflow import FIGURE, figure_document

    project = core.create("Synthetic figure proposal freeze", is_fixture=True)
    legacy = figure_document("original", "observation", image=True)
    assessments = legacy["storyboard"].pop("figure_workflow")["assessments"]
    monkeypatch.setattr(
        "menumotion_api.planner.service.read_plan",
        lambda *_: {"document": {"visual_analysis": {"figures": assessments}}},
    )
    with core.connection() as conn:
        for status in ("ingesting", "planning", "storyboard_review"):
            conn.execute("UPDATE projects SET status=%s WHERE id=%s", (status, project.id))
        append_revision(conn, project.id, legacy, None)
    first = read_draft(project.id, PROFILE, core)
    enabled = mutate(
        project.id,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=1,
            expected_version=first["version"],
            patch={"storyboard": {"figure_workflow": {"choices": {FIGURE: "original"}}}},
        ),
        "patch",
    )
    assert enabled["document"]["storyboard"]["figure_workflow"]["assessments"] == assessments
    changed = mutate(
        project.id,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=1,
            expected_version=enabled["version"],
            patch={"storyboard": {"figure_workflow": {"choices": {FIGURE: "animate_original"}}}},
        ),
        "patch",
    )
    workflow = changed["document"]["storyboard"]["figure_workflow"]
    assert workflow["proposals"][0]["readiness"] == "treatment_mismatch"
    monkeypatch.setattr(production, "read_plan", lambda *_: {"document": {"project_issues": []}})
    # Visual treatment is advisory. The missing synthetic image remains a hard
    # input error when approval reaches actual render preparation.
    with pytest.raises(JobConflict, match="Evidence input artifact is unavailable"):
        production.approve(
            project.id,
            production.Approval(
                base_revision=1, expected_version=changed["version"], narration_mode="silent"
            ),
            PROFILE,
            core,
            Queue(core.settings.database_url),
        )
    scenes = deepcopy(changed["document"]["storyboard"]["scenes"])
    scenes[0]["visual"]["params"]["motion"] = "guided"
    ready = mutate(
        project.id,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=1,
            expected_version=changed["version"],
            patch={"storyboard": {"scenes": scenes}},
        ),
        "patch",
    )
    assert (
        ready["document"]["storyboard"]["figure_workflow"]["proposals"][0]["readiness"]
        == "ready_for_review"
    )
    # This check covers transaction/freeze semantics; renderer execution is tested separately.
    monkeypatch.setattr(
        production, "graph_estimate", lambda *_args, **_kwargs: {"graph": {}, "priced_microusd": 0}
    )
    monkeypatch.setattr(production, "queue_render_window", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(production, "advance_production", lambda *_args: None)
    result = production.approve(
        project.id,
        production.Approval(
            base_revision=1, expected_version=ready["version"], narration_mode="silent"
        ),
        PROFILE,
        core,
        Queue(core.settings.database_url),
    )
    with core.connection() as conn:
        snapshot = conn.execute(
            "SELECT document FROM production_snapshots WHERE project_id=%s AND run_id=%s",
            (project.id, UUID(result["run_id"])),
        ).fetchone()
    assert snapshot is not None
    frozen = cast(dict[str, Any], snapshot["document"])
    checked_document(frozen)
    assert (
        frozen["storyboard"]["figure_workflow"]
        == ready["document"]["storyboard"]["figure_workflow"]
    )
    assert frozen["evidence"] == first["document"]["evidence"]


def patch(document: dict[str, Any], title: str) -> DraftPatch:
    scenes = deepcopy(document["document"]["storyboard"]["scenes"])
    scenes[0]["title"] = title
    return DraftPatch(
        base_revision=document["base_revision"],
        expected_version=document["version"],
        patch={"storyboard": {"scenes": scenes}},
    )


def test_simultaneous_autosaves_have_one_winner_with_reconcilable_diff(core: ProjectStore) -> None:
    project, draft = setup(core)
    barrier = threading.Barrier(2)

    def save(title: str) -> dict[str, Any] | HTTPException:
        body = patch(draft, title)
        barrier.wait(timeout=5)
        try:
            return mutate(project, LOCAL_USER_ID, core, uuid4().hex, body, "patch")
        except HTTPException as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(save, ["First writer", "Second writer"]))
    winners = [result for result in results if isinstance(result, dict)]
    failures = [result for result in results if isinstance(result, HTTPException)]
    assert len(winners) == len(failures) == 1
    failure = failures[0]
    detail: Any = failure.detail
    assert failure.status_code == 409 and detail["current"]["version"] == 1
    assert any(
        change["path"] == "/storyboard/scenes/0/title" for change in detail["diff"]["changes"]
    )
    assert read_draft(project, PROFILE, core)["document"] == winners[0]["document"]
    with core.connection() as conn:
        assert conn.execute(
            "SELECT version FROM project_draft_versions WHERE project_id=%s", (project,)
        ).fetchall() == [{"version": 1}]
    assert core.get(project).job_revision == 1  # Autosave does not fence the frozen revision.


def test_lost_ack_replay_and_key_conflict_do_not_add_versions(core: ProjectStore) -> None:
    project, draft = setup(core)
    body = patch(draft, "Saved once")
    first = mutate(project, LOCAL_USER_ID, core, "synthetic-replay", body, "patch")
    second = mutate(project, LOCAL_USER_ID, core, "synthetic-replay", body, "patch")
    assert first == second and first["version"] == 1
    with pytest.raises(ProjectConflict, match="different revision work"):
        mutate(project, LOCAL_USER_ID, core, "synthetic-replay", patch(draft, "Different"), "patch")
    assert read_draft(project, PROFILE, core)["version"] == 1


def test_freeze_restore_hashes_scene_parents_and_worker_fence(core: ProjectStore) -> None:
    project, draft = setup(core)
    queue = Queue(core.settings.database_url)
    with queue.connection() as conn:
        queue.enqueue(conn, project, key="frozen-revision-probe", spec={"text": "old revision"})
    job = queue.lease(queue.session("cpu", project))
    assert job is not None
    original = read_revision(project, 1, PROFILE, core)
    saved = mutate(
        project, LOCAL_USER_ID, core, "synthetic-autosave", patch(draft, "Edited"), "patch"
    )
    frozen = mutate(
        project,
        LOCAL_USER_ID,
        core,
        "synthetic-freeze",
        Preconditions(base_revision=1, expected_version=1),
        "freeze",
    )
    assert frozen["revision"] == 2 and frozen["draft_version"] == 2
    with queue.connection() as conn, pytest.raises(JobConflict):
        queue.locked_attempt(conn, job["id"], job["token"])
    restored = mutate(
        project,
        LOCAL_USER_ID,
        core,
        "synthetic-restore",
        RestoreRequest(base_revision=2, expected_version=2),
        "restore",
        1,
    )
    assert restored["revision"] == 3 and core.get(project).job_revision == 3
    final = read_revision(project, 3, PROFILE, core)
    checked_document(final["document"])
    assert final["parent_revision"] == 2 and final["restored_from_revision"] == 1
    assert final["document"]["storyboard"] == original["document"]["storyboard"]
    assert read_revision(project, 1, PROFILE, core) == original
    assert read_draft(project, PROFILE, core)["version"] == 3
    assert not read_draft(project, PROFILE, core)["dirty"]
    scene_id = saved["document"]["storyboard"]["scenes"][0]["id"]
    with core.connection() as conn:
        rows = conn.execute(
            "SELECT revision,parent_revision FROM scene_revisions "
            "WHERE project_id=%s AND scene_id=%s ORDER BY revision",
            (project, scene_id),
        ).fetchall()
        assert rows == [
            {"revision": 1, "parent_revision": None},
            {"revision": 2, "parent_revision": 1},
            {"revision": 3, "parent_revision": 2},
        ]


def test_dirty_restore_requires_explicit_discard_and_stale_restore_cannot_overwrite(
    core: ProjectStore,
) -> None:
    project, draft = setup(core)
    mutate(
        project, LOCAL_USER_ID, core, "synthetic-autosave", patch(draft, "Unfrozen edits"), "patch"
    )
    with pytest.raises(HTTPException) as conflict:
        mutate(
            project,
            LOCAL_USER_ID,
            core,
            "synthetic-restore",
            RestoreRequest(base_revision=1, expected_version=1),
            "restore",
            1,
        )
    assert conflict.value.status_code == 409
    with pytest.raises(HTTPException):
        mutate(
            project,
            LOCAL_USER_ID,
            core,
            "synthetic-stale-restore",
            RestoreRequest(base_revision=1, expected_version=0, discard_draft=True),
            "restore",
            1,
        )
    restored = mutate(
        project,
        LOCAL_USER_ID,
        core,
        "synthetic-restore",
        RestoreRequest(base_revision=1, expected_version=1, discard_draft=True),
        "restore",
        1,
    )
    assert restored["revision"] == 2 and not read_draft(project, PROFILE, core)["dirty"]


def test_noop_and_late_retry_do_not_duplicate_frozen_revisions(core: ProjectStore) -> None:
    project, draft = setup(core)
    noop = mutate(
        project,
        LOCAL_USER_ID,
        core,
        "synthetic-noop",
        Preconditions(base_revision=1, expected_version=0),
        "freeze",
    )
    assert not noop["created"] and noop["revision"] == 1
    first_body = patch(draft, "First")
    first = mutate(project, LOCAL_USER_ID, core, "synthetic-first", first_body, "patch")
    mutate(project, LOCAL_USER_ID, core, "synthetic-second", patch(first, "Second"), "patch")
    assert mutate(project, LOCAL_USER_ID, core, "synthetic-first", first_body, "patch") == first
    assert read_draft(project, PROFILE, core)["version"] == 2
    with pytest.raises(HTTPException) as conflict:
        mutate(
            project,
            LOCAL_USER_ID,
            core,
            "synthetic-stale-version-one",
            patch(first, "Third"),
            "patch",
        )
    detail: Any = conflict.value.detail
    change = next(c for c in detail["diff"]["changes"] if c["path"] == "/storyboard/scenes/0/title")
    assert change["before"] == "First" and change["after"] == "Second"


def test_revision_api_cannot_create_an_initial_plan_or_edit_outside_review(
    core: ProjectStore,
) -> None:
    created = core.create("Synthetic unplanned project", is_fixture=True)
    with pytest.raises(ProjectConflict, match="storyboard review"):
        mutate(
            created.id,
            LOCAL_USER_ID,
            core,
            "synthetic-no-initial-plan",
            Preconditions(base_revision=1, expected_version=0),
            "freeze",
        )
    with pytest.raises(ProjectNotFound):
        read_draft(created.id, PROFILE, core)
    project, draft = setup(core)
    with core.connection() as conn:
        conn.execute("UPDATE projects SET status='generating' WHERE id=%s", (project,))
    with pytest.raises(ProjectConflict, match="storyboard review"):
        mutate(
            project,
            LOCAL_USER_ID,
            core,
            "synthetic-generating-edit",
            patch(draft, "Disallowed"),
            "patch",
        )


def test_boolean_to_number_parameter_edit_is_not_a_noop(core: ProjectStore) -> None:
    project, draft = setup(core)
    scenes = deepcopy(draft["document"]["storyboard"]["scenes"])
    scenes[0]["visual"]["params"]["test_flag"] = True
    first = mutate(
        project,
        LOCAL_USER_ID,
        core,
        "synthetic-bool-param",
        DraftPatch(base_revision=1, expected_version=0, patch={"storyboard": {"scenes": scenes}}),
        "patch",
    )
    scenes[0]["visual"]["params"]["test_flag"] = 1
    second = mutate(
        project,
        LOCAL_USER_ID,
        core,
        "synthetic-numeric-param",
        DraftPatch(base_revision=1, expected_version=1, patch={"storyboard": {"scenes": scenes}}),
        "patch",
    )
    assert first["version"] == 1 and second["version"] == 2
    assert first["document"]["content_hash"] != second["document"]["content_hash"]


@pytest.mark.parametrize("claim", ["publication", "recorded_measurement"])
def test_synthetic_classification_cannot_be_removed(core: ProjectStore, claim: str) -> None:
    project, draft = setup(core)
    changes: dict[str, Any] = {"page": {"status": "peer_reviewed"}}
    if claim == "recorded_measurement":
        scenes = deepcopy(draft["document"]["storyboard"]["scenes"])
        scenes[0]["evidence_label"] = "recorded_data"
        changes = {"storyboard": {"scenes": scenes}}
    with pytest.raises(HTTPException) as rejected:
        mutate(
            project,
            LOCAL_USER_ID,
            core,
            "synthetic-classification-change",
            DraftPatch(base_revision=1, expected_version=0, patch=changes),
            "patch",
        )
    assert rejected.value.status_code == 422
    assert read_draft(project, PROFILE, core)["version"] == 0


def test_histories_are_immutable_and_project_scoped(core: ProjectStore) -> None:
    project, draft = setup(core)
    other, _ = setup(core)
    mutate(project, LOCAL_USER_ID, core, "synthetic-autosave", patch(draft, "Edited"), "patch")
    with pytest.raises(ProjectNotFound):
        read_draft(project, LocalProfile(user_id=uuid4(), reviewer_name="Other"), core)
    with pytest.raises(ProjectNotFound):
        read_revision(other, 2, PROFILE, core)
    with core.connection() as conn:
        for table in (
            "project_revisions",
            "scene_revisions",
            "project_draft_versions",
            "revision_requests",
        ):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                field = "result" if table == "revision_requests" else "document"
                # Names above are fixed test constants, never request input.
                conn.execute(f"UPDATE {table} SET {field}='{{}}' WHERE project_id=%s", (project,))


def test_http_preconditions_ownership_and_cross_origin_boundary(core: ProjectStore) -> None:
    project, draft = setup(core)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[current_local_profile] = lambda: PROFILE
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        root = f"/v1/projects/{project}"
        body = patch(draft, "HTTP edit").model_dump(mode="json")
        headers = {"X-MenuMotion-Local-Request": "1", "Idempotency-Key": "synthetic-http"}
        assert client.patch(root + "/draft", json=body).status_code == 403
        assert (
            client.patch(
                root + "/draft", json=body, headers={**headers, "Origin": "https://foreign.invalid"}
            ).status_code
            == 403
        )
        assert (
            client.patch(
                root + "/draft", json={"patch": body["patch"]}, headers=headers
            ).status_code
            == 422
        )
        result = client.patch(root + "/draft", json=body, headers=headers)
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        assert (
            client.patch(
                root + "/draft",
                json=body,
                headers={**headers, "Idempotency-Key": "synthetic-stale"},
            ).status_code
            == 409
        )
        frozen = client.post(
            root + "/revisions",
            json={"base_revision": 1, "expected_version": 1},
            headers={**headers, "Idempotency-Key": "synthetic-freeze"},
        )
        assert frozen.status_code == 201
        assert client.get(root + "/revisions").json()[0]["revision"] == 2
        assert (
            client.get(root + "/revision-comparisons?from_revision=1&to_revision=2").status_code
            == 200
        )
