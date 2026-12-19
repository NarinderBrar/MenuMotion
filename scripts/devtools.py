"""Shared helpers for compact developer tooling (verify, rebuild, lanes, worker).

Pattern adopted from the RobotLens E2E orchestrator: run a bounded command and return a
short structured summary (status, duration, key counts, a few failure lines) instead of
the full output, so people and agents read one line per check.
"""

import os
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
Summarizer = Callable[[str, int], tuple[str, list[str]]]
CLEAN_ENV = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}


@dataclass
class Outcome:
    name: str
    ok: bool
    seconds: float
    summary: str
    details: list[str] = field(default_factory=list)
    timed_out: bool = False

    def line(self) -> str:
        status = "TIMEOUT" if self.timed_out else ("PASS" if self.ok else "FAIL")
        return f"{status:<7} {self.name:<18} {self.summary} ({self.seconds:.0f}s)"


def run(
    name: str,
    argv: list[str],
    summarize: Summarizer,
    *,
    timeout: int = 1200,
    cwd: Path = ROOT,
) -> Outcome:
    started = time.monotonic()
    try:
        completed = subprocess.run(
            argv,
            cwd=cwd,
            env=CLEAN_ENV,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        output = (error.stdout or "") if isinstance(error.stdout, str) else ""
        return Outcome(name, False, time.monotonic() - started, "timed out", tail(output), True)
    except FileNotFoundError:
        return Outcome(name, False, 0.0, f"{argv[0]} not found")
    output = completed.stdout + "\n" + completed.stderr
    summary, details = summarize(output, completed.returncode)
    return Outcome(name, completed.returncode == 0, time.monotonic() - started, summary, details)


def tail(text: str, lines: int = 8) -> list[str]:
    kept = [line.rstrip() for line in text.splitlines() if line.strip()]
    return [line[:200] for line in kept[-lines:]]


def last_match(pattern: str, text: str) -> str | None:
    found = re.findall(pattern, text, flags=re.MULTILINE)
    return found[-1] if found else None
