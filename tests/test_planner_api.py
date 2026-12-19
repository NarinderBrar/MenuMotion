"""Owned latest-plan API contract, without a database or model calls."""

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import ProjectNotFound, project_store


@pytest.mark.parametrize("missing", [None, "plan", "owner"])
def test_latest_plan(missing: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "menumotion_api.planner.api.revision",
        lambda *_: {"document": {"storyboard": {"scenes": []}, "evidence": {"items": []}}},
    )
    store = MagicMock()
    project_id, run_id = uuid4(), uuid4()
    conn = store.connection.return_value.__enter__.return_value
    document = {
        "blocking": True,
        "issues": [],
        "project_issues": [],
        "key_topics": [],
        "simulation": {"supported": False, "missing_requirements": ["equations"]},
        "private_extra": "must not be returned",
    }
    conn.execute.return_value.fetchone.return_value = (
        None
        if missing == "plan"
        else {
            "id": run_id,
            "revision": 1,
            "created_at": datetime(2026, 1, 1, tzinfo=UTC),
            "document": document,
            "prompt_version": "test-v1",
            "catalog_digest": "digest",
        }
    )
    if missing == "owner":
        store.lock_project.side_effect = ProjectNotFound("Project not found")
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: store
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Reviewer"
    )
    with TestClient(app, base_url="http://localhost") as client:
        response = client.get(f"/v1/projects/{project_id}/plan")
    assert response.headers["cache-control"] == "no-store"
    store.lock_project.assert_called_once_with(conn, project_id, LOCAL_USER_ID)
    if missing:
        assert response.status_code == 404
        assert "detail" in response.json()
        if missing == "owner":
            conn.execute.assert_not_called()
    else:
        assert response.status_code == 200
        assert response.json() == {
            **{k: v for k, v in document.items() if k != "private_extra"},
            "plan_run_id": str(run_id),
            "revision": 1,
            "created_at": "2026-01-01T00:00:00Z",
            "approved": False,
            "production_style": "basic",
            "prompt_version": "test-v1",
            "catalog_digest": "digest",
            "outputs": {"video": True, "lab": True, "page": True},
            "narration": {"mode": "silent", "voice": "af_heart"},
            "animatic": {"fps": 5, "scenes": []},
            "figure_images": {},
            "figure_choices": {},
        }
        assert "ORDER BY created_at DESC" in conn.execute.call_args.args[0]
        assert "INSERT" not in conn.execute.call_args.args[0]


def test_plans_stored_before_the_shortlist_stage_still_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "menumotion_api.planner.api.revision",
        lambda *_: {"document": {"storyboard": {"scenes": []}, "evidence": {"items": []}}},
    )
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = {
        "id": uuid4(),
        "revision": 1,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "document": {
            "blocking": False,
            "issues": [],
            "project_issues": [],
            "simulation": {"supported": True, "missing_requirements": []},
        },
        "prompt_version": "combined-plan-v1",
        "catalog_digest": "digest",
    }
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: store
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Reviewer"
    )
    with TestClient(app, base_url="http://localhost") as client:
        response = client.get(f"/v1/projects/{uuid4()}/plan")
    assert response.status_code == 200 and response.json()["key_topics"] == []
