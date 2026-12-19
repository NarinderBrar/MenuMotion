"""Owned dashboard snapshots and a project-scoped durable event stream."""

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from starlette.concurrency import run_in_threadpool

from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectError, ProjectNotFound, ProjectStore, ProjectStoreDep
from menumotion_api.studio_routes import storyboard_url

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Local dashboard"])
MAX_CURSOR = 9223372036854775807


def cursor_value(value: str) -> int:
    if not re.fullmatch(r"0|[1-9][0-9]{0,18}", value) or int(value) > MAX_CURSOR:
        raise HTTPException(400, "Event cursor must be a nonnegative 64-bit integer")
    return int(value)


def resume_link(row: dict[str, Any]) -> dict[str, str]:
    identity = str(row["id"])
    if row["status"] == "deleting":
        return {"href": f"/projects?project={identity}", "label": "View cleanup status"}
    if row["status"] == "final_review":
        return {"href": f"/projects/{identity}/review", "label": "Review the video"}
    if row["status"] == "generating":
        return {"href": f"/projects/{identity}/render", "label": "View render progress"}
    if row.get("intake_status") == "frozen" and row["status"] == "planning":
        return {"href": storyboard_url(identity), "label": "View progress"}
    if row.get("intake_status") == "frozen" and row["status"] != "needs_input":
        return {"href": storyboard_url(identity), "label": "Open storyboard"}
    if row.get("intake_status"):
        return {
            "href": f"/projects/{identity}/check",
            "label": "View progress" if row["intake_status"] == "frozen" else "Continue",
        }
    if row["status"] in {"created", "ingesting", "needs_input"} and (
        row["is_fixture"] or row.get("is_published")
    ):
        return {"href": f"/upload?project={identity}", "label": "Resume upload"}
    return {"href": f"/projects?project={identity}", "label": "View activity"}


@router.get("/v1/dashboard")
def dashboard(
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    with store.connection() as conn:
        rows = conn.execute(
            "SELECT p.id,p.title,p.status,p.is_fixture,p.is_published,p.updated_at,"
            "i.status AS intake_status,"
            "(SELECT count(*) FROM uploads u WHERE u.project_id=p.id "
            "AND u.status='pending') AS pending_uploads,"
            "(SELECT count(*) FROM uploads u WHERE u.project_id=p.id "
            "AND u.status='complete') AS verified_uploads,"
            "j.kind AS job_kind,j.status AS job_status,j.attempt_count,j.max_attempts,"
            "r.status AS planning_status,r.message AS planning_message "
            "FROM projects p LEFT JOIN intake_sessions i ON i.project_id=p.id "
            "LEFT JOIN planning_requests r ON r.project_id=p.id "
            "LEFT JOIN LATERAL (SELECT kind,status,attempt_count,max_attempts FROM jobs "
            "WHERE project_id=p.id ORDER BY created_at DESC,id DESC LIMIT 1) j ON true "
            "WHERE p.owner_id=%s ORDER BY p.created_at DESC,p.id DESC LIMIT %s OFFSET %s",
            (profile.user_id, limit + 1, offset),
        ).fetchall()
        projects = [{**dict(row), "resume": resume_link(dict(row))} for row in rows[:limit]]
        return {"projects": projects, "has_more": len(rows) > limit}


def event_page(
    store: ProjectStore, project_id: UUID, owner_id: UUID, after: int, limit: int = 100
) -> dict[str, Any]:
    # A single statement gives ownership, watermark and events one MVCC snapshot.
    # No project lock or database transaction survives a yield or idle interval.
    with store.connection() as conn:
        row = conn.execute(
            "SELECT p.event_sequence,p.status,"
            "coalesce((SELECT jsonb_agg(e.document ORDER BY e.sequence) FROM "
            "(SELECT sequence,jsonb_build_object('id',sequence::text,'type',event_type,"
            "'payload',payload,'created_at',created_at) AS document FROM project_events "
            "WHERE project_id=p.id AND sequence>%s ORDER BY sequence LIMIT %s) e),'[]'::jsonb) "
            "AS events FROM projects p WHERE p.id=%s AND p.owner_id=%s AND p.status<>'deleting'",
            (after, limit, project_id, owner_id),
        ).fetchone()
        if row is None:
            raise ProjectNotFound("Active project not found")
        watermark = int(str(row["event_sequence"]))
        if after > watermark:
            raise HTTPException(409, "Event cursor is ahead of this project; reload its activity")
        events = cast(list[dict[str, Any]], row["events"])
        return {
            "events": events,
            "next_cursor": events[-1]["id"] if events else str(after),
            "has_more": bool(events and int(events[-1]["id"]) < watermark),
        }


@dataclass(frozen=True)
class Subscription:
    store: ProjectStore
    project_id: UUID
    owner_id: UUID
    after: int


def subscription(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    after: Annotated[str, Query(max_length=19)] = "0",
    last_event_id: Annotated[list[str] | None, Header()] = None,
) -> Subscription:
    if last_event_id is not None and len(last_event_id) != 1:
        raise HTTPException(400, "One Last-Event-ID header is allowed")
    cursor = cursor_value(last_event_id[0] if last_event_id else after)
    event_page(store, project_id, profile.user_id, cursor)
    return Subscription(store, project_id, profile.user_id, cursor)


SubscriptionDep = Annotated[Subscription, Depends(subscription)]


@router.get("/v1/projects/{project_id}/events")
def poll_events(sub: SubscriptionDep) -> dict[str, Any]:
    return event_page(sub.store, sub.project_id, sub.owner_id, sub.after)


@router.get("/v1/projects/{project_id}/events/stream", response_class=EventSourceResponse)
async def stream_events(request: Request, sub: SubscriptionDep) -> AsyncIterator[ServerSentEvent]:
    cursor = sub.after
    yield ServerSentEvent(comment="Connected", retry=2000)
    while not await request.is_disconnected():
        try:
            page = await run_in_threadpool(
                event_page, sub.store, sub.project_id, sub.owner_id, cursor
            )
        except ProjectNotFound:
            yield ServerSentEvent(
                event="unavailable", data={"message": "Project no longer available"}
            )
            return
        except ProjectError:
            logger.warning("Dashboard event store unavailable; client can retry or poll")
            yield ServerSentEvent(event="retry", data={"message": "Event store unavailable"})
            return
        for event in page["events"]:
            cursor = int(event["id"])
            yield ServerSentEvent(event="activity", id=event["id"], data=event)
        if not page["has_more"]:
            await asyncio.sleep(1)
