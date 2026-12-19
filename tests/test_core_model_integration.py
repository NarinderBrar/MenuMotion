"""Core-model checks use isolated DB schemas and only their own synthetic S3 keys."""

import io
import os
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO
from unittest.mock import patch
from urllib.error import HTTPError as ResponseError
from urllib.request import urlopen
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from menumotion_api.bootstrap import migrate
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, ProfileStore, profile_store
from menumotion_api.projects import (
    Artifact,
    ProjectConflict,
    ProjectError,
    ProjectNotFound,
    ProjectStatus,
    ProjectStore,
    project_store,
)
from psycopg import sql
from urllib3.exceptions import HTTPError

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
HASH = "sha256:" + "0" * 64
CORE_TABLES = {
    "users",
    "projects",
    "uploads",
    "input_snapshots",
    "source_items",
    "evidence_items",
    "project_revisions",
    "scene_revisions",
    "change_proposals",
    "generation_runs",
    "candidates",
    "jobs",
    "job_attempts",
    "artifacts",
    "checks",
    "approvals",
    "publication_releases",
    "llm_calls",
    "budget_ledger",
    "project_events",
}


def revision(connection: psycopg.Connection[tuple[object, ...]], project_id: UUID) -> None:
    connection.execute(
        "INSERT INTO project_revisions (project_id, revision, document, content_hash) VALUES "
        "(%s, 1, '{}', %s)",
        (project_id, HASH),
    )


def candidate(connection: psycopg.Connection[tuple[object, ...]], project_id: UUID) -> UUID:
    revision(connection, project_id)
    run_id, candidate_id = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO generation_runs (id, project_id, revision, status) VALUES (%s, %s, 1, "
        "'complete')",
        (run_id, project_id),
    )
    connection.execute(
        "INSERT INTO candidates (id, project_id, generation_run_id, content_hash, manifest) "
        "VALUES (%s, %s, %s, %s, '{}')",
        (candidate_id, project_id, run_id, HASH),
    )
    return candidate_id


def test_core_tables_and_migration_replay(core: ProjectStore) -> None:
    migrate(core.settings.database_url, Path("infra/migrations"))
    with psycopg.connect(core.settings.database_url) as connection:
        names = {
            row[0]
            for row in connection.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = "
                "current_schema()"
            )
        }
        assert CORE_TABLES <= names
        assert connection.execute("SELECT count(*) FROM schema_migrations").fetchone() == (
            len(list(Path("infra/migrations").glob("*.sql"))),
        )


def test_project_transitions_reject_skips_and_reopening_deletion(core: ProjectStore) -> None:
    project = core.create("Synthetic lifecycle", is_fixture=True)
    with pytest.raises(ProjectConflict):
        core.transition(project.id, ProjectStatus.FINAL_REVIEW)
    for target in [
        ProjectStatus.INGESTING,
        ProjectStatus.NEEDS_INPUT,
        ProjectStatus.INGESTING,
        ProjectStatus.PLANNING,
        ProjectStatus.STORYBOARD_REVIEW,
        ProjectStatus.GENERATING,
        ProjectStatus.STORYBOARD_REVIEW,
        ProjectStatus.GENERATING,
        ProjectStatus.FINAL_REVIEW,
        ProjectStatus.STORYBOARD_REVIEW,
    ]:
        assert core.transition(project.id, target).status == target
    core.transition(project.id, ProjectStatus.DELETING)
    with pytest.raises(ProjectConflict):
        core.transition(project.id, ProjectStatus.INGESTING)
    with psycopg.connect(core.settings.database_url) as connection:
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute(
                "INSERT INTO project_events (project_id, event_type) VALUES (%s, 'too-late')",
                (project.id,),
            )
    core.delete(project.id)


def test_direct_sql_cannot_skip_project_state_or_remove_fixture_flag(core: ProjectStore) -> None:
    project = core.create("Synthetic protected identity", is_fixture=True)
    with psycopg.connect(core.settings.database_url) as connection:
        for statement, args in [
            ("UPDATE projects SET status = 'final_review' WHERE id = %s", (project.id,)),
            ("UPDATE projects SET is_fixture = false WHERE id = %s", (project.id,)),
            ("DELETE FROM projects WHERE id = %s", (project.id,)),
            (
                "INSERT INTO projects (id, owner_id, status) VALUES (%s, %s, 'planning')",
                (uuid4(), LOCAL_USER_ID),
            ),
        ]:
            with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
                connection.execute(statement, args)


def test_release_state_is_separate_and_blocks_live_record_removal(core: ProjectStore) -> None:
    project = core.create("Synthetic ordinary-project lifecycle")
    release_id = uuid4()
    with psycopg.connect(core.settings.database_url) as connection:
        candidate_id = candidate(connection, project.id)
        connection.execute(
            "INSERT INTO publication_releases (id, project_id, candidate_id, version) VALUES "
            "(%s, %s, %s, 1)",
            (release_id, project.id, candidate_id),
        )
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute(
                "UPDATE publication_releases SET status = 'live', manifest_hash = %s WHERE id = %s",
                (HASH, release_id),
            )
        connection.execute(
            "UPDATE publication_releases SET status = 'ready', manifest_hash = %s WHERE id = %s",
            (HASH, release_id),
        )
        connection.execute(
            "UPDATE publication_releases SET status = 'live', is_current = true WHERE id = %s",
            (release_id,),
        )
        assert connection.execute(
            "SELECT status FROM projects WHERE id = %s", (project.id,)
        ).fetchone() == ("created",)
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute("DELETE FROM publication_releases WHERE id = %s", (release_id,))
    with pytest.raises(ProjectConflict, match="Unpublish"):
        core.delete(project.id)
    with psycopg.connect(core.settings.database_url) as connection:
        connection.execute(
            "UPDATE publication_releases SET status = 'unpublished', is_current = false WHERE "
            "id = %s",
            (release_id,),
        )
    core.delete(project.id)


def test_fixture_release_cannot_go_live(core: ProjectStore) -> None:
    project = core.create("Synthetic fixture", is_fixture=True)
    with psycopg.connect(core.settings.database_url) as connection:
        candidate_id = candidate(connection, project.id)
        release_id = uuid4()
        connection.execute(
            "INSERT INTO publication_releases (id, project_id, candidate_id, version) VALUES "
            "(%s, %s, %s, 1)",
            (release_id, project.id, candidate_id),
        )
        connection.execute(
            "UPDATE publication_releases SET status = 'ready', manifest_hash = %s WHERE id = %s",
            (HASH, release_id),
        )
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute(
                "UPDATE publication_releases SET status = 'live' WHERE id = %s", (release_id,)
            )


def test_artifacts_deduplicate_only_within_project_and_originals_stay_private(
    core: ProjectStore,
) -> None:
    first, second = core.create("Synthetic A"), core.create("Synthetic B")
    content = b"Synthetic original bytes"

    def put(project_id: UUID) -> Artifact:
        return core.put_artifact(
            project_id, content, mime="text/plain", kind="original", producer="test"
        )

    a, duplicate, b = put(first.id), put(first.id), put(second.id)
    assert a.id == duplicate.id and a.sha256 == b.sha256
    assert a.object_key != b.object_key
    with pytest.raises(ProjectConflict):
        core.put_artifact(
            first.id,
            content,
            mime="text/plain",
            kind="original",
            producer="test",
            classification="public",
        )
    with psycopg.connect(core.settings.database_url) as connection:
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute(
                "UPDATE artifacts SET classification = 'public' WHERE id = %s", (a.id,)
            )
    core.delete(first.id)
    response = core.store.get_object(core.settings.s3_bucket, b.object_key)
    try:
        assert response.read() == content
    finally:
        response.close()
        response.release_conn()
    assert core.get(second.id).status == ProjectStatus.CREATED


def test_cross_project_artifact_parent_is_rejected(core: ProjectStore) -> None:
    first, second = core.create("Synthetic parent A"), core.create("Synthetic parent B")
    a = core.put_artifact(first.id, b"A", mime="text/plain", kind="derived", producer="test")
    b = core.put_artifact(second.id, b"B", mime="text/plain", kind="derived", producer="test")
    with psycopg.connect(core.settings.database_url) as connection:
        with pytest.raises(psycopg.errors.ForeignKeyViolation), connection.transaction():
            connection.execute(
                "INSERT INTO artifact_parents (project_id, artifact_id, parent_id) VALUES (%s, "
                "%s, %s)",
                (first.id, a.id, b.id),
            )


def test_delete_failure_leaves_intent_and_retry_cleans_unregistered_objects(
    core: ProjectStore,
) -> None:
    project = core.create("Synthetic retry deletion")
    core.put_artifact(project.id, b"original", mime="text/plain", kind="original", producer="test")
    key = f"projects/{project.id}/uploads/interrupted-upload"
    core.store.put_object(core.settings.s3_bucket, key, io.BytesIO(b"synthetic orphan"), 16)
    with patch.object(
        core.store, "remove_object", side_effect=HTTPError("synthetic storage failure")
    ):
        with pytest.raises(ProjectError):
            core.delete(project.id)
    assert core.get(project.id).status == ProjectStatus.DELETING
    with pytest.raises(ProjectConflict):
        core.put_artifact(
            project.id, b"late write", mime="text/plain", kind="derived", producer="test"
        )
    core.delete(project.id)
    core.delete(project.id)
    assert (
        list(
            core.store.list_objects(
                core.settings.s3_bucket, prefix=f"projects/{project.id}/", recursive=True
            )
        )
        == []
    )
    with pytest.raises(ProjectNotFound):
        core.get(project.id)


def test_successful_upload_with_lost_ack_is_removed_by_project_cleanup(core: ProjectStore) -> None:
    project = core.create("Synthetic lost upload ack")
    original_put = core.store.put_object

    def lost_ack(bucket: str, key: str, data: BinaryIO, length: int, *, content_type: str) -> None:
        original_put(bucket, key, data, length, content_type=content_type)
        raise HTTPError("synthetic lost acknowledgement")

    with patch.object(core.store, "put_object", side_effect=lost_ack):
        with pytest.raises(ProjectError):
            core.put_artifact(
                project.id, b"synthetic", mime="text/plain", kind="original", producer="test"
            )
    assert core.artifacts(project.id, LOCAL_USER_ID) == []
    assert (
        len(
            list(
                core.store.list_objects(
                    core.settings.s3_bucket, prefix=f"projects/{project.id}/", recursive=True
                )
            )
        )
        == 1
    )
    core.delete(project.id)
    assert (
        list(
            core.store.list_objects(
                core.settings.s3_bucket, prefix=f"projects/{project.id}/", recursive=True
            )
        )
        == []
    )


def test_child_insert_lock_blocks_deletion_intent(core: ProjectStore) -> None:
    project = core.create("Synthetic locking")
    with psycopg.connect(core.settings.database_url) as writer:
        writer.execute(
            "INSERT INTO project_events (project_id, event_type) VALUES (%s, 'test')", (project.id,)
        )
        with (
            pytest.raises(psycopg.errors.LockNotAvailable),
            psycopg.connect(core.settings.database_url) as deleter,
        ):
            deleter.execute("SET LOCAL lock_timeout = '100ms'")
            deleter.execute("UPDATE projects SET status = 'deleting' WHERE id = %s", (project.id,))
    assert core.get(project.id).status == ProjectStatus.CREATED


@pytest.mark.parametrize("kind", ["job", "upload", "generation"])
def test_active_work_prevents_deletion(core: ProjectStore, kind: str) -> None:
    project = core.create("Synthetic active work")
    with psycopg.connect(core.settings.database_url) as connection:
        if kind == "job":
            connection.execute(
                "INSERT INTO jobs (id, project_id, kind, pool, spec) VALUES (%s, %s, 'test', "
                "'cpu', '{}')",
                (uuid4(), project.id),
            )
        elif kind == "upload":
            connection.execute(
                "INSERT INTO uploads (id, project_id, filename, object_key) VALUES (%s, %s, "
                "'test', %s)",
                (uuid4(), project.id, f"projects/{project.id}/uploads/test"),
            )
        else:
            revision(connection, project.id)
            connection.execute(
                "INSERT INTO generation_runs (id, project_id, revision, status) VALUES (%s, "
                "%s, 1, 'running')",
                (uuid4(), project.id),
            )
    with pytest.raises(ProjectConflict, match="Stop active"):
        core.delete(project.id)
    assert core.get(project.id).status == ProjectStatus.CREATED


def test_project_api_crud_and_owner_filter(core: ProjectStore) -> None:
    app = create_app(lambda: None)
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[profile_store] = lambda: ProfileStore(core.settings.database_url)
    headers = {"X-MenuMotion-Local-Request": "1"}
    with TestClient(app, base_url="http://localhost:8000") as client:
        response = client.post(
            "/v1/projects", headers=headers, json={"title": "  Synthetic HTTP project  "}
        )
        assert response.status_code == 201
        project = response.json()
        assert project["title"] == "Synthetic HTTP project"
        assert project["owner_id"] == str(LOCAL_USER_ID)
        assert client.get("/v1/projects?limit=1").json()[0]["id"] == project["id"]
        assert client.get(f"/v1/projects/{project['id']}").status_code == 200
        assert client.get(f"/v1/projects/{project['id']}").headers["cache-control"] == "no-store"
        other_owner = uuid4()
        with psycopg.connect(core.settings.database_url) as connection:
            connection.execute("INSERT INTO users (id) VALUES (%s)", (other_owner,))
        other = core.create("Synthetic other owner", owner_id=other_owner)
        assert client.get(f"/v1/projects/{other.id}").status_code == 404
        assert client.delete(f"/v1/projects/{other.id}", headers=headers).status_code == 404
        assert client.get(f"/v1/projects/{other.id}/artifacts").status_code == 404
        assert (
            client.post(
                "/v1/projects", headers=headers, json={"title": "bad", "owner_id": str(other_owner)}
            ).status_code
            == 422
        )
        assert client.delete(f"/v1/projects/{project['id']}", headers=headers).status_code == 204
        assert client.delete(f"/v1/projects/{project['id']}", headers=headers).status_code == 204


def test_provenance_versions_and_parents_are_preserved_on_dedup(core: ProjectStore) -> None:
    project = core.create("Synthetic provenance")
    parent = core.put_artifact(
        project.id, b"source", mime="text/plain", kind="original", producer="test"
    )
    child = core.put_artifact(
        project.id,
        b"derived",
        mime="text/plain",
        kind="derived",
        producer="test",
        tool_versions={"tool": "1"},
        parents=(parent.id,),
    )
    same = core.put_artifact(
        project.id,
        b"derived",
        mime="text/plain",
        kind="derived",
        producer="test",
        tool_versions={"tool": "1"},
        parents=(parent.id,),
    )
    assert same.id == child.id and same.tool_versions == {"tool": "1"}
    with pytest.raises(ProjectConflict, match="provenance"):
        core.put_artifact(
            project.id,
            b"derived",
            mime="text/plain",
            kind="derived",
            producer="test",
            tool_versions={"tool": "2"},
            parents=(parent.id,),
        )


def test_frozen_revision_and_ready_release_cannot_be_rewritten(core: ProjectStore) -> None:
    project = core.create("Synthetic frozen content")
    with psycopg.connect(core.settings.database_url) as connection:
        candidate_id = candidate(connection, project.id)
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute(
                "UPDATE project_revisions SET document = '{\"changed\":true}' "
                "WHERE project_id = %s",
                (project.id,),
            )
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute(
                "UPDATE candidates SET manifest = '{\"changed\":true}' WHERE id = %s",
                (candidate_id,),
            )
        release_id = uuid4()
        connection.execute(
            "INSERT INTO publication_releases (id, project_id, candidate_id, version) VALUES "
            "(%s, %s, %s, 1)",
            (release_id, project.id, candidate_id),
        )
        connection.execute(
            "UPDATE publication_releases SET status = 'ready', manifest_hash = %s WHERE id = %s",
            (HASH, release_id),
        )
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute(
                "UPDATE publication_releases SET manifest = '{\"changed\":true}' WHERE id = %s",
                (release_id,),
            )


def test_delete_cascades_all_project_core_records(core: ProjectStore) -> None:
    project = core.create("Synthetic complete metadata graph", is_fixture=True)
    original = core.put_artifact(
        project.id, b"original", mime="text/plain", kind="original", producer="test"
    )
    core.put_artifact(
        project.id,
        b"derived",
        mime="text/plain",
        kind="derived",
        producer="test",
        parents=(original.id,),
    )
    upload_id, snapshot_id, source_id = uuid4(), uuid4(), uuid4()
    job_id, call_id = uuid4(), uuid4()
    with psycopg.connect(core.settings.database_url) as connection:
        candidate_id = candidate(connection, project.id)
        statements = [
            (
                "INSERT INTO uploads (id, project_id, object_key, filename, status) VALUES "
                "(%s, %s, %s, 'synthetic', 'complete')",
                (upload_id, project.id, f"projects/{project.id}/uploads/test"),
            ),
            (
                "INSERT INTO input_snapshots (id, project_id, upload_id, content_hash, "
                "manifest) VALUES (%s, %s, %s, %s, '{}')",
                (snapshot_id, project.id, upload_id, HASH),
            ),
            (
                "INSERT INTO source_items (id, project_id, snapshot_id, artifact_id, role) "
                "VALUES (%s, %s, %s, %s, 'manuscript')",
                (source_id, project.id, snapshot_id, original.id),
            ),
            (
                "INSERT INTO evidence_items (id, project_id, source_item_id, evidence_key, "
                "kind, document) VALUES (%s, %s, %s, 'c01', 'claim', '{}')",
                (uuid4(), project.id, source_id),
            ),
            (
                "INSERT INTO scene_revisions (project_id, scene_id, revision, "
                "project_revision, content_hash, document) VALUES (%s, 's01', 1, 1, %s, '{}')",
                (project.id, HASH),
            ),
            (
                "INSERT INTO change_proposals (id, project_id, revision, proposal) VALUES (%s, "
                "%s, 1, '{}')",
                (uuid4(), project.id),
            ),
            (
                "INSERT INTO jobs (id, project_id, kind, pool, status, spec) VALUES (%s, %s, "
                "'test', 'cpu', 'succeeded', '{}')",
                (job_id, project.id),
            ),
            (
                "INSERT INTO job_attempts (id, project_id, job_id, attempt, status) VALUES "
                "(%s, %s, %s, 1, 'succeeded')",
                (uuid4(), project.id, job_id),
            ),
            (
                "INSERT INTO checks (id, project_id, target_hash, code, severity, passed) "
                "VALUES (%s, %s, %s, 'test', 'info', true)",
                (uuid4(), project.id, HASH),
            ),
            (
                "INSERT INTO approvals (id, project_id, target_hash, scope, reviewer_id, "
                "reviewer_name) VALUES (%s, %s, %s, 'scene', %s, 'Synthetic reviewer')",
                (uuid4(), project.id, HASH, LOCAL_USER_ID),
            ),
            (
                "INSERT INTO publication_releases (id, project_id, candidate_id, version) "
                "VALUES (%s, %s, %s, 1)",
                (uuid4(), project.id, candidate_id),
            ),
            (
                "INSERT INTO llm_calls (id, project_id, stage, model, prompt_version) VALUES "
                "(%s, %s, 'synthetic', 'no-call', 'test')",
                (call_id, project.id),
            ),
            (
                "INSERT INTO budget_ledger (id, project_id, llm_call_id, kind, "
                "amount_microusd, idempotency_key) VALUES (%s, %s, %s, 'reserve', 0, 'test')",
                (uuid4(), project.id, call_id),
            ),
            (
                "INSERT INTO project_events (project_id, event_type) VALUES (%s, 'test')",
                (project.id,),
            ),
        ]
        for statement, arguments in statements:
            connection.execute(statement, arguments)
        tables = CORE_TABLES - {"users", "projects"} | {"artifact_parents"}
        for table in tables:
            row = connection.execute(
                sql.SQL("SELECT count(*) FROM {} WHERE project_id = %s").format(
                    sql.Identifier(table)
                ),
                (project.id,),
            ).fetchone()
            assert row is not None and row[0] > 0
    core.delete(project.id)
    with psycopg.connect(core.settings.database_url) as connection:
        for table in tables:
            assert connection.execute(
                sql.SQL("SELECT count(*) FROM {} WHERE project_id = %s").format(
                    sql.Identifier(table)
                ),
                (project.id,),
            ).fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM local_profile").fetchone() == (1,)
    assert (
        list(
            core.store.list_objects(
                core.settings.s3_bucket, prefix=f"projects/{project.id}/", recursive=True
            )
        )
        == []
    )


def test_public_classification_does_not_publish_storage(core: ProjectStore) -> None:
    project = core.create("Synthetic classification")
    artifact = core.put_artifact(
        project.id,
        b"synthetic public-eligible output",
        mime="text/plain",
        kind="derived",
        producer="test",
        classification="public",
    )
    with pytest.raises(ResponseError) as error:
        urlopen(
            f"http://{core.settings.s3_endpoint}/{core.settings.s3_bucket}/{artifact.object_key}",
            timeout=5,
        )
    assert error.value.code in (401, 403)


def test_cleanup_budget_preserves_retryable_intent(core: ProjectStore) -> None:
    project = core.create("Synthetic cleanup budget")
    objects = [
        SimpleNamespace(object_name=f"projects/{project.id}/mock-{index}") for index in range(1001)
    ]
    with (
        patch.object(core.store, "list_objects", side_effect=[iter(objects), iter(objects[-1:])]),
        patch.object(core.store, "remove_object") as remove,
    ):
        with pytest.raises(ProjectError, match="incomplete"):
            core.delete(project.id)
        assert remove.call_count == 1000
    assert core.get(project.id).status == ProjectStatus.DELETING
    core.delete(project.id)
