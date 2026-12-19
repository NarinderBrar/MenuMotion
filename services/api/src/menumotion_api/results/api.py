"""Local canonical result map and private artifact endpoints."""

import io
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Response
from fastapi.responses import StreamingResponse
from psycopg.types.json import Jsonb

from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectStoreDep
from menumotion_api.results.service import latest_pack, read_artifact, resolve_in_connection
from menumotion_api.uploads import request_key

router = APIRouter(tags=["Canonical results"])
Key = Annotated[list[str] | None, Header(alias="Idempotency-Key")]


@router.get("/v1/projects/{project_id}/results")
def get_results(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep, response: Response
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, profile.user_id)
        results = resolve_in_connection(
            conn, project_id, profile.user_id, latest_pack(conn, project_id), store, build=False
        )
    return {
        "results": {
            key: ref.model_dump(mode="json", exclude={"visibility"}) for key, ref in results.items()
        }
    }


@router.post("/v1/projects/{project_id}/results")
def post_results(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    response: Response,
    idempotency_key: Key = None,
    local_request: Annotated[list[str] | None, Header(alias="X-MenuMotion-Local-Request")] = None,
) -> dict[str, Any]:
    if local_request != ["1"]:
        raise HTTPException(403, "Local request header required")
    key = request_key(idempotency_key)
    response.headers["Cache-Control"] = "no-store"
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, profile.user_id)
        receipt = conn.execute(
            "SELECT result FROM canonical_result_requests WHERE project_id=%s AND request_key=%s",
            (project_id, key),
        ).fetchone()
        if receipt:
            return dict(receipt["result"])
        pack_id = latest_pack(conn, project_id)
        results = resolve_in_connection(
            conn, project_id, profile.user_id, pack_id, store, build=True
        )
        payload = {
            "results": {
                identity: ref.model_dump(mode="json", exclude={"visibility"})
                for identity, ref in results.items()
            }
        }
        conn.execute(
            "INSERT INTO canonical_result_requests "
            "(project_id,request_key,evidence_pack_id,result) "
            "VALUES (%s,%s,%s,%s)",
            (project_id, key, pack_id, Jsonb(payload)),
        )
    return payload


@router.get("/v1/projects/{project_id}/results/{sha256}")
def get_result(
    project_id: UUID, sha256: str, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> StreamingResponse:
    from re import fullmatch

    if fullmatch(r"sha256:[0-9a-f]{64}", sha256) is None:
        raise HTTPException(422, "Expected a sha256: hash")
    raw = read_artifact(project_id, profile.user_id, sha256, store)
    return StreamingResponse(
        io.BytesIO(raw),
        media_type="application/x-npz",
        headers={"Cache-Control": "no-store", "Content-Length": str(len(raw))},
    )
