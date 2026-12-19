"""Transactional state, identity preservation, leases and review gates."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from scripts.capability_pipeline.contracts import (
    AssessmentOutcome,
    AttemptState,
    ExtractionState,
    IdentityState,
    ReviewState,
    TaskState,
)
from scripts.capability_pipeline.state import (
    AttemptRow,
    PaperRow,
    StateError,
    StateStore,
    TaskRow,
    utc_now,
)


def _paper(run_id: str, paper_id: str = "paper-001") -> PaperRow:
    return PaperRow(
        run_id=run_id,
        paper_id=paper_id,
        batch="batch-01",
        collection_id=paper_id,
        domain="Physics",
        title="A source-bound title",
        pdf_path="",
        expected_sha256="",
        observed_sha256="",
        role="development",
        identity_status=IdentityState.UNKNOWN,
        extraction_status=ExtractionState.PENDING,
    )


def _task(run_id: str, status: TaskState = TaskState.READY) -> TaskRow:
    return TaskRow(
        run_id=run_id,
        task_id="T-01-gap",
        fingerprint="sha256:task",
        gap_key="gap",
        dependent_papers=("paper-001",),
        benchmark_paths=(),
        benchmark_hashes=(),
        allowed_changes=(),
        input_contract=(),
        acceptance=(),
        status=status,
    )


def test_run_config_is_immutable_and_catalog_changes_are_events(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.sqlite3")
    store.initialize("run-1", {"parser": "v1"}, "sha256:catalog-1")
    store.initialize("run-1", {"parser": "v1"}, "sha256:catalog-1")
    with pytest.raises(StateError, match="configuration changed"):
        store.initialize("run-1", {"parser": "v2"}, "sha256:catalog-1")
    store.initialize("run-1", {"parser": "v1"}, "sha256:catalog-2")
    assert store.config("run-1")["catalog_digest"] == "sha256:catalog-2"


def test_paper_rerun_preserves_assessment_and_review_status(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.sqlite3")
    paper = _paper("run-1")
    store.upsert_paper(paper)
    store.set_paper_status(
        "run-1",
        paper.paper_id,
        assessment=AssessmentOutcome.GAP_PROPOSED,
        implementation=TaskState.IMPLEMENTED,
        review=ReviewState.ACCEPTED,
    )
    store.upsert_paper(replace(paper, identity_status=IdentityState.VERIFIED))
    current = store.paper("run-1", paper.paper_id)
    assert current is not None
    assert current.identity_status == IdentityState.VERIFIED
    assert current.assessment_status == AssessmentOutcome.GAP_PROPOSED
    assert current.implementation_status == TaskState.IMPLEMENTED
    assert current.review_status == ReviewState.ACCEPTED


def test_task_dedup_and_lease_are_transactional(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.sqlite3")
    assert store.upsert_task(_task("run-1")) == "T-01-gap"
    assert store.upsert_task(_task("run-1")) == "T-01-gap"
    assert len(store.tasks("run-1")) == 1
    now = utc_now()
    assert store.acquire_lease("run-1", "T-01-gap", "owner-a", now, 60)
    assert not store.acquire_lease("run-1", "T-01-gap", "owner-b", now, 60)
    leased = store.task("run-1", "T-01-gap")
    assert leased is not None
    assert leased.status == TaskState.RUNNING
    assert leased.attempt_count == 1
    future = (datetime.fromisoformat(now) + timedelta(seconds=61)).isoformat(timespec="seconds")
    store.set_task_status("run-1", "T-01-gap", TaskState.READY)
    assert store.acquire_lease("run-1", "T-01-gap", "owner-b", future, 60)
    store.release_lease("run-1", "T-01-gap", "owner-b")
    released = store.task("run-1", "T-01-gap")
    assert released is not None
    assert released.lease_owner == ""


def test_attempt_status_and_review_gate(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.sqlite3")
    store.upsert_paper(_paper("run-1"))
    store.upsert_task(_task("run-1", TaskState.TECHNICALLY_VERIFIED))
    store.record_attempt(
        AttemptRow(
            run_id="run-1",
            attempt_id="A-01-abc",
            task_id="T-01-gap",
            runner="fake",
            provider="fake",
            status=AttemptState.RUNNING,
            started_at=utc_now(),
        )
    )
    store.set_attempt_status(
        "run-1", "A-01-abc", AttemptState.SUCCEEDED, finished_at=utc_now(), diff_hash="sha256:diff"
    )
    attempt = store.attempt("run-1", "A-01-abc")
    assert attempt is not None
    assert attempt.status == AttemptState.SUCCEEDED
    assert attempt.diff_hash == "sha256:diff"
    with pytest.raises(StateError, match="reviewer identity"):
        store.record_review("run-1", "R-1", "T-01-gap", ReviewState.ACCEPTED, "", "no identity")
    store.record_review(
        "run-1", "R-2", "T-01-gap", ReviewState.ACCEPTED, "reviewer@example.org", "checked evidence"
    )
    paper = store.paper("run-1", "paper-001")
    assert paper is not None
    assert paper.review_status == ReviewState.ACCEPTED
    reviewed_task = store.task("run-1", "T-01-gap")
    assert reviewed_task is not None
    assert reviewed_task.status == TaskState.ACCEPTED


def test_review_requires_technical_verification(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.sqlite3")
    store.upsert_task(_task("run-1", TaskState.IMPLEMENTED))
    with pytest.raises(StateError, match="technical verification"):
        store.record_review(
            "run-1", "R-3", "T-01-gap", ReviewState.ACCEPTED, "reviewer", "too early"
        )
