"""Publish fabricated approved candidates against real release-state constraints."""

import os
from uuid import UUID, uuid4

import pytest
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectStatus, ProjectStore
from menumotion_api.publish import make_current, publish, unpublish
from menumotion_api.revision_rules import sealed_document
from psycopg.types.json import Jsonb
from scripts.check_local_revisions import fixture_document

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)
PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic publishing test")
HASH = "sha256:" + "1" * 64


def approved_candidate(core: ProjectStore) -> tuple[UUID, UUID]:
    project = core.create("Synthetic publication lifecycle")
    for status in (
        ProjectStatus.INGESTING,
        ProjectStatus.PLANNING,
        ProjectStatus.STORYBOARD_REVIEW,
        ProjectStatus.GENERATING,
        ProjectStatus.FINAL_REVIEW,
    ):
        core.transition(project.id, status)
    candidate_id, run_id = uuid4(), uuid4()
    document = fixture_document(project.id)
    document["page"]["title"] = "Synthetic publication lifecycle"
    document = sealed_document(document, 1, None)
    manifest = {"composition": {"video.mp4": {"id": str(uuid4()), "sha256": HASH}}}
    with core.connection() as conn:
        conn.execute(
            "INSERT INTO project_revisions(project_id,revision,document,content_hash) "
            "VALUES (%s,1,%s,%s)",
            (project.id, Jsonb(document), document["content_hash"]),
        )
        conn.execute(
            "INSERT INTO generation_runs(id,project_id,revision,status) "
            "VALUES (%s,%s,1,'complete')",
            (run_id, project.id),
        )
        conn.execute(
            "INSERT INTO candidates(id,project_id,generation_run_id,content_hash,manifest) "
            "VALUES (%s,%s,%s,%s,%s)",
            (candidate_id, project.id, run_id, HASH, Jsonb(manifest)),
        )
        conn.execute(
            "INSERT INTO approvals(id,project_id,target_hash,scope,reviewer_id,reviewer_name) "
            "VALUES (%s,%s,%s,'final',%s,%s)",
            (uuid4(), project.id, HASH, LOCAL_USER_ID, PROFILE.reviewer_name),
        )
    return project.id, candidate_id


def test_publish_uses_legal_states_and_duplicate_publish_reuses_release(core: ProjectStore) -> None:
    pid, _ = approved_candidate(core)
    first = publish(pid, PROFILE, core)
    assert first["url"] == "/r/synthetic-publication-lifecycle"
    assert len(first["releases"]) == 1
    assert first["releases"][0]["status"] == "live" and first["releases"][0]["current"]
    assert publish(pid, PROFILE, core) == first
    unpublished = unpublish(pid, PROFILE, core)
    assert unpublished["url"] is None
    assert unpublished["releases"][0]["status"] == "unpublished"
    assert make_current(pid, 1, PROFILE, core) == first


def test_failed_activation_rolls_back_release_and_slug(
    core: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pid, _ = approved_candidate(core)

    def fail(*args: object) -> None:
        raise RuntimeError("Synthetic activation failure")

    monkeypatch.setattr("menumotion_api.publish.switch", fail)
    with pytest.raises(RuntimeError, match="Synthetic activation failure"):
        publish(pid, PROFILE, core)
    with core.connection() as conn:
        assert not conn.execute(
            "SELECT 1 FROM publication_releases WHERE project_id=%s", (pid,)
        ).fetchall()
        row = conn.execute("SELECT slug FROM projects WHERE id=%s", (pid,)).fetchone()
        assert row is not None and row["slug"] is None
