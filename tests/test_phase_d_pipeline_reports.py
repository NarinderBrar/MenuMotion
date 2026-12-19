"""CSV exports and reports are honest, human-readable artifacts only."""

from __future__ import annotations

import csv
from pathlib import Path

from scripts.capability_pipeline.artifacts import ArtifactStore
from scripts.capability_pipeline.contracts import (
    AssessmentOutcome,
    AttemptState,
    ExtractionState,
    IdentityState,
    ReviewState,
    TaskState,
    Usage,
)
from scripts.capability_pipeline.reports import build_usage_report, export_csvs, report_all
from scripts.capability_pipeline.state import AttemptRow, PaperRow, StateStore, TaskRow, utc_now


def _seed(tmp_path: Path) -> tuple[StateStore, ArtifactStore, Path]:
    state = StateStore(tmp_path / "state.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    state.initialize("run-1", {"parser": "v1"}, "sha256:catalog")
    state.upsert_paper(
        PaperRow(
            run_id="run-1",
            paper_id="paper-b",
            batch="batch-02",
            collection_id="paper-b",
            domain="Physics",
            title="A paper",
            pdf_path="",
            expected_sha256="",
            observed_sha256="",
            role="development",
            identity_status=IdentityState.VERIFIED,
            extraction_status=ExtractionState.EXTRACTED,
        )
    )
    state.upsert_task(
        TaskRow(
            run_id="run-1",
            task_id="T-01-gap",
            fingerprint="sha256:task",
            gap_key="gap",
            dependent_papers=("paper-b",),
            benchmark_paths=(),
            benchmark_hashes=(),
            allowed_changes=(),
            input_contract=(),
            acceptance=(),
            status=TaskState.TECHNICALLY_VERIFIED,
        )
    )
    state.record_attempt(
        AttemptRow(
            run_id="run-1",
            attempt_id="A-01-abc",
            task_id="T-01-gap",
            runner="fake",
            provider="fake",
            status=AttemptState.SUCCEEDED,
            started_at=utc_now(),
        )
    )
    usage = artifacts.write("usage", Usage().as_dict())
    state.set_attempt_status(
        "run-1", "A-01-abc", AttemptState.SUCCEEDED, usage_path=str(usage.path)
    )
    verification = artifacts.write(
        "verification", {"passed": True, "review_state": str(ReviewState.PENDING)}
    )
    state.record_verification(
        "run-1", "V-1", "T-01-gap", "A-01-abc", "sha256:deps", str(verification.path), False
    )
    return state, artifacts, tmp_path


def test_export_csvs_are_scheduled_state_snapshots(tmp_path: Path) -> None:
    state, _, output = _seed(tmp_path)
    paths = export_csvs("run-1", state, output / "exports")
    with Path(paths["papers"]).open(newline="", encoding="utf-8") as handle:
        paper_rows = list(csv.DictReader(handle))
    assert len(paper_rows) == 1
    assert paper_rows[0]["paper_id"] == "paper-b"
    assert paper_rows[0]["assessment"] == str(AssessmentOutcome.PENDING)
    with Path(paths["tasks"]).open(newline="", encoding="utf-8") as handle:
        task_rows = list(csv.DictReader(handle))
    assert task_rows[0]["status"] == str(TaskState.TECHNICALLY_VERIFIED)
    assert set(Path(paths["verifications"]).read_text(encoding="utf-8").splitlines()) >= {
        "verification_id,task_id,attempt_id,dependencies_hash,stale,created_at"
    }


def test_usage_report_never_invents_costs(tmp_path: Path) -> None:
    state, _, output = _seed(tmp_path)
    result = build_usage_report(run_id="run-1", state=state, output_dir=output)
    report = Path(str(result["path"])).read_text(encoding="utf-8")
    assert "Measured cost (USD): unknown" in report
    assert "savings not computed" in report
    assert "unknown" in (output / "usage.csv").read_text(encoding="utf-8")


def test_report_all_writes_batch_and_json_summaries(tmp_path: Path) -> None:
    state, artifacts, output = _seed(tmp_path)
    inventory = artifacts.write(
        "inventory",
        {"counts": {"papers": 1, "blocked": 0}, "holdout_notes": ["paper-042 is contaminated"]},
    )
    plan = artifacts.write(
        "plan",
        {"counts": {"tasks": 1}, "covered_by_existing": ["paper-b"]},
    )
    assessment = artifacts.write(
        "assessment-summary",
        {"assessments": [{"paper_id": "paper-b", "outcome": "gap_proposed"}]},
    )
    summary = report_all(
        run_id="run-1",
        state=state,
        output_dir=output / "reports",
        inventory_path=inventory.path,
        plan_path=plan.path,
        assessment_path=assessment.path,
    )
    reports = output / "reports"
    assert (reports / "batch_report.md").is_file()
    assert "paper-042 is contaminated" in (reports / "batch_report.md").read_text(encoding="utf-8")
    assert (reports / "report.json").is_file()
    assert (reports / "exports" / "papers.csv").is_file()
    assert summary["review_pending_papers"] == 1
