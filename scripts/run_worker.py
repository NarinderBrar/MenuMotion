"""Restarting host CPU worker loop for local live checks."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID

DEFAULT_API = "http://127.0.0.1:8000"
DEFAULT_MINUTES = 30
MAX_MINUTES = 240
STOP_GRACE_SECONDS = 10.0
RETRY_SECONDS = 5.0
MAX_CONSECUTIVE_FAILURES = 5
WORKER_ARGV: tuple[str, ...] = (
    "uv",
    "run",
    "--locked",
    "--all-packages",
    "python",
    "-m",
    "menumotion_agent.main",
)


def project_uuid(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError as error:
        raise argparse.ArgumentTypeError("--project must be a UUID") from error


def minutes_value(value: str) -> int:
    try:
        minutes = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("--minutes must be an integer") from error
    if not 1 <= minutes <= MAX_MINUTES:
        raise argparse.ArgumentTypeError(f"--minutes must be between 1 and {MAX_MINUTES}")
    return minutes


def api_url(value: str) -> str:
    try:
        parsed = urllib.parse.urlparse(value)
        port = parsed.port
    except ValueError as error:
        raise argparse.ArgumentTypeError("--api must be a local HTTP URL") from error
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise argparse.ArgumentTypeError(
            "--api must be http://127.0.0.1:<port> or http://localhost:<port>"
        )
    if parsed.username is not None or parsed.password is not None:
        raise argparse.ArgumentTypeError("--api must not include credentials")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise argparse.ArgumentTypeError("--api must not include a path, query, or fragment")
    if port is None:
        raise argparse.ArgumentTypeError("--api must include a port")
    return f"http://{parsed.hostname}:{port}"


def session_token(
    api: str,
    project: str,
    opener: Callable[..., Any] = urllib.request.urlopen,
    pool: str = "cpu",
) -> str:
    body = json.dumps({"pool": pool, "project_id": project}).encode()
    request = urllib.request.Request(
        f"{api}/v1/worker-sessions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-MenuMotion-Local-Request": "1",
        },
        method="POST",
    )
    with opener(request, timeout=30) as response:
        payload: Any = json.load(response)
    token = payload.get("token") if isinstance(payload, dict) else None
    if not isinstance(token, str) or not token:
        raise ValueError("worker session response did not include a token")
    return token


def worker_command(token: str) -> tuple[list[str], dict[str, str]]:
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env["MENUMOTION_WORKER_TOKEN"] = token
    return list(WORKER_ARGV), env


def _wait(
    child: Any,
    seconds: float,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> None:
    deadline = clock() + max(0.0, seconds)
    while clock() < deadline and child.poll() is None:
        sleep(min(0.5, deadline - clock()))


def _signal(child: Any, number: int, fallback: Callable[[], None]) -> None:
    """Signal the child's whole process group: the worker runs as `uv run ... python`,
    so stopping only `uv` would orphan the Python worker. The child was started with
    start_new_session=True, so its PID is its own group ID and no other group is hit."""
    pid = getattr(child, "pid", None)
    if isinstance(pid, int) and pid > 0:
        os.killpg(pid, number)
    else:
        fallback()


def _stop(
    child: Any,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> None:
    if child.poll() is not None:
        return
    try:
        _signal(child, signal.SIGTERM, child.terminate)
    except ProcessLookupError:
        return
    deadline = clock() + STOP_GRACE_SECONDS
    while clock() < deadline and child.poll() is None:
        sleep(min(0.5, deadline - clock()))
    if child.poll() is None:
        try:
            _signal(child, signal.SIGKILL, child.kill)
        except ProcessLookupError:
            return
        child.wait()


def run(
    args: argparse.Namespace,
    popen: Callable[..., Any] = subprocess.Popen,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    deadline = clock() + args.minutes * 60
    failures = 0
    child: Any = None
    try:
        while clock() < deadline:
            try:
                token = session_token(args.api, args.project, pool=getattr(args, "pool", "cpu"))
            except (OSError, ValueError) as error:
                failures += 1
                print(
                    f"worker session request failed "
                    f"({failures}/{MAX_CONSECUTIVE_FAILURES}): {type(error).__name__}",
                    file=sys.stderr,
                )
                if failures >= MAX_CONSECUTIVE_FAILURES:
                    return 1
                sleep(RETRY_SECONDS)
                continue
            failures = 0
            argv, env = worker_command(token)
            child = popen(argv, env=env, start_new_session=True)
            # The agent exits on its next lease request after session expiry.
            # Its in-flight job has a separate scoped token and must finish first.
            _wait(child, deadline - clock(), clock, sleep)
            _stop(child, clock, sleep)
            child = None
    except KeyboardInterrupt:
        print("Stopping worker.", file=sys.stderr)
        if child is not None:
            _stop(child, clock, sleep)
        return 0
    return 0


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the local CPU worker, refreshing its token until the budget ends."
    )
    parser.add_argument("--project", required=True, type=project_uuid)
    parser.add_argument("--minutes", type=minutes_value, default=DEFAULT_MINUTES)
    parser.add_argument(
        "--pool", choices=["cpu", "ingest"], default="cpu", help="ingest: upload checks"
    )
    parser.add_argument("--api", type=api_url, default=DEFAULT_API)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
