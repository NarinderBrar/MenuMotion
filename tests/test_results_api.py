"""HTTP result map, retry, privacy and local boundary contracts with stubs."""

from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import ProjectNotFound, project_store
from menumotion_api.results import api

from menumotion_specs.models import ArtifactRef


@pytest.mark.parametrize("method", ["get", "post", "download"])
@pytest.mark.parametrize("owned", [True, False])
def test_results_contract(method: str, owned: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = None
    if not owned:
        store.lock_project.side_effect = ProjectNotFound("Project not found")
    project, pack_id = uuid4(), uuid4()
    ref = ArtifactRef(name="result", sha256="sha256:" + "a" * 64)
    resolve = MagicMock(return_value={"data": ref})
    monkeypatch.setattr(api, "latest_pack", lambda *args: pack_id)
    monkeypatch.setattr(api, "resolve_in_connection", resolve)

    def read(*args: Any) -> bytes:
        store.lock_project(conn, project, LOCAL_USER_ID)
        return b"NPZ bytes"

    monkeypatch.setattr(api, "read_artifact", read)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: store
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Reviewer"
    )
    url = f"/v1/projects/{project}/results"
    with TestClient(app, base_url="http://localhost") as client:
        if method == "download":
            response = client.get(url + "/" + ref.sha256)
        elif method == "post":
            response = client.post(
                url, headers={"X-MenuMotion-Local-Request": "1", "Idempotency-Key": "results-key-1"}
            )
        else:
            response = client.get(url)
    assert response.headers["cache-control"] == "no-store"
    assert response.status_code == (200 if owned else 404)
    store.lock_project.assert_called_once_with(conn, project, LOCAL_USER_ID)
    if not owned:
        resolve.assert_not_called()
        conn.execute.assert_not_called()
    elif method == "download":
        assert response.content == b"NPZ bytes"
        assert response.headers["content-type"] == "application/x-npz"
    else:
        assert response.json() == {"results": {"data": {"name": "result", "sha256": ref.sha256}}}
        assert resolve.call_args.kwargs["build"] == (method == "post")
        if method == "get":
            conn.execute.assert_not_called()


def test_post_requires_headers_and_receipt_replays_without_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    payload = {"results": {"previous-dataset": {"name": "result", "sha256": "sha256:" + "a" * 64}}}
    conn.execute.return_value.fetchone.return_value = {"result": payload}
    resolve = MagicMock()
    monkeypatch.setattr(api, "resolve_in_connection", resolve)
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: store
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Reviewer"
    )
    with TestClient(app, base_url="http://localhost") as client:
        url = f"/v1/projects/{uuid4()}/results"
        assert client.post(url).status_code == 403
        assert client.post(url, headers={"X-MenuMotion-Local-Request": "1"}).status_code == 400
        assert (
            client.post(
                url, headers={"X-MenuMotion-Local-Request": "1", "Idempotency-Key": "x"}
            ).status_code
            == 400
        )
        response = client.post(
            url, headers={"X-MenuMotion-Local-Request": "1", "Idempotency-Key": "receipt-key"}
        )
        assert response.json() == payload
        assert response.headers["cache-control"] == "no-store"
        assert client.get(url + "/invalid").status_code == 422
    resolve.assert_not_called()
