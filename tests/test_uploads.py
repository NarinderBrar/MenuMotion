"""Reject unsafe metadata and ambiguous retry keys before touching storage."""

from unittest.mock import create_autospec
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import ProjectStore, project_store
from menumotion_api.uploads import UploadRequest, request_key
from pydantic import ValidationError


@pytest.mark.parametrize(
    "filename",
    [
        "../paper.pdf",
        "folder/paper.pdf",
        "folder\\paper.pdf",
        "bad\n.txt",
        "paper.exe",
        " paper.pdf",
        "paper.pdf ",
        "\u202epaper.pdf",
    ],
)
def test_unsafe_names_are_rejected(filename: str) -> None:
    with pytest.raises(ValidationError):
        UploadRequest(filename=filename, sha256="sha256:" + "0" * 64, size_bytes=1)


@pytest.mark.parametrize(
    "change",
    [
        {"size_bytes": 0},
        {"size_bytes": True},
        {"size_bytes": 1.2},
        {"size_bytes": 262144001},
        {"filename": "data.csv", "size_bytes": 52428801},
        {"sha256": "0" * 64},
        {"preferences": {"duration_seconds": 1000}},
        {"preferences": {"audience": "invented"}},
        {"owner_id": str(uuid4())},
    ],
)
def test_invalid_upload_fields_are_rejected(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        UploadRequest.model_validate(
            {"filename": "synthetic.txt", "sha256": "sha256:" + "0" * 64, "size_bytes": 1, **change}
        )


@pytest.mark.parametrize(
    "values",
    [None, [], ["short"], ["x" * 129], ["valid-key-1", "valid-key-1"], ["contains spaces"]],
)
def test_ambiguous_retry_keys_are_rejected_before_storage(values: list[str] | None) -> None:
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        request_key(values)
    assert error.value.status_code == 400


def test_http_upload_requires_retry_key_and_foreign_origin_is_blocked() -> None:
    app = create_app(lambda: None)
    store = create_autospec(ProjectStore, instance=True)
    app.dependency_overrides[project_store] = lambda: store
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Synthetic reviewer"
    )
    headers = {"X-MenuMotion-Local-Request": "1"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert (
            client.post(
                "/v1/synthetic-projects", json={"title": "Synthetic"}, headers=headers
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/v1/synthetic-projects",
                json={"title": "Synthetic"},
                headers={
                    **headers,
                    "Origin": "http://foreign.invalid",
                    "Idempotency-Key": "valid-key-1",
                },
            ).status_code
            == 403
        )
    store.connection.assert_not_called()
