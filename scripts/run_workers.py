"""Start a host worker for every project with waiting jobs (local MVP convenience).

Workers are project-scoped (one session token per project and pool), so a fresh
upload used to sit at "Files are being checked" until someone ran `make worker`.
This loop watches the queue and starts `scripts.run_worker` for each project and
pool that has queued work, then lets each worker end after its time budget.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from typing import Any

POOLS = ("ingest", "cpu")
POLL_SECONDS = 3.0

Key = tuple[str, str, int]


def slots(pairs: set[tuple[str, str]], parallel: int) -> set[Key]:
    """CPU work (renders, joining, voice) gets `parallel` workers per project; upload
    checks get one. The queue leases with SKIP LOCKED, so workers never share a job."""
    return {
        (project, pool, slot)
        for project, pool in pairs
        for slot in range(parallel if pool == "cpu" else 1)
    }


def waiting(store: Any) -> set[tuple[str, str]]:
    with store.connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT project_id, pool FROM jobs WHERE status='queued' "
            "AND pool = ANY(%s) AND available_at <= now() "
            "AND (attempt_count=0 OR deadline > now())",
            (list(POOLS),),
        ).fetchall()
    return {(str(row["project_id"]), str(row["pool"])) for row in rows}


def worker_argv(project: str, pool: str, slot: int, minutes: int) -> list[str]:
    return [
        sys.executable,
        "-m",
        "scripts.run_worker",
        "--project",
        project,
        "--pool",
        pool,
        "--minutes",
        str(minutes),
    ]


def step(
    running: dict[Key, Any],
    wanted: Iterable[Key],
    minutes: int,
    popen: Callable[..., Any] = subprocess.Popen,
) -> list[Key]:
    """Reap finished workers and start one for each waiting key; returns started keys."""
    for key in [key for key, child in running.items() if child.poll() is not None]:
        del running[key]
    started = []
    for key in sorted(set(wanted) - set(running)):
        env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
        running[key] = popen(worker_argv(*key, minutes), env=env, start_new_session=True)
        started.append(key)
    return started


def stop_all(running: dict[Key, Any]) -> None:
    for child in running.values():
        if child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--minutes", type=int, default=15, help="time budget per started worker (1-240)"
    )
    parser.add_argument("--parallel", type=int, default=3, help="CPU workers per project (1-6)")
    args = parser.parse_args()
    if not 1 <= args.minutes <= 240:
        parser.error("--minutes must be 1-240")
    if not 1 <= args.parallel <= 6:
        parser.error("--parallel must be 1-6")

    from scripts.build_local_evidence import local_store

    store = local_store()
    running: dict[Key, Any] = {}

    def terminate(signum: int, frame: object) -> None:
        raise KeyboardInterrupt  # a plain `kill` also stops the started workers

    signal.signal(signal.SIGTERM, terminate)
    print("Watching the job queue; workers start when a project has waiting jobs.", flush=True)
    try:
        while True:
            try:
                wanted = slots(waiting(store), args.parallel)
            except Exception as error:  # database restarting: keep watching
                print(f"queue unavailable: {error}", flush=True)
                wanted = set()
            for project, pool, slot in step(running, wanted, args.minutes):
                print(f"started {pool} worker {slot + 1} for {project}", flush=True)
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        pass
    finally:
        stop_all(running)


if __name__ == "__main__":
    main()
