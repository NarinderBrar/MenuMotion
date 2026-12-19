"""Owned, immutable, project-scoped CSV result cache."""

import copy
import hashlib
import io
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from menumotion_api.frozen_data import frozen_rows
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import BUILDER_VERSION, MAX_BYTES, builder_key, read_result
from menumotion_specs.models import ArtifactRef, DatasetEvidence, EvidencePack


def result_inputs(conn: Any, project_id: UUID, pack_id: UUID) -> dict[str, Any]:
    """Verify frozen identities as the planner does, also after planning has finished."""
    row = conn.execute(
        "SELECT * FROM evidence_packs WHERE project_id=%s AND id=%s", (project_id, pack_id)
    ).fetchone()
    if row is None:
        raise ProjectNotFound("Evidence bundle not found")
    document = row["document"]
    if document.get("planning_ready") is not True or document.get("approved") is not False:
        raise ProjectConflict("Results require a planning-ready evidence bundle")
    intake = conn.execute(
        "SELECT * FROM frozen_intakes WHERE project_id=%s AND id=%s",
        (project_id, row["intake_id"]),
    ).fetchone()
    if (
        intake is None
        or not intake["document"]["report"].get("ready")
        or intake["content_hash"] != document.get("intake_hash")
    ):
        raise ProjectConflict("Frozen intake identity differs or is not ready")
    sources = []
    for file in intake["document"]["report"]["files"]:
        source = conn.execute(
            "SELECT p.report,p.source_sha256,a.sha256,s.metadata FROM source_profiles p "
            "JOIN source_items s ON s.project_id=p.project_id AND s.id=p.source_item_id "
            "JOIN artifacts a ON a.project_id=s.project_id AND a.id=s.artifact_id "
            "WHERE p.project_id=%s AND p.id=%s AND s.id=%s AND s.snapshot_id=%s",
            (project_id, UUID(file["profile_id"]), UUID(file["source_id"]), intake["snapshot_id"]),
        ).fetchone()
        if (
            source is None
            or source["source_sha256"] != file["sha256"]
            or source["sha256"] != file["sha256"]
            or source["metadata"]["path"] != file["path"]
        ):
            raise ProjectConflict("Frozen source/profile identity is unavailable")
        sources.append({**file, "report": source["report"]})
    return {
        "pack": EvidencePack.model_validate(document["pack"], strict=True),
        "intake": dict(intake),
        "sources": sources,
    }


def latest_pack(conn: Any, project_id: UUID) -> UUID:
    row = conn.execute(
        "SELECT id FROM evidence_packs WHERE project_id=%s "
        "AND document->>'planning_ready'='true' AND document->>'approved'='false' "
        "ORDER BY created_at DESC,id DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    if row is None:
        raise ProjectNotFound("No planning-ready evidence bundle")
    return UUID(str(row["id"]))


def cached(conn: Any, project_id: UUID, dataset: DatasetEvidence) -> ArtifactRef | None:
    row = conn.execute(
        "SELECT sha256,metadata FROM canonical_results "
        "WHERE project_id=%s AND dataset_hash=%s AND builder_version=%s",
        (project_id, dataset.source.dataset_hash, builder_key(dataset.source.row_filter)),
    ).fetchone()
    if row is None:
        return None
    columns = row["metadata"]["columns"]
    if set(columns) != set(dataset.source.columns) or any(
        columns[name]["unit"] != unit for name, unit in dataset.units.items()
    ):
        raise ProjectConflict("Frozen dataset units differ from its immutable canonical result")
    return result_ref(row["sha256"])


def result_ref(sha: str) -> ArtifactRef:
    return ArtifactRef(name="result-" + sha[7:], sha256=sha)


def resolve_in_connection(
    conn: Any, project_id: UUID, owner_id: UUID, pack_id: UUID, store: ProjectStore, *, build: bool
) -> dict[str, ArtifactRef]:
    inputs = result_inputs(conn, project_id, pack_id)
    rows_for = frozen_rows(conn, store, project_id, inputs)
    results: dict[str, ArtifactRef] = {}
    for dataset in inputs["pack"].items:
        if not isinstance(dataset, DatasetEvidence):
            continue
        ref = cached(conn, project_id, dataset)
        if ref is None and build:
            try:
                raw = build_result(dataset, rows_for(dataset.id))
                metadata, _ = read_result(raw)
            except ValueError as error:
                raise ProjectConflict("Frozen CSV cannot produce a canonical result") from error
            sha = "sha256:" + hashlib.sha256(raw).hexdigest()
            existing = conn.execute(
                "SELECT id,producer,classification FROM artifacts "
                "WHERE project_id=%s AND sha256=%s",
                (project_id, sha),
            ).fetchone()
            if existing:
                if (existing["producer"], existing["classification"]) != (
                    BUILDER_VERSION,
                    "private",
                ):
                    raise ProjectConflict("Existing result has different provenance")
                artifact_id = existing["id"]
            else:
                artifact_id = uuid4()
                object_key = f"projects/{project_id}/objects/{sha[7:]}"
                store.store.put_object(
                    store.settings.s3_bucket,
                    object_key,
                    io.BytesIO(raw),
                    len(raw),
                    content_type="application/x-npz",
                )
                conn.execute(
                    "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,kind,"
                    "classification,producer,tool_versions) "
                    "VALUES (%s,%s,%s,%s,'application/x-npz',"
                    "%s,'derived','private',%s,%s)",
                    (
                        artifact_id,
                        project_id,
                        sha,
                        object_key,
                        len(raw),
                        BUILDER_VERSION,
                        Jsonb({"canonical_results": BUILDER_VERSION}),
                    ),
                )
            conn.execute(
                "INSERT INTO canonical_results "
                "(project_id,dataset_hash,builder_version,artifact_id,sha256,metadata) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (
                    project_id,
                    dataset.source.dataset_hash,
                    builder_key(dataset.source.row_filter),
                    artifact_id,
                    sha,
                    Jsonb(metadata),
                ),
            )
            ref = result_ref(sha)
        if ref is not None:
            results[dataset.id] = ref
    return results


def resolve_results(
    project_id: UUID, owner_id: UUID, pack_id: UUID, store: ProjectStore
) -> dict[str, ArtifactRef]:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        project = store.lock_project(conn, project_id, owner_id)
        if project.status == "deleting":
            raise ProjectConflict("Project is being deleted")
        return resolve_in_connection(conn, project_id, owner_id, pack_id, store, build=True)


def bind_scene_results(document: dict[str, Any], results: dict[str, ArtifactRef]) -> dict[str, Any]:
    """Bind a copy before normal revision sealing; existing revision hashes are untouched."""
    bound = copy.deepcopy(document)
    for scene in bound.get("storyboard", {}).get("scenes", []):
        visual = scene.get("visual")
        if isinstance(visual, dict):
            dataset_id = visual.get("params", {}).get("dataset_id")
            if isinstance(dataset_id, str) and dataset_id in results:
                visual["results_ref"] = results[dataset_id].model_dump(mode="json")
    return bound


def read_artifact(project_id: UUID, owner_id: UUID, sha: str, store: ProjectStore) -> bytes:
    with store.connection() as raw_conn:
        conn: Any = raw_conn
        store.lock_project(conn, project_id, owner_id)
        row = conn.execute(
            "SELECT a.object_key,a.size_bytes FROM canonical_results r JOIN artifacts a "
            "ON a.project_id=r.project_id AND a.id=r.artifact_id AND a.sha256=r.sha256 "
            "WHERE r.project_id=%s AND r.sha256=%s AND a.classification='private' LIMIT 1",
            (project_id, sha),
        ).fetchone()
        if row is None:
            raise ProjectNotFound("Canonical result not found")
        if row["size_bytes"] > MAX_BYTES + 65536:
            raise ProjectConflict("Canonical result exceeds size limit")
        response = store.store.get_object(store.settings.s3_bucket, row["object_key"])
        try:
            raw = response.read(MAX_BYTES + 65537)
        finally:
            response.close()
            response.release_conn()
        if len(raw) != row["size_bytes"] or "sha256:" + hashlib.sha256(raw).hexdigest() != sha:
            raise ProjectConflict("Canonical result checksum or size differs")
        return raw
