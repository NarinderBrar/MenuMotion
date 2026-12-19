"""Real PostgreSQL/S3 queue failures, scoped capabilities and completion fencing."""

import hashlib
import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_api.jobs import ProbeSpec, finish, queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, ProfileStore, profile_store
from menumotion_api.projects import ProjectStore, project_store
from menumotion_pipeline.queue import InvalidToken, JobConflict, Queue
from urllib3.exceptions import HTTPError

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)


def add_job(
    core: ProjectStore, *, attempts: int = 3, pool: str = "cpu"
) -> tuple[Queue, UUID, UUID]:
    project = core.create("Synthetic queue fixture", is_fixture=True)
    queue = Queue(core.settings.database_url)
    with queue.connection() as conn:
        job = queue.enqueue(
            conn,
            project.id,
            key="probe-1",
            spec=ProbeSpec().model_dump(mode="json"),
            max_attempts=attempts,
            pool=pool,
        )
    return queue, project.id, job["id"]


def claim(queue: Queue, pool: str = "cpu") -> dict[str, object]:
    job = queue.lease(queue.session(pool))
    assert job is not None
    return job


def expire(queue: Queue, job_id: UUID) -> None:
    with queue.connection() as conn:
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
            (job_id,),
        )


def ready(queue: Queue, job_id: UUID) -> None:
    with queue.connection() as conn:
        conn.execute("UPDATE jobs SET available_at=clock_timestamp() WHERE id=%s", (job_id,))


def state(queue: Queue, job_id: UUID) -> str:
    with queue.connection() as conn:
        row = conn.execute("SELECT status FROM jobs WHERE id=%s", (job_id,)).fetchone()
        assert row is not None
        return str(row["status"])


def upload(core: ProjectStore, job: dict[str, object], text: str = "Synthetic queue probe") -> str:
    content = json.dumps({"text": text, "input_sha256": None}, sort_keys=True).encode()
    core.store.put_object(
        core.settings.s3_bucket, str(job["staging_key"]), io.BytesIO(content), len(content)
    )
    return hashlib.sha256(content).hexdigest()


def test_enqueue_and_transition_roll_back_together(core: ProjectStore) -> None:
    project = core.create("Synthetic atomic enqueue", is_fixture=True)
    queue = Queue(core.settings.database_url)
    with pytest.raises(RuntimeError), queue.connection() as conn:
        queue.enqueue(
            conn,
            project.id,
            key="atomic",
            spec={},
            expected_status="created",
            next_status="ingesting",
        )
        raise RuntimeError("Transaction aborted")
    assert core.get(project.id).status == "created"
    with queue.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM jobs").fetchone() == {"n": 0}
        first = queue.enqueue(
            conn,
            project.id,
            key="atomic",
            spec={},
            expected_status="created",
            next_status="ingesting",
        )
    assert core.get(project.id).status == "ingesting"
    with queue.connection() as conn:
        second = queue.enqueue(
            conn,
            project.id,
            key="atomic",
            spec={},
            expected_status="created",
            next_status="ingesting",
        )
    assert first["id"] == second["id"]
    with pytest.raises(JobConflict), queue.connection() as conn:
        queue.enqueue(conn, project.id, key="atomic", spec={"changed": True})


def test_concurrent_redelivery_has_one_attempt(core: ProjectStore) -> None:
    queue, _, job_id = add_job(core)
    token = queue.session("cpu")
    with ThreadPoolExecutor(max_workers=2) as threads:
        results = list(threads.map(lambda _: queue.lease(token), range(2)))
    assert sum(result is not None for result in results) == 1
    with queue.connection() as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM job_attempts WHERE job_id=%s", (job_id,)
        ).fetchone() == {"n": 1}


def test_locked_project_is_skipped_without_waiting(core: ProjectStore) -> None:
    queue, project_id, _ = add_job(core)
    token = queue.session("cpu")
    with queue.connection() as conn:
        queue.project(conn, project_id)
        with ThreadPoolExecutor(max_workers=1) as threads:
            assert threads.submit(queue.lease, token).result(timeout=2) is None


def test_pool_scope_and_worker_session_expiry(core: ProjectStore) -> None:
    queue, _, _ = add_job(core)
    assert queue.lease(queue.session("gpu")) is None
    token = queue.session("cpu")
    with queue.connection() as conn:
        conn.execute("UPDATE worker_sessions SET expires_at=clock_timestamp()-interval '1 second'")
    with pytest.raises(InvalidToken):
        queue.lease(token)


def test_heartbeat_progress_is_kept_and_cleared_on_the_next_lease(core: ProjectStore) -> None:
    queue, _, job_id = add_job(core)
    job = claim(queue)
    queue.heartbeat(job_id, str(job["token"]), "Reading paper.pdf (1 of 2)")
    queue.heartbeat(job_id, str(job["token"]))
    with queue.connection() as conn:
        row = conn.execute("SELECT progress FROM jobs WHERE id=%s", (job_id,)).fetchone()
    assert row is not None and row["progress"] == "Reading paper.pdf (1 of 2)"
    expire(queue, job_id)
    queue.sweep()
    ready(queue, job_id)
    claim(queue)
    with queue.connection() as conn:
        row = conn.execute("SELECT progress FROM jobs WHERE id=%s", (job_id,)).fetchone()
    assert row is not None and row["progress"] is None


def test_heartbeat_never_revives_expired_lease(core: ProjectStore) -> None:
    queue, _, job_id = add_job(core)
    job = claim(queue)
    queue.heartbeat(job_id, str(job["token"]))
    expire(queue, job_id)
    with pytest.raises(JobConflict):
        queue.heartbeat(job_id, str(job["token"]))


@pytest.mark.parametrize("seconds_remaining", [45, 1200])
def test_heartbeat_renews_live_attempt_token_within_job_deadline(
    core: ProjectStore, seconds_remaining: int
) -> None:
    queue, _, job_id = add_job(core)
    job = claim(queue)
    with queue.connection() as conn:
        conn.execute(
            "UPDATE jobs SET deadline=clock_timestamp()+make_interval(secs => %s) WHERE id=%s",
            (seconds_remaining, job_id),
        )
        conn.execute(
            "UPDATE job_attempts SET token_expires_at=clock_timestamp()+interval '5 seconds' "
            "WHERE job_id=%s",
            (job_id,),
        )
    queue.heartbeat(job_id, str(job["token"]))
    with queue.connection() as conn:
        row = conn.execute(
            "SELECT a.token_expires_at<=j.deadline AS bounded, "
            "extract(epoch FROM a.token_expires_at-clock_timestamp()) AS remaining "
            "FROM job_attempts a JOIN jobs j ON j.id=a.job_id WHERE j.id=%s",
            (job_id,),
        ).fetchone()
    assert row and row["bounded"]
    assert min(300, seconds_remaining) - 5 <= row["remaining"] <= min(300, seconds_remaining)


def test_expired_worker_is_retried_with_new_fenced_attempt(core: ProjectStore) -> None:
    queue, _, job_id = add_job(core)
    first = claim(queue)
    expire(queue, job_id)
    assert queue.sweep() == 1
    assert queue.sweep() == 0
    assert queue.lease(queue.session("cpu")) is None  # bounded backoff
    ready(queue, job_id)
    second = claim(queue)
    assert first["attempt_id"] != second["attempt_id"]
    assert first["staging_key"] != second["staging_key"]
    for stale in (str(first["token"]),):
        with pytest.raises(JobConflict):
            queue.heartbeat(job_id, stale)
        with pytest.raises(JobConflict):
            finish(queue, core, job_id, stale, upload(core, first))
    artifact_id = finish(queue, core, job_id, str(second["token"]), upload(core, second))
    assert state(queue, job_id) == "succeeded"
    assert len(core.artifacts(UUID(str(second["project_id"])), LOCAL_USER_ID)) == 1
    with pytest.raises(JobConflict):
        finish(queue, core, job_id, str(second["token"]), upload(core, second))
    assert artifact_id is not None


@pytest.mark.parametrize("failure", ["reported", "expired"])
def test_retries_stop_at_limit(core: ProjectStore, failure: str) -> None:
    queue, _, job_id = add_job(core, attempts=1)
    job = claim(queue)
    if failure == "reported":
        queue.fail(job_id, str(job["token"]))
    else:
        expire(queue, job_id)
        queue.sweep()
    assert state(queue, job_id) == "failed"
    ready(queue, job_id)
    assert queue.lease(queue.session("cpu")) is None


@pytest.mark.parametrize("leased", [False, True])
def test_deadline_is_terminal(core: ProjectStore, leased: bool) -> None:
    queue, _, job_id = add_job(core)
    job = claim(queue)
    if not leased:
        queue.fail(job_id, str(job["token"]))
    with queue.connection() as conn:
        conn.execute(
            "UPDATE jobs SET deadline=clock_timestamp()-interval '1 second' WHERE id=%s", (job_id,)
        )
    if leased:
        with pytest.raises(JobConflict):
            queue.heartbeat(job_id, str(job["token"]))
    assert queue.sweep() == 1
    assert state(queue, job_id) == "failed"


@pytest.mark.parametrize("sweep_first", [False, True])
@pytest.mark.parametrize("pool", ["cpu", "ingest"])
def test_queue_wait_does_not_consume_processing_deadline(
    core: ProjectStore, sweep_first: bool, pool: str
) -> None:
    from scripts.run_workers import waiting

    queue, project_id, job_id = add_job(core, pool=pool)
    with queue.connection() as conn:
        conn.execute(
            "UPDATE jobs SET deadline=clock_timestamp()-interval '1 hour' WHERE id=%s",
            (job_id,),
        )
    if sweep_first:
        assert queue.sweep() == 0
    assert state(queue, job_id) == "queued"
    assert (str(project_id), pool) in waiting(core)
    job = claim(queue, pool)
    assert job["id"] == job_id and job["attempt_count"] == 1
    with queue.connection() as conn:
        row = conn.execute(
            "SELECT deadline>clock_timestamp()+interval '290 seconds' AS fresh FROM jobs "
            "WHERE id=%s",
            (job_id,),
        ).fetchone()
        assert row and row["fresh"]
    queue.fail(job_id, str(job["token"]))
    ready(queue, job_id)
    retry = claim(queue, pool)
    assert retry["deadline"] == job["deadline"]


@pytest.mark.parametrize("leased", [False, True])
def test_revision_supersedes_queued_and_leased_work(core: ProjectStore, leased: bool) -> None:
    queue, project_id, job_id = add_job(core)
    job = claim(queue) if leased else None
    with queue.connection() as conn:
        conn.execute(
            "INSERT INTO project_revisions VALUES (%s,1,NULL,'{}',%s,now())",
            (project_id, "sha256:" + "0" * 64),
        )
    if job:
        with pytest.raises(JobConflict):
            finish(queue, core, job_id, str(job["token"]), upload(core, job))
    queue.sweep()
    assert state(queue, job_id) == "cancelled"
    assert core.artifacts(project_id, LOCAL_USER_ID) == []


@pytest.mark.parametrize("leased", [False, True])
def test_cancel_is_idempotent_and_fences_completion(core: ProjectStore, leased: bool) -> None:
    queue, project_id, job_id = add_job(core)
    job = claim(queue) if leased else None
    queue.cancel(project_id, job_id, LOCAL_USER_ID)
    queue.cancel(project_id, job_id, LOCAL_USER_ID)
    assert state(queue, job_id) == "cancelled"
    if job:
        with pytest.raises(JobConflict):
            finish(queue, core, job_id, str(job["token"]), upload(core, job))
    assert core.artifacts(project_id, LOCAL_USER_ID) == []


def test_wrong_job_or_wrong_token_cannot_control_attempt(core: ProjectStore) -> None:
    queue, _, job_id = add_job(core)
    job = claim(queue)
    with pytest.raises(InvalidToken):
        queue.heartbeat(job_id, "wrong-token")
    with pytest.raises(InvalidToken):
        queue.heartbeat(uuid4(), str(job["token"]))
    assert state(queue, job_id) == "leased"


def test_completion_checks_bytes_and_preserves_retry_after_storage_failure(
    core: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue, project_id, job_id = add_job(core)
    job = claim(queue)
    sha = upload(core, job)
    with pytest.raises(JobConflict):
        finish(queue, core, job_id, str(job["token"]), "0" * 64)
    with pytest.raises(JobConflict):
        finish(queue, core, job_id, str(job["token"]), upload(core, job, "Wrong output"))
    sha = upload(core, job)
    original = core.store.put_object

    def fail_put(*args: object, **kwargs: object) -> None:
        raise HTTPError("Synthetic lost connection")

    monkeypatch.setattr(core.store, "put_object", fail_put)
    from menumotion_api.projects import ProjectError

    with pytest.raises(ProjectError):
        finish(queue, core, job_id, str(job["token"]), sha)
    assert state(queue, job_id) == "leased"
    assert core.artifacts(project_id, LOCAL_USER_ID) == []
    monkeypatch.setattr(core.store, "put_object", original)
    finish(queue, core, job_id, str(job["token"]), sha)
    assert state(queue, job_id) == "succeeded"


def test_http_capabilities_are_exact_key_and_project_scoped(core: ProjectStore) -> None:
    from urllib.error import HTTPError as ResponseError
    from urllib.request import Request, urlopen

    queue, project_id, job_id = add_job(core)
    app = create_app(lambda: None)
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[profile_store] = lambda: ProfileStore(core.settings.database_url)
    headers = {"X-MenuMotion-Local-Request": "1"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.post("/internal/lease", headers=headers).status_code == 401
        session = client.post(
            "/v1/worker-sessions",
            json={"pool": "cpu", "project_id": str(project_id)},
            headers=headers,
        ).json()["token"]
        leased = client.post(
            "/internal/lease", headers={**headers, "Authorization": "Bearer " + session}
        )
        assert leased.status_code == 200 and leased.headers["cache-control"] == "no-store"
        token = leased.json()["token"]
        auth = {**headers, "Authorization": "Bearer " + token}
        urls = client.post(f"/internal/jobs/{job_id}/transfers", headers=auth).json()
        content = json.dumps(
            {"text": "Synthetic queue probe", "input_sha256": None}, sort_keys=True
        ).encode()
        with urlopen(
            Request(urls["upload_url"], data=content, method="PUT"), timeout=5
        ) as response:
            assert response.status == 200
        with pytest.raises(ResponseError) as denied:
            urlopen(
                Request(
                    urls["upload_url"].replace("output.json", "other.json"),
                    data=content,
                    method="PUT",
                ),
                timeout=5,
            )
        assert denied.value.code in (401, 403)
        assert client.post(f"/internal/jobs/{uuid4()}/heartbeat", headers=auth).status_code == 401
        done = client.post(
            f"/internal/jobs/{job_id}/complete",
            json={"sha256": hashlib.sha256(content).hexdigest()},
            headers=auth,
        )
        assert done.status_code == 200
        assert client.post(f"/internal/jobs/{job_id}/heartbeat", headers=auth).status_code == 409
        assert client.get(f"/v1/projects/{project_id}/jobs").json()[0]["status"] == "succeeded"
        assert (
            client.post(
                "/internal/lease", headers={**auth, "Origin": "http://foreign.invalid"}
            ).status_code
            == 403
        )


def test_only_fixtures_can_enqueue_probe(core: ProjectStore) -> None:
    project = core.create("Synthetic test of ordinary project restriction")
    queue = Queue(core.settings.database_url)
    with pytest.raises(JobConflict), queue.connection() as conn:
        queue.enqueue(conn, project.id, key="not-enabled", spec={})


def test_transfer_capability_blocks_deletion_even_after_cancel(core: ProjectStore) -> None:
    from menumotion_api.jobs import transfers
    from menumotion_api.projects import ProjectConflict

    queue, project_id, job_id = add_job(core)
    job = claim(queue)
    transfers(job_id, str(job["token"]), queue, core)
    queue.cancel(project_id, job_id, LOCAL_USER_ID)
    with pytest.raises(ProjectConflict, match="transfer"):
        core.delete(project_id)
    assert core.get(project_id).status != "deleting"


def test_expired_token_cannot_renew_live_lease(core: ProjectStore) -> None:
    queue, _, job_id = add_job(core)
    job = claim(queue)
    with queue.connection() as conn:
        conn.execute(
            "UPDATE job_attempts SET token_expires_at=clock_timestamp()-interval '1 second' "
            "WHERE id=%s",
            (job["attempt_id"],),
        )
    with pytest.raises(JobConflict):
        queue.heartbeat(job_id, str(job["token"]))


def test_presigned_input_and_result_parent_are_same_project(core: ProjectStore) -> None:
    from urllib.request import urlopen

    from menumotion_api.jobs import transfers

    project = core.create("Synthetic input transfer", is_fixture=True)
    source = core.put_artifact(
        project.id, b"Synthetic source", mime="text/plain", kind="original", producer="queue-test"
    )
    queue = Queue(core.settings.database_url)
    with queue.connection() as conn:
        job = queue.enqueue(
            conn,
            project.id,
            key="input",
            spec=ProbeSpec(input_artifact_id=source.id).model_dump(mode="json"),
        )
    leased = claim(queue)
    urls = transfers(job["id"], str(leased["token"]), queue, core)
    with urlopen(str(urls["input_url"]), timeout=5) as response:
        assert response.read() == b"Synthetic source"
    content = json.dumps(
        {"text": "Synthetic queue probe", "input_sha256": source.sha256[7:]}, sort_keys=True
    ).encode()
    core.store.put_object(
        core.settings.s3_bucket, str(leased["staging_key"]), io.BytesIO(content), len(content)
    )
    artifact_id = finish(
        queue, core, job["id"], str(leased["token"]), hashlib.sha256(content).hexdigest()
    )
    with queue.connection() as conn:
        assert conn.execute(
            "SELECT parent_id FROM artifact_parents WHERE artifact_id=%s", (artifact_id,)
        ).fetchone() == {"parent_id": source.id}
    other = core.create("Synthetic foreign source", is_fixture=True)
    with queue.connection() as conn:
        foreign = queue.enqueue(
            conn,
            other.id,
            key="foreign",
            spec=ProbeSpec(input_artifact_id=source.id).model_dump(mode="json"),
        )
    claimed = claim(queue)
    from menumotion_api.projects import ProjectConflict

    with pytest.raises(ProjectConflict):
        transfers(foreign["id"], str(claimed["token"]), queue, core)


def test_wall_clock_expiry_during_result_storage_rolls_back(
    core: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    queue, project_id, job_id = add_job(core)
    job = claim(queue)
    sha = upload(core, job)
    with queue.connection() as conn:
        conn.execute(
            "UPDATE jobs SET lease_until=clock_timestamp()+interval '0.2 seconds' WHERE id=%s",
            (job_id,),
        )
    original = core.store.put_object

    def slow_put(*args: object, **kwargs: object) -> object:
        result = original(*args, **kwargs)  # type: ignore[arg-type]
        time.sleep(0.3)
        return result

    monkeypatch.setattr(core.store, "put_object", slow_put)
    with pytest.raises(JobConflict):
        finish(queue, core, job_id, str(job["token"]), sha)
    assert state(queue, job_id) == "leased"
    assert core.artifacts(project_id, LOCAL_USER_ID) == []


def test_claim_session_cannot_take_another_projects_job(core: ProjectStore) -> None:
    queue, _, first_id = add_job(core)
    _, second_project, second_id = add_job(core)
    token = queue.session("cpu", second_project)
    leased = queue.lease(token)
    assert leased is not None and leased["id"] == second_id
    assert queue.lease(token) is None
    assert state(queue, first_id) == "queued"


def test_owner_retry_keeps_attempt_numbers_unique(core: ProjectStore) -> None:
    # Regression: resetting attempt_count to 0 made the next lease insert attempt 1 again,
    # a unique violation that aborted every lease for the project (endless 503s).
    from menumotion_api.production import OWNER_RETRY_SET

    queue, _, job_id = add_job(core, attempts=1)
    job = claim(queue)
    queue.fail(job_id, str(job["token"]))
    assert state(queue, job_id) == "failed"
    with queue.connection() as conn:
        conn.execute(OWNER_RETRY_SET + "WHERE id=%s AND status='failed'", (job_id,))
    retried = claim(queue)
    assert retried["id"] == job_id
    with queue.connection() as conn:
        rows = conn.execute(
            "SELECT attempt FROM job_attempts WHERE job_id=%s ORDER BY attempt", (job_id,)
        ).fetchall()
    assert [row["attempt"] for row in rows] == [1, 2]
