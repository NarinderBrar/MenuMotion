"""Synthetic upload bytes travel through real private S3 and isolated PostgreSQL."""

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError as ResponseError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, ProfileStore, profile_store
from menumotion_api.projects import (
    ProjectConflict,
    ProjectError,
    ProjectNotFound,
    ProjectStore,
    project_store,
)
from menumotion_api.uploads import (
    UploadRequest,
    UploadTicket,
    cancel_upload,
    complete_upload,
    create_fixture,
    issue_upload,
)
from urllib3.exceptions import HTTPError

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
DATA = b"Synthetic upload, not a real manuscript.\n"


def body(content: bytes = DATA, filename: str = "synthetic.txt") -> UploadRequest:
    return UploadRequest(
        filename=filename,
        size_bytes=len(content),
        sha256="sha256:" + hashlib.sha256(content).hexdigest(),
    )


def ticket(core: ProjectStore) -> UploadTicket:
    project = core.create("Synthetic upload fixture", is_fixture=True)
    return issue_upload(core, project.id, LOCAL_USER_ID, body(), "file-key-1")


def put(ticket: UploadTicket, content: bytes = DATA) -> None:
    assert ticket.upload_url is not None
    with urlopen(Request(ticket.upload_url, data=content, method="PUT"), timeout=10) as response:
        assert response.status == 200


def test_interrupted_upload_retry_and_completion_are_idempotent(core: ProjectStore) -> None:
    first = ticket(core)
    # Metadata saved before research video preferences existed must still replay.
    with core.connection() as conn:
        conn.execute(
            "UPDATE uploads SET preferences=preferences-'research_video'-"
            "'awaiting_video_preferences' WHERE id=%s",
            (first.upload.id,),
        )
    with pytest.raises(ProjectConflict, match="incomplete"):
        complete_upload(core, first.upload.id, LOCAL_USER_ID)
    retry = issue_upload(core, first.upload.project_id, LOCAL_USER_ID, body(), "file-key-1")
    assert retry.upload.id == first.upload.id
    put(retry)
    verified = complete_upload(core, first.upload.id, LOCAL_USER_ID)
    assert verified.status == "complete" and verified.sha256 == body().sha256
    assert complete_upload(core, first.upload.id, LOCAL_USER_ID) == verified
    complete_ticket = issue_upload(
        core, first.upload.project_id, LOCAL_USER_ID, body(), "file-key-1"
    )
    assert complete_ticket.upload_url is None
    assert len(core.artifacts(first.upload.project_id, LOCAL_USER_ID)) == 1
    with core.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM uploads").fetchone() == {"n": 1}


@pytest.mark.parametrize("content", [b"Partial", b"X" * len(DATA)])
def test_bad_size_or_hash_remains_retryable(core: ProjectStore, content: bytes) -> None:
    issued = ticket(core)
    put(issued, content)
    with pytest.raises(ProjectConflict):
        complete_upload(core, issued.upload.id, LOCAL_USER_ID)
    assert core.artifacts(issued.upload.project_id, LOCAL_USER_ID) == []
    put(issued)
    assert complete_upload(core, issued.upload.id, LOCAL_USER_ID).status == "complete"


def test_completed_bytes_cannot_be_changed_using_old_put_url(core: ProjectStore) -> None:
    issued = ticket(core)
    put(issued)
    verified = complete_upload(core, issued.upload.id, LOCAL_USER_ID)
    put(issued, b"Overwritten staging after verification")
    again = complete_upload(core, issued.upload.id, LOCAL_USER_ID)
    assert again == verified
    artifact = core.artifacts(issued.upload.project_id, LOCAL_USER_ID)[0]
    response = core.store.get_object(core.settings.s3_bucket, artifact.object_key)
    try:
        assert response.read() == DATA
    finally:
        response.close()
        response.release_conn()
    with pytest.raises(ResponseError) as denied:
        urlopen(f"http://127.0.0.1:9000/{core.settings.s3_bucket}/{artifact.object_key}", timeout=5)
    assert denied.value.code in (401, 403)


def test_concurrent_create_and_upload_keys_do_not_duplicate(core: ProjectStore) -> None:
    def create(_: int) -> UUID:
        return create_fixture(
            core, LOCAL_USER_ID, "Synthetic concurrent project", "project-key-1"
        ).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(create, range(2)))
    assert ids[0] == ids[1]

    def issue(_: int) -> UUID:
        return issue_upload(core, ids[0], LOCAL_USER_ID, body(), "file-key-1").upload.id

    with ThreadPoolExecutor(max_workers=2) as pool:
        uploads = list(pool.map(issue, range(2)))
    assert uploads[0] == uploads[1]
    with pytest.raises(ProjectConflict):
        create_fixture(core, LOCAL_USER_ID, "Different title", "project-key-1")
    with pytest.raises(ProjectConflict):
        issue_upload(core, ids[0], LOCAL_USER_ID, body(filename="different.txt"), "file-key-1")


def test_completion_storage_failure_rolls_back_and_retries(
    core: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    issued = ticket(core)
    put(issued)
    original = core.store.put_object

    def failed(*args: object, **kwargs: object) -> None:
        original(*args, **kwargs)  # type: ignore[arg-type]
        raise HTTPError("Synthetic lost acknowledgement after storage write")

    monkeypatch.setattr(core.store, "put_object", failed)
    with pytest.raises(ProjectError):
        complete_upload(core, issued.upload.id, LOCAL_USER_ID)
    assert core.artifacts(issued.upload.project_id, LOCAL_USER_ID) == []
    monkeypatch.setattr(core.store, "put_object", original)
    assert complete_upload(core, issued.upload.id, LOCAL_USER_ID).status == "complete"


def test_only_owned_fixtures_accept_uploads(core: ProjectStore) -> None:
    ordinary = core.create("Synthetic test of ordinary project restriction")
    with pytest.raises(ProjectConflict):
        issue_upload(core, ordinary.id, LOCAL_USER_ID, body(), "file-key-1")
    issued = ticket(core)
    with pytest.raises(ProjectNotFound):
        complete_upload(core, issued.upload.id, uuid4())
    with pytest.raises(ProjectNotFound):
        complete_upload(core, uuid4(), LOCAL_USER_ID)


def test_cancel_blocks_retry_and_deletion_waits_for_capability(core: ProjectStore) -> None:
    issued = ticket(core)
    assert (
        cancel_upload(
            issued.upload.id,
            LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic reviewer"),
            core,
        ).status
        == "failed"
    )
    with pytest.raises(ProjectConflict):
        complete_upload(core, issued.upload.id, LOCAL_USER_ID)
    with pytest.raises(ProjectConflict):
        issue_upload(core, issued.upload.project_id, LOCAL_USER_ID, body(), "file-key-1")
    with pytest.raises(ProjectConflict, match="expire"):
        core.delete(issued.upload.project_id)


def test_file_names_zip_and_preferences_remain_unparsed_metadata(core: ProjectStore) -> None:
    project = core.create("Synthetic independent files", is_fixture=True)
    for index, name in enumerate(["fake.zip", "model.py", "<script>.txt"]):
        request = body(filename=name)
        request.preferences.audience = "specialist"
        issued = issue_upload(core, project.id, LOCAL_USER_ID, request, f"file-key-{index}")
        put(issued)
        verified = complete_upload(core, issued.upload.id, LOCAL_USER_ID)
        assert verified.filename == name and verified.preferences.audience == "specialist"
    # Identical bytes are deduplicated without attempting to execute or unpack them.
    assert len(core.artifacts(project.id, LOCAL_USER_ID)) == 1
    with core.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM input_snapshots").fetchone() == {"n": 0}


def test_http_signed_url_scope_and_cors_preflight(core: ProjectStore) -> None:
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[profile_store] = lambda: ProfileStore(core.settings.database_url)
    headers = {"X-MenuMotion-Local-Request": "1", "Idempotency-Key": "request-key-1"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        project = client.post(
            "/v1/synthetic-projects", json={"title": "Synthetic HTTP upload"}, headers=headers
        )
        assert project.status_code == 201
        project_id = project.json()["id"]
        response = client.post(
            f"/v1/projects/{project_id}/uploads",
            json=body().model_dump(mode="json"),
            headers=headers,
        )
        assert response.status_code == 200
        issued = UploadTicket.model_validate(response.json())
        assert response.headers["cache-control"] == "no-store"
        assert issued.upload_url is not None
        preflight = Request(
            issued.upload_url,
            method="OPTIONS",
            headers={
                "Origin": "http://127.0.0.1:8000",
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        with urlopen(preflight, timeout=5) as allowed:
            assert allowed.status == 200
            assert allowed.headers["Access-Control-Allow-Origin"] in ("*", "http://127.0.0.1:8000")
        with pytest.raises(ResponseError):
            urlopen(
                Request(issued.upload_url.replace("/payload", "/other"), data=DATA, method="PUT"),
                timeout=5,
            )
        put(issued)
        assert (
            client.post(f"/v1/uploads/{issued.upload.id}/complete", headers=headers).json()[
                "status"
            ]
            == "complete"
        )
        assert len(client.get(f"/v1/projects/{project_id}/uploads").json()) == 1
        assert (
            client.post(
                f"/v1/projects/{project_id}/uploads",
                json=body().model_dump(mode="json"),
                headers={**headers, "Origin": "http://foreign.invalid"},
            ).status_code
            == 403
        )


def test_concurrent_completion_attaches_only_one_original(core: ProjectStore) -> None:
    issued = ticket(core)
    put(issued)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: complete_upload(core, issued.upload.id, LOCAL_USER_ID), range(2))
        )
    assert results[0].artifact_id == results[1].artifact_id
    assert len(core.artifacts(issued.upload.project_id, LOCAL_USER_ID)) == 1
