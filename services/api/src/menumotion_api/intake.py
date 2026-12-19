"""Owned local intake sessions, optimistic edits and an atomic immutable planner handoff."""

import hashlib
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from menumotion_agent.parsing import canonical
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from menumotion_api.evidence.brief_view import reading_view
from menumotion_api.intake_figures import FigureTreatment, extracted_figures
from menumotion_api.intake_rules import Corrections, evaluate
from menumotion_api.jobs import QueueDep
from menumotion_api.operation_control import check_operation, control
from menumotion_api.parsing import ParsePolicy, enqueue_snapshot_parse
from menumotion_api.planning_estimate import planning_estimate
from menumotion_api.planning_failure import MAX_RETRIES, planning_failure
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import (
    ProjectConflict,
    ProjectNotFound,
    ProjectStore,
    ProjectStoreDep,
    local_input_allowed,
)
from menumotion_api.uploads import Preferences

router = APIRouter(tags=["Local intake"])


class IntakeStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    upload_id: UUID
    preferences: Preferences | None = None


class IntakeEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1, strict=True)
    corrections: Corrections


class FigureEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1, strict=True)
    figure_id: str = Field(pattern=r"^fig-[0-9a-f]{32}$")
    treatment: FigureTreatment


class RoundStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1, strict=True)


def session(conn: Any, project_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM intake_sessions WHERE project_id=%s", (project_id,)
    ).fetchone()
    if row is None:
        raise ProjectNotFound("Start intake from a verified upload first")
    return dict(row)


def source_reports(conn: Any, project_id: UUID, snapshot_id: UUID) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT s.id AS source_id,a.sha256,s.metadata,p.id AS profile_id,p.report "
        "FROM source_items s JOIN artifacts a ON a.project_id=s.project_id AND a.id=s.artifact_id "
        "LEFT JOIN LATERAL (SELECT id,report FROM source_profiles "
        "WHERE project_id=s.project_id AND source_item_id=s.id "
        "ORDER BY created_at DESC,id DESC LIMIT 1) p ON true "
        "WHERE s.project_id=%s AND s.snapshot_id=%s ORDER BY s.id",
        (project_id, snapshot_id),
    ).fetchall()
    if not rows or any(row["profile_id"] is None for row in rows):
        return []
    return [
        {
            **row["metadata"],
            "source_id": str(row["source_id"]),
            "sha256": row["sha256"],
            "profile_id": str(row["profile_id"]),
            "report": row["report"],
        }
        for row in rows
    ]


def view(conn: Any, project_id: UUID) -> dict[str, Any]:
    row = session(conn, project_id)
    preferences = conn.execute(
        "SELECT preferences FROM uploads WHERE id=%s AND project_id=%s",
        (row["upload_id"], project_id),
    ).fetchone()["preferences"]
    handoff = conn.execute(
        "SELECT r.id,r.intake_id,r.status,r.message,r.failure,r.retry_count,"
        "r.updated_at,f.content_hash "
        "FROM planning_requests r "
        "JOIN frozen_intakes f ON f.id=r.intake_id AND f.project_id=r.project_id "
        "WHERE r.project_id=%s AND f.snapshot_id=%s ORDER BY r.created_at DESC LIMIT 1",
        (project_id, row["snapshot_id"]),
    ).fetchone()
    if handoff:
        handoff = dict(handoff)
        handoff["failure"] = planning_failure(conn, project_id, handoff)
        handoff["can_retry"] = (
            handoff["status"] == "not_started"
            and handoff["retry_count"] < MAX_RETRIES
            and bool((handoff["failure"] or {}).get("retryable"))
        )
        handoff["progress"] = planning_estimate(
            conn, project_id, handoff, row["report"].get("outputs") or {}
        )
    jobs = conn.execute(
        # A recovered step supersedes older failed jobs for the same input.
        # History stays in jobs; the intake view describes the current attempt.
        "SELECT DISTINCT ON (kind) id,kind,status,error,progress FROM jobs WHERE project_id=%s "
        "AND ((kind='safe_ingest' AND spec->>'upload_id'=%s) "
        "OR (kind='parse_sources' AND spec->>'snapshot_id'=%s)) "
        "ORDER BY kind,created_at DESC,id DESC",
        (project_id, str(row["upload_id"]), str(row["snapshot_id"])),
    ).fetchall()
    report = {**row["report"]}
    if "figures" not in report and row["snapshot_id"] is not None:
        choices = row["corrections"].get("figures", {})
        report["figures"] = [
            {**figure, "treatment": choices.get(figure["id"], "original")}
            for figure in extracted_figures(source_reports(conn, project_id, row["snapshot_id"]))
        ]
    if row["role_suggestions"]:
        report["triage"] = "local_rules_and_gateway_fixture_suggestions"
    if "files" in report:
        report["files"] = [
            {**file, "role_suggestion": row["role_suggestions"].get(file["source_id"])}
            for file in report["files"]
        ]
    from menumotion_api.video_duration import duration_selection

    resolved = duration_selection(conn, project_id) if row["status"] == "frozen" else None
    return {
        "upload_id": row["upload_id"],
        "snapshot_id": row["snapshot_id"],
        "revision": row["revision"],
        "status": row["status"],
        "can_reopen": can_reopen(conn, project_id, row),
        "video_preferences_pending": bool(preferences.get("awaiting_video_preferences")),
        "preferences": Preferences.model_validate(preferences).model_dump(mode="json"),
        "report": report,
        "corrections": row["corrections"],
        "duration_resolution": resolved if resolved and resolved["resolution_id"] else None,
        "planning_request": handoff,
        "jobs": jobs,
        # AI reading of the data files: null (not requested), running, done, failed, skipped.
        "data_reading": (row.get("data_decisions") or {}).get("status"),
        # The AI's early reading of the manuscript (Manuscript section); null until it starts.
        "paper_reading": reading_view(conn, project_id, row["snapshot_id"]),
    }


def can_reopen(conn: Any, project_id: UUID, row: dict[str, Any]) -> bool:
    if row["status"] != "frozen" or not control(conn, project_id)["cancelled"]:
        return False
    return bool(
        conn.execute(
            "SELECT p.status='planning' AND p.job_revision=%s "
            "AND NOT EXISTS (SELECT 1 FROM plan_runs WHERE project_id=p.id) "
            "AND EXISTS (SELECT 1 FROM planning_requests WHERE project_id=p.id "
            "AND status='not_started') AS allowed FROM projects p WHERE p.id=%s",
            (row["target_revision"], project_id),
        ).fetchone()["allowed"]
    )


@router.post("/v1/projects/{project_id}/intake/reopen")
def reopen_intake(
    project_id: UUID, body: RoundStart, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, profile.user_id)
        row = session(conn, project_id)
        if body.revision != row["revision"]:
            raise ProjectConflict("Intake changed; reload before editing inputs")
        if not can_reopen(conn, project_id, row):
            raise ProjectConflict("Cancel storyboard planning before editing its inputs")
        state = control(conn, project_id)
        # Retire the cancelled handoff; immutable snapshots and evidence stay intact.
        requests = conn.execute(
            "SELECT to_jsonb(r) AS document FROM planning_requests r WHERE project_id=%s",
            (project_id,),
        ).fetchall()
        conn.execute("DELETE FROM planning_requests WHERE project_id=%s", (project_id,))
        conn.execute("UPDATE projects SET status='needs_input' WHERE id=%s", (project_id,))
        conn.execute(
            "UPDATE intake_sessions SET status='needs_input',revision=revision+1,updated_at=now() "
            "WHERE project_id=%s",
            (project_id,),
        )
        conn.execute(
            "INSERT INTO project_events(project_id,event_type,payload) "
            "VALUES (%s,'intake.reopened',%s),(%s,'operation.control',%s)",
            (
                project_id,
                Jsonb({"planning_requests": [r["document"] for r in requests]}),
                project_id,
                Jsonb(
                    {
                        "cancelled": False,
                        "generation": int(state.get("generation", 0)) + 1,
                        "jobs": [],
                        "planning": [],
                        "runs": [],
                    }
                ),
            ),
        )
        refresh(conn, project_id, store)
        return view(conn, project_id)


def refresh(conn: Any, project_id: UUID, store: ProjectStore, *, start: bool = False) -> None:
    """Re-evaluate the intake. It freezes and hands off to planning only when the author
    presses Start round 1 (`start=True`) and nothing blocks (owner decision 2026-11-12)."""
    row = session(conn, project_id)
    if row["status"] == "frozen" or row["snapshot_id"] is None:
        return
    project = conn.execute("SELECT * FROM projects WHERE id=%s", (project_id,)).fetchone()
    if (
        project["status"] not in {"ingesting", "needs_input"}
        or project["job_revision"] != row["target_revision"]
    ):
        raise ProjectConflict("The project changed; start a new intake")
    items = source_reports(conn, project_id, row["snapshot_id"])
    if not items:
        return
    upload = conn.execute(
        "SELECT preferences FROM uploads WHERE id=%s AND project_id=%s",
        (row["upload_id"], project_id),
    ).fetchone()
    report = evaluate(
        items,
        Corrections.model_validate(row["corrections"]),
        upload["preferences"],
        synthetic=project["is_fixture"],
        data_decisions=(row.get("data_decisions") or {}).get("decisions"),
    )
    status = "frozen" if report["ready"] and start else "needs_input"
    if status == "frozen":
        document = {
            "snapshot_id": str(row["snapshot_id"]),
            "target_revision": row["target_revision"],
            "intake_revision": row["revision"] + 1,
            "report": report,
        }
        sha = "sha256:" + hashlib.sha256(canonical(document)).hexdigest()
        intake_id = uuid4()
        conn.execute(
            "INSERT INTO frozen_intakes (id,project_id,snapshot_id,content_hash,document) "
            "VALUES (%s,%s,%s,%s,%s)",
            (intake_id, project_id, row["snapshot_id"], sha, Jsonb(document)),
        )
        conn.execute(
            "INSERT INTO planning_requests (id,project_id,intake_id) VALUES (%s,%s,%s)",
            (uuid4(), project_id, intake_id),
        )
        if project["status"] == "needs_input":
            conn.execute("UPDATE projects SET status='ingesting' WHERE id=%s", (project_id,))
        conn.execute("UPDATE projects SET status='planning' WHERE id=%s", (project_id,))
    elif project["status"] == "ingesting":
        conn.execute("UPDATE projects SET status='needs_input' WHERE id=%s", (project_id,))
    conn.execute(
        "UPDATE intake_sessions SET report=%s,status=%s,revision=revision+1,updated_at=now() "
        "WHERE project_id=%s",
        (Jsonb(report), status, project_id),
    )
    conn.execute(
        "INSERT INTO project_events (project_id,event_type,payload) VALUES (%s,%s,%s)",
        (project_id, "intake." + status, Jsonb({"revision": row["revision"] + 1})),
    )


def after_ingest(
    conn: Any, project_id: UUID, upload_id: UUID, snapshot_id: UUID, queue: Any, store: ProjectStore
) -> None:
    row = conn.execute(
        "SELECT * FROM intake_sessions WHERE project_id=%s AND upload_id=%s",
        (project_id, upload_id),
    ).fetchone()
    if row is None or row["status"] != "ingesting":
        return
    project = store.lock_project(
        conn,
        project_id,
        conn.execute("SELECT owner_id FROM projects WHERE id=%s", (project_id,)).fetchone()[
            "owner_id"
        ],
    )
    if project.job_revision != row["target_revision"]:
        raise ProjectConflict("Intake project revision changed")
    conn.execute(
        "UPDATE intake_sessions SET snapshot_id=%s,status='parsing',revision=revision+1 "
        "WHERE project_id=%s",
        (snapshot_id, project_id),
    )
    enqueue_snapshot_parse(conn, project, snapshot_id, ParsePolicy(), queue)


def after_parse(conn: Any, project_id: UUID, snapshot_id: UUID, store: ProjectStore) -> None:
    row = conn.execute(
        "SELECT snapshot_id,status FROM intake_sessions WHERE project_id=%s", (project_id,)
    ).fetchone()
    if row is not None and row["snapshot_id"] == snapshot_id and row["status"] == "parsing":
        refresh(conn, project_id, store)


def preference_corrections(selected: dict[str, Any]) -> dict[str, Any]:
    """The intake answers that the Preferences step owns: length, outputs and narration
    (mode and voice). The Prompt page shows them read-only (owner, 2026-11-20)."""
    video = selected["research_video"]
    return {
        "duration_s": selected["duration_seconds"],
        "narration": {"mode": video["narration"], "voice": video.get("voice", "af_heart")},
        "outputs": {
            "video": selected.get("include_video", True),
            "lab": selected.get("include_lab", True),
            "page": selected.get("include_page", True),
        },
    }


@router.post("/v1/projects/{project_id}/intake", status_code=202)
def start_intake(
    project_id: UUID,
    body: IntakeStart,
    profile: CurrentLocalProfile,
    queue: QueueDep,
    store: ProjectStoreDep,
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        check_operation(conn, project_id)
        if not local_input_allowed(project) or project.status == "deleting":
            raise ProjectConflict(
                "Intake accepts only active synthetic or published-paper projects"
            )
        old = conn.execute(
            "SELECT * FROM intake_sessions WHERE project_id=%s", (project_id,)
        ).fetchone()
        if old:
            if old["upload_id"] != body.upload_id or old["target_revision"] != project.job_revision:
                raise ProjectConflict(
                    "An intake already exists; use a new project for replacement inputs"
                )
            if body.preferences is not None:
                saved = conn.execute(
                    "SELECT preferences FROM uploads WHERE id=%s AND project_id=%s",
                    (body.upload_id, project_id),
                ).fetchone()["preferences"]
                selected = body.preferences.model_dump(mode="json")
                if saved != selected:
                    if not saved.get("awaiting_video_preferences"):
                        raise ProjectConflict("Video preferences have already been submitted")
                    if old["status"] != "needs_input":
                        raise ProjectConflict("Wait for ingestion to finish before continuing")
                    if selected["awaiting_video_preferences"] or not selected["research_video"]:
                        raise ProjectConflict("Choose research video preferences before continuing")
                    conn.execute(
                        "UPDATE uploads SET preferences=%s WHERE id=%s AND project_id=%s",
                        (Jsonb(selected), body.upload_id, project_id),
                    )
                    corrections = {
                        **old["corrections"],
                        **preference_corrections(selected),
                    }
                    conn.execute(
                        "UPDATE intake_sessions SET corrections=%s,revision=revision+1 "
                        "WHERE project_id=%s",
                        (Jsonb(corrections), project_id),
                    )
                    refresh(conn, project_id, store)
            return view(conn, project_id)
        if project.status not in {"created", "ingesting", "needs_input"}:
            raise ProjectConflict("New intake is only available before planning")
        upload = conn.execute(
            "SELECT status FROM uploads WHERE id=%s AND project_id=%s", (body.upload_id, project_id)
        ).fetchone()
        if upload is None:
            raise ProjectNotFound("Upload not found")
        if upload["status"] != "complete":
            raise ProjectConflict("Verify the upload first")
        if project.status in {"created", "needs_input"}:
            conn.execute("UPDATE projects SET status='ingesting' WHERE id=%s", (project_id,))
        snapshot = conn.execute(
            "SELECT id FROM input_snapshots WHERE project_id=%s AND upload_id=%s",
            (project_id, body.upload_id),
        ).fetchone()
        conn.execute(
            "INSERT INTO intake_sessions (project_id,upload_id,snapshot_id,target_revision,status) "
            "VALUES (%s,%s,%s,%s,%s)",
            (
                project_id,
                body.upload_id,
                snapshot["id"] if snapshot else None,
                project.job_revision,
                "parsing" if snapshot else "ingesting",
            ),
        )
        if snapshot:
            if source_reports(conn, project_id, UUID(str(snapshot["id"]))):
                refresh(conn, project_id, store)
            else:
                enqueue_snapshot_parse(
                    conn, project, UUID(str(snapshot["id"])), ParsePolicy(), queue
                )
        else:
            queue.enqueue(
                conn,
                project_id,
                key=f"ingest-{body.upload_id}",
                kind="safe_ingest",
                pool="ingest",
                spec={"upload_id": str(body.upload_id)},
                timeout_seconds=600,
            )
        return view(conn, project_id)


@router.post("/v1/projects/{project_id}/intake/start")
def start_round_one(
    project_id: UUID, body: RoundStart, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    """Start round 1: freeze the intake and hand it to planning, never automatically."""
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        check_operation(conn, project_id)
        row = session(conn, project_id)
        if row["status"] != "needs_input" or project.status != "needs_input":
            raise ProjectConflict("Only an intake awaiting input can start round 1")
        if body.revision != row["revision"] or row["target_revision"] != project.job_revision:
            raise ProjectConflict("Intake changed; reload before starting round 1")
        preferences = conn.execute(
            "SELECT preferences FROM uploads WHERE id=%s AND project_id=%s",
            (row["upload_id"], project_id),
        ).fetchone()["preferences"]
        if preferences.get("awaiting_video_preferences"):
            raise ProjectConflict("Submit research video preferences on Check your inputs first")
        refresh(conn, project_id, store, start=True)
        result = view(conn, project_id)
        if result["status"] != "frozen":
            # Raising rolls back the re-evaluation, so nothing changes.
            raise ProjectConflict("Resolve the listed issues before starting round 1")
        return result


@router.post("/v1/projects/{project_id}/intake/paper-reading/retry")
def retry_paper_reading(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    """Let the dispatcher read the paper again after a failed early reading.

    Without this, a failed reading stayed failed until Storyboard, and Smart Prompt kept
    saying "not ready yet". Batches that already succeeded are replayed from the gateway
    cache, so a retry only repeats the work that failed.
    """
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        check_operation(conn, project_id)
        row = session(conn, project_id)
        if row["status"] != "needs_input":
            raise ProjectConflict("The paper can be read again only before the storyboard")
        reading = conn.execute(
            "SELECT status FROM paper_readings WHERE project_id=%s", (project_id,)
        ).fetchone()
        if reading is None or reading["status"] != "failed":
            raise ProjectConflict("Only a failed paper reading can be retried")
        from menumotion_api.evidence.reading import MAX_READING_RETRIES, retry_count

        if retry_count(conn, project_id) >= MAX_READING_RETRIES:
            raise ProjectConflict(
                "Reading has been retried three times. Enter instructions manually, "
                "or press Create storyboard to read the paper there."
            )
        conn.execute("DELETE FROM paper_readings WHERE project_id=%s", (project_id,))
        conn.execute(
            "INSERT INTO project_events(project_id,event_type,payload) "
            "VALUES (%s,'paper_reading.retry_requested','{}')",
            (project_id,),
        )
        return view(conn, project_id)


@router.get("/v1/projects/{project_id}/intake")
def read_intake(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        return view(conn, project_id)


@router.get("/v1/projects/{project_id}/intake/manuscript")
def read_manuscript(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    """Read owned, parsed manuscript text on demand without another model call."""
    from menumotion_api.evidence.reading import intake_sources
    from menumotion_api.evidence.rules import page_segments

    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        row = session(conn, project_id)
        documents = []
        if row["snapshot_id"] is not None:
            for source in intake_sources(conn, project_id, row):
                if source["role"] != "manuscript":
                    continue
                report = source["report"]
                documents.append(
                    {
                        "source_id": source["source_id"],
                        "path": source["path"],
                        "pages": [
                            {"page": page, "text": "\n\n".join(page_segments(report, page))}
                            for page in range(1, report.get("pages", 0) + 1)
                        ],
                    }
                )
        return {"documents": documents}


@router.patch("/v1/projects/{project_id}/intake")
def edit_intake(
    project_id: UUID, body: IntakeEdit, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        row = session(conn, project_id)
        if row["status"] != "needs_input" or project.status != "needs_input":
            raise ProjectConflict("Only an intake awaiting input can be edited")
        if body.revision != row["revision"] or row["target_revision"] != project.job_revision:
            raise ProjectConflict("Intake changed; reload before saving")
        try:
            from menumotion_api.intake_roles import validate_decisions
            from menumotion_api.intake_rules import validate_corrections

            validate_decisions(body.corrections, row["role_suggestions"])
            validate_corrections(
                source_reports(conn, project_id, row["snapshot_id"]), body.corrections
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        conn.execute(
            "UPDATE intake_sessions SET corrections=%s WHERE project_id=%s",
            (Jsonb(body.corrections.model_dump()), project_id),
        )
        refresh(conn, project_id, store)
        return view(conn, project_id)


@router.patch("/v1/projects/{project_id}/intake/figures")
def edit_figure(
    project_id: UUID, body: FigureEdit, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        row = session(conn, project_id)
        if row["status"] != "needs_input" or project.status != "needs_input":
            raise ProjectConflict(
                "Figure choices can only be edited before creating the storyboard"
            )
        if body.revision != row["revision"] or row["target_revision"] != project.job_revision:
            raise ProjectConflict("Intake changed; reload before saving figure choices")
        if body.figure_id not in {
            figure["id"]
            for figure in extracted_figures(source_reports(conn, project_id, row["snapshot_id"]))
        }:
            raise HTTPException(422, "Choose an extracted figure from this manuscript")
        corrections = Corrections.model_validate(row["corrections"])
        corrections.figures[body.figure_id] = body.treatment
        conn.execute(
            "UPDATE intake_sessions SET corrections=%s WHERE project_id=%s",
            (Jsonb(corrections.model_dump()), project_id),
        )
        refresh(conn, project_id, store)
        return view(conn, project_id)


class PreferencesReopen(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1, strict=True)


@router.post("/v1/projects/{project_id}/intake/preferences/reopen")
def reopen_preferences(
    project_id: UUID, body: PreferencesReopen, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    """Edit preferences before the storyboard exists. The prompts are redrafted when the
    author continues again, so they always match the figure and narration choices."""
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        check_operation(conn, project_id)
        row = session(conn, project_id)
        if row["status"] != "needs_input" or project.status != "needs_input":
            raise ProjectConflict("Preferences can only be edited before creating the storyboard")
        if body.revision != row["revision"] or row["target_revision"] != project.job_revision:
            raise ProjectConflict("Intake changed; reload before editing preferences")
        conn.execute(
            "UPDATE uploads SET preferences=preferences||%s WHERE id=%s AND project_id=%s",
            (Jsonb({"awaiting_video_preferences": True}), row["upload_id"], project_id),
        )
        conn.execute(
            "UPDATE intake_sessions SET revision=revision+1 WHERE project_id=%s", (project_id,)
        )
        refresh(conn, project_id, store)
        return view(conn, project_id)


class PlanningRetry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planning_request_id: UUID
    retry_count: int = Field(ge=0, le=MAX_RETRIES, strict=True)


@router.post("/v1/projects/{project_id}/intake/retry")
def retry_planning(
    project_id: UUID, body: PlanningRetry, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    """Queue one explicit retry; immutable inputs and successful stage caches survive."""
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        row = session(conn, project_id)
        if (
            project.status != "planning"
            or row["status"] != "frozen"
            or row["target_revision"] != project.job_revision
        ):
            raise ProjectConflict("Only the current frozen intake can retry planning")
        current = view(conn, project_id)["planning_request"]
        if (
            not current
            or current["id"] != body.planning_request_id
            or current["retry_count"] != body.retry_count
        ):
            raise ProjectConflict("Planning changed; reload before retrying")
        if not current["can_retry"]:
            raise ProjectConflict(
                "Planning cannot be retried automatically. Review the failure or retry limit."
            )
        count = current["retry_count"] + 1
        conn.execute(
            "UPDATE planning_requests SET status='queued',message=%s,failure=NULL,retry_count=%s,"
            "updated_at=now() WHERE id=%s AND project_id=%s",
            ("Retry queued. Successful stages will be reused.", count, current["id"], project_id),
        )
        conn.execute(
            "INSERT INTO project_events(project_id,event_type,payload) "
            "VALUES (%s,'intake.retry',%s)",
            (
                project_id,
                Jsonb(
                    {
                        "request_id": str(current["id"]),
                        "retry_count": count,
                        "stage": current["failure"]["stage"],
                    }
                ),
            ),
        )
        return view(conn, project_id)
