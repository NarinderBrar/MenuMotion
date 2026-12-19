"""The trusted adapter runs without credentials and cancellation kills its process group."""

import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, create_autospec
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from menumotion_agent.main import Client, Stopped, run_once, run_process
from menumotion_api.jobs import queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile, current_local_profile
from menumotion_pipeline.queue import InvalidToken, JobConflict, Queue


def test_probe_runs_with_only_local_paths_and_minimal_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MENUMOTION_WORKER_TOKEN", "secret-must-not-reach-adapter")
    script = tmp_path / "child.py"
    script.write_text(
        "import os, json\nfrom pathlib import Path\n"
        'Path("env.json").write_text(json.dumps(dict(os.environ)))\n'
    )
    run_process([sys.executable, "-I", str(script)], tmp_path, lambda: None, threading.Event())
    environment = json.loads((tmp_path / "env.json").read_text())
    assert "MENUMOTION_WORKER_TOKEN" not in environment
    assert "DATABASE_URL" not in environment and "S3_SECRET_KEY" not in environment


@pytest.mark.parametrize("reason", ["cancel", "heartbeat_failure", "deadline"])
def test_stopping_adapter_kills_surviving_child_group(tmp_path: Path, reason: str) -> None:
    pid_file = tmp_path / "pids.json"
    script = tmp_path / "tree.py"
    script.write_text(
        "import json, os, subprocess, sys, time\nfrom pathlib import Path\n"
        'child=subprocess.Popen([sys.executable,"-c","import signal,time; '
        'signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)"])\n'
        'Path("pids.json").write_text(json.dumps([os.getpid(),child.pid]))\n'
        "time.sleep(60)\n"
    )
    stop = threading.Event()

    def heartbeat() -> None:
        if pid_file.exists():
            if reason == "cancel":
                stop.set()
            elif reason == "heartbeat_failure":
                raise Stopped("Lease refused")

    try:
        with pytest.raises(Stopped):
            run_process(
                [sys.executable, "-I", str(script)],
                tmp_path,
                heartbeat,
                stop,
                heartbeat_seconds=0.01,
                poll_seconds=0.01,
                timeout_seconds=0.5 if reason == "deadline" else 3,
            )
        assert pid_file.exists()
        for pid in json.loads(pid_file.read_text()):
            status = Path(f"/proc/{pid}/stat")
            deadline = time.monotonic() + 1
            while status.exists() and status.read_text().split()[2] != "Z":
                assert time.monotonic() < deadline
                time.sleep(0.01)
    finally:
        if pid_file.exists():
            for pid in json.loads(pid_file.read_text()):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def test_full_agent_probe_protocol_uses_paths_and_fresh_capabilities() -> None:
    client = create_autospec(Client, instance=True)
    job_id = uuid4()

    def post(path: str, body: dict[str, object] | None = None, token: str | None = None) -> object:
        if path == "/internal/lease":
            return {
                "id": str(job_id),
                "kind": "synthetic_probe",
                "token": "attempt-token",
                "spec": {"text": "Synthetic", "delay_seconds": 0, "input_artifact_id": None},
            }
        if path.endswith("/transfers"):
            return {"upload_url": "local-url", "input_url": None}
        return None

    client.post.side_effect = post
    assert run_once(client, threading.Event())
    assert sum(call.args[0].endswith("/transfers") for call in client.post.call_args_list) == 2
    assert client.transfer.call_args.args[0] == "local-url"
    assert json.loads(client.transfer.call_args.args[1]) == {
        "text": "Synthetic",
        "input_sha256": None,
    }


@pytest.mark.parametrize(
    "url",
    ["https://example.com/file", "http://127.0.0.1:8000/file", "http://user@127.0.0.1:9000/file"],
)
def test_agent_refuses_foreign_transfer_locations(url: str) -> None:
    with pytest.raises(ValueError):
        Client("unused").transfer(url)


@pytest.fixture
def job_api() -> tuple[TestClient, MagicMock]:
    queue = create_autospec(Queue, instance=True)
    app = create_app(lambda: None)
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[current_local_profile] = lambda: LocalProfile(
        user_id=LOCAL_USER_ID, reviewer_name="Synthetic reviewer"
    )
    return TestClient(app, base_url="http://127.0.0.1:8000"), queue


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer short"}, {"Authorization": "Basic " + "x" * 32}]
)
def test_internal_api_requires_bearer(
    job_api: tuple[TestClient, MagicMock], headers: dict[str, str]
) -> None:
    client, queue = job_api
    response = client.post(
        "/internal/lease", headers={**headers, "X-MenuMotion-Local-Request": "1"}
    )
    assert response.status_code == 401
    queue.lease.assert_not_called()


@pytest.mark.parametrize(
    "error,status",
    [
        (InvalidToken("Expired"), 401),
        (JobConflict("Stale"), 409),
        (psycopg.OperationalError("secret connection string"), 503),
    ],
)
def test_worker_errors_are_safe(
    job_api: tuple[TestClient, MagicMock], error: Exception, status: int
) -> None:
    client, queue = job_api
    queue.lease.side_effect = error
    response = client.post(
        "/internal/lease",
        headers={"Authorization": "Bearer " + "x" * 32, "X-MenuMotion-Local-Request": "1"},
    )
    assert response.status_code == status
    assert "secret connection string" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_expired_session_exits_quietly_for_a_fresh_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io
    from email.message import Message
    from urllib.error import HTTPError

    from menumotion_agent import main as agent

    def expired(client: object, stop: object) -> bool:
        raise HTTPError(
            "http://127.0.0.1:8000/internal/lease", 401, "Unauthorized", Message(), io.BytesIO()
        )

    monkeypatch.setenv("MENUMOTION_WORKER_TOKEN", "expired")
    monkeypatch.setattr(agent, "run_once", expired)
    monkeypatch.setattr("sys.argv", ["menumotion_agent.main"])
    agent.main()
    assert "Worker session ended (401)" in capsys.readouterr().err
