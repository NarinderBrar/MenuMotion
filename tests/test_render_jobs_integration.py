"""Real queue + sandbox + object storage; opt in alongside the existing live tests."""

import os
import threading
from typing import Any

import pytest
from fastapi.testclient import TestClient
from menumotion_agent.adapters.reference import ReferenceAdapter
from menumotion_agent.main import Client, run_once
from menumotion_api.jobs import queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, ProfileStore, profile_store
from menumotion_api.projects import ProjectStore, project_store
from menumotion_api.render_jobs import reference_spec
from menumotion_pipeline.queue import Queue

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1",
    reason="Run with MENUMOTION_INTEGRATION=1 and the local stack",
)


def test_production_window_is_bounded_and_old_revision_jobs_do_not_block_it(
    core: ProjectStore,
) -> None:
    from menumotion_agent.adapters.blender_adapter import BlenderAdapter
    from menumotion_api.production import RENDER_WINDOW, queue_render_window
    from menumotion_api.render_jobs import render_identity
    from menumotion_api.revisions import append_revision, revision
    from scripts.check_local_revisions import seed_review_fixture

    from menumotion_specs.models import RenderSpec, Timing

    project = core.create("Synthetic bounded production window", is_fixture=True)
    seed_review_fixture(core, project.id)
    queue = Queue(core.settings.database_url)
    adapter = BlenderAdapter()
    spec = RenderSpec(
        adapter="blender",
        adapter_version=adapter.version,
        template="hero_object_closeup@1",
        params={"object": "tube_motor"},
        inputs=[],
        timing=Timing(fps=30, frames=64),
        quality="final",
        resolution=[1920, 1080],
        alpha=False,
        seed=42,
    )
    chunks = adapter.plan(spec)
    scene_hash = "sha256:" + "a" * 64
    graph = {
        "s1": {
            "content_hash": scene_hash,
            "keys": [render_identity(c, scene_hash) for c in chunks],
            "chunks": [c.model_dump(mode="json") for c in chunks],
        }
    }
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        core.lock_project(conn, project.id, LOCAL_USER_ID)
        queue_render_window(conn, queue, project.id, graph, revision=1)
        queue_render_window(conn, queue, project.id, graph, revision=1)
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE project_id=%s", (project.id,)
            ).fetchone()["n"]
            == RENDER_WINDOW
        )
        conn.execute(
            "UPDATE jobs SET status='cancelled' WHERE project_id=%s AND status='queued'",
            (project.id,),
        )
        queue_render_window(conn, queue, project.id, graph, revision=1)
        queue_render_window(conn, queue, project.id, graph, revision=1)
        counts = {
            row["status"]: row["n"]
            for row in conn.execute(
                "SELECT status,count(*) AS n FROM jobs WHERE project_id=%s GROUP BY status",
                (project.id,),
            ).fetchall()
        }
        assert counts == {"cancelled": RENDER_WINDOW, "queued": RENDER_WINDOW}
        head = revision(conn, project.id)
        append_revision(conn, project.id, head["document"], head)
        queue_render_window(conn, queue, project.id, graph, revision=2)
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE project_id=%s AND target_revision=2",
                (project.id,),
            ).fetchone()["n"]
            == RENDER_WINDOW
        )


def test_render_queue_and_cache(core: ProjectStore) -> None:
    project = core.create("Synthetic adapter SDK integration", is_fixture=True)
    queue = Queue(core.settings.database_url)
    app = create_app(lambda: None)
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[profile_store] = lambda: ProfileStore(core.settings.database_url)
    chunk = ReferenceAdapter().plan(reference_spec())[0]
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        headers = {"X-MenuMotion-Local-Request": "1"}
        path = f"/v1/projects/{project.id}/render-chunks"
        first = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
        assert first.status_code == 200, first.text
        assert first.json()["cache_hit"] is False
        pending = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
        assert pending.json()["job_id"] == first.json()["job_id"]
        session = http.post(
            "/v1/worker-sessions",
            json={"pool": "cpu", "project_id": str(project.id)},
            headers=headers,
        ).json()["token"]

        class LocalClient(Client):
            def post(
                self, path: str, body: dict[str, object] | None = None, token: str | None = None
            ) -> Any:
                response = http.post(
                    path,
                    json=body or {},
                    headers={**headers, "Authorization": "Bearer " + (token or self.token)},
                )
                assert response.status_code < 300, response.text
                return response.json() if response.content else None

        assert run_once(LocalClient(session), threading.Event())
        second = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
        assert second.status_code == 200, second.text
        assert second.json()["cache_hit"] is True
        assert first.json()["cache_key"] == second.json()["cache_key"]
        artifacts = core.artifacts(project.id, LOCAL_USER_ID)
        assert len(artifacts) == 1
        with core.connection() as conn:
            row = conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE project_id=%s", (project.id,)
            ).fetchone()
            assert row == {"n": 1}
            artifact = conn.execute(
                "SELECT object_key FROM artifacts WHERE project_id=%s", (project.id,)
            ).fetchone()
            assert artifact is not None
        response = core.store.get_object(core.settings.s3_bucket, str(artifact["object_key"]))
        try:
            assert response.read().startswith(b"\x89PNG\r\n\x1a\n")
        finally:
            response.close()
            response.release_conn()
        assert queue.lease(session) is None
