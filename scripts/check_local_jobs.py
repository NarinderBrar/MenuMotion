"""Verify the running local queue with synthetic jobs, then remove its own project."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from menumotion_agent.main import Client
from menumotion_api.config import Settings
from menumotion_api.jobs import ProbeSpec
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectConflict, ProjectStore
from menumotion_pipeline.queue import Queue, digest


def wait_for(check: Any, timeout: float = 10) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.05)
    raise TimeoutError("Synthetic queue verification timed out")


def main() -> None:
    settings = Settings(
        database_url="postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        s3_endpoint="127.0.0.1:9000",
        s3_access_key="menumotion-local",
        s3_secret_key="local-development-only",
        s3_bucket="menumotion-private",
    )
    store, queue = ProjectStore(settings), Queue(settings.database_url)
    project = store.create("Synthetic live worker verification", is_fixture=True)
    client = Client("local-session-creation")
    token = client.post("/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)})[
        "token"
    ]
    processes: list[subprocess.Popen[bytes]] = []
    adapter_pids: set[int] = set()
    passed: list[str] = []

    def enqueue(key: str, spec: ProbeSpec) -> UUID:
        with queue.connection() as conn:
            row = queue.enqueue(
                conn,
                project.id,
                key=key,
                spec=spec.model_dump(mode="json"),
                expected_status="created" if key == "normal" else None,
                next_status="ingesting" if key == "normal" else None,
            )
        return UUID(str(row["id"]))

    def status(job_id: UUID) -> str:
        with queue.connection() as conn:
            row = conn.execute("SELECT status FROM jobs WHERE id=%s", (job_id,)).fetchone()
            assert row is not None
            return str(row["status"])

    def worker() -> subprocess.Popen[bytes]:
        process = subprocess.Popen(
            [sys.executable, "-m", "menumotion_agent.main", "--once"],
            env={"PATH": os.defpath, "PYTHONNOUSERSITE": "1", "MENUMOTION_WORKER_TOKEN": token},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        processes.append(process)
        return process

    def adapter(process: subprocess.Popen[bytes]) -> int:
        def children() -> list[int]:
            path = Path(f"/proc/{process.pid}/task/{process.pid}/children")
            return [int(pid) for pid in path.read_text().split()] if path.exists() else []

        pid = wait_for(children)[0]
        adapter_pids.add(pid)
        return int(pid)

    try:
        source = store.put_artifact(
            project.id,
            b"Synthetic worker input",
            mime="text/plain",
            kind="original",
            producer="local-queue-smoke",
        )
        normal = enqueue("normal", ProbeSpec(input_artifact_id=source.id))
        assert worker().wait(timeout=15) == 0
        assert status(normal) == "succeeded"
        assert len(store.artifacts(project.id, LOCAL_USER_ID)) == 2
        passed.append("lease-download-run-upload-commit")

        cancelled = enqueue("cancel", ProbeSpec(delay_seconds=20))
        process = worker()
        adapter(process)
        started = time.monotonic()
        client.post(f"/v1/projects/{project.id}/jobs/{cancelled}/cancel")
        assert process.wait(timeout=8) != 0
        assert status(cancelled) == "cancelled"
        cancel_seconds = time.monotonic() - started
        passed.append("http-cancel-stops-worker-adapter")

        killed = enqueue("kill", ProbeSpec(delay_seconds=2))
        process = worker()
        child_pid = adapter(process)
        assert status(killed) == "leased"
        process.kill()
        process.wait(timeout=5)
        # A SIGKILL cannot run the worker's cleanup handler; remove its synthetic
        # child explicitly. Queue recovery must still fence the abandoned attempt.
        try:
            os.killpg(child_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        with queue.connection() as conn:
            conn.execute(
                "UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE id=%s",
                (killed,),
            )
        queue.sweep()
        with queue.connection() as conn:
            conn.execute("UPDATE jobs SET available_at=clock_timestamp() WHERE id=%s", (killed,))
        assert worker().wait(timeout=15) == 0
        assert status(killed) == "succeeded"
        with queue.connection() as conn:
            attempts = conn.execute(
                "SELECT status FROM job_attempts WHERE job_id=%s ORDER BY attempt", (killed,)
            ).fetchall()
            assert [row["status"] for row in attempts] == ["expired", "succeeded"]
        passed.append("killed-worker-recovered-with-new-attempt")
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
        for pid in adapter_pids:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        # Only this script's fixture is touched. Stop its work and allow issued
        # short-lived S3 capabilities to expire before invoking normal deletion.
        with queue.connection() as conn:
            ids = conn.execute(
                "SELECT id FROM jobs WHERE project_id=%s AND status IN ('queued','leased')",
                (project.id,),
            ).fetchall()
        for row in ids:
            queue.cancel(project.id, row["id"], LOCAL_USER_ID)
        deadline = time.monotonic() + 40
        while True:
            try:
                store.delete(project.id)
                break
            except ProjectConflict:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        with queue.connection() as conn:
            conn.execute("DELETE FROM worker_sessions WHERE token_hash=%s", (digest(token),))
    path = Path(".cache/jobs/live-worker.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "status": "passed",
        "checks": passed,
        "cancel_seconds": round(cancel_seconds, 3),
        "kill_test_expiry": "injected past timestamp; backoff advanced in synthetic fixture",
        "synthetic_project_removed": True,
    }
    path.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
