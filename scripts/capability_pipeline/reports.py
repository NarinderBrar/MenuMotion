"""Human-readable CSV exports and honest batch/usage reports.

CSV files are exports only; the pipeline never schedules from them.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scripts.capability_pipeline.artifacts import artifact_payload
from scripts.capability_pipeline.contracts import (
    AssessmentOutcome,
    AttemptState,
    ReviewState,
    Usage,
    UsageKind,
)
from scripts.capability_pipeline.state import StateStore


def _write_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in columns})
    return str(path)


def export_csvs(run_id: str, state: StateStore, output_dir: Path) -> dict[str, str]:
    papers = [paper.as_dict() for paper in state.papers(run_id)]
    tasks = [task.as_dict() for task in state.tasks(run_id)]
    attempts = [attempt.as_dict() for attempt in state.attempts(run_id)]
    paths = {
        "papers": _write_csv(
            output_dir / "papers.csv",
            [
                "paper_id",
                "batch",
                "collection_id",
                "domain",
                "title",
                "pdf_path",
                "expected_sha256",
                "observed_sha256",
                "role",
                "identity",
                "extraction",
                "assessment",
                "implementation",
                "verification",
                "review",
                "last_error",
                "updated_at",
            ],
            papers,
        ),
        "tasks": _write_csv(
            output_dir / "tasks.csv",
            [
                "task_id",
                "gap_key",
                "ladder_target",
                "fingerprint",
                "dependent_papers",
                "status",
                "attempt_count",
                "lease_owner",
                "last_error",
            ],
            tasks,
        ),
        "attempts": _write_csv(
            output_dir / "attempts.csv",
            [
                "attempt_id",
                "task_id",
                "runner",
                "provider",
                "status",
                "baseline_hash",
                "diff_hash",
                "started_at",
                "finished_at",
                "error",
                "repair_of",
            ],
            attempts,
        ),
        "verifications": _write_csv(
            output_dir / "verifications.csv",
            [
                "verification_id",
                "task_id",
                "attempt_id",
                "dependencies_hash",
                "stale",
                "created_at",
            ],
            [
                {key: str(value) for key, value in row.items()}
                for row in state.verifications(run_id)
            ],
        ),
        "reviews": _write_csv(
            output_dir / "reviews.csv",
            ["review_id", "task_id", "status", "reviewer", "rationale", "created_at"],
            [{key: str(value) for key, value in row.items()} for row in state.reviews(run_id)],
        ),
    }
    return paths


def _string_list(value: object) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item) for item in value]


def _counts(items: Sequence[Any], key: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for item in items:
        if isinstance(item, dict):
            value = str(item.get(key, "unknown"))
            result[value] = result.get(value, 0) + 1
    return dict(sorted(result.items()))


def build_batch_report(
    *,
    run_id: str,
    state: StateStore,
    inventory_path: Path,
    plan_path: Path,
    assessment_path: Path,
    output_path: Path,
) -> dict[str, Any]:
    inventory = artifact_payload(inventory_path)
    plan = artifact_payload(plan_path)
    assessment = artifact_payload(assessment_path)
    papers = [paper.as_dict() for paper in state.papers(run_id)]
    tasks = [task.as_dict() for task in state.tasks(run_id)]
    lines = [
        f"# Phase D capability pipeline report ({run_id})",
        "",
        "This report is generated from the SQLite state store and versioned artifacts.",
        "It is a technical coordination record, not author acceptance or Phase E completion.",
        "",
        "## Batch coverage",
        "",
        f"- Papers tracked: {len(papers)}",
        f"- Assessment outcomes: {_counts(assessment.get('assessments', []), 'outcome')}",
        f"- Identity states: {_counts(papers, 'identity')}",
        f"- Blocked inventory entries: {inventory.get('counts', {}).get('blocked', 'unknown')}",
        f"- Capability tasks: {len(tasks)}",
        f"- Task states: {_counts(tasks, 'status')}",
        f"- Existing-template coverage: {plan.get('covered_by_existing', [])}",
        "",
        "## Holdout and scope notes",
        "",
    ]
    notes = inventory.get("holdout_notes", [])
    if isinstance(notes, list):
        lines.extend(f"- {note}" for note in notes)
    lines.extend(
        [
            "- Reviews remain pending unless a recorded reviewer decision exists.",
            "- Full intake to export workflow (Phase E) is not established by this pipeline.",
            "",
            "## Papers",
            "",
            "| Paper | Batch | Identity | Assessment | Implementation | Review |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for paper in papers:
        row = "| {paper_id} | {batch} | {identity} | {assessment} | {implementation} | {review} |"
        lines.append(row.format(**paper))
    lines.extend(
        ["", "## Tasks", "", "| Task | Gap | Papers | Status |", "| --- | --- | --- | --- |"]
    )
    for task in tasks:
        lines.append(
            f"| {task['task_id']} | {task['gap_key']} | "
            f"{', '.join(_string_list(task['dependent_papers']))} | {task['status']} |"
        )
    lines.extend(
        [
            "",
            "## Claim boundaries",
            "",
            "- Pipeline implemented, papers assessed, capability technically verified and",
            "  scientifically accepted are separate claims with separate evidence.",
            "- Unknown values are labelled unknown; no token or cost estimate is silently zero.",
            "",
        ]
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return {
        "path": str(output_path),
        "papers": len(papers),
        "tasks": len(tasks),
        "assessment_outcomes": _counts(assessment.get("assessments", []), "outcome"),
        "task_states": _counts(tasks, "status"),
    }


def build_usage_report(*, run_id: str, state: StateStore, output_dir: Path) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    totals: dict[str, float] = {}
    for attempt in state.attempts(run_id):
        usage = Usage()
        path = Path(attempt.usage_path) if attempt.usage_path else Path("")
        if path.is_file():
            usage = Usage.from_dict(artifact_payload(path))
        measured_input = (
            usage.input_tokens.value if usage.input_tokens.kind == UsageKind.MEASURED else None
        )
        measured_output = (
            usage.output_tokens.value if usage.output_tokens.kind == UsageKind.MEASURED else None
        )
        measured_cost = usage.cost_usd.value if usage.cost_usd.kind == UsageKind.MEASURED else None
        for key, value in (
            ("input_tokens", measured_input),
            ("output_tokens", measured_output),
            ("cost_usd", measured_cost),
        ):
            if value is not None:
                totals[key] = totals.get(key, 0.0) + value
        rows.append(
            {
                "attempt_id": attempt.attempt_id,
                "task_id": attempt.task_id,
                "runner": attempt.runner,
                "status": str(attempt.status),
                "input_kind": str(usage.input_tokens.kind),
                "input_tokens": "" if measured_input is None else int(measured_input),
                "output_kind": str(usage.output_tokens.kind),
                "output_tokens": "" if measured_output is None else int(measured_output),
                "cached_kind": str(usage.cached_tokens.kind),
                "cost_kind": str(usage.cost_usd.kind),
                "cost_usd": "" if measured_cost is None else measured_cost,
                "source": usage.source,
            }
        )
    _write_csv(
        output_dir / "usage.csv",
        [
            "attempt_id",
            "task_id",
            "runner",
            "status",
            "input_kind",
            "input_tokens",
            "output_kind",
            "output_tokens",
            "cached_kind",
            "cost_kind",
            "cost_usd",
            "source",
        ],
        rows,
    )
    input_total = str(int(totals["input_tokens"])) if "input_tokens" in totals else "unknown"
    output_total = str(int(totals["output_tokens"])) if "output_tokens" in totals else "unknown"
    lines = [
        "# Phase D pipeline usage report",
        "",
        "Measured values come from provider-reported metadata. Missing metadata stays unknown.",
        "No estimate is presented as measured, and no percentage saving is claimed without a",
        "matched manual baseline.",
        "",
        f"- Attempts: {len(rows)}",
        f"- Measured input tokens: {input_total}",
        f"- Measured output tokens: {output_total}",
        f"- Measured cost (USD): {totals.get('cost_usd', 'unknown')}",
        "- Manual baseline: not recorded; savings not computed.",
        "",
    ]
    path = output_dir / "usage_report.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return {"path": str(path), "attempts": len(rows), "measured_totals": totals}


def report_all(
    *,
    run_id: str,
    state: StateStore,
    output_dir: Path,
    inventory_path: Path,
    plan_path: Path,
    assessment_path: Path,
) -> dict[str, Any]:
    csv_paths = export_csvs(run_id, state, output_dir / "exports")
    batch = build_batch_report(
        run_id=run_id,
        state=state,
        inventory_path=inventory_path,
        plan_path=plan_path,
        assessment_path=assessment_path,
        output_path=output_dir / "batch_report.md",
    )
    usage = build_usage_report(run_id=run_id, state=state, output_dir=output_dir)
    summary: dict[str, Any] = {
        "schema": "phase-d-pipeline/report-v1",
        "run_id": run_id,
        "csv": csv_paths,
        "batch": batch,
        "usage": usage,
        "review_states": _counts(
            [{"status": str(row["status"])} for row in state.reviews(run_id)], "status"
        ),
        "review_pending_papers": sum(
            1 for paper in state.papers(run_id) if paper.review_status == ReviewState.PENDING
        ),
        "failed_attempts": sum(
            1 for attempt in state.attempts(run_id) if attempt.status == AttemptState.FAILED
        ),
        "assessments_pending": sum(
            1
            for paper in state.papers(run_id)
            if paper.assessment_status == AssessmentOutcome.PENDING
        ),
    }
    (output_dir / "report.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


TRACKER_COLUMNS = [
    "batch_id",
    "collection_id",
    "domain",
    "title",
    "doi",
    "paper_url",
    "article_licence",
    "pdf_path",
    "pdf_sha256",
    "role",
    "pdf_integrity",
    "text_review",
    "source_assessment",
    "assessment_provider",
    "existing_templates",
    "capability_gap",
    "task_id",
    "task_status",
    "registered_sources",
    "source_licences",
    "missing_inputs",
    "fallback",
    "application_processing",
    "capability_implementation",
    "render_verification",
    "generalization",
    "full_workflow",
    "author_acceptance",
    "evidence_paths",
    "limitations",
    "last_checked",
]


def export_tracker(
    *,
    run_id: str,
    state: StateStore,
    inventory: dict[str, Any],
    assessment_summary: dict[str, Any],
    batch: str,
    output: Path,
) -> dict[str, Any]:
    """Write a batch tracker CSV with one status field per completion level.

    Levels the pipeline has not exercised (application processing, render
    verification, generalization, full workflow, author acceptance) are written
    as not_started/pending; nothing here infers them from other fields.
    """
    papers = {
        str(item.get("paper_id")): item
        for item in inventory.get("papers", [])
        if isinstance(item, dict) and item.get("batch") == batch
    }
    assessments = {
        str(row.get("paper_id")): row
        for row in assessment_summary.get("assessments", [])
        if isinstance(row, dict)
    }
    sources: dict[str, list[dict[str, Any]]] = {}
    for source in state.sources(run_id):
        sources.setdefault(str(source.get("paper_id", "")), []).append(source)
    tasks_by_paper: dict[str, list[Any]] = {}
    for task in state.tasks(run_id):
        if str(task.status) == "stale":
            continue
        for paper_id in task.dependent_papers:
            tasks_by_paper.setdefault(paper_id, []).append(task)

    rows: list[dict[str, Any]] = []
    for paper_id in sorted(papers, key=lambda key: str(papers[key].get("item_id", key))):
        paper = papers[paper_id]
        row = assessments.get(paper_id, {})
        payload: dict[str, Any] = {}
        if row.get("assessment_path"):
            payload = artifact_payload(Path(str(row["assessment_path"])))
        registered = [item for item in sources.get(paper_id, []) if item.get("local_path")]
        tasks = tasks_by_paper.get(paper_id, [])
        reviewed = payload.get("provider") == "reviewed-agent"
        implemented = [str(task.status) for task in tasks]
        rows.append(
            {
                "batch_id": paper.get("item_id", ""),
                "collection_id": paper_id,
                "domain": paper.get("domain", ""),
                "title": paper.get("title", ""),
                "doi": paper.get("doi", ""),
                "paper_url": paper.get("paper_url", ""),
                "article_licence": paper.get("article_licence", ""),
                "pdf_path": paper.get("pdf_path", ""),
                "pdf_sha256": paper.get("observed_sha256", ""),
                "role": paper.get("role", ""),
                "pdf_integrity": paper.get("identity", ""),
                "text_review": "agent_reviewed" if reviewed else "keyword_slices_only",
                "source_assessment": payload.get("outcome", "pending"),
                "assessment_provider": payload.get("provider", ""),
                "existing_templates": "; ".join(
                    str(item.get("template", ""))
                    for item in payload.get("supported_needs", [])
                    if isinstance(item, dict)
                ),
                "capability_gap": "; ".join(
                    str(item.get("gap_key", ""))
                    for item in payload.get("gaps", [])
                    if isinstance(item, dict)
                ),
                "task_id": "; ".join(task.task_id for task in tasks),
                "task_status": "; ".join(f"{task.ladder_target}: {task.status}" for task in tasks),
                "registered_sources": "; ".join(
                    f"{item.get('source_id')} ({item.get('availability')})" for item in registered
                ),
                "source_licences": "; ".join(
                    f"{item.get('source_id')}: {item.get('licence')}" for item in registered
                ),
                "missing_inputs": "; ".join(_string_list(payload.get("missing_inputs"))),
                "fallback": payload.get("fallback", ""),
                "application_processing": "not_started",
                "capability_implementation": (
                    "not_applicable"
                    if not tasks
                    else (
                        "implemented"
                        if any(
                            s
                            in {
                                "implemented",
                                "technically_verified",
                                "awaiting_review",
                                "accepted",
                            }
                            for s in implemented
                        )
                        else "not_started"
                    )
                ),
                "render_verification": "not_started",
                "generalization": "not_started",
                "full_workflow": "pending_phase_e",
                "author_acceptance": "pending",
                "evidence_paths": "; ".join(
                    f"{ref.get('path')}#{ref.get('locator')}"
                    for ref in payload.get("evidence_refs", [])[:6]
                    if isinstance(ref, dict)
                ),
                "limitations": "; ".join(_string_list(payload.get("unsupported"))),
                "last_checked": str(payload.get("assessed_at", "")),
            }
        )
    path = _write_csv(output, TRACKER_COLUMNS, rows)
    return {"path": path, "rows": len(rows), "batch": batch}
