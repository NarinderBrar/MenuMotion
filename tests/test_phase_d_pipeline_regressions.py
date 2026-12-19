"""Regressions for controller defects found in review: verification target, repair,
re-planning, cache scope, crash recovery, allowlists, usage and artifact pointers."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from scripts.capability_pipeline import controller as controller_module
from scripts.capability_pipeline.baseline import BaselineError, disallowed_paths
from scripts.capability_pipeline.contracts import (
    AttemptState,
    PipelineLimits,
    ReviewState,
    TaskState,
)
from scripts.capability_pipeline.controller import Pipeline, PipelineError
from scripts.capability_pipeline.planning import ALLOWED_CHANGES
from scripts.capability_pipeline.runner import FakeRunner, _usage_from_output
from scripts.capability_pipeline.state import StateError
from test_phase_d_pipeline_cli import _fixture

RUN = "r"


def _pipeline(tmp_path: Path, *, checks: dict[str, object] | None = None) -> Pipeline:
    repo, collection, cache = _fixture(tmp_path)
    if checks is not None:
        path = repo / "docs" / "benchmarks" / "phase_d_pipeline" / "checks_v1.json"
        path.write_text(json.dumps({"version": "phase-d-checks-v1", "checks": checks}))
    pipeline = Pipeline(run_id=RUN, repo_root=repo, cache_root=cache, collection_dir=collection)
    pipeline.inventory()
    pipeline.assess()
    pipeline.plan()
    return pipeline


def _task_id(pipeline: Pipeline) -> str:
    live = [t for t in pipeline.state.tasks(RUN) if t.status != TaskState.STALE]
    assert len(live) == 1
    return live[0].task_id


def _text(pipeline: Pipeline) -> Path:
    return pipeline.collection_dir / "text" / "Physics" / "source.txt"


def test_verification_runs_in_the_isolated_checkout_with_the_patch(tmp_path: Path) -> None:
    # Passes only where the fake runner's patch exists: the isolated checkout,
    # never the user's working tree.
    probe = (
        "import pathlib, sys; "
        "sys.exit(0 if pathlib.Path('docs/benchmarks/phase_d_pipeline/fake-result.txt')"
        ".is_file() else 1)"
    )
    pipeline = _pipeline(
        tmp_path, checks={"patch_present": {"argv": ["python", "-c", probe], "required": True}}
    )
    task_id = _task_id(pipeline)
    assert not (pipeline.repo_root / "docs/benchmarks/phase_d_pipeline/fake-result.txt").exists()
    assert pipeline.run_task(task_id)["status"] == "succeeded"
    result = pipeline.verify(task_id)
    assert result["passed"] is True
    task = pipeline.state.task(RUN, task_id)
    assert task is not None and task.status == TaskState.TECHNICALLY_VERIFIED


def test_verification_refuses_a_checkout_changed_after_the_attempt(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)
    pipeline.run_task(task_id)
    [attempt] = pipeline.state.attempts(RUN, task_id)
    (Path(attempt.checkout_path) / "docs" / "tampered.txt").write_text("late edit\n")
    with pytest.raises(Exception, match="no longer matches the recorded patch"):
        pipeline.verify(task_id)


def test_required_list_check_fails_when_the_patch_has_no_tests(tmp_path: Path) -> None:
    pipeline = _pipeline(
        tmp_path,
        checks={
            "changed_tests": {
                "argv": ["python", "-m", "pytest", "-q", "{changed_tests}"],
                "required": True,
                "if_empty": "fail",
            }
        },
    )
    task_id = _task_id(pipeline)
    pipeline.run_task(task_id)
    result: Any = pipeline.verify(task_id)
    assert result["passed"] is False
    assert "no files for {changed_tests}" in result["commands"]["changed_tests"]["reason"]


def test_reverification_marks_only_older_records_stale(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)
    pipeline.run_task(task_id)
    pipeline.verify(task_id)
    pipeline.state.set_task_status(RUN, task_id, TaskState.IMPLEMENTED)
    pipeline.checks_path.write_text(
        json.dumps(
            {
                "version": "phase-d-checks-v1",
                "checks": {"noop": {"argv": ["python", "-c", "pass"], "required": True}},
            }
        )
    )
    second = pipeline.verify(task_id)
    assert second["superseded_verifications"] == 1
    rows = pipeline.state.verifications(RUN)
    assert [row["stale"] for row in rows] == [1, 0]


def test_targeted_repair_runs_after_a_failed_attempt(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)
    assert pipeline.run_task(task_id, scenario="agent_failure")["status"] == "failed"
    assert pipeline.run_task(task_id, scenario="success")["status"] == "succeeded"
    with pytest.raises(PipelineError, match="is implemented"):
        pipeline.run_task(task_id)


def test_repair_exhaustion_stops_further_attempts(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)
    pipeline.run_task(task_id, scenario="agent_failure")
    pipeline.run_task(task_id, scenario="repair_exhaustion")
    with pytest.raises(PipelineError, match="exhausted"):
        pipeline.run_task(task_id)
    task = pipeline.state.task(RUN, task_id)
    assert task is not None and "repair attempts exhausted" in task.last_error


def test_replanning_after_a_source_change_supersedes_instead_of_crashing(
    tmp_path: Path,
) -> None:
    pipeline = _pipeline(tmp_path)
    old_id = _task_id(pipeline)
    _text(pipeline).write_text(_text(pipeline).read_text() + "Calibration table updated.\n")
    pipeline.inventory()
    pipeline.assess()
    result: Any = pipeline.plan()
    new_id = _task_id(pipeline)
    assert new_id != old_id
    assert result["counts"]["superseded"] == 1
    old = pipeline.state.task(RUN, old_id)
    assert old is not None and old.status == TaskState.STALE


def test_one_changed_paper_does_not_invalidate_other_assessments(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    _text(pipeline).write_text(_text(pipeline).read_text() + "Calibration table updated.\n")
    pipeline.inventory()
    result = pipeline.assess()
    assert result["created"] == 1  # paper-b changed
    assert result["reused"] == 1  # paper-a untouched


def test_stage_pointers_follow_the_latest_run_not_file_mtimes(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    first = pipeline.state.pointer(RUN, "inventory")
    original = _text(pipeline).read_text()
    _text(pipeline).write_text(original + "Calibration table updated.\n")
    pipeline.inventory()
    _text(pipeline).write_text(original)
    pipeline.inventory()  # identical content to the first run: a no-op artifact write
    assert pipeline.state.pointer(RUN, "inventory") == first


def test_baseline_failure_releases_the_claim_without_consuming_an_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)

    def broken(**_: object) -> object:
        raise BaselineError("diff does not apply")

    monkeypatch.setattr(controller_module, "capture_baseline", broken)
    with pytest.raises(BaselineError):
        pipeline.run_task(task_id)
    task = pipeline.state.task(RUN, task_id)
    assert task is not None
    assert (task.status, task.attempt_count, task.lease_owner) == (TaskState.READY, 0, "")


def test_resume_never_reclaims_a_live_lease_and_releases_expired_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)

    def killed(self: FakeRunner, request: object, baseline: object) -> object:
        raise KeyboardInterrupt  # controller dies mid-run; no completion marker

    monkeypatch.setattr(FakeRunner, "execute", killed)
    with pytest.raises(KeyboardInterrupt):
        pipeline.run_task(task_id)
    monkeypatch.undo()

    resumed: Any = pipeline.resume()
    assert resumed["interrupted"] == [] and len(resumed["still_leased"]) == 1
    with pytest.raises(PipelineError):
        pipeline.run_task(task_id)  # no duplicate agent while the lease is live

    with sqlite3.connect(pipeline.state.path) as conn:
        conn.execute("UPDATE tasks SET lease_until='2000-01-01T00:00:00+00:00'")
    resumed = pipeline.resume()
    assert len(resumed["interrupted"]) == 1
    [attempt] = pipeline.state.attempts(RUN, task_id)
    assert attempt.status == AttemptState.INTERRUPTED


def test_resume_releases_a_claim_abandoned_before_the_attempt_started(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)
    assert pipeline.state.acquire_lease(RUN, task_id, "dead-owner", "2000-01-01T00:00:00+00:00", 1)
    resumed = pipeline.resume()
    assert resumed["orphaned_claims_released"] == [task_id]
    task = pipeline.state.task(RUN, task_id)
    assert task is not None and (task.status, task.attempt_count) == (TaskState.READY, 0)


def test_patch_outside_the_allowlist_fails_the_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)
    original = FakeRunner.execute

    def escaping(self: FakeRunner, request: object, baseline: object) -> object:
        target = Path(str(baseline.path)) / "scripts" / "phase_d_pipeline" / "controller.py"  # type: ignore[attr-defined]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# agent edited its own judge\n")
        return original(self, request, baseline)  # type: ignore[arg-type]

    monkeypatch.setattr(FakeRunner, "execute", escaping)
    result = pipeline.run_task(task_id)
    assert result["status"] == "failed"
    assert "outside the task allowlist" in str(result["error"])


def test_allowlist_covers_capability_code_but_not_the_pipeline() -> None:
    allowed = disallowed_paths(
        (
            "services/agent/src/menumotion_agent/adapters/manim/new_template.py",
            "services/api/src/menumotion_api/planner/catalog.py",
            "tests/test_new_template.py",
            "docs/benchmarks/Phase_D_New_v1.json",
        ),
        ALLOWED_CHANGES,
    )
    assert allowed == []
    assert disallowed_paths(
        ("scripts/phase_d_pipeline/controller.py", ".env", "Makefile"), ALLOWED_CHANGES
    ) == ["scripts/phase_d_pipeline/controller.py", ".env", "Makefile"]


def test_review_rules(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    task_id = _task_id(pipeline)
    pipeline.run_task(task_id)
    pipeline.verify(task_id)
    pipeline.record_review(task_id, status=ReviewState.ACCEPTED, reviewer="r", rationale="ok")
    with pytest.raises(StateError, match="already accepted"):
        pipeline.record_review(
            task_id, status=ReviewState.CHANGES_REQUESTED, reviewer="r", rationale="no"
        )


def test_changing_limits_does_not_invalidate_the_run(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    again = Pipeline(
        run_id=RUN,
        repo_root=pipeline.repo_root,
        cache_root=pipeline.run_dir.parent,
        collection_dir=pipeline.collection_dir,
        limits=PipelineLimits(timeout_seconds=999),
    )
    status: Any = again.status()
    assert status["counts"]["tasks"] == 1


def test_usage_sums_every_step_and_reads_nested_cache_tokens() -> None:
    stdout = "\n".join(
        [
            '{"type":"step_finish","part":{"tokens":{"input":10,"output":3,'
            '"cache":{"read":4}},"cost":0.1}}',
            "not json",
            '{"type":"step_finish","part":{"tokens":{"input":5,"output":2,'
            '"cache":{"read":1}},"cost":0.2}}',
        ]
    )
    usage = _usage_from_output(stdout, "test")
    assert usage.input_tokens.value == 15
    assert usage.output_tokens.value == 5
    assert usage.cached_tokens.value == 5
    assert usage.cost_usd.value == pytest.approx(0.3)
    assert "2 usage events" in usage.source


def test_untracked_sources_reach_the_isolated_checkout(tmp_path: Path) -> None:
    pipeline = _pipeline(tmp_path)
    new_module = pipeline.repo_root / "scripts" / "new_untracked.py"
    new_module.parent.mkdir(parents=True, exist_ok=True)
    new_module.write_text("VALUE = 1\n")
    (pipeline.repo_root / ".env").write_text("SECRET=1\n")
    task_id = _task_id(pipeline)
    pipeline.run_task(task_id)
    [attempt] = pipeline.state.attempts(RUN, task_id)
    checkout = Path(attempt.checkout_path)
    assert (checkout / "scripts" / "new_untracked.py").is_file()
    assert not (checkout / ".env").exists()
