"""Phase B storyboard review: research coverage, verified paper tables and source checks.

Everything here is deterministic. Model output (coverage claims, intake figure hints) is
treated as untrusted input that these checks either confirm or report.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from menumotion_api.evidence.table_datasets import TableDataset, manuscript_tables, table_dataset
from menumotion_api.evidence.tables import compare_series
from menumotion_api.planner.coverage import CoverageClaim, coverage_report
from menumotion_api.planner.source_checks import source_issues
from menumotion_specs.models import DatasetEvidence, EvidencePack, FigureEvidence, Issue, SceneSpec

FIGURE_NUMBER = re.compile(r"(?i)\bfig(?:ure)?\.?\s*(\d+)")
CAPTION_NUMBER = re.compile(r"(?i)^\s*fig(?:ure)?\.?\s*(\d+)")


def table_chart_issues(
    scenes: Sequence[SceneSpec],
    tables: Sequence[TableDataset],
    rows_for: Callable[[str], list[dict[str, str]]],
) -> list[Issue]:
    """A chart drawn from a paper table must match its verified cells exactly."""
    by_id = {table.dataset.id: table for table in tables}
    issues: list[Issue] = []
    for scene in scenes:
        if scene.visual is None or scene.visual.adapter != "matplotlib":
            continue
        dataset_id = scene.visual.params.get("dataset_id")
        table = by_id.get(dataset_id) if isinstance(dataset_id, str) else None
        if table is None or "filter" in scene.visual.params:
            continue  # A filtered subset is compared by source checks, not cell by cell.
        rows = rows_for(table.dataset.id)
        keys = ["x", "y", "value"]
        uncertainty = scene.visual.params.get("uncertainty")
        if isinstance(uncertainty, dict):
            keys.extend(str(uncertainty[k]) for k in ("low", "high", "n") if k in uncertainty)
        for key in keys:
            column = scene.visual.params.get(key, key)
            if not isinstance(column, str) or column not in table.value_columns:
                continue
            try:
                values = [float(row[column]) for row in rows]
            except (KeyError, ValueError):
                continue  # Text or missing cells: nothing numeric to compare.
            for issue in compare_series(table.verification, table.value_columns[column], values):
                issues.append(
                    issue.model_copy(
                        update={
                            "field_path": f"scenes/{scene.id}/visual/params/{key}",
                            "evidence_ids": [table.dataset.id],
                        }
                    )
                )
    return issues


def figure_links(report: Mapping[str, Any], pack: EvidencePack) -> dict[str, str]:
    """Figure evidence id -> dataset evidence id, from intake's (untrusted) figure hints."""
    figures: dict[str, list[str]] = {}
    for item in pack.items:
        if isinstance(item, FigureEvidence) and (match := CAPTION_NUMBER.search(item.caption)):
            figures.setdefault(match.group(1), []).append(item.id)
    links: dict[str, str] = {}
    for file in report.get("files") or []:
        hint = FIGURE_NUMBER.search(str(file.get("figure_hint") or ""))
        if file.get("role") != "dataset" or hint is None:
            continue
        dataset = next(
            (
                item.id
                for item in pack.items
                if isinstance(item, DatasetEvidence)
                and item.source.dataset_hash == file.get("sha256")
            ),
            None,
        )
        matches = figures.get(hint.group(1), [])
        if dataset is not None and len(matches) == 1:
            links.setdefault(matches[0], dataset)
    return links


def _same_file(pack: EvidencePack, first: str, second: str) -> bool:
    hashes = {
        item.id: item.source.dataset_hash
        for item in pack.items
        if isinstance(item, DatasetEvidence)
    }
    return first in hashes and hashes.get(first) == hashes.get(second)


def source_review(
    *,
    coverage: Sequence[CoverageClaim],
    scenes: Sequence[SceneSpec],
    pack: EvidencePack,
    sources: Sequence[Mapping[str, Any]],
    intake_report: Mapping[str, Any],
    rows_for: Callable[[str], list[dict[str, str]]],
    author_omitted: frozenset[str] = frozenset(),
) -> tuple[dict[str, Any], list[Issue]]:
    """Return the review summary and the issues that belong in the plan's issue list.

    Informational coverage notes stay in the summary so they do not crowd the issue list;
    warnings and errors (unsupported claims, contradicted author choices) are raised."""
    report, coverage_issues = coverage_report(
        coverage,
        evidence_ids={item.id for item in pack.items},
        scene_evidence={scene.id: {s.evidence_id for s in scene.sources} for scene in scenes},
        author_omitted=author_omitted,
    )
    verified = manuscript_tables(sources)
    usable = {
        verification.table_id: dataset
        for source_id, verification in verified
        if (dataset := table_dataset(source_id, verification)) is not None
    }
    pack_ids = {item.id for item in pack.items}
    checks = [
        issue
        for issue in [
            *source_issues(scenes, pack, rows_for, figure_links(intake_report, pack)),
            *table_chart_issues(
                scenes, [t for t in usable.values() if t.dataset.id in pack_ids], rows_for
            ),
        ]
        if not (
            issue.code == "source_conflict_figure_dataset"
            and len(issue.evidence_ids) == 3
            and _same_file(pack, issue.evidence_ids[1], issue.evidence_ids[2])
        )
    ]
    # Plan issues attach to scenes by storyboard index (planner.assemble.scoped_issues).
    index = {scene.id: position for position, scene in enumerate(scenes)}
    checks = [
        issue.model_copy(
            update={
                "field_path": re.sub(
                    r"^scenes/([^/]+)",
                    lambda m: f"scenes/{index.get(m[1], m[1])}",
                    issue.field_path,
                )
            }
        )
        for issue in checks
    ]
    summary = {
        "coverage": {
            **report.model_dump(mode="json"),
            "issues": [issue.model_dump(mode="json") for issue in coverage_issues],
        },
        "tables": [
            {
                "table_id": table.table_id,
                "page": table.page,
                "verified": table.verified,
                "columns": table.column_headers,
                "units": table.column_units,
                "rows": len({cell.row for cell in table.cells}),
                "issues": [issue.model_dump(mode="json") for issue in table.issues],
                # Set when the table is a chart-ready dataset in this plan's evidence.
                "dataset_id": dataset.dataset.id
                if (dataset := usable.get(table.table_id)) and dataset.dataset.id in pack_ids
                else None,
            }
            for _, table in verified
        ],
        "source_checks": [issue.model_dump(mode="json") for issue in checks],
    }
    raised = [issue for issue in coverage_issues if issue.severity != "info"] + checks
    return summary, raised
