"""Owned parsing jobs, context-sensitive cache keys and private full-text retrieval."""

import hashlib
import io
import json
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from menumotion_agent.parsing import ALGORITHM_VERSION, MAX_REPORT, canonical
from menumotion_pipeline.queue import JobConflict
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from menumotion_api.jobs import QueueDep, Token
from menumotion_api.parsing_figures import save_figures
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectNotFound, ProjectStore, ProjectStoreDep
from menumotion_api.safe_ingest import signer


class ParsePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    upper_bounds: dict[
        Annotated[str, Field(min_length=1, max_length=200)],
        Annotated[float, Field(allow_inf_nan=False)],
    ] = Field(default_factory=dict)
    lower_bounds: dict[
        Annotated[str, Field(min_length=1, max_length=200)],
        Annotated[float, Field(allow_inf_nan=False)],
    ] = Field(default_factory=dict)


def runtime_version() -> str:
    try:
        data = json.loads(
            (Path(__file__).resolve().parents[4] / "infra/parsing/runtime.json").read_text()
        )
        return str(data["runtime_version"])
    except (OSError, ValueError, KeyError) as error:
        raise HTTPException(
            503, "Build the local parser image and export its runtime descriptor first"
        ) from error


def cache_key(
    source: dict[str, Any], version: str, policy: dict[str, Any], dictionary_hash: str
) -> str:
    return (
        "sha256:"
        + hashlib.sha256(
            canonical(
                {
                    "sha256": source["sha256"],
                    "path": source["path"],
                    "runtime_version": version,
                    "algorithm": ALGORITHM_VERSION,
                    "policy": policy,
                    "dictionary_hash": dictionary_hash,
                }
            )
        ).hexdigest()
    )


def sources(conn: Any, snapshot_id: UUID, project_id: UUID) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT s.id,s.artifact_id,s.metadata,a.object_key,a.sha256,a.size_bytes "
        "FROM source_items s "
        "JOIN artifacts a ON a.id=s.artifact_id AND a.project_id=s.project_id "
        "WHERE s.snapshot_id=%s AND s.project_id=%s ORDER BY s.id",
        (snapshot_id, project_id),
    ).fetchall()
    return [
        {
            **row["metadata"],
            "source_id": str(row["id"]),
            "artifact_id": str(row["artifact_id"]),
            "object_key": row["object_key"],
            "sha256": row["sha256"],
            "size_bytes": row["size_bytes"],
        }
        for row in rows
    ]


def locked_parse(
    queue: Any, conn: Any, job_id: UUID, token: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    job, attempt = queue.locked_attempt(conn, job_id, token)
    if job["kind"] != "parse_sources":
        raise JobConflict("Attempt is not a parsing job")
    return job, attempt


router = APIRouter(tags=["Local parsing"])


@router.post("/v1/uploads/{upload_id}/parse", status_code=202)
def enqueue_parse(
    upload_id: UUID,
    body: ParsePolicy,
    profile: CurrentLocalProfile,
    queue: QueueDep,
    store: ProjectStoreDep,
) -> dict[str, object]:
    with store.connection() as conn:
        row = conn.execute(
            "SELECT id,project_id FROM input_snapshots WHERE upload_id=%s", (upload_id,)
        ).fetchone()
        if row is None:
            raise ProjectNotFound("Accepted input snapshot not found")
        project = store.lock_project(conn, UUID(str(row["project_id"])), profile.user_id)
        return enqueue_snapshot_parse(conn, project, UUID(str(row["id"])), body, queue)


def enqueue_snapshot_parse(
    conn: Any, project: Any, snapshot_id: UUID, body: ParsePolicy, queue: Any
) -> dict[str, object]:
    source_list = sources(conn, snapshot_id, project.id)
    dictionary_hash = (
        "sha256:"
        + hashlib.sha256(
            canonical(
                sorted(
                    (source["path"], source["sha256"])
                    for source in source_list
                    if source["path"].lower().endswith(".md")
                )
            )
        ).hexdigest()
    )
    version = runtime_version()
    spec = {
        "snapshot_id": str(snapshot_id),
        "target_revision": project.job_revision,
        "runtime_version": version,
        "policy": body.model_dump(),
        "dictionary_hash": dictionary_hash,
    }
    identity = hashlib.sha256(canonical(spec)).hexdigest()
    job = queue.enqueue(
        conn,
        project.id,
        key="parse-" + identity,
        kind="parse_sources",
        pool="cpu",
        spec=spec,
        timeout_seconds=600,
    )
    return {"job_id": job["id"], "status": job["status"]}


def parse_transfers(
    conn: Any, job: dict[str, Any], attempt: dict[str, Any], store: ProjectStore
) -> dict[str, object]:
    source_list = sources(conn, UUID(job["spec"]["snapshot_id"]), job["project_id"])
    if not source_list:
        raise JobConflict("Source snapshot is unavailable")
    signing = signer(store)
    cache_bytes = 0
    for source in source_list:
        key = cache_key(
            source,
            job["spec"]["runtime_version"],
            job["spec"]["policy"],
            job["spec"]["dictionary_hash"],
        )
        cached = conn.execute(
            "SELECT report FROM source_profiles WHERE project_id=%s AND cache_key=%s LIMIT 1",
            (job["project_id"], key),
        ).fetchone()
        cached_report = cached["report"] if cached else None
        encoded_size = len(canonical(cached_report)) if cached_report is not None else 0
        if cache_bytes + encoded_size > MAX_REPORT:
            cached_report = None
            encoded_size = 0
        cache_bytes += encoded_size
        source["cached_report"] = cached_report
        source["input_url"] = signing.presigned_get_object(
            store.settings.s3_bucket, source.pop("object_key"), expires=timedelta(seconds=15)
        )
    conn.execute(
        "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
        (job["id"],),
    )
    return {
        "sources": source_list,
        "policy": job["spec"]["policy"],
        "runtime_version": job["spec"]["runtime_version"],
        "upload_url": signing.presigned_put_object(
            store.settings.s3_bucket, attempt["staging_key"], expires=timedelta(seconds=15)
        ),
    }


@router.post("/internal/jobs/{job_id}/complete-parse")
def complete_parse(
    job_id: UUID, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, object]:
    with store.connection() as conn:
        job, attempt = locked_parse(queue, conn, job_id, token)
        response = store.store.get_object(store.settings.s3_bucket, attempt["staging_key"])
        try:
            content = response.read(MAX_REPORT + 1)
        finally:
            response.close()
            response.release_conn()
        if len(content) > MAX_REPORT:
            raise JobConflict("Parse report exceeds its limit")
        try:
            result = json.loads(content)
            canonical(result)
            if result.get("version") != 1:
                raise ValueError("Unsupported parser report version")
            if (
                result["runtime_version"] != job["spec"]["runtime_version"]
                or result["algorithm_version"] != ALGORITHM_VERSION
                or result["policy"] != job["spec"]["policy"]
            ):
                raise ValueError("Parser version or configuration differs")
            expected = {
                source["source_id"]: source
                for source in sources(conn, UUID(job["spec"]["snapshot_id"]), job["project_id"])
            }
            profiles = result["profiles"]
            if (
                not isinstance(profiles, list)
                or len(profiles) != len(expected)
                or {profile["source_id"] for profile in profiles} != set(expected)
            ):
                raise ValueError("Source set differs")
            for profile in profiles:
                source = expected[profile["source_id"]]
                if (
                    profile["sha256"] != source["sha256"]
                    or profile["path"] != source["path"]
                    or not isinstance(profile["report"], dict)
                ):
                    raise ValueError("Source identity differs")
                issues = profile["report"].get("issues", [])
                if (
                    not isinstance(issues, list)
                    or len(issues) > 400
                    or any(
                        not isinstance(issue, dict)
                        or not isinstance(issue.get("code"), str)
                        or not isinstance(issue.get("confirmation_blocked", False), bool)
                        for issue in issues
                    )
                ):
                    raise ValueError("Invalid issue records")
                chunks = profile["report"].get("chunks", [])
                if not isinstance(chunks, list) or len(chunks) > 2000:
                    raise ValueError("Chunk limit exceeded")
                for chunk in chunks:
                    if (
                        not isinstance(chunk["text"], str)
                        or len(chunk["text"]) > 8192
                        or not isinstance(chunk["anchor"], dict)
                    ):
                        raise ValueError("Invalid text anchor")
                tables = profile["report"].get("tables", [])
                if not isinstance(tables, list) or len(tables) > 40:
                    raise ValueError("Table limit exceeded")
                for table in tables:
                    grid = [*table["headers"], *table["rows"]]
                    if (
                        not isinstance(table["page"], int)
                        or not isinstance(table.get("caption", ""), str)
                        or len(grid) > 200
                        or any(
                            not isinstance(row, list)
                            or len(row) > 40
                            or any(not isinstance(cell, str) or len(cell) > 200 for cell in row)
                            for row in grid
                        )
                    ):
                        raise ValueError("Invalid table record")
        except (ValueError, KeyError, TypeError) as error:
            raise JobConflict("Invalid parser report") from error
        sha = "sha256:" + hashlib.sha256(content).hexdigest()
        artifact_id = uuid4()
        final = f"projects/{job['project_id']}/objects/{sha[7:]}"
        store.store.put_object(
            store.settings.s3_bucket,
            final,
            io.BytesIO(content),
            len(content),
            content_type="application/json",
        )
        existing = conn.execute(
            "SELECT id,classification,producer FROM artifacts WHERE project_id=%s AND sha256=%s",
            (job["project_id"], sha),
        ).fetchone()
        if existing:
            if (existing["classification"], existing["producer"]) != ("private", "parser-v1"):
                raise JobConflict("Existing report has different provenance")
            artifact_id = UUID(str(existing["id"]))
        else:
            conn.execute(
                "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,"
                "kind,classification,producer,tool_versions) "
                "VALUES (%s,%s,%s,%s,'application/json',%s,'derived','private','parser-v1',%s)",
                (
                    artifact_id,
                    job["project_id"],
                    sha,
                    final,
                    len(content),
                    Jsonb(
                        {"runtime": job["spec"]["runtime_version"], "algorithm": ALGORITHM_VERSION}
                    ),
                ),
            )
        for profile in profiles:
            source = expected[profile["source_id"]]
            key = cache_key(
                source,
                job["spec"]["runtime_version"],
                job["spec"]["policy"],
                job["spec"]["dictionary_hash"],
            )
            cache_hit = profile.get("cache_hit", False)
            if not isinstance(cache_hit, bool):
                raise JobConflict("Invalid cache declaration")
            if cache_hit:
                previous = conn.execute(
                    "SELECT report FROM source_profiles WHERE project_id=%s "
                    "AND cache_key=%s LIMIT 1",
                    (job["project_id"], key),
                ).fetchone()
                if previous is None or previous["report"] != profile["report"]:
                    raise JobConflict("Cached report does not match an owned cache entry")
            else:
                profile["report"] = save_figures(
                    conn, store, job["project_id"], source, profile["report"]
                )
            profile_id = uuid4()
            inserted = conn.execute(
                "INSERT INTO source_profiles (id,project_id,source_item_id,source_sha256,"
                "runtime_version,cache_key,report,report_artifact_id,cache_hit) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                (
                    profile_id,
                    job["project_id"],
                    UUID(profile["source_id"]),
                    source["sha256"],
                    job["spec"]["runtime_version"],
                    key,
                    Jsonb(profile["report"]),
                    artifact_id,
                    cache_hit,
                ),
            ).fetchone()
            if inserted:
                for index, chunk in enumerate(profile["report"].get("chunks", [])):
                    conn.execute(
                        "INSERT INTO source_text_chunks "
                        "(project_id,profile_id,ordinal,anchor,content) "
                        "VALUES (%s,%s,%s,%s,%s)",
                        (
                            job["project_id"],
                            profile_id,
                            index,
                            Jsonb(chunk["anchor"]),
                            chunk["text"],
                        ),
                    )
            conn.execute(
                "INSERT INTO artifact_parents VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                (job["project_id"], artifact_id, UUID(source["artifact_id"])),
            )
        if any(
            issue.get("confirmation_blocked")
            for profile in profiles
            for issue in profile["report"].get("issues", [])
        ):
            conn.execute(
                "UPDATE projects SET status='needs_input' WHERE id=%s AND status='ingesting'",
                (job["project_id"],),
            )
        queue.locked_attempt(conn, job_id, token)
        queue.end_attempt(conn, job, "succeeded")
        conn.execute(
            "UPDATE jobs SET status='succeeded',lease_until=NULL,result_artifact_id=%s WHERE id=%s",
            (artifact_id, job_id),
        )
        from menumotion_api.intake import after_parse

        after_parse(conn, job["project_id"], UUID(job["spec"]["snapshot_id"]), store)
        return {"artifact_id": artifact_id, "profiles": len(profiles)}


@router.get("/v1/projects/{project_id}/profiles")
def read_profiles(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> list[dict[str, object]]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        return conn.execute(
            "SELECT DISTINCT ON (source_item_id) id,source_item_id,source_sha256,"
            "runtime_version,report,cache_hit "
            "FROM source_profiles WHERE project_id=%s "
            "ORDER BY source_item_id,created_at DESC,id DESC",
            (project_id,),
        ).fetchall()


@router.get("/v1/projects/{project_id}/search")
def search(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[dict[str, object]]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        return conn.execute(
            "WITH latest AS (SELECT DISTINCT ON (source_item_id) id,source_item_id "
            "FROM source_profiles "
            "WHERE project_id=%s ORDER BY source_item_id,created_at DESC,id DESC) "
            "SELECT p.source_item_id,c.anchor,c.content,"
            "ts_rank_cd(c.search_vector,websearch_to_tsquery('english',%s)) AS rank "
            "FROM source_text_chunks c JOIN latest p ON p.id=c.profile_id "
            "WHERE c.project_id=%s AND c.search_vector@@websearch_to_tsquery('english',%s) "
            "ORDER BY rank DESC,c.id LIMIT %s",
            (project_id, q, project_id, q, limit),
        ).fetchall()
