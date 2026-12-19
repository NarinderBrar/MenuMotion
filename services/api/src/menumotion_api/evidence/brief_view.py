"""The short brief the author sees in the Check page's Manuscript section."""

from typing import Any
from uuid import UUID

from menumotion_api.evidence.rules import BRIEF_RULES

PARTS = ("problem", "method", "findings", "limitations")


def compact_brief(document: dict[str, Any]) -> dict[str, Any]:
    """Problem, method, findings and limitations, each with the page it was quoted from.

    `document` is a built evidence bundle (`evidence.rules.build`). Missing parts are
    null or empty and are explained in `warnings`.
    """
    pages: dict[str, int] = {}
    for item in document["pack"]["items"]:
        statement = item.get("statement")
        if statement and statement not in pages:
            pages[statement] = item["source"]["page"]

    def entry(text: str | None) -> dict[str, Any] | None:
        if not text or text not in pages:
            return None
        return {"text": text, "page": pages[text]}

    brief = document["brief"]
    findings = [entry(finding["text"]) for finding in brief["findings"]]
    limitations = [entry(text) for text in brief["limitations"]]
    warnings = list(
        dict.fromkeys(
            issue["message"]
            for issue in document["pack"]["unresolved"]
            if issue["field_path"].startswith("brief/")
        )
    )
    return {
        "problem": entry(brief["problem"]),
        "method": entry(brief["method"]),
        "findings": [item for item in findings if item],
        "limitations": [item for item in limitations if item],
        "warnings": warnings,
    }


def reading_view(conn: Any, project_id: UUID, snapshot_id: UUID | None) -> dict[str, Any] | None:
    """The Check page's Manuscript section: the early reading, else the brief of the
    evidence pack built after Storyboard (projects frozen before early reading existed)."""
    row = conn.execute(
        "SELECT status,completed,total,message,brief FROM paper_readings "
        "WHERE project_id=%s AND snapshot_id=%s AND brief_rules=%s",
        (project_id, snapshot_id, BRIEF_RULES),
    ).fetchone()
    if row:
        return dict(row)
    pack = conn.execute(
        "SELECT e.document FROM evidence_packs e JOIN frozen_intakes f "
        "ON f.project_id=e.project_id AND f.id=e.intake_id "
        "WHERE e.project_id=%s AND f.snapshot_id=%s AND e.document->>'brief_rules'=%s "
        "ORDER BY e.created_at DESC LIMIT 1",
        (project_id, snapshot_id, BRIEF_RULES),
    ).fetchone()
    if pack is None:
        return None
    return {
        "status": "succeeded",
        "completed": 0,
        "total": 0,
        "message": None,
        "brief": compact_brief(pack["document"]),
    }
