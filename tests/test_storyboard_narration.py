"""Narration is queued from the saved draft and must still match at approval."""

from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api.ai_voice import VoiceRequest, latest, narration_lines, request_voice
from menumotion_api.production_narration import narration_artifact
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectStore
from menumotion_api.revision_rules import sealed_document
from menumotion_api.revisions import draft, revision, save_draft
from menumotion_pipeline.queue import JobConflict, Queue
from scripts.check_local_revisions import seed_review_fixture


def test_ai_approval_never_silently_drops_pending_or_changed_narration() -> None:
    conn = MagicMock()
    pid, asset = uuid4(), uuid4()
    document: dict[str, Any] = {
        "storyboard": {
            "scenes": [
                {"id": "s1", "narration": {"start": 0, "end": 5, "text": "Synthetic words."}}
            ]
        }
    }
    conn.execute.return_value.fetchone.return_value = None
    with pytest.raises(JobConflict, match="not ready"):
        narration_artifact(conn, pid, "ai", None, document)
    row = {
        "artifact_id": asset,
        "status": "succeeded",
        "spec": {"lines": narration_lines(document)},
    }
    conn.execute.return_value.fetchone.return_value = row
    assert narration_artifact(conn, pid, "ai", asset, document) == asset
    changed = deepcopy(document)
    changed["storyboard"]["scenes"][0]["narration"]["text"] = "Edited words."
    with pytest.raises(JobConflict, match="Narration changed"):
        narration_artifact(conn, pid, "ai", asset, changed)
    assert narration_artifact(conn, pid, "silent", None, changed) is None


def test_voice_uses_saved_draft_reuses_requested_voice_and_retries_failure(
    core: ProjectStore,
) -> None:
    # This test creates only database rows, so cleanup must not need an object store.
    core.store = MagicMock()
    project = core.create("Synthetic storyboard narration", is_fixture=True)
    seed_review_fixture(core, project.id)
    profile = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic narrator")
    queue = Queue(core.settings.database_url)
    with core.connection() as conn:
        head = revision(conn, project.id)
        original = draft(conn, project.id, head)
        edited = deepcopy(original["document"])
        edited["storyboard"]["scenes"][0]["narration"]["text"] = "Saved synthetic narration."
        edited = sealed_document(edited, 1, None)
        save_draft(conn, project.id, 1, 1, edited)
    first = request_voice(project.id, VoiceRequest(), profile, core, queue)["voice"]
    assert first["status"] == "queued" and first["matches_draft"]
    with core.connection() as conn:
        db: Any = conn
        spec = db.execute("SELECT spec FROM jobs WHERE project_id=%s", (project.id,)).fetchone()
        assert spec is not None and spec["spec"]["lines"] == narration_lines(edited)
    second = request_voice(project.id, VoiceRequest(voice="am_adam"), profile, core, queue)["voice"]
    assert second["id"] != first["id"]
    reused = request_voice(project.id, VoiceRequest(), profile, core, queue)["voice"]
    assert reused["id"] == first["id"]
    with core.connection() as conn:
        conn.execute("UPDATE jobs SET status='failed' WHERE project_id=%s", (project.id,))
    retried = request_voice(project.id, VoiceRequest(), profile, core, queue)["voice"]
    assert retried["id"] != first["id"] and retried["status"] == "queued"
    assert (
        request_voice(project.id, VoiceRequest(), profile, core, queue)["voice"]["id"]
        == retried["id"]
    )
    with core.connection() as conn:
        edited["storyboard"]["scenes"][0]["narration"]["end"] += 1
        edited = sealed_document(edited, 1, None)
        save_draft(conn, project.id, 2, 1, edited)
        assert not latest(conn, project.id)["voice"]["matches_draft"]
