from typing import Any

from scripts import run_workers


class FakeChild:
    def __init__(self, done: bool = False) -> None:
        self.done = done
        self.pid = 0

    def poll(self) -> int | None:
        return 0 if self.done else None


def test_cpu_work_gets_parallel_workers_and_uploads_get_one() -> None:
    wanted = run_workers.slots({("p1", "cpu"), ("p1", "ingest")}, 3)
    assert sorted(wanted) == [
        ("p1", "cpu", 0),
        ("p1", "cpu", 1),
        ("p1", "cpu", 2),
        ("p1", "ingest", 0),
    ]


def test_step_starts_one_worker_per_slot_and_not_twice() -> None:
    calls: list[list[str]] = []

    def popen(argv: list[str], **_: Any) -> FakeChild:
        calls.append(argv)
        return FakeChild()

    running: dict[run_workers.Key, Any] = {}
    wanted = run_workers.slots({("p1", "cpu"), ("p2", "ingest")}, 2)
    started = run_workers.step(running, wanted, 15, popen)
    assert sorted(started) == sorted(wanted)
    assert all(["--minutes", "15"] == argv[-2:] for argv in calls)
    assert run_workers.step(running, wanted, 15, popen) == []
    assert len(calls) == 3


def test_step_reaps_finished_workers_and_restarts_if_still_waiting() -> None:
    key = ("p1", "cpu", 0)
    running: dict[run_workers.Key, Any] = {key: FakeChild(done=True)}
    assert run_workers.step(running, {key}, 5, lambda argv, **_: FakeChild()) == [key]
    assert run_workers.step(running, set(), 5, lambda argv, **_: FakeChild()) == []
    assert key in running
