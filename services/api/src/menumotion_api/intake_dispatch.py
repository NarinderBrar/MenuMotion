"""Durable intake dispatcher, shared by the API and explicit host planning commands.

A session advisory lock fences concurrent dispatchers across provider I/O without
holding the project row lock. Gateway keys and persisted plan runs fence replays.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from psycopg.types.json import Jsonb

from menumotion_api.config import Settings
from menumotion_api.evidence.api import create_preview
from menumotion_api.evidence.rules import BRIEF_RULES
from menumotion_api.intake import refresh, session, source_reports
from menumotion_api.intake_roles import suggest_role
from menumotion_api.operation_control import OperationCancelled, check_operation, operation_scope
from menumotion_api.planning_failure import PlanningStageError, failure
from menumotion_api.projects import ProjectConflict, ProjectStore, local_input_allowed

logger = logging.getLogger(__name__)
EvidenceBuilder = Callable[[UUID, UUID, UUID, ProjectStore, str], dict[str, Any]]
PlanBuilder = Callable[[UUID, UUID, UUID, ProjectStore, str], dict[str, Any]]
# Reads the uploaded tables with an agent (intake_data.read_data); host dispatcher only.
DataReader = Callable[[ProjectStore, UUID, UUID, list[dict[str, Any]]], dict[str, Any]]
# Reads the manuscript before Check (evidence.reading.read_paper); host dispatcher only.
PaperReader = Callable[[ProjectStore, UUID, UUID], None]
NO_ROUTE = (
    "Planning not started: no API-safe planner route configured. Use the opt-in host dispatcher."
)


def planning_status(
    conn: Any, project_id: UUID, status: str, message: str, problem: dict[str, Any] | None = None
) -> None:
    conn.execute(
        "UPDATE planning_requests SET status=%s,message=%s,failure=%s,updated_at=now() "
        "WHERE project_id=%s",
        (status, message, Jsonb(problem) if problem else None, project_id),
    )
    conn.execute(
        "INSERT INTO project_events(project_id,event_type,payload) "
        "VALUES (%s,'intake.planning',%s)",
        (project_id, Jsonb({"status": status, "message": message, "failure": problem})),
    )


def planning_progress(store: ProjectStore, project_id: UUID, message: str) -> None:
    """Publish host progress in its own transaction, visible during model calls."""
    with store.connection() as conn:
        row = conn.execute(
            "UPDATE planning_requests SET message=%s,updated_at=clock_timestamp() "
            "WHERE project_id=%s AND status='running' AND message IS DISTINCT FROM %s "
            "RETURNING project_id",
            (message, project_id, message),
        ).fetchone()
        if row:
            conn.execute(
                "INSERT INTO project_events(project_id,event_type,payload) "
                "VALUES (%s,'intake.planning',%s)",
                (project_id, Jsonb({"status": "running", "message": message})),
            )


def dispatch_project(
    store: ProjectStore,
    project_id: UUID,
    owner_id: UUID,
    **options: Any,
) -> None:
    try:
        _dispatch_project(store, project_id, owner_id, **options)
    except OperationCancelled:
        return


def _dispatch_project(
    store: ProjectStore,
    project_id: UUID,
    owner_id: UUID,
    *,
    evidence: EvidenceBuilder = create_preview,
    planner: PlanBuilder | None = None,
    reader: DataReader | None = None,
    paper_reader: PaperReader | None = None,
    planning: bool = True,
    evidence_mode: str = "extractive_preview",
) -> None:
    with store.connection() as raw_lock:
        lock: Any = raw_lock
        # Session-scoped lock survives commits and is released when the connection closes.
        acquired = lock.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,27)) AS acquired", (str(project_id),)
        ).fetchone()["acquired"]
        lock.commit()
        if not acquired:
            return
        with operation_scope(store, project_id):
            with store.connection() as raw_conn:
                conn: Any = raw_conn
                project = store.lock_project(conn, project_id, owner_id)
                check_operation(conn, project_id)
                if not local_input_allowed(project) or project.status == "deleting":
                    return
                row = session(conn, project_id)
                preferences = conn.execute(
                    "SELECT preferences FROM uploads WHERE id=%s AND project_id=%s",
                    (row["upload_id"], project_id),
                ).fetchone()["preferences"]
                # Deterministic ingestion/parsing may finish, but no host AI work starts
                # until the author submits the research video preferences.
                if preferences.get("awaiting_video_preferences"):
                    return
                read_manuscript = paper_reader is not None and row["status"] == "needs_input"
                if row["status"] == "needs_input":
                    pending = [
                        item
                        for item in source_reports(conn, project_id, row["snapshot_id"])
                        if any(
                            file["source_id"] == item["source_id"] and file["role"] is None
                            for file in row["report"].get("files", [])
                        )
                        and item["source_id"] not in row["role_suggestions"]
                    ]
                    handoff = None
                    tables: list[dict[str, Any]] = []
                    if reader is not None and row["data_decisions"] is None:
                        tables = source_reports(conn, project_id, row["snapshot_id"])
                        conn.execute(
                            "UPDATE intake_sessions SET data_decisions=%s WHERE project_id=%s",
                            (Jsonb({"status": "running"}), project_id),
                        )
                elif row["status"] == "frozen":
                    pending = []
                    tables = []
                    handoff = conn.execute(
                        "SELECT * FROM planning_requests WHERE project_id=%s", (project_id,)
                    ).fetchone()
                    if handoff is None or handoff["status"] == "succeeded" or not planning:
                        return
                    if handoff["status"] == "not_started" and planner is None:
                        return
                    # Recover a crash after plan persistence and before handoff acknowledgment.
                    if conn.execute(
                        "SELECT 1 FROM plan_runs WHERE project_id=%s LIMIT 1", (project_id,)
                    ).fetchone():
                        planning_status(
                            conn, project_id, "succeeded", "Draft plan ready for review."
                        )
                        return
                    planning_status(conn, project_id, "running", "Reading paper evidence")
                else:
                    return
            for item in pending:
                try:
                    suggestion = suggest_role(store, project_id, owner_id, item)
                except Exception:
                    logger.exception("Intake role suggestion failed")
                    suggestion = {
                        "status": "unavailable",
                        "message": "Role suggestion unavailable; choose the role manually.",
                    }
                with store.connection() as raw_conn:
                    conn = raw_conn
                    store.lock_project(conn, project_id, owner_id)
                    check_operation(conn, project_id)
                    current = session(conn, project_id)
                    if current["status"] != "needs_input" or not any(
                        f["source_id"] == item["source_id"] and f["role"] is None
                        for f in current["report"].get("files", [])
                    ):
                        continue
                    suggestions = {**current["role_suggestions"], item["source_id"]: suggestion}
                    conn.execute(
                        "UPDATE intake_sessions SET role_suggestions=%s,revision=revision+1 "
                        "WHERE project_id=%s",
                        (Jsonb(suggestions), project_id),
                    )
            if tables and reader is not None:
                read_tables(store, project_id, owner_id, tables, reader)
            if read_manuscript and paper_reader is not None:
                try:
                    paper_reader(store, project_id, owner_id)
                except Exception:
                    # The reading runs again after Storyboard; it never blocks the intake.
                    logger.exception("Early paper reading failed")
            if handoff is None:
                return
            problem = None
            current_stage = "evidence"
            try:
                with store.connection() as conn:
                    # A retry reuses evidence only from this immutable intake/revision.
                    # Only a pack built by this evidence route counts: a pack from another
                    # route (e.g. the deterministic fixture extractor) is never
                    # planning-ready for a real paper and must not block a real review.
                    pack = conn.execute(
                        "SELECT id,document FROM evidence_packs "
                        "WHERE project_id=%s AND intake_id=%s "
                        "AND target_revision=%s AND document->>'mode'=%s "
                        "AND document->>'brief_rules'=%s "
                        "ORDER BY created_at DESC LIMIT 1",
                        (
                            project_id,
                            handoff["intake_id"],
                            project.job_revision,
                            evidence_mode,
                            BRIEF_RULES,
                        ),
                    ).fetchone()
                if pack is None:
                    evidence_key = f"intake-evidence-{handoff['id']}"
                    if handoff.get("retry_count", 0):
                        evidence_key += f"-retry-{handoff['retry_count']}"
                    pack = evidence(
                        project_id,
                        handoff["intake_id"],
                        owner_id,
                        store,
                        evidence_key,
                    )
                with store.connection() as conn:
                    store.lock_project(conn, project_id, owner_id)
                    check_operation(conn, project_id)
                    conn.execute(
                        "UPDATE planning_requests SET evidence_pack_id=%s "
                        "WHERE project_id=%s AND id=%s",
                        (pack["id"], project_id, handoff["id"]),
                    )
                if planner is None:
                    status, message = "not_started", NO_ROUTE
                    problem = failure("evidence", "no_route")
                elif not pack["document"]["planning_ready"]:
                    problem = failure("evidence", "evidence_review")
                    status, message = "not_started", problem["message"]
                else:
                    current_stage = "checks"
                    planning_progress(store, project_id, "Planning selected outputs")
                    key = f"intake-plan-{handoff['id']}"
                    if handoff.get("retry_count", 0):
                        key += f"-retry-{handoff['retry_count']}"
                    planner(project_id, owner_id, pack["id"], store, key)
                    status, message = "succeeded", "Draft plan ready for review."
            except PlanningStageError as error:
                problem = error.failure
                status, message = "not_started", problem["message"]
                logger.warning(
                    "Intake stage failed: project=%s stage=%s code=%s",
                    project_id,
                    problem["stage"],
                    problem["code"],
                )
            except Exception as error:
                logger.error(
                    "Intake processing stopped: project=%s stage=%s exception=%s",
                    project_id,
                    current_stage,
                    type(error).__name__,
                    exc_info=True,
                )
                problem = failure(
                    current_stage,
                    "validation_failed" if current_stage == "checks" else "processing_error",
                )
                status, message = "not_started", problem["message"]
            with store.connection() as raw_conn:
                conn = raw_conn
                project = store.lock_project(conn, project_id, owner_id)
                check_operation(conn, project_id)
                if project.status != "deleting":
                    planning_status(conn, project_id, status, message, problem)


def read_tables(
    store: ProjectStore,
    project_id: UUID,
    owner_id: UUID,
    items: list[dict[str, Any]],
    reader: DataReader,
) -> None:
    """Run the agent outside any lock, store its validated decisions, re-check the intake."""
    try:
        result = reader(store, project_id, owner_id, items)
    except Exception:
        logger.exception("Reading the data files failed")
        result = {"status": "failed", "message": "Data reading unavailable", "decisions": {}}
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, owner_id)
        check_operation(conn, project_id)
        current = session(conn, project_id)
        conn.execute(
            "UPDATE intake_sessions SET data_decisions=%s WHERE project_id=%s",
            (Jsonb(result), project_id),
        )
        if current["status"] == "needs_input":
            try:
                refresh(conn, project_id, store)
            except ProjectConflict:
                logger.info("Intake changed while its data was being read")


def dispatch_once(store: ProjectStore) -> None:
    with store.connection() as conn:
        rows = conn.execute(
            "SELECT p.id,p.owner_id FROM projects p JOIN intake_sessions i ON i.project_id=p.id "
            "WHERE (p.is_fixture OR p.is_published) AND p.status<>'deleting' AND "
            "i.status='needs_input' AND EXISTS "
            "(SELECT 1 FROM jsonb_array_elements(i.report->'files') f "
            "WHERE f->>'role' IS NULL AND NOT (i.role_suggestions ? (f->>'source_id'))) "
            "AND NOT coalesce((SELECT (e.payload->>'cancelled')::boolean FROM project_events e "
            "WHERE e.project_id=p.id AND e.event_type='operation.control' "
            "ORDER BY e.sequence DESC LIMIT 1),false) ORDER BY i.updated_at LIMIT 10"
        ).fetchall()
    for row in rows:
        # Planning belongs to the host dispatcher (scripts.dispatch_intake). This loop
        # has no planner and only the fixture evidence route; if it took a queued
        # request, it would persist an empty, never planning-ready evidence pack that
        # the host dispatcher then reuses ("The evidence needs review...").
        dispatch_project(store, UUID(str(row["id"])), UUID(str(row["owner_id"])), planning=False)


@asynccontextmanager
async def intake_lifespan(app: FastAPI) -> AsyncIterator[None]:
    async def run() -> None:
        while True:
            try:
                await asyncio.to_thread(dispatch_once, ProjectStore(Settings.from_env()))
            except Exception:
                logger.warning("Intake dispatcher unavailable; durable requests remain saved")
            await asyncio.sleep(2)

    task = asyncio.create_task(run())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
