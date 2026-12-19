"""Fake runner scenarios and the optional live runner's safety preflight."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from scripts.capability_pipeline.baseline import BaselineInfo
from scripts.capability_pipeline.contracts import AttemptState, TaskRequest, Usage
from scripts.capability_pipeline.runner import (
    FakeRunner,
    OpenCodeRunner,
    RunnerError,
    _usage_from_output,
    make_runner,
)


def _git(repo: Path, *args: str) -> None:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "checkout"
    repo.mkdir()
    (repo / "source.txt").write_text("fixture\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "init")
    return repo


def _request(output: Path, scenario: str = "success", model: str = "") -> TaskRequest:
    return TaskRequest(
        task_id="T-01-gap",
        fingerprint="sha256:task",
        handoff_path="/tmp/handoff.json",
        benchmark_paths=(),
        checkout_path="/tmp/checkout",
        output_path=str(output),
        allowed_paths=("scripts/**",),
        allowed_commands=("pytest",),
        required_checks=("pipeline_contracts",),
        stopping_conditions=("stop on failure",),
        expected_deliverables=("patch",),
        timeout_seconds=30,
        max_output_bytes=4096,
        prompt_budget_bytes=4096,
        scenario=scenario,
        model=model,
    )


def _baseline(repo: Path) -> BaselineInfo:
    return BaselineInfo("rev", "sha256:diff", "sha256:baseline", repo, ())


def test_fake_runner_success_and_failure_scenarios(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    runner = FakeRunner()
    success = runner.execute(_request(tmp_path / "out-success"), _baseline(repo))
    assert success.status == AttemptState.SUCCEEDED
    assert Path(success.patch_path).is_file()
    assert Path(success.log_path).is_file()
    stored = json.loads(Path(success.log_path).with_name("result.json").read_text(encoding="utf-8"))
    assert stored["status"] == str(AttemptState.SUCCEEDED)

    failed = runner.execute(_request(tmp_path / "out-failure", "agent_failure"), _baseline(repo))
    assert failed.status == AttemptState.FAILED
    assert failed.patch_path == ""
    assert "deterministic contract failure" in failed.error

    interrupted = runner.execute(
        _request(tmp_path / "out-interrupt", "interrupted"), _baseline(repo)
    )
    assert interrupted.status == AttemptState.INTERRUPTED
    assert runner.reconcile(_request(tmp_path / "out-interrupt")) is None
    reconciled = runner.reconcile(_request(tmp_path / "out-success"))
    assert reconciled is not None
    assert reconciled.status == AttemptState.SUCCEEDED


def test_usage_keeps_unknown_or_records_measured_metadata() -> None:
    unknown = _usage_from_output("no usage here\n", "test")
    assert unknown.input_tokens.value is None
    assert unknown.source.endswith("no usage reported")

    measured = _usage_from_output(
        '{"type":"result","usage":{"input_tokens":12,"output_tokens":7,"cached_tokens":2},"cost":0.5}\n',
        "test",
    )
    assert measured.input_tokens.value == 12
    assert measured.output_tokens.value == 7
    assert measured.cached_tokens.value == 2
    assert measured.cost_usd.value == 0.5


def test_opencode_preflight_checks_installed_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = OpenCodeRunner("opencode")

    def fake_run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if argv[1:] == ["--version"]:
            return subprocess.CompletedProcess(argv, 0, "opencode 1.2.3\n", "")
        return subprocess.CompletedProcess(
            argv, 0, "usage: opencode run --dir --format --model\n", ""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert runner.preflight() == "opencode 1.2.3"
    with pytest.raises(RunnerError, match="explicit --model"):
        runner.execute(_request(Path("/tmp/no-model")), _baseline(Path("/tmp/no-repo")))

    def missing_flags(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            argv, 0, "opencode 9.9.9\n" if argv[1:] == ["--version"] else "usage\n", ""
        )

    monkeypatch.setattr(subprocess, "run", missing_flags)
    with pytest.raises(RunnerError, match="lacks flags"):
        OpenCodeRunner("opencode").preflight()


def test_make_runner_boundary() -> None:
    assert make_runner("fake").name == "fake"
    assert make_runner("opencode", binary="/bin/false").name == "opencode"
    with pytest.raises(RunnerError):
        make_runner("other")
    assert isinstance(FakeRunner(Usage()).usage, Usage)
