"""Public project API accepts metadata, never caller-selected ownership or workflow state."""

from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import (
    Project,
    ProjectConflict,
    ProjectError,
    ProjectNotFound,
    ProjectStatus,
    ProjectStore,
    project_store,
)


@pytest.fixture
def api() -> Iterator[tuple[TestClient, MagicMock, Project]]:
    app = create_app(lambda: None)
    store = create_autospec(ProjectStore, instance=True)
    project = Project(
        id=uuid4(),
        owner_id=LOCAL_USER_ID,
        title="Synthetic project",
        status=ProjectStatus.CREATED,
        is_fixture=False,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    store.create.return_value = project
    store.get.return_value = project
    store.list_projects.return_value = [project]
    app.dependency_overrides[project_store] = lambda: store
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Local reviewer"
    )
    with TestClient(app, base_url="http://localhost:8000") as client:
        yield client, store, project


def test_create_project_uses_server_identity(api: tuple[TestClient, MagicMock, Project]) -> None:
    client, store, project = api
    response = client.post(
        "/v1/projects",
        json={"title": "  Synthetic project  "},
        headers={"X-MenuMotion-Local-Request": "1", "X-Owner-ID": str(uuid4())},
    )
    assert response.status_code == 201
    assert response.json()["owner_id"] == str(LOCAL_USER_ID)
    assert response.json()["status"] == "created"
    store.create.assert_called_once_with(project.title, LOCAL_USER_ID)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"title": ""},
        {"title": "   "},
        {"title": "x" * 201},
        {"title": "test", "owner_id": str(uuid4())},
        {"title": "test", "status": "final_review"},
        {"title": "test", "is_fixture": False},
    ],
)
def test_invalid_or_privileged_create_fields_are_rejected(
    api: tuple[TestClient, MagicMock, Project], payload: object
) -> None:
    client, store, _project = api
    assert (
        client.post(
            "/v1/projects", json=payload, headers={"X-MenuMotion-Local-Request": "1"}
        ).status_code
        == 422
    )
    store.create.assert_not_called()


def test_foreign_project_creation_is_refused(api: tuple[TestClient, MagicMock, Project]) -> None:
    client, store, _project = api
    response = client.post(
        "/v1/projects",
        json={"title": "test"},
        headers={"X-MenuMotion-Local-Request": "1", "Origin": "http://foreign.example"},
    )
    assert response.status_code == 403
    store.create.assert_not_called()


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1"])
def test_project_pagination_is_bounded(
    api: tuple[TestClient, MagicMock, Project], query: str
) -> None:
    client, store, _project = api
    assert client.get("/v1/projects?" + query).status_code == 422
    store.list_projects.assert_not_called()


@pytest.mark.parametrize(
    "failure, code",
    [
        (ProjectNotFound("Project not found"), 404),
        (ProjectConflict("Project is being deleted"), 409),
        (ProjectError("Project storage is unavailable; retry the request"), 503),
    ],
)
def test_project_errors_have_consistent_responses(
    api: tuple[TestClient, MagicMock, Project], failure: ProjectError, code: int
) -> None:
    client, store, project = api
    store.get.side_effect = failure
    response = client.get(f"/v1/projects/{project.id}")
    assert response.status_code == code
    assert response.json() == {"detail": str(failure)}
    assert response.headers["cache-control"] == "no-store"


def test_no_public_workflow_or_publication_shortcut(
    api: tuple[TestClient, MagicMock, Project],
) -> None:
    client, _store, project = api
    for path in (f"/v1/projects/{project.id}/status", f"/v1/projects/{project.id}/publications"):
        assert (
            client.post(
                path, headers={"X-MenuMotion-Local-Request": "1"}, json={"status": "live"}
            ).status_code
            == 404
        )
