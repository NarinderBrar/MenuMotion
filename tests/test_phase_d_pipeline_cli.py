"""End-to-end offline CLI flow from read-only collection to human review."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from scripts.capability_pipeline.__main__ import main
from scripts.capability_pipeline.contracts import ReviewState, TaskState

MANIFEST_HEADER = (
    "collection_id,domain,title,split,doi,repository_id,version,license,sha256,pdf_path,paper_url\n"
)
FIRST_HEADER = (
    "batch_id,collection_id,title,domain,pdf_path,pdf_sha256,"
    "phase_d_status,capability_focus,missing_inputs\n"
)


def _fixture(tmp_path: Path, *, missing_input_hint: str = "") -> tuple[Path, Path, Path]:
    repo = tmp_path / "repo"
    (repo / "docs" / "benchmarks" / "phase_d_pipeline").mkdir(parents=True)
    (repo / "scripts" / "capability_pipeline").mkdir(parents=True)
    (repo / "scripts" / "capability_pipeline" / "Phase_D_Agent_Handoff_Plan.md").write_text(
        "| D2 ID | Collection ID | Domain | Theme | Paper | Capability target | Why | Use |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
        "| D2-01 | paper-b | Physics | Theme B | Cached paper | "
        "calibration and units | evidence | development |\n",
        encoding="utf-8",
    )
    (repo / "docs" / "benchmarks" / "Phase_D_10_Papers.csv").write_text(
        FIRST_HEADER
        + (
            "D1-01,paper-a,Original paper,Physics,/tmp/missing.pdf,sha256:" + "0" * 64 + ","
            "tracked,mesh and trajectory,source only\n"
        ),
        encoding="utf-8",
    )
    (repo / "docs" / "benchmarks" / "phase_d_pipeline" / "capability_rules_v1.json").write_text(
        json.dumps(
            {
                "version": "capability-rules-v1",
                "rules": [
                    {
                        "gap_key": "calibration_and_units",
                        "keywords": ["calibration", "units"],
                        "templates": [],
                        "required_params": [],
                        "supported": "bounded presentation",
                        "unsupported": "inferred measurement",
                        "missing_input_hint": missing_input_hint,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (repo / "docs" / "benchmarks" / "phase_d_pipeline" / "checks_v1.json").write_text(
        json.dumps({"version": "phase-d-checks-v1", "checks": {}}), encoding="utf-8"
    )
    collection = tmp_path / "collection"
    (collection / "papers").mkdir(parents=True)
    (collection / "text" / "Physics").mkdir(parents=True)
    pdf = collection / "papers" / "source.pdf"
    pdf.write_bytes(b"%PDF-1.4 CLI fixture\n")
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    (collection / "manifest.csv").write_text(
        MANIFEST_HEADER
        + (
            f"paper-b,Physics,Cached paper,development,10.1/cli,repo-cli,v1,CC0,"
            f"sha256:{digest},papers/source.pdf,https://example.org/cli\n"
        ),
        encoding="utf-8",
    )
    (collection / "text" / "Physics" / "source.txt").write_text(
        "Methods. Calibration and units are described here.\nData availability: see repository.\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Phase D Test",
            "-c",
            "user.email=phase-d@example.org",
            "commit",
            "-qm",
            "fixture",
        ],
        check=True,
    )
    return repo, collection, tmp_path / "cache"


def test_cli_inventory_assess_plan_run_verify_review_and_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, collection, cache = _fixture(tmp_path)
    base = [
        "--run-id",
        "cli-run",
        "--repo-root",
        str(repo),
        "--cache-root",
        str(cache),
        "--collection-dir",
        str(collection),
        "--json",
    ]

    def call(*args: str) -> dict[str, Any]:
        capsys.readouterr()
        assert main([*base, *args]) == 0
        out = capsys.readouterr().out
        payload: dict[str, Any] = json.loads(out)
        return payload

    inventory = call("inventory")
    assert inventory["counts"]["papers"] == 2
    assessed = call("assess")
    assert assessed["counts"] == {"gap_proposed": 1, "blocked_missing_input": 1}
    plan = call("plan")
    assert plan["counts"]["tasks"] == 1
    assert plan["counts"]["ready"] == 1
    [task] = call("status")["tasks"]
    task_id = str(task["task_id"])
    assert task_id.startswith("T-calibration_and_units-")

    assert main([*base, "run-task", "--task", task_id, "--runner", "opencode"]) == 1
    capsys.readouterr()

    execution = call("run-task", "--task", task_id, "--runner", "fake")
    assert execution["status"] == "succeeded"
    verified = call("verify", "--task", task_id)
    assert verified["passed"] is True
    reviewed = call(
        "record-review",
        "--task",
        task_id,
        "--status",
        "accepted",
        "--reviewer",
        "reviewer@example.org",
        "--rationale",
        "evidence reviewed",
    )
    assert reviewed["status"] == str(ReviewState.ACCEPTED)
    report = call("report")
    assert report["summary"]["review_pending_papers"] == 1
    assert Path(str(report["summary"]["batch"]["path"])).is_file()
    status = call("status")
    assert status["counts"]["papers"] == 2
    assert str(TaskState.ACCEPTED) in status["counts"]["task_states"] or any(
        task["status"] == str(TaskState.ACCEPTED) for task in status["tasks"]
    )


def test_blocked_gaps_become_tasks_waiting_on_inputs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, collection, cache = _fixture(tmp_path, missing_input_hint="numeric source")
    base = [
        "--run-id",
        "blocked-run",
        "--repo-root",
        str(repo),
        "--cache-root",
        str(cache),
        "--collection-dir",
        str(collection),
        "--json",
    ]

    def call(*args: str) -> dict[str, Any]:
        capsys.readouterr()
        assert main([*base, *args]) == 0
        payload: dict[str, Any] = json.loads(capsys.readouterr().out)
        return payload

    call("inventory")
    assessed = call("assess")
    assert assessed["counts"] == {"blocked_missing_input": 2}
    plan = call("plan")
    assert plan["counts"] == {
        "tasks": 2,
        "gaps": 1,
        "benchmarks": 2,
        "ready": 1,
        "placeholder_tasks": 1,
        "blocked_inputs": 1,
        "covered": 0,
        "blocked_assessments": 2,
        "superseded": 0,
        "unreviewed_hints": 0,
    }
    tasks = {task["ladder_target"]: task for task in call("status")["tasks"]}
    # Template-first: missing real data blocks verification, not the placeholder.
    assert tasks["placeholder"]["status"] == str(TaskState.READY)
    assert tasks["verified"]["status"] == str(TaskState.BENCHMARK_READY)
    assert "numeric source" in tasks["verified"]["last_error"]
    capsys.readouterr()
    assert main([*base, "run-task", "--task", str(tasks["verified"]["task_id"])]) == 1
    assert "waiting on inputs" in capsys.readouterr().err
