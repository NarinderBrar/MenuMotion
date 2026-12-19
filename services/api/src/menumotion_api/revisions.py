"""Owned autosaves and immutable revisions with explicit optimistic preconditions."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Path, Query, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import (
    ProjectConflict,
    ProjectNotFound,
    ProjectStore,
    ProjectStoreDep,
    local_input_allowed,
)
from menumotion_api.revision_rules import (
    apply_patch,
    authored_content,
    bounded,
    checked_document,
    diff,
    sealed_document,
)
from menumotion_api.uploads import request_key
from menumotion_specs.canonical import content_hash
from menumotion_specs.models import JsonValue

router = APIRouter(tags=["Local revisions"])


class Preconditions(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    base_revision: int = Field(ge=1, le=2147483647, strict=True)
    expected_version: int = Field(ge=0, le=2147483647, strict=True)


class DraftPatch(Preconditions):
    patch: dict[str, JsonValue] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def patch_bounds(self) -> "DraftPatch":
        bounded(self.patch)
        return self


class RestoreRequest(Preconditions):
    discard_draft: bool = Field(default=False, strict=True)


def owned(conn: Any, store: ProjectStore, project_id: UUID, owner_id: UUID) -> None:
    project = store.lock_project(conn, project_id, owner_id)
    if not local_input_allowed(project) or project.status == "deleting":
        raise ProjectConflict(
            "Revision APIs require an active synthetic or published-paper project"
        )


def synthetic_project(conn: Any, project_id: UUID) -> bool:
    """Synthetic fixtures may never hold recorded data; published papers may (migration 026)."""
    row = conn.execute("SELECT is_fixture FROM projects WHERE id=%s", (project_id,)).fetchone()
    return bool(row and row["is_fixture"])


def revision(conn: Any, project_id: UUID, number: int | None = None) -> dict[str, Any]:
    if number is None:
        row = conn.execute(
            "SELECT * FROM project_revisions WHERE project_id=%s ORDER BY revision DESC LIMIT 1",
            (project_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM project_revisions WHERE project_id=%s AND revision=%s",
            (project_id, number),
        ).fetchone()
    if row is None:
        raise ProjectNotFound("Project revision not found")
    try:
        document = checked_document(row["document"], synthetic=synthetic_project(conn, project_id))
        if (document.project_id, document.revision, document.content_hash) != (
            str(project_id),
            row["revision"],
            row["content_hash"],
        ):
            raise ValueError("Revision identity differs")
    except ValueError as error:
        raise ProjectConflict("Stored revision is not a verified ProjectSpec") from error
    return dict(row)


def projected(head: dict[str, Any]) -> dict[str, Any]:
    return sealed_document(head["document"], head["revision"] + 1, head["content_hash"])


def draft(conn: Any, project_id: UUID, head: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM project_draft_versions WHERE project_id=%s ORDER BY version DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    base = projected(head)
    return {
        "version": row["version"] if row else 0,
        "base_revision": row["base_revision"] if row else head["revision"],
        "current_revision": head["revision"],
        "document": row["document"] if row else base,
        "dirty": bool(
            row
            and content_hash(authored_content(row["document"]))
            != content_hash(authored_content(base))
        ),
        "stale": bool(row and row["base_revision"] != head["revision"]),
    }


def stale(
    conn: Any,
    project_id: UUID,
    body: Preconditions,
    current: dict[str, Any],
    message: str = "Draft changed; reload and reconcile before saving",
) -> None:
    previous = conn.execute(
        "SELECT document FROM project_draft_versions WHERE project_id=%s "
        "AND version=%s AND base_revision=%s",
        (project_id, body.expected_version, body.base_revision),
    ).fetchone()
    expected = previous["document"] if previous else None
    if body.expected_version == 0:
        try:
            expected = projected(revision(conn, project_id, body.base_revision))
        except ProjectNotFound:
            pass
    raise HTTPException(
        409,
        detail={
            "code": "stale_draft",
            "message": message,
            "current": current,
            "expected_document_available": expected is not None,
            "diff": diff(expected, current["document"]) if expected is not None else None,
        },
    )


def precondition(
    conn: Any,
    project_id: UUID,
    body: Preconditions,
    current: dict[str, Any],
    *,
    restoring: bool = False,
) -> None:
    if (
        body.expected_version != current["version"]
        or body.base_revision != current["current_revision"]
        or (current["stale"] and not restoring)
    ):
        stale(conn, project_id, body, current)


def save_draft(
    conn: Any, project_id: UUID, version: int, base: int, document: dict[str, Any]
) -> None:
    conn.execute(
        "INSERT INTO project_draft_versions "
        "(project_id,version,base_revision,document,content_hash) "
        "VALUES (%s,%s,%s,%s,%s)",
        (project_id, version, base, Jsonb(document), document["content_hash"]),
    )


def append_revision(
    conn: Any,
    project_id: UUID,
    document: dict[str, Any],
    previous: dict[str, Any] | None,
    restored_from: int | None = None,
) -> dict[str, Any]:
    """Trusted producer primitive: caller holds the project lock; no initial-plan HTTP API."""
    number = previous["revision"] + 1 if previous else 1
    result = sealed_document(
        {**document, "project_id": str(project_id)},
        number,
        previous["content_hash"] if previous else None,
    )
    checked_document(result, synthetic=synthetic_project(conn, project_id))
    conn.execute(
        "INSERT INTO project_revisions "
        "(project_id,revision,parent_revision,document,content_hash,restored_from_revision) "
        "VALUES (%s,%s,%s,%s,%s,%s)",
        (
            project_id,
            number,
            previous["revision"] if previous else None,
            Jsonb(result),
            result["content_hash"],
            restored_from,
        ),
    )
    old_scenes = (
        {scene["id"]: scene for scene in previous["document"]["storyboard"]["scenes"]}
        if previous
        else {}
    )
    for scene in result["storyboard"]["scenes"]:
        if scene["content_hash"] == old_scenes.get(scene["id"], {}).get("content_hash"):
            continue
        parent = conn.execute(
            "SELECT revision FROM scene_revisions WHERE project_id=%s AND scene_id=%s "
            "ORDER BY revision DESC LIMIT 1",
            (project_id, scene["id"]),
        ).fetchone()
        scene_number = parent["revision"] + 1 if parent else 1
        conn.execute(
            "INSERT INTO scene_revisions "
            "(project_id,scene_id,revision,project_revision,content_hash,document,parent_revision) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (
                project_id,
                scene["id"],
                scene_number,
                number,
                scene["content_hash"],
                Jsonb(scene),
                parent["revision"] if parent else None,
            ),
        )
    conn.execute(
        "INSERT INTO project_events (project_id,event_type,payload) "
        "VALUES (%s,'revision.created',%s)",
        (project_id, Jsonb({"revision": number, "restored_from_revision": restored_from})),
    )
    return {"revision": number, "document": result, "content_hash": result["content_hash"]}


def mutate(
    project_id: UUID,
    owner_id: UUID,
    store: ProjectStore,
    key: str,
    body: Preconditions,
    kind: str,
    target: int | None = None,
) -> dict[str, Any]:
    identity = content_hash({"kind": kind, "target": target, "body": body.model_dump(mode="json")})
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        owned(conn, store, project_id, owner_id)
        receipt = conn.execute(
            "SELECT * FROM revision_requests WHERE project_id=%s AND idempotency_key=%s",
            (project_id, key),
        ).fetchone()
        if receipt:
            if receipt["request_hash"] != identity:
                raise ProjectConflict("Idempotency key was used for different revision work")
            return dict(receipt["result"])
        project = store.lock_project(conn, project_id, owner_id)
        if project.status != "storyboard_review":
            raise ProjectConflict("Save revisions only while the project is in storyboard review")
        head = revision(conn, project_id)
        if project.job_revision != head["revision"]:
            raise ProjectConflict("Revision head and worker fence differ")
        current = draft(conn, project_id, head)
        precondition(conn, project_id, body, current, restoring=kind == "restore")
        if isinstance(body, DraftPatch):
            try:
                assessments = None
                storyboard_patch = body.patch.get("storyboard")
                if (
                    not current["document"]["storyboard"].get("figure_workflow")
                    and isinstance(storyboard_patch, dict)
                    and storyboard_patch.get("figure_workflow") is not None
                ):
                    from menumotion_api.planner.service import read_plan

                    try:
                        summary = read_plan(conn, project_id)["document"]
                    except ProjectNotFound:
                        summary = {}
                    analysis = summary.get("visual_analysis") or {}
                    assessments = analysis.get("figures", []) if isinstance(analysis, dict) else []
                document = apply_patch(
                    current["document"], body.patch, figure_assessments=assessments
                )
                checked_document(document, synthetic=project.is_fixture)
            except ValueError as error:
                raise HTTPException(
                    422, detail="Invalid draft patch: " + str(error).splitlines()[0]
                ) from error
            if document["content_hash"] != current["document"]["content_hash"]:
                save_draft(conn, project_id, current["version"] + 1, head["revision"], document)
                from menumotion_api.ai_voice import auto_voice

                auto_voice(conn, project_id, head["revision"], current["document"], document)
                conn.execute(
                    "INSERT INTO project_events (project_id,event_type,payload) "
                    "VALUES (%s,'draft.saved',%s)",
                    (
                        project_id,
                        Jsonb(
                            {"version": current["version"] + 1, "base_revision": head["revision"]}
                        ),
                    ),
                )
            result = draft(conn, project_id, head)
        else:
            if kind == "restore":
                if not isinstance(body, RestoreRequest) or target is None:
                    raise ValueError("Restore target is required")
                if current["dirty"] and not body.discard_draft:
                    stale(
                        conn,
                        project_id,
                        body,
                        current,
                        "Restore would discard draft edits; "
                        "save them or explicitly set discard_draft",
                    )
                document = revision(conn, project_id, target)["document"]
            else:
                document = current["document"]
            created = kind == "restore" or current["dirty"]
            if created:
                saved = append_revision(
                    conn, project_id, document, head, target if kind == "restore" else None
                )
                new_head = revision(conn, project_id, saved["revision"])
                save_draft(
                    conn, project_id, current["version"] + 1, saved["revision"], projected(new_head)
                )
            else:
                saved = head
            result = {
                "revision": saved["revision"],
                "content_hash": saved["content_hash"],
                "draft_version": current["version"] + int(created),
                "created": created,
            }
        conn.execute(
            "INSERT INTO revision_requests (project_id,idempotency_key,request_hash,result) "
            "VALUES (%s,%s,%s,%s)",
            (project_id, key, identity, Jsonb(result)),
        )
        return result


@router.get("/v1/projects/{project_id}/draft")
def read_draft(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        owned(conn, store, project_id, profile.user_id)
        return draft(conn, project_id, revision(conn, project_id))


@router.patch("/v1/projects/{project_id}/draft")
def patch_draft(
    project_id: UUID,
    body: DraftPatch,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    idempotency_key: Annotated[list[str] | None, Header()] = None,
) -> dict[str, Any]:
    return mutate(project_id, profile.user_id, store, request_key(idempotency_key), body, "patch")


@router.post("/v1/projects/{project_id}/revisions")
def freeze_draft(
    project_id: UUID,
    body: Preconditions,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    response: Response,
    idempotency_key: Annotated[list[str] | None, Header()] = None,
) -> dict[str, Any]:
    result = mutate(
        project_id, profile.user_id, store, request_key(idempotency_key), body, "freeze"
    )
    response.status_code = 201 if result["created"] else 200
    return result


@router.post("/v1/projects/{project_id}/revisions/{number}/restore", status_code=201)
def restore(
    project_id: UUID,
    number: Annotated[int, Path(ge=1, le=2147483647)],
    body: RestoreRequest,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    idempotency_key: Annotated[list[str] | None, Header()] = None,
) -> dict[str, Any]:
    return mutate(
        project_id, profile.user_id, store, request_key(idempotency_key), body, "restore", number
    )


@router.get("/v1/projects/{project_id}/revisions/{number}")
def read_revision(
    project_id: UUID, number: int, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        owned(conn, store, project_id, profile.user_id)
        return revision(conn, project_id, number)


@router.get("/v1/projects/{project_id}/revisions")
def list_revisions(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict[str, Any]]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        owned(conn, store, project_id, profile.user_id)
        return list(
            conn.execute(
                "SELECT revision,parent_revision,restored_from_revision,content_hash,created_at "
                "FROM project_revisions WHERE project_id=%s "
                "ORDER BY revision DESC LIMIT %s OFFSET %s",
                (project_id, limit, offset),
            ).fetchall()
        )


@router.get("/v1/projects/{project_id}/revision-comparisons")
def compare_revisions(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    from_revision: Annotated[int, Query(ge=1)],
    to_revision: Annotated[int, Query(ge=1)],
) -> dict[str, Any]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        owned(conn, store, project_id, profile.user_id)
        before = revision(conn, project_id, from_revision)
        after = revision(conn, project_id, to_revision)
        return {
            "from_revision": from_revision,
            "to_revision": to_revision,
            "diff": diff(before["document"], after["document"]),
        }
