"""Tests for the restarting host worker loop."""

from __future__ import annotations

import argparse
import io
import json
import urllib.request
from typing import Any
from uuid import uuid4

import pytest
from scripts import run_worker


class FakeOpener:
    def __init__(self, payloads: list[bytes] | None = None) -> None:
        self.payloads = payloads or [b'{"token": "first", "expires_in": 300}']
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> io.BytesIO:
        self.requests.append(request)
        index = min(len(self.requests) - 1, len(self.payloads) - 1)
        return io.BytesIO(self.payloads[index])


class FailingOpener:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, request: urllib.request.Request, timeout: float) -> io.BytesIO:
        self.calls += 1
        raise OSError("connection refused")


class FakeChild:
    def __init__(self) -> None:
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = 0

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    def wait(self) -> int:
        return self.returncode if self.returncode is not None else 0


class FakePopen:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        self.children: list[FakeChild] = []

    def __call__(self, argv: list[str], **kwargs: Any) -> FakeChild:
        env: dict[str, str] = kwargs["env"]
        self.calls.append((argv, env))
        child = FakeChild()
        self.children.append(child)
        return child


class FakeClock:
    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += self.step


def _constant_token(api: str, project: str, **_: object) -> str:
    return "super-secret"


def test_project_uuid_validation() -> None:
    value = str(uuid4())
    assert run_worker.project_uuid(value) == value
    with pytest.raises(argparse.ArgumentTypeError):
        run_worker.project_uuid("not-a-uuid")


def test_minutes_validation() -> None:
    assert run_worker.minutes_value("30") == 30
    with pytest.raises(argparse.ArgumentTypeError):
        run_worker.minutes_value("0")
    with pytest.raises(argparse.ArgumentTypeError):
        run_worker.minutes_value("241")
    with pytest.raises(argparse.ArgumentTypeError):
        run_worker.minutes_value("soon")


def test_api_url_validation() -> None:
    assert run_worker.api_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    assert run_worker.api_url("http://localhost:9000/") == "http://localhost:9000"
    for bad in (
        "https://127.0.0.1:8000",
        "http://example.com:8000",
        "http://127.0.0.1",
        "http://127.0.0.1:8000/path",
        "http://user@127.0.0.1:8000",
    ):
        with pytest.raises(argparse.ArgumentTypeError):
            run_worker.api_url(bad)


def test_session_token_posts_expected_request() -> None:
    opener = FakeOpener([b'{"token": "secret-token", "expires_in": 300}'])
    project = str(uuid4())
    token = run_worker.session_token("http://127.0.0.1:8000", project, opener)

    assert token == "secret-token"
    request = opener.requests[0]
    assert request.get_method() == "POST"
    assert request.full_url == "http://127.0.0.1:8000/v1/worker-sessions"
    assert request.headers["X-menumotion-local-request"] == "1"
    assert request.headers["Content-type"] == "application/json"
    assert isinstance(request.data, bytes)
    assert json.loads(request.data) == {"pool": "cpu", "project_id": project}


def test_worker_command_removes_pythonpath(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONPATH", "/tmp/does-not-belong")
    argv, env = run_worker.worker_command("token")

    assert argv == [
        "uv",
        "run",
        "--locked",
        "--all-packages",
        "python",
        "-m",
        "menumotion_agent.main",
    ]
    assert env["MENUMOTION_WORKER_TOKEN"] == "token"
    assert "PYTHONPATH" not in env


def test_run_never_prints_the_token(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_worker, "session_token", _constant_token)
    clock = FakeClock(step=50.0)
    args = argparse.Namespace(project=str(uuid4()), minutes=1, api="http://127.0.0.1:8000")

    result = run_worker.run(args, popen=FakePopen(), clock=clock, sleep=clock.sleep)

    assert result == 0
    captured = capsys.readouterr()
    assert "super-secret" not in captured.out
    assert "super-secret" not in captured.err


def test_run_gives_up_after_five_failures(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(api: str, project: str, **_: object) -> str:
        raise OSError("connection refused")

    monkeypatch.setattr(run_worker, "session_token", failing)
    clock = FakeClock(step=0.0)
    popen = FakePopen()
    args = argparse.Namespace(project=str(uuid4()), minutes=30, api="http://127.0.0.1:8000")

    result = run_worker.run(args, popen=popen, clock=clock, sleep=clock.sleep)

    assert result == 1
    assert popen.calls == []
    captured = capsys.readouterr()
    assert captured.err.count("worker session request failed") == 5


def test_run_renews_after_agent_exits_without_interrupting_long_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tokens = iter(["token-one", "token-two"])

    def next_token(api: str, project: str, **_: object) -> str:
        return next(tokens)

    monkeypatch.setattr(run_worker, "session_token", next_token)
    clock = FakeClock(step=50.0)
    popen = FakePopen()
    args = argparse.Namespace(project=str(uuid4()), minutes=12, api="http://127.0.0.1:8000")

    def finish_job_then_expire(seconds: float) -> None:
        clock.sleep(seconds)
        # A long composition finishes after the five-minute lease session expires.
        if clock.now >= 400 and len(popen.children) == 1:
            popen.children[0].returncode = 0

    result = run_worker.run(args, popen=popen, clock=clock, sleep=finish_job_then_expire)

    assert result == 0
    assert len(popen.calls) == 2
    assert [env["MENUMOTION_WORKER_TOKEN"] for _, env in popen.calls] == [
        "token-one",
        "token-two",
    ]
    assert all("PYTHONPATH" not in env for _, env in popen.calls)
    assert not popen.children[0].terminated
    assert popen.children[1].terminated  # Overall runtime budget still stops work.
    assert all(not child.killed for child in popen.children)


def test_stop_ends_the_whole_process_group() -> None:
    import os
    import subprocess
    import time

    child = subprocess.Popen(
        ["sh", "-c", "sleep 30 & echo $!; wait"],
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    assert child.stdout is not None
    grandchild = int(child.stdout.readline())
    run_worker._stop(child, time.monotonic, time.sleep)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(grandchild, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("grandchild still running")
