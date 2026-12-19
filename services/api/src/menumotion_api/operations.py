"""Cancel or explicitly resume the current owned project operation."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter
from psycopg.types.json import Jsonb

from menumotion_api.jobs import QueueDep
from menumotion_api.llm.gateway import Gateway
from menumotion_api.operation_control import control
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectStoreDep

router = APIRouter(tags=["Operation control"])
STOPPED = "Cancelled by user"


def view(conn: Any, project_id: UUID) -> dict[str, Any]:
    state = control(conn, project_id)
    active = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM jobs WHERE project_id=%s "
        "AND status IN ('queued','leased')) OR EXISTS "
        "(SELECT 1 FROM llm_requests WHERE project_id=%s AND status='running') OR EXISTS "
        "(SELECT 1 FROM planning_requests WHERE project_id=%s AND status IN ('queued','running')) "
        "OR EXISTS (SELECT 1 FROM paper_readings WHERE project_id=%s AND status='running') "
        "OR EXISTS (SELECT 1 FROM change_batches WHERE project_id=%s AND state='pending') "
        "OR EXISTS (SELECT 1 FROM generation_runs WHERE project_id=%s "
        "AND status IN ('planned','running')) OR EXISTS "
        "(SELECT 1 FROM intake_sessions i JOIN uploads u ON u.id=i.upload_id "
        "JOIN projects p ON p.id=i.project_id WHERE i.project_id=%s AND i.status='needs_input' "
        "AND NOT coalesce((u.preferences->>'awaiting_video_preferences')::boolean,false) "
        "AND ((p.is_published AND i.data_decisions IS NULL) OR (EXISTS "
        "(SELECT 1 FROM jsonb_array_elements(i.report->'files') f "
        "WHERE f->>'role'='manuscript') AND NOT EXISTS "
        "(SELECT 1 FROM paper_readings r WHERE r.project_id=i.project_id)))) AS active",
        (project_id,) * 7,
    ).fetchone()["active"]
    return {"active": bool(active) and not state["cancelled"], "cancelled": state["cancelled"]}


@router.get("/v1/projects/{project_id}/operation")
def read_operation(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        return view(conn, project_id)


@router.post("/v1/projects/{project_id}/operation/cancel")
def cancel_operation(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep, queue: QueueDep
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        previous = control(conn, project_id)
        if previous["cancelled"] or not view(conn, project_id)["active"]:
            return view(conn, project_id)
        jobs = conn.execute(
            "SELECT * FROM jobs WHERE project_id=%s AND status IN ('queued','leased') FOR UPDATE",
            (project_id,),
        ).fetchall()
        for job in jobs:
            queue.end_attempt(conn, job, "cancelled", STOPPED)
            conn.execute(
                "UPDATE jobs SET status='cancelled',lease_until=NULL,error=%s WHERE id=%s",
                (STOPPED, job["id"]),
            )
        # Already-sent calls cannot be recalled. Reconcile unknown usage
        # conservatively and fence their results before allowing a later resume.
        calls = conn.execute(
            "SELECT id,reserved_microusd FROM llm_calls WHERE project_id=%s "
            "AND status='reserved' FOR UPDATE",
            (project_id,),
        ).fetchall()
        for call in calls:
            Gateway.account(
                conn, project_id, call["id"], call["reserved_microusd"], call["reserved_microusd"]
            )
            conn.execute(
                "UPDATE llm_calls SET status='failed',error_code='cancelled',"
                "cost_microusd=reserved_microusd,finished_at=clock_timestamp() WHERE id=%s",
                (call["id"],),
            )
        conn.execute(
            "UPDATE llm_requests SET status='failed',error_code='cancelled',message=%s,"
            "finished_at=clock_timestamp() WHERE project_id=%s AND status='running'",
            (STOPPED, project_id),
        )
        planning = conn.execute(
            "UPDATE planning_requests SET status='not_started',message=%s,updated_at=now() "
            "WHERE project_id=%s AND status IN ('queued','running') RETURNING id",
            (STOPPED, project_id),
        ).fetchall()
        runs = conn.execute(
            "UPDATE generation_runs SET status='cancelled' WHERE project_id=%s "
            "AND status IN ('planned','running') RETURNING id",
            (project_id,),
        ).fetchall()
        conn.execute(
            "UPDATE paper_readings SET status='failed',message=%s,updated_at=now() "
            "WHERE project_id=%s AND status='running'",
            (STOPPED, project_id),
        )
        state = {
            "cancelled": True,
            "generation": int(previous.get("generation", 0)) + 1,
            "jobs": [str(job["id"]) for job in jobs],
            "planning": [str(row["id"]) for row in planning],
            "runs": [str(row["id"]) for row in runs],
            "project_status": project.status,
        }
        conn.execute(
            "INSERT INTO project_events(project_id,event_type,payload) "
            "VALUES (%s,'operation.control',%s)",
            (project_id, Jsonb(state)),
        )
        return view(conn, project_id)


@router.post("/v1/projects/{project_id}/operation/resume")
def resume_operation(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        state = control(conn, project_id)
        if not state["cancelled"]:
            return view(conn, project_id)
        conn.execute(
            "UPDATE jobs SET status='queued',current_attempt_id=NULL,error=NULL,progress=NULL,"
            "available_at=clock_timestamp(),deadline=clock_timestamp()+interval '1 hour' "
            "WHERE project_id=%s AND id=ANY(%s::uuid[]) AND status='cancelled' AND error=%s "
            "AND target_revision=%s",
            (project_id, state["jobs"], STOPPED, project.job_revision),
        )
        conn.execute(
            "UPDATE planning_requests SET status='queued',"
            "message='Resuming operation',failure=NULL "
            "WHERE project_id=%s AND id=ANY(%s::uuid[]) AND status='not_started' AND message=%s",
            (project_id, state["planning"], STOPPED),
        )
        conn.execute(
            "UPDATE generation_runs SET status='running' WHERE project_id=%s "
            "AND id=ANY(%s::uuid[]) AND status='cancelled' AND revision=%s",
            (project_id, state["runs"], project.job_revision),
        )
        # Early readings are reproducible from immutable parser evidence and cached
        # completed pages. A cancelled partial reading must be eligible again.
        conn.execute(
            "DELETE FROM paper_readings WHERE project_id=%s AND "
            "((status='failed' AND message=%s) OR (brief->'instructions' IS NULL AND EXISTS "
            "(SELECT 1 FROM llm_requests WHERE project_id=%s AND stage='draft_instructions' "
            "AND error_code='cancelled')))",
            (project_id, STOPPED, project_id),
        )
        conn.execute(
            "UPDATE intake_sessions SET data_decisions=NULL WHERE project_id=%s "
            "AND data_decisions->>'status'='running'",
            (project_id,),
        )
        conn.execute(
            "INSERT INTO project_events(project_id,event_type,payload) VALUES "
            "(%s,'operation.control',%s)",
            (project_id, Jsonb({**state, "cancelled": False})),
        )
        return view(conn, project_id)
