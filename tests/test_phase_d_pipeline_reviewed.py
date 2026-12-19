"""Reviewed inputs: registered sources and agent assessments kept in the repository."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from scripts.capability_pipeline.contracts import TaskState
from scripts.capability_pipeline.controller import Pipeline
from scripts.capability_pipeline.reviewed import ReviewedInputError
from test_phase_d_pipeline_cli import _fixture

RUN = "reviewed"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _setup(tmp_path: Path, *, template: str = "equation_build@1") -> tuple[Pipeline, Path]:
    repo, collection, cache = _fixture(tmp_path)
    source = repo / ".cache" / "sources" / "paper-b" / "data.csv"
    source.parent.mkdir(parents=True)
    source.write_text("t,v\n0,1\n1,2\n")
    root = repo / "docs" / "benchmarks" / "phase_d_batch_02"
    (root / "assessments").mkdir(parents=True)
    (root / "sources.json").write_text(
        json.dumps(
            {
                "schema": "phase-d-pipeline/registered-sources-v1",
                "sources": [
                    {
                        "source_id": "paper-b:data",
                        "paper_id": "paper-b",
                        "kind": "dataset",
                        "format": "csv",
                        "local_path": ".cache/sources/paper-b/data.csv",
                        "sha256": _sha(source),
                        "url": "https://example.org/data.csv",
                        "version": "v1",
                        "licence": "CC0",
                        "provenance": "fixture",
                    }
                ],
            }
        )
    )
    text = collection / "text" / "Physics" / "source.txt"
    (root / "assessments" / "paper-b.json").write_text(
        json.dumps(
            {
                "schema": "phase-d-pipeline/reviewed-assessment-v1",
                "paper_id": "paper-b",
                "outcome": "gap_proposed",
                "assessor": "test",
                "assessed_at": "2026-11-18",
                "evidence": [
                    {
                        "kind": "text",
                        "path": "text/Physics/source.txt",
                        "sha256": _sha(text),
                        "locator": "line 1",
                        "description": "methods mention calibration",
                    },
                    {
                        "kind": "source",
                        "source_id": "paper-b:data",
                        "locator": "rows 1-2",
                        "description": "supplied trace",
                    },
                ],
                "supported_needs": [{"template": template, "use": "equations"}],
                "gaps": [
                    {
                        "gap_key": "fixture_gap",
                        "reason": "no template",
                        "required_sources": ["paper-b:data"],
                        "missing_inputs": [],
                    }
                ],
                "missing_inputs": [],
                "fallback": "original figures",
            }
        )
    )
    pipeline = Pipeline(run_id=RUN, repo_root=repo, cache_root=cache, collection_dir=collection)
    return pipeline, source


def _run(pipeline: Pipeline) -> list[Any]:
    pipeline.inventory()
    pipeline.assess()
    pipeline.plan()
    return [task for task in pipeline.state.tasks(RUN) if task.status != TaskState.STALE]


def test_reviewed_gap_with_downloaded_source_becomes_a_ready_task(tmp_path: Path) -> None:
    pipeline, _ = _setup(tmp_path)
    [task] = _run(pipeline)  # real inputs present: straight to verified, no placeholder
    assert task.gap_key == "fixture_gap"
    assert task.ladder_target == "verified"
    assert task.status == TaskState.READY
    paper = pipeline.state.paper(RUN, "paper-b")
    assert paper is not None and str(paper.assessment_status) == "gap_proposed"


def test_altered_source_downgrades_the_assessment_and_blocks_the_task(tmp_path: Path) -> None:
    pipeline, source = _setup(tmp_path)
    _run(pipeline)
    source.write_text("t,v\n0,999\n")
    tasks = {task.ladder_target: task for task in _run(pipeline)}
    assert tasks["verified"].status == TaskState.BENCHMARK_READY
    assert "hash_mismatch" in tasks["verified"].last_error
    # The template itself can still be built as a placeholder.
    assert tasks["placeholder"].status == TaskState.READY
    paper = pipeline.state.paper(RUN, "paper-b")
    assert paper is not None and str(paper.assessment_status) == "stale"


def test_changed_paper_text_makes_the_reviewed_assessment_stale(tmp_path: Path) -> None:
    pipeline, _ = _setup(tmp_path)
    text = pipeline.collection_dir / "text" / "Physics" / "source.txt"
    text.write_text(text.read_text() + "Revised.\n")
    _run(pipeline)
    paper = pipeline.state.paper(RUN, "paper-b")
    assert paper is not None and str(paper.assessment_status) == "stale"


def test_unknown_template_is_rejected(tmp_path: Path) -> None:
    pipeline, _ = _setup(tmp_path, template="imaginary@9")
    pipeline.inventory()
    with pytest.raises(ReviewedInputError, match="absent from the catalog"):
        pipeline.assess()


def test_missing_local_copy_is_reported_not_trusted(tmp_path: Path) -> None:
    pipeline, source = _setup(tmp_path)
    source.unlink()
    result: Any = pipeline.inventory()
    assert result["counts"]["blocked"] >= 1
    sources = [item for item in pipeline.state.sources(RUN) if item.get("local_path")]
    assert sources[0]["availability"] == "unavailable_locally"


def test_tracker_export_keeps_completion_levels_separate(tmp_path: Path) -> None:
    pipeline, _ = _setup(tmp_path)
    _run(pipeline)
    output = tmp_path / "tracker.csv"
    pipeline.export_tracker(batch="batch-02", output=output)
    [row] = list(csv.DictReader(output.open()))
    assert row["batch_id"] == "D2-01"
    assert row["text_review"] == "agent_reviewed"
    assert row["source_assessment"] == "gap_proposed"
    assert row["task_status"] == "verified: ready"
    assert row["render_verification"] == "not_started"
    assert row["author_acceptance"] == "pending"
    assert row["full_workflow"] == "pending_phase_e"


def test_placeholder_is_stable_until_real_inputs_arrive(tmp_path: Path) -> None:
    pipeline, source = _setup(tmp_path)
    data = source.read_text()
    source.unlink()
    first = {task.ladder_target: task for task in _run(pipeline)}
    placeholder_id = first["placeholder"].task_id
    benchmark = json.loads(Path(first["placeholder"].benchmark_paths[0]).read_text())["payload"]
    assert benchmark["fixture_policy"]["label"].startswith("illustrative")
    assert "paper-b" in benchmark["suggested_by"]

    source.write_text("t,v\n5,5\n")  # still not the registered file: still missing
    again = {task.ladder_target: task for task in _run(pipeline)}
    assert again["placeholder"].task_id == placeholder_id

    source.write_text(data)  # the registered input arrives
    final = {task.ladder_target: task for task in _run(pipeline)}
    assert set(final) == {"verified"} and final["verified"].status == TaskState.READY
    old = pipeline.state.task(RUN, placeholder_id)
    assert old is not None and old.status == TaskState.STALE


def test_older_state_databases_gain_the_ladder_column(tmp_path: Path) -> None:
    import sqlite3

    from scripts.capability_pipeline.state import StateStore

    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE tasks (run_id TEXT NOT NULL, task_id TEXT PRIMARY KEY, "
            "fingerprint TEXT NOT NULL, gap_key TEXT NOT NULL, dependent_papers TEXT NOT NULL, "
            "benchmark_paths TEXT NOT NULL, benchmark_hashes TEXT NOT NULL, "
            "allowed_changes TEXT NOT NULL, input_contract TEXT NOT NULL, "
            "acceptance TEXT NOT NULL, status TEXT NOT NULL, attempt_count INTEGER NOT NULL, "
            "lease_owner TEXT NOT NULL, lease_until TEXT NOT NULL, handoff_path TEXT NOT NULL, "
            "last_error TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
            "UNIQUE (run_id, fingerprint))"
        )
        conn.execute(
            "INSERT INTO tasks VALUES ('r','T-1','f','g','[]','[]','[]','[]','[]','[]',"
            "'ready',0,'','','','','t','t')"
        )
    task = StateStore(path).task("r", "T-1")
    assert task is not None and task.ladder_target == "verified"
