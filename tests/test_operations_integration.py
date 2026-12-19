"""Owner cancellation fences leased jobs, model responses and explicit resumption."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from menumotion_api.llm.fixture import CheckOutput, FixtureProvider
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import Prompt, ProviderRequest, ProviderResponse, Stage
from menumotion_api.operation_control import OperationCancelled, check_operation, operation_scope
from menumotion_api.operations import cancel_operation, read_operation, resume_operation
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectNotFound, ProjectStore
from menumotion_pipeline.queue import JobConflict, Queue
from scripts.check_local_revisions import seed_review_fixture

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic cancellation reviewer")


def test_operation_http_requires_owner_and_local_mutation_marker(core: ProjectStore) -> None:
    from fastapi.testclient import TestClient
    from menumotion_api.jobs import queue_store
    from menumotion_api.main import create_app
    from menumotion_api.profile import current_local_profile
    from menumotion_api.projects import project_store

    project = core.create("Synthetic cancellation HTTP boundary", is_fixture=True)
    queue = Queue(core.settings.database_url)
    with queue.connection() as conn:
        queue.enqueue(conn, project.id, key="cancel-http", spec={})
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[current_local_profile] = lambda: PROFILE
    root = f"/v1/projects/{project.id}/operation"
    headers = {"X-MenuMotion-Local-Request": "1"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        assert http.get(root).json()["active"]
        assert http.post(root + "/cancel", json={}).status_code == 403
        assert (
            http.post(
                root + "/cancel", json={}, headers={**headers, "Origin": "https://evil.example"}
            ).status_code
            == 403
        )
        assert http.get(root).json()["active"]
        assert http.post(root + "/cancel", json={}, headers=headers).json()["cancelled"]
        assert http.get(root).json()["cancelled"]
        assert http.post(root + "/resume", json={}, headers=headers).json()["active"]
        app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
            user_id=uuid4(), reviewer_name="Other owner"
        )
        assert http.get(root).status_code == 404
        assert http.post(root + "/cancel", json={}, headers=headers).status_code == 404


@pytest.mark.parametrize(
    "kind", ["safe_ingest", "parse_sources", "render_chunk", "compose_video", "lab_thumbnail"]
)
def test_operation_cancel_fences_workers_and_keeps_completed_work(
    core: ProjectStore, kind: str
) -> None:
    project = core.create("Synthetic operation cancellation", is_fixture=True)
    queue = Queue(core.settings.database_url)
    with queue.connection() as raw_conn:
        conn: Any = raw_conn
        first = queue.enqueue(conn, project.id, key="cancel-first", spec={}, kind=kind)
        queue.enqueue(conn, project.id, key="cancel-second", spec={}, kind=kind)
        complete = queue.enqueue(conn, project.id, key="completed", spec={})
        conn.execute("UPDATE jobs SET status='succeeded' WHERE id=%s", (complete["id"],))
    artifact = core.put_artifact(
        project.id, b"completed work", mime="text/plain", kind="derived", producer="cancel-test"
    )
    session = queue.session("cpu", project.id)
    leased = queue.lease(session)
    assert leased is not None
    assert read_operation(project.id, PROFILE, core) == {"active": True, "cancelled": False}
    assert cancel_operation(project.id, PROFILE, core, queue) == {
        "active": False,
        "cancelled": True,
    }
    assert cancel_operation(project.id, PROFILE, core, queue)["cancelled"]
    with pytest.raises(JobConflict):
        queue.heartbeat(leased["id"], leased["token"])
    assert queue.lease(session) is None
    with pytest.raises(JobConflict), queue.connection() as conn:
        queue.enqueue(conn, project.id, key="not-while-cancelled", spec={})
    with core.connection() as raw_conn:
        conn = raw_conn
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (complete["id"],)).fetchone()[
                "status"
            ]
            == "succeeded"
        )
    assert artifact.id in {row.id for row in core.artifacts(project.id, LOCAL_USER_ID)}
    assert resume_operation(project.id, PROFILE, core) == {"active": True, "cancelled": False}
    resumed = queue.lease(session)
    assert resumed is not None and resumed["token"] != leased["token"]
    with pytest.raises(JobConflict):
        queue.heartbeat(leased["id"], leased["token"])
    with queue.connection() as raw_conn:
        conn = raw_conn
        assert conn.execute("SELECT status FROM jobs WHERE id=%s", (first["id"],)).fetchone()[
            "status"
        ] in {"queued", "leased"}


def test_cancelled_provider_result_is_discarded_and_reservation_reconciled(
    core: ProjectStore,
) -> None:
    entered, release = threading.Event(), threading.Event()

    class BlockingProvider(FixtureProvider):
        def generate(self, request: ProviderRequest) -> ProviderResponse:
            entered.set()
            assert release.wait(10)
            return super().generate(request)

    project = core.create("Synthetic cancelled AI response", is_fixture=True)
    provider = BlockingProvider()
    gateway = Gateway(core, {"fixture": provider})
    queue = Queue(core.settings.database_url)

    def call() -> dict[str, Any]:
        return gateway.run(
            project.id,
            LOCAL_USER_ID,
            "cancelled-provider",
            Stage.EVIDENCE,
            Prompt(version="cancel-test", system="Return the fixed synthetic check."),
            {},
            CheckOutput,
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(call)
        try:
            assert entered.wait(5)
            cancel_operation(project.id, PROFILE, core, queue)
            resume_operation(project.id, PROFILE, core)
        finally:
            release.set()
        result = future.result(timeout=10)
    assert result["status"] == "failed" and result["error_code"] == "cancelled"
    assert result["budget"]["held_microusd"] == 0
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM llm_cache WHERE project_id=%s", (project.id,)
            ).fetchone()["n"]
            == 0
        )
    assert len(provider.calls) == 1
    assert call()["status"] == "succeeded"


def test_cancel_generation_fence_survives_resume_and_owner_boundary(core: ProjectStore) -> None:
    project = core.create("Synthetic render cancellation", is_fixture=True)
    seed_review_fixture(core, project.id)
    run = uuid4()
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        conn.execute(
            "INSERT INTO generation_runs(id,project_id,revision,status) VALUES (%s,%s,1,'running')",
            (run, project.id),
        )
    queue = Queue(core.settings.database_url)
    foreign = LocalProfile(user_id=uuid4(), reviewer_name="Other owner")
    with pytest.raises(ProjectNotFound):
        cancel_operation(project.id, foreign, core, queue)
    with operation_scope(core, project.id):
        cancel_operation(project.id, PROFILE, core, queue)
        resume_operation(project.id, PROFILE, core)
        with core.connection() as conn, pytest.raises(OperationCancelled):
            check_operation(conn, project.id)
    with core.connection() as raw_conn:
        conn = raw_conn
        check_operation(conn, project.id)
        assert (
            conn.execute("SELECT status FROM generation_runs WHERE id=%s", (run,)).fetchone()[
                "status"
            ]
            == "running"
        )


def test_discarding_a_paused_render_returns_to_storyboard_and_cannot_resume(
    core: ProjectStore,
) -> None:
    # "Cancel operation" pauses a render; the author must still be able to drop it and
    # render again with other settings (2026-11-18: the project stayed `generating`).
    from menumotion_api.production import cancel as cancel_production

    project = core.create("Synthetic paused render discard", is_fixture=True)
    seed_review_fixture(core, project.id)
    run = uuid4()
    queue = Queue(core.settings.database_url)
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        conn.execute(
            "INSERT INTO generation_runs(id,project_id,revision,status) VALUES (%s,%s,1,'running')",
            (run, project.id),
        )
        conn.execute(
            "INSERT INTO production_snapshots(project_id,run_id,document,selection,graph,"
            "estimate,narration,reserved_microusd) VALUES (%s,%s,'{}','[]',"
            "'{\"scene\":{\"keys\":[\"render-key\"]}}','{}','{}',0)",
            (project.id, run),
        )
        conn.execute("UPDATE projects SET status='generating' WHERE id=%s", (project.id,))
    with queue.connection() as raw_conn:
        conn = raw_conn
        chunk = queue.enqueue(
            conn,
            project.id,
            key="paused-chunk",
            spec={"cache_key": "render-key"},
            kind="render_chunk",
        )
    cancel_operation(project.id, PROFILE, core, queue)
    assert cancel_production(project.id, run, PROFILE, core, queue) == {"cancelled": True}
    assert read_operation(project.id, PROFILE, core)["cancelled"] is False
    resume_operation(project.id, PROFILE, core)
    with core.connection() as raw_conn:
        conn = raw_conn
        status = conn.execute("SELECT status FROM projects WHERE id=%s", (project.id,)).fetchone()[
            "status"
        ]
        assert status == "storyboard_review"
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (chunk["id"],)).fetchone()["status"]
            == "cancelled"
        )
        assert (
            conn.execute("SELECT status FROM generation_runs WHERE id=%s", (run,)).fetchone()[
                "status"
            ]
            == "cancelled"
        )
