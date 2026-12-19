"""Private parsing persistence, cache invalidation and anchored full-text retrieval."""

import hashlib
import io
import os
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
import pytest
from menumotion_agent.parsing import ALGORITHM_VERSION, canonical
from menumotion_api.parsing import (
    ParsePolicy,
    complete_parse,
    enqueue_parse,
    parse_transfers,
    read_profiles,
    search,
)
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectStore
from menumotion_pipeline.queue import JobConflict, Queue
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
VERSION = "sha256:" + "1" * 64
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic parser reviewer")


def setup_source(core: ProjectStore, existing: UUID | None = None) -> tuple[UUID, UUID, UUID]:
    project = (
        core.get(existing)
        if existing
        else core.create("Synthetic parsing persistence", is_fixture=True)
    )
    content = b"Synthetic Janus particle feedback with page anchors."
    artifact = core.put_artifact(
        project.id, content, mime="text/plain", kind="original", producer="parser-test"
    )
    upload_id, snapshot_id, source_id = uuid4(), uuid4(), uuid4()
    metadata = {
        "path": "notes.txt",
        "sha256": artifact.sha256,
        "size_bytes": len(content),
        "mime": "text/plain",
        "stored_only": False,
        "artifact_id": str(artifact.id),
    }
    frozen = {"files": [metadata], "code_policy": "stored_only"}
    with core.connection() as conn:
        conn.execute(
            "INSERT INTO uploads (id,project_id,object_key,filename,status,"
            "sha256,size_bytes,artifact_id) "
            "VALUES (%s,%s,%s,'notes.txt','complete',%s,%s,%s)",
            (
                upload_id,
                project.id,
                f"projects/{project.id}/uploads/{upload_id}/payload",
                artifact.sha256,
                len(content),
                artifact.id,
            ),
        )
        conn.execute(
            "INSERT INTO input_snapshots (id,project_id,upload_id,content_hash,manifest) "
            "VALUES (%s,%s,%s,%s,%s)",
            (
                snapshot_id,
                project.id,
                upload_id,
                "sha256:" + hashlib.sha256(canonical(frozen)).hexdigest(),
                Jsonb(frozen),
            ),
        )
        conn.execute(
            "INSERT INTO source_items (id,project_id,snapshot_id,artifact_id,role,metadata) "
            "VALUES (%s,%s,%s,%s,'unclassified',%s)",
            (source_id, project.id, snapshot_id, artifact.id, Jsonb(metadata)),
        )
    return project.id, upload_id, source_id


def prepare(core: ProjectStore) -> tuple[Queue, UUID, UUID, dict[str, object]]:
    project_id, upload_id, source_id = setup_source(core)
    queue = Queue(core.settings.database_url)
    with patch("menumotion_api.parsing.runtime_version", return_value=VERSION):
        job = enqueue_parse(upload_id, ParsePolicy(), PROFILE, queue, core)
        assert (
            enqueue_parse(upload_id, ParsePolicy(), PROFILE, queue, core)["job_id"] == job["job_id"]
        )
    leased = queue.lease(queue.session("cpu", project_id))
    assert leased is not None
    return queue, project_id, source_id, leased


def stage(
    core: ProjectStore,
    job: dict[str, object],
    source_id: UUID,
    *,
    bad_identity: bool = False,
    cache_hit: bool = False,
) -> None:
    with core.connection() as conn:
        row = conn.execute("SELECT metadata FROM source_items WHERE id=%s", (source_id,)).fetchone()
        assert row is not None and isinstance(row["metadata"], dict)
        sha = row["metadata"]["sha256"]
    result = {
        "version": 1,
        "algorithm_version": ALGORITHM_VERSION,
        "runtime_version": VERSION,
        "policy": {"upper_bounds": {}, "lower_bounds": {}},
        "profiles": [
            {
                "source_id": str(uuid4() if bad_identity else source_id),
                "sha256": sha,
                "path": "notes.txt",
                "cache_hit": cache_hit,
                "report": {
                    "kind": "text",
                    "issues": [],
                    "chunks": [
                        {
                            "text": "Synthetic Janus particle feedback.",
                            "anchor": {"page": 3, "offset": 10},
                        }
                    ],
                },
            }
        ],
    }
    content = canonical(result)
    core.store.put_object(
        core.settings.s3_bucket, str(job["staging_key"]), io.BytesIO(content), len(content)
    )


def test_parse_freezes_profile_and_search_keeps_source_anchor(core: ProjectStore) -> None:
    queue, project_id, source_id, job = prepare(core)
    stage(core, job, source_id)
    complete_parse(UUID(str(job["id"])), str(job["token"]), queue, core)
    profiles = read_profiles(project_id, PROFILE, core)
    assert len(profiles) == 1
    results = search(project_id, PROFILE, core, "particle")
    assert len(results) == 1 and results[0]["source_item_id"] == source_id
    assert results[0]["anchor"] == {"page": 3, "offset": 10}
    with core.connection() as conn:
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "UPDATE source_profiles SET report='{}' WHERE project_id=%s", (project_id,)
            )


def test_wrong_source_and_cancelled_attempt_create_no_profiles(core: ProjectStore) -> None:
    queue, project_id, source_id, job = prepare(core)
    stage(core, job, source_id, bad_identity=True)
    with pytest.raises(JobConflict):
        complete_parse(UUID(str(job["id"])), str(job["token"]), queue, core)
    stage(core, job, source_id)
    queue.cancel(project_id, UUID(str(job["id"])), LOCAL_USER_ID)
    with pytest.raises(JobConflict):
        complete_parse(UUID(str(job["id"])), str(job["token"]), queue, core)
    assert read_profiles(project_id, PROFILE, core) == []


def test_cache_and_search_cannot_cross_project_boundaries(core: ProjectStore) -> None:
    queue, project_id, source_id, job = prepare(core)
    stage(core, job, source_id)
    complete_parse(UUID(str(job["id"])), str(job["token"]), queue, core)
    other, upload_id, _ = setup_source(core)
    with patch("menumotion_api.parsing.runtime_version", return_value=VERSION):
        enqueue_parse(upload_id, ParsePolicy(), PROFILE, queue, core)
    leased = queue.lease(queue.session("cpu", other))
    assert leased is not None
    with queue.connection() as conn:
        _, attempt = queue.locked_attempt(conn, leased["id"], leased["token"])
        transfers = parse_transfers(conn, leased, attempt, core)
    transfer_sources = transfers["sources"]
    assert isinstance(transfer_sources, list) and transfer_sources[0]["cached_report"] is None
    assert search(other, PROFILE, core, "particle") == []
    with core.connection() as conn:
        source = conn.execute(
            "SELECT source_sha256 FROM source_profiles WHERE project_id=%s", (project_id,)
        ).fetchone()
        assert source is not None


def test_same_project_new_snapshot_uses_matching_owned_cache(core: ProjectStore) -> None:
    queue, project_id, source_id, job = prepare(core)
    stage(core, job, source_id)
    complete_parse(UUID(str(job["id"])), str(job["token"]), queue, core)
    _, upload_id, new_source = setup_source(core, project_id)
    with patch("menumotion_api.parsing.runtime_version", return_value=VERSION):
        enqueue_parse(upload_id, ParsePolicy(), PROFILE, queue, core)
    leased = queue.lease(queue.session("cpu", project_id))
    assert leased is not None
    with queue.connection() as conn:
        _, attempt = queue.locked_attempt(conn, leased["id"], leased["token"])
        transfer = parse_transfers(conn, leased, attempt, core)
    values = transfer["sources"]
    assert isinstance(values, list) and values[0]["cached_report"] is not None
    stage(core, leased, new_source, cache_hit=True)
    complete_parse(leased["id"], leased["token"], queue, core)
    results = read_profiles(project_id, PROFILE, core)
    assert len(results) == 2 and sum(bool(result["cache_hit"]) for result in results) == 1


def test_revision_change_can_enqueue_fresh_parse_after_fencing(core: ProjectStore) -> None:
    queue, project_id, _, job = prepare(core)
    with core.connection() as conn:
        upload = conn.execute(
            "SELECT upload_id FROM input_snapshots WHERE project_id=%s", (project_id,)
        ).fetchone()
        assert upload is not None
        upload_id = UUID(str(upload["upload_id"]))
        conn.execute(
            "INSERT INTO project_revisions (project_id,revision,document,content_hash) "
            "VALUES (%s,1,'{}',%s)",
            (project_id, "sha256:" + "0" * 64),
        )
    queue.sweep()
    with patch("menumotion_api.parsing.runtime_version", return_value=VERSION):
        new = enqueue_parse(upload_id, ParsePolicy(), PROFILE, queue, core)
    assert new["job_id"] != job["id"]
