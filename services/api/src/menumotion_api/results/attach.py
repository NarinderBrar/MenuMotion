"""Attach existing canonical results to chart scenes of the current draft (Task 4.5).

Plans saved before results were bound on save have chart scenes without
`Visual.results_ref`, so their stills cannot render. This builds any missing canonical
results from the frozen CSVs and binds them through an ordinary draft autosave with the
usual base-revision/version preconditions and idempotency key: no LLM call and no change
to frozen revisions.
"""

import copy
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header

from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectStoreDep
from menumotion_api.results.service import bind_scene_results, latest_pack, resolve_in_connection
from menumotion_api.revisions import DraftPatch, Preconditions, draft, mutate, owned, revision
from menumotion_api.uploads import request_key
from menumotion_specs.models import ArtifactRef

router = APIRouter(tags=["Canonical results"])


def attach_storyboard(
    document: dict[str, Any], results: dict[str, ArtifactRef]
) -> tuple[dict[str, Any], list[str]]:
    """Bound copy of the storyboard and the ids of scenes whose binding changed."""
    bound = bind_scene_results(copy.deepcopy(document), results)["storyboard"]
    before = {scene["id"]: scene for scene in document["storyboard"]["scenes"]}
    changed = [
        scene["id"]
        for scene in bound["scenes"]
        if (scene.get("visual") or {}).get("results_ref")
        != (before[scene["id"]].get("visual") or {}).get("results_ref")
    ]
    return bound, changed


@router.post("/v1/projects/{project_id}/draft/attach-results")
def attach_results(
    project_id: UUID,
    body: Preconditions,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    idempotency_key: Annotated[list[str] | None, Header()] = None,
) -> dict[str, Any]:
    key = request_key(idempotency_key)
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        owned(conn, store, project_id, profile.user_id)
        current = draft(conn, project_id, revision(conn, project_id))
        results = resolve_in_connection(
            conn, project_id, profile.user_id, latest_pack(conn, project_id), store, build=True
        )
    storyboard, changed = attach_storyboard(current["document"], results)
    if not changed:
        return {"attached": [], "draft": current}
    patch = DraftPatch(
        base_revision=body.base_revision,
        expected_version=body.expected_version,
        patch={"storyboard": storyboard},
    )
    saved = mutate(project_id, profile.user_id, store, key, patch, "patch")
    return {"attached": changed, "draft": saved}
