"""Preview HTTP validation and ownership without PostgreSQL or object storage."""

from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from menumotion_api import previews
from menumotion_api.jobs import queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import ProjectNotFound, project_store
from menumotion_api.revision_rules import checked_document
from menumotion_pipeline.queue import JobConflict
from scripts.check_local_revisions import fixture_document

KEY = "sha256:" + "1" * 64


@pytest.mark.parametrize("action", ["get", "post", "download"])
@pytest.mark.parametrize("owned", [True, False])
def test_preview_routes_are_owner_scoped(
    action: str, owned: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id, artifact_id = uuid4(), uuid4()
    store, queue = MagicMock(), MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchall.return_value = []
    conn.execute.return_value.fetchone.return_value = {"exists": True}
    if not owned:
        store.lock_project.side_effect = ProjectNotFound("Project not found")
    document = checked_document(fixture_document(project_id))
    select = MagicMock(return_value=document)
    schedule = MagicMock()
    read = MagicMock(return_value=b"PNG private bytes")
    monkeypatch.setattr(previews, "selected_document", select)
    monkeypatch.setattr(previews, "request_scenes", schedule)
    monkeypatch.setattr(previews, "read_png", read)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: store
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Preview reviewer"
    )
    with TestClient(app, base_url="http://localhost") as client:
        url = f"/v1/projects/{project_id}/previews"
        if action == "download":
            response = client.get(url + f"/stills/{artifact_id}")
        elif action == "post":
            response = client.post(
                url, json={"draft_version": 0}, headers={"X-MenuMotion-Local-Request": "1"}
            )
        else:
            response = client.get(url)
    assert response.status_code == (200 if owned else 404), response.text
    assert response.headers["cache-control"] == "no-store"
    store.lock_project.assert_called_once_with(conn, project_id, LOCAL_USER_ID)
    if not owned:
        select.assert_not_called()
        schedule.assert_not_called()
        read.assert_not_called()
        conn.execute.assert_not_called()
    elif action == "download":
        assert response.content == b"PNG private bytes"
        assert response.headers["content-type"] == "image/png"
    else:
        assert response.json()["previews"][0]["status"] == "missing"
        assert response.json()["timeline"]["duration_s"] > 0
        if action == "post":
            schedule.assert_called_once_with(conn, store, queue, project_id, document)
        else:
            schedule.assert_not_called()


def test_preview_request_validation_and_foreign_artifact(monkeypatch: pytest.MonkeyPatch) -> None:
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = None
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: store
    app.dependency_overrides[queue_store] = lambda: MagicMock()
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Preview reviewer"
    )
    with TestClient(app, base_url="http://localhost") as client:
        url = f"/v1/projects/{uuid4()}/previews"
        headers = {"X-MenuMotion-Local-Request": "1"}
        for invalid in (
            {"revision": 0},
            {"draft_version": -1},
            {"revision": True},
            {"draft_version": "1"},
            {"evidence_label": "recorded_data"},
        ):
            assert client.post(url, json=invalid, headers=headers).status_code == 422
        assert (
            client.post(url, json={}, headers={"Origin": "https://foreign.example"}).status_code
            == 403
        )
        assert (
            client.post(url, json={"revision": 1, "draft_version": 0}, headers=headers).status_code
            == 422
        )
        assert client.get(url + "/stills/invalid").status_code == 422
        assert client.get(url + f"/stills/{uuid4()}").status_code == 404
        assert client.get(url + "?revision=0").status_code == 422
    store.store.get_object.assert_not_called()


def test_stale_draft_prevents_preview_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(previews, "revision", lambda *args: {})
    monkeypatch.setattr(previews, "draft", lambda *args: {"version": 4, "stale": False})
    with pytest.raises(HTTPException) as error:
        previews.selected_document(MagicMock(), uuid4(), previews.PreviewRequest(draft_version=3))
    assert error.value.status_code == 409


def test_schedule_dedupes_scene_hash_and_does_not_call_renderer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = uuid4()
    document = checked_document(fixture_document(project_id))
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [
        {"scene_id": scene.id, "content_hash": scene.content_hash, "status": "rendered"}
        for scene in document.storyboard.scenes
    ]
    enqueue = MagicMock()
    monkeypatch.setattr(previews, "enqueue_render", enqueue)
    previews.request_scenes(conn, MagicMock(), MagicMock(), project_id, document)
    enqueue.assert_not_called()


def test_list_never_returns_an_old_hash_artifact() -> None:
    project_id = uuid4()
    document = checked_document(fixture_document(project_id))
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [
        {
            "scene_id": document.storyboard.scenes[0].id,
            "content_hash": "sha256:" + "a" * 64,
            "artifact_id": uuid4(),
            "status": "rendered",
        }
    ]
    result: dict[str, Any] = previews.listing(conn, project_id, document)
    assert result["previews"][0]["artifact_url"] is None
    assert result["previews"][0]["status"] == "missing"


def test_pending_preview_requeues_after_revision_fence(monkeypatch: pytest.MonkeyPatch) -> None:
    project_id, old_job, new_job = uuid4(), uuid4(), uuid4()
    document = checked_document(fixture_document(project_id))
    scene = document.storyboard.scenes[0]
    conn, queue = MagicMock(), MagicMock()
    conn.execute.return_value.fetchall.return_value = [
        {
            "scene_id": scene.id,
            "content_hash": scene.content_hash,
            "status": "queued",
            "job_id": old_job,
        }
    ]
    conn.execute.return_value.fetchone.return_value = {"revision": 1, "status": "cancelled"}
    queue.project.return_value = {"job_revision": 2}
    enqueue = MagicMock(return_value={"cache_hit": False, "job_id": new_job})
    monkeypatch.setattr(previews, "enqueue_render", enqueue)
    monkeypatch.setattr(previews, "bind_visual_inputs", lambda *args: scene)
    monkeypatch.setattr(previews, "still_chunk", lambda *args: (MagicMock(), {"index": 0}))
    monkeypatch.setattr(previews, "preview_identity", lambda chunk, scene: KEY)
    previews.request_scenes(conn, MagicMock(), queue, project_id, document)
    enqueue.assert_called_once()
    assert enqueue.call_args.kwargs["scene_content_hash"] == scene.content_hash
    assert any("DELETE FROM scene_previews" in call.args[0] for call in conn.execute.call_args_list)


def test_one_rejected_scene_input_does_not_block_other_scenes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = uuid4()
    base = checked_document(fixture_document(project_id))
    first = base.storyboard.scenes[0]
    second = first.model_copy(update={"id": "s_second", "content_hash": "sha256:" + "f" * 64})
    scenes = [first, second]
    document = MagicMock()
    document.storyboard.scenes = scenes
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = []
    calls: list[str] = []

    def enqueue(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs["scene_content_hash"])
        if len(calls) == 1:
            raise JobConflict("Render input is missing, oversized or has an unsupported format")
        return {"cache_hit": False, "job_id": uuid4()}

    monkeypatch.setattr(previews, "enqueue_render", enqueue)
    monkeypatch.setattr(previews, "bind_visual_inputs", lambda *args: args[3])
    monkeypatch.setattr(previews, "still_chunk", lambda *args: (MagicMock(), {"index": 0}))
    monkeypatch.setattr(previews, "preview_identity", lambda chunk, scene: KEY)
    previews.request_scenes(conn, MagicMock(), MagicMock(), project_id, document)
    assert calls == [scene.content_hash for scene in scenes]
    statements = [call.args[0] for call in conn.execute.call_args_list]
    assert sum("INSERT" in sql and "'unsupported'" in sql for sql in statements) == 1
    assert sum("'queued'" in sql for sql in statements) == len(scenes) - 1


def test_unsupported_previews_are_re_evaluated_on_each_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = uuid4()
    document = checked_document(fixture_document(project_id))
    scene = document.storyboard.scenes[0]
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [
        {"scene_id": scene.id, "content_hash": scene.content_hash, "status": "unsupported"}
    ]
    enqueue = MagicMock(return_value={"cache_hit": False, "job_id": uuid4()})
    monkeypatch.setattr(previews, "enqueue_render", enqueue)
    monkeypatch.setattr(previews, "bind_visual_inputs", lambda *args: scene)
    monkeypatch.setattr(previews, "still_chunk", lambda *args: (MagicMock(), {"index": 0}))
    monkeypatch.setattr(previews, "preview_identity", lambda chunk, scene: KEY)
    previews.request_scenes(conn, MagicMock(), MagicMock(), project_id, document)
    enqueue.assert_called_once()
    statements = [call.args[0] for call in conn.execute.call_args_list]
    assert any("status='unsupported'" in sql and "DELETE" in sql for sql in statements)


def schedule_with(
    monkeypatch: pytest.MonkeyPatch, row: dict[str, Any], job: dict[str, Any] | None
) -> MagicMock:
    project_id = uuid4()
    document = checked_document(fixture_document(project_id))
    scene = document.storyboard.scenes[0]
    conn, queue = MagicMock(), MagicMock()
    conn.execute.return_value.fetchall.return_value = [
        {"scene_id": scene.id, "content_hash": scene.content_hash, "job_id": uuid4(), **row}
    ]
    conn.execute.return_value.fetchone.return_value = job
    queue.project.return_value = {"job_revision": 2}
    enqueue = MagicMock(return_value={"cache_hit": False, "job_id": uuid4()})
    monkeypatch.setattr(previews, "enqueue_render", enqueue)
    monkeypatch.setattr(previews, "bind_visual_inputs", lambda *args: scene)
    monkeypatch.setattr(previews, "still_chunk", lambda *args: (MagicMock(), {"index": 0}))
    monkeypatch.setattr(previews, "preview_identity", lambda chunk, scene: KEY)
    previews.request_scenes(conn, MagicMock(), queue, project_id, document)
    return enqueue


def test_rendered_still_with_current_render_key_is_reused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueue = schedule_with(monkeypatch, {"status": "rendered", "render_key": KEY}, None)
    enqueue.assert_not_called()


@pytest.mark.parametrize("render_key", [None, "sha256:" + "2" * 64])
def test_still_from_an_older_adapter_version_is_re_rendered(
    monkeypatch: pytest.MonkeyPatch, render_key: str | None
) -> None:
    enqueue = schedule_with(monkeypatch, {"status": "rendered", "render_key": render_key}, None)
    enqueue.assert_called_once()
    assert enqueue.call_args.kwargs["retry"] is False


@pytest.mark.parametrize("status", ["failed", "cancelled", "timed_out"])
def test_failed_preview_job_is_retried_with_a_fresh_key(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    job = {"revision": 2, "status": status}
    enqueue = schedule_with(monkeypatch, {"status": "queued", "render_key": KEY}, job)
    enqueue.assert_called_once()
    assert enqueue.call_args.kwargs["retry"] is True


def test_in_progress_preview_job_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    job = {"revision": 2, "status": "queued"}
    enqueue = schedule_with(monkeypatch, {"status": "queued", "render_key": KEY}, job)
    enqueue.assert_not_called()
