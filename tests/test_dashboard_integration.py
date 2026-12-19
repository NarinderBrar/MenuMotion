"""Durable replay, transactional event ordering and actual HTTP SSE reconnects."""

import os
import socket
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import psycopg
import pytest
import uvicorn
from fastapi import HTTPException
from menumotion_api.dashboard import dashboard, event_page
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_api.projects import ProjectNotFound, ProjectStatus, ProjectStore, project_store
from menumotion_api.uploads import UploadRequest, issue_upload, retry_upload
from menumotion_pipeline.queue import Queue

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic dashboard reviewer")


@pytest.fixture
def event_server(core: ProjectStore) -> Iterator[str]:
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[current_local_profile] = lambda: PROFILE
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        address = f"http://127.0.0.1:{listener.getsockname()[1]}"
        # The production Host boundary stays intact even with an ephemeral test port.
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 5
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("Isolated event API did not start")
            time.sleep(0.01)
        try:
            yield address
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


def sse_event(lines: Iterator[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
        if not line:
            if "id" in fields:
                return fields
            fields = {}
        elif not line.startswith(":"):
            key, _, value = line.partition(":")
            fields[key] = value.lstrip()
    raise AssertionError("SSE ended before an event")


def test_transaction_rollback_and_concurrent_writer_cannot_skip_events(core: ProjectStore) -> None:
    project = core.create("Synthetic ordered events", is_fixture=True)
    assert event_page(core, project.id, LOCAL_USER_ID, 0)["next_cursor"] == "1"
    with psycopg.connect(core.settings.database_url) as first:
        first.execute(
            "INSERT INTO project_events(project_id,event_type) VALUES (%s,'test.first')",
            (project.id,),
        )

        def blocked_writer() -> None:
            with psycopg.connect(core.settings.database_url) as second:
                second.execute("SET LOCAL lock_timeout='100ms'")
                with pytest.raises(psycopg.errors.LockNotAvailable):
                    second.execute(
                        "INSERT INTO project_events(project_id,event_type) "
                        "VALUES (%s,'test.second')",
                        (project.id,),
                    )

        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(blocked_writer).result(timeout=5)
        assert event_page(core, project.id, LOCAL_USER_ID, 1)["events"] == []
        first.rollback()
    with core.connection() as conn:
        conn.execute(
            "INSERT INTO project_events(project_id,event_type) VALUES (%s,'test.committed')",
            (project.id,),
        )
    page = event_page(core, project.id, LOCAL_USER_ID, 1)
    assert [event["id"] for event in page["events"]] == ["2"]
    assert page["events"][0]["type"] == "test.committed"


def test_paginated_replay_keeps_every_persisted_event_and_empty_cursor(core: ProjectStore) -> None:
    project = core.create("Synthetic replay batches", is_fixture=True)
    with core.connection() as conn:
        for _ in range(120):
            conn.execute(
                "INSERT INTO project_events(project_id,event_type) VALUES (%s,'test.batch')",
                (project.id,),
            )
    first = event_page(core, project.id, LOCAL_USER_ID, 0)
    second = event_page(core, project.id, LOCAL_USER_ID, int(first["next_cursor"]))
    assert first["has_more"] and not second["has_more"]
    assert [int(event["id"]) for event in first["events"] + second["events"]] == list(range(1, 122))
    assert event_page(core, project.id, LOCAL_USER_ID, 121)["next_cursor"] == "121"
    with pytest.raises(HTTPException) as ahead:
        event_page(core, project.id, LOCAL_USER_ID, 122)
    assert ahead.value.status_code == 409


def test_owner_scope_and_deletion_stop_event_reads(core: ProjectStore) -> None:
    project = core.create("Synthetic private activity", is_fixture=True)
    assert dashboard(PROFILE, core)["projects"][0]["id"] == project.id
    foreign = LocalProfile(user_id=uuid4(), reviewer_name="Other owner")
    assert dashboard(foreign, core)["projects"] == []
    with pytest.raises(ProjectNotFound):
        event_page(core, project.id, foreign.user_id, 0)
    core.transition(project.id, ProjectStatus.DELETING)
    with pytest.raises(ProjectNotFound):
        event_page(core, project.id, LOCAL_USER_ID, 0)


def test_job_status_and_upload_retry_events_hide_tokens_and_urls(core: ProjectStore) -> None:
    project = core.create("Synthetic job activity", is_fixture=True)
    queue = Queue(core.settings.database_url)
    with queue.connection() as conn:
        job = queue.enqueue(conn, project.id, key="synthetic-events", spec={})
    leased = queue.lease(queue.session("cpu", project.id))
    assert leased is not None
    queue.cancel(project.id, job["id"], LOCAL_USER_ID)
    request = UploadRequest(filename="synthetic.csv", sha256="sha256:" + "a" * 64, size_bytes=10)
    ticket = issue_upload(core, project.id, LOCAL_USER_ID, request, "synthetic-upload")
    retried = retry_upload(ticket.upload.id, PROFILE, core)
    assert retried.upload.id == ticket.upload.id and retried.upload_url
    events = event_page(core, project.id, LOCAL_USER_ID, 0)["events"]
    assert [event["payload"]["status"] for event in events if event["type"] == "job.changed"] == [
        "queued",
        "leased",
        "cancelled",
    ]
    assert leased["token"] not in str(events) and "token_hash" not in str(events)
    assert "upload_url" not in str(events) and "object_key" not in str(events)
    with pytest.raises(ProjectNotFound):
        retry_upload(ticket.upload.id, LocalProfile(user_id=uuid4(), reviewer_name="Other"), core)


def test_real_sse_disconnect_replays_with_last_event_id(
    core: ProjectStore, event_server: str
) -> None:
    project = core.create("Synthetic real SSE", is_fixture=True)
    path = f"{event_server}/v1/projects/{project.id}/events/stream"
    with httpx.Client(headers={"Host": "127.0.0.1"}, timeout=5) as client:
        with client.stream("GET", path) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            assert response.headers["cache-control"] == "no-store"
            first = sse_event(response.iter_lines())
            assert first["id"] == "1"
        core.transition(project.id, ProjectStatus.INGESTING)
        core.transition(project.id, ProjectStatus.NEEDS_INPUT)
        # Header takes precedence over the initial URL cursor on native reconnect.
        with client.stream(
            "GET", path + "?after=0", headers={"Last-Event-ID": first["id"]}
        ) as response:
            lines = response.iter_lines()
            replay = [sse_event(lines), sse_event(lines)]
            assert [event["id"] for event in replay] == ["2", "3"]
        polled = client.get(f"{event_server}/v1/projects/{project.id}/events?after=1").json()
        assert [event["id"] for event in polled["events"]] == ["2", "3"]
        assert client.get(path, headers={"Last-Event-ID": "invalid"}).status_code == 400
        assert (
            client.get(path, headers=[("Last-Event-ID", "1"), ("Last-Event-ID", "2")]).status_code
            == 400
        )
        assert client.get(path, headers={"Last-Event-ID": "999"}).status_code == 409
        assert client.get(f"{event_server}/v1/projects/{uuid4()}/events").status_code == 404
        assert client.get(path, headers={"Origin": "https://foreign.invalid"}).status_code == 403
