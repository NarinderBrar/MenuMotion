import json
import os
import subprocess
import sys

import pytest


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", None])
def test_ci_gate_rejects_unsuccessful_prerequisite(result: str | None) -> None:
    environment = dict(
        os.environ,
        NEEDS_JSON=json.dumps(
            {
                "check": {"result": "success"},
                "secrets": {"result": result},
            }
        ),
    )
    process = subprocess.run(
        [sys.executable, "scripts/check_ci_gate.py"],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode != 0
    assert "secrets" in process.stderr


def test_ci_gate_accepts_only_successful_prerequisites() -> None:
    environment = dict(
        os.environ,
        NEEDS_JSON=json.dumps(
            {
                "check": {"result": "success"},
                "secrets": {"result": "success"},
            }
        ),
    )
    process = subprocess.run(
        [sys.executable, "scripts/check_ci_gate.py"],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode == 0


def test_ci_gate_rejects_missing_results() -> None:
    process = subprocess.run(
        [sys.executable, "scripts/check_ci_gate.py"],
        env=dict(os.environ, NEEDS_JSON="{}"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert process.returncode != 0
