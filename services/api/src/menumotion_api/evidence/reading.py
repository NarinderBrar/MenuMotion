"""Read the manuscript right after ingestion, before the author answers Check (2026-11-16).

The host dispatcher calls `read_paper` while the intake still needs input. The AI reads
every page and the brief is chosen from its labels, so the Check page can show it. The
page requests match the ones the evidence step sends after Storyboard is pressed, so that
step is answered from the gateway cache and only the author's instructions are new.
"""

import logging
from collections.abc import Callable
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from menumotion_api.evidence.brief_view import compact_brief
from menumotion_api.evidence.local import extract_local
from menumotion_api.evidence.loopback import AuditedModel, reading_model
from menumotion_api.evidence.rules import BRIEF_RULES, build
from menumotion_api.intake import session, source_reports
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import content_hash
from menumotion_api.operation_control import check_operation
from menumotion_api.parsing_figures import figure_sources
from menumotion_api.projects import ProjectStore

logger = logging.getLogger(__name__)
# A reading still "running" after this long was cut off (dispatcher stopped); read again.
STALE_MINUTES = 15
FAILED = "Reading the paper failed. It will be read again when you press Storyboard."
PaperReader = Callable[[ProjectStore, UUID, UUID], None]
# Drafts {"video", "lab"} instructions from a compact brief and figure captions.
InstructionDrafter = Callable[[dict[str, Any], list[str]], dict[str, str] | None]


def intake_sources(conn: Any, project_id: UUID, row: dict[str, Any]) -> list[dict[str, Any]]:
    """The manuscript sources of an intake that still needs input, with their figures.

    A file's role is the author's choice, else the role assumed by intake rules, else the
    AI's role suggestion.
    """
    reports = {
        item["source_id"]: item for item in source_reports(conn, project_id, row["snapshot_id"])
    }
    sources = []
    for file in row["report"].get("files", []):
        suggestion = (row["role_suggestions"] or {}).get(file["source_id"]) or {}
        role = file.get("role") or suggestion.get("role")
        item = reports.get(file["source_id"])
        if role != "manuscript" or item is None or item["report"].get("kind") != "pdf":
            continue
        sources.append({**file, "role": "manuscript", "report": item["report"]})
    return figure_sources(sources)


def sources_key(sources: list[dict[str, Any]]) -> str:
    return content_hash(
        sorted(
            [source["source_id"], source["sha256"], source.get("profile_id")]
            for source in sources
            if source["role"] == "manuscript"
        )
    )


MAX_READING_RETRIES = 3


def retry_count(conn: Any, project_id: UUID) -> int:
    row = conn.execute(
        "SELECT count(*) AS n FROM project_events WHERE project_id=%s "
        "AND event_type='paper_reading.retry_requested'",
        (project_id,),
    ).fetchone()
    return min(MAX_READING_RETRIES, int(row["n"]))


def read_paper(
    store: ProjectStore,
    project_id: UUID,
    owner_id: UUID,
    model_name: str,
    *,
    gateway: Gateway | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
    drafter: InstructionDrafter | None = None,
    draft_key: str | None = None,
) -> None:
    """Read the manuscript once per set of sources; failures never block the intake.

    With `drafter`, the AI then drafts video and lab instructions from the brief; they
    are stored with it (`brief.instructions`) and pre-fill the Prompt page's empty boxes.
    `draft_key` names the drafting inputs (preferences and figure choices). When it
    changes after a finished reading, only the drafts are redone, from the stored brief.
    """
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, owner_id)
        operation_generation = check_operation(conn, project_id)
        row = session(conn, project_id)
        if row["status"] != "needs_input" or row["snapshot_id"] is None:
            return
        sources = intake_sources(conn, project_id, row)
        if not any(source["role"] == "manuscript" for source in sources):
            return
        key = sources_key(sources)
        # Each author retry (intake.retry_paper_reading) gets a fresh gateway request key,
        # or the gateway would return the stored failure without asking the provider.
        retries = retry_count(conn, project_id)
        existing = conn.execute(
            "SELECT sources_hash,brief_rules,status,brief,"
            "updated_at < now() - make_interval(mins => %s) AS stale "
            "FROM paper_readings WHERE project_id=%s",
            (STALE_MINUTES, project_id),
        ).fetchone()
        redraft_brief: dict[str, Any] | None = None
        if (
            existing
            and existing["sources_hash"] == key
            and existing["brief_rules"] == BRIEF_RULES
            and not (existing["status"] == "running" and existing["stale"])
        ):
            stored = existing["brief"] or {}
            if not (
                existing["status"] == "succeeded"
                and drafter is not None
                and draft_key is not None
                and stored.get("draft_key") != draft_key
            ):
                return
            # Preferences or figure choices changed: mark the drafts as being redone, so
            # the Prompt page waits and a second dispatcher pass does not start again.
            conn.execute(
                "UPDATE paper_readings SET brief=brief||%s,updated_at=now() "
                "WHERE project_id=%s AND sources_hash=%s",
                (Jsonb({"draft_key": draft_key, "instructions": None}), project_id, key),
            )
            redraft_brief = {k: v for k, v in stored.items() if k != "instructions"}
        else:
            conn.execute(
                "INSERT INTO paper_readings (project_id,snapshot_id,sources_hash,brief_rules,"
                "status,completed,total,message,brief,updated_at) "
                "VALUES (%s,%s,%s,%s,'running',0,0,NULL,NULL,now()) "
                "ON CONFLICT (project_id) DO UPDATE SET snapshot_id=EXCLUDED.snapshot_id,"
                "sources_hash=EXCLUDED.sources_hash,brief_rules=EXCLUDED.brief_rules,"
                "status='running',completed=0,total=0,message=NULL,brief=NULL,updated_at=now()",
                (project_id, row["snapshot_id"], key, BRIEF_RULES),
            )
    if redraft_brief is not None:
        _store_drafts(
            store,
            project_id,
            owner_id,
            key,
            operation_generation,
            drafter,
            redraft_brief,
            list(redraft_brief.get("figure_captions") or []),
            draft_key,
        )
        return
    synthetic = bool(row["report"].get("synthetic", True))

    def page_done(entry: dict[str, Any]) -> None:
        with store.connection() as raw_conn:
            conn: Any = raw_conn
            store.lock_project(conn, project_id, owner_id)
            check_operation(conn, project_id, operation_generation)
            conn.execute(
                "UPDATE paper_readings SET completed=%s,total=%s,updated_at=clock_timestamp() "
                "WHERE project_id=%s AND sources_hash=%s AND status='running'",
                (entry["completed"], entry["total"], project_id, key),
            )
        if progress:
            progress(entry)

    try:
        model = AuditedModel(
            reading_model(model_name, gateway),
            store,
            project_id,
            owner_id,
            key,
            [],
            {},
            gateway=gateway,
            retry_count=retries,
        )
        proposal, _ = extract_local(sources, model, progress=page_done, published=not synthetic)
        result = build(
            sources, proposal, synthetic=synthetic, mode="local_semantic_preview", intake_ready=True
        )
        compact = compact_brief(result)
        captions = [
            item["caption"] for item in result["pack"]["items"] if item.get("kind") == "figure"
        ]
        # Captions are kept so a later redraft needs no second reading.
        status, message, brief = (
            "succeeded",
            None,
            Jsonb({**compact, "figure_captions": captions[:12]}),
        )
    except Exception:
        logger.exception("Early paper reading failed: project=%s", project_id)
        status, message, brief = "failed", FAILED, None
    with store.connection() as raw_conn:
        conn = raw_conn
        store.lock_project(conn, project_id, owner_id)
        check_operation(conn, project_id, operation_generation)
        conn.execute(
            "UPDATE paper_readings SET status=%s,message=%s,brief=%s,updated_at=now() "
            "WHERE project_id=%s AND sources_hash=%s AND status='running'",
            (status, message, brief, project_id, key),
        )
    if status != "succeeded" or drafter is None:
        return
    # The brief is already visible; the drafts follow when ready.
    _store_drafts(
        store,
        project_id,
        owner_id,
        key,
        operation_generation,
        drafter,
        compact,
        captions,
        draft_key,
    )


def _store_drafts(
    store: ProjectStore,
    project_id: UUID,
    owner_id: UUID,
    key: str,
    operation_generation: Any,
    drafter: InstructionDrafter | None,
    compact: dict[str, Any],
    captions: list[str],
    draft_key: str | None,
) -> None:
    if drafter is None:
        return
    try:
        drafts = drafter(compact, captions)
    except Exception:
        logger.exception("Drafting instructions failed: project=%s", project_id)
        drafts = None
    if drafts:
        with store.connection() as raw_conn:
            conn: Any = raw_conn
            store.lock_project(conn, project_id, owner_id)
            check_operation(conn, project_id, operation_generation)
            conn.execute(
                "UPDATE paper_readings SET brief=brief||%s,updated_at=now() "
                "WHERE project_id=%s AND sources_hash=%s AND status='succeeded'",
                (
                    Jsonb({"instructions": drafts, "draft_key": draft_key}),
                    project_id,
                    key,
                ),
            )
