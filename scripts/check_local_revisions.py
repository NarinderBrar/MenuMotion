"""Synthetic review fixture → HTTP autosave conflict → freeze → compare → restore → cleanup."""

import json
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from uuid import UUID, uuid4

from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.revision_rules import checked_document, sealed_document
from menumotion_api.revisions import append_revision

from scripts.build_local_evidence import local_store
from scripts.check_local_parsing import api


def fixture_document(project_id: UUID) -> dict[str, Any]:
    document = json.loads(Path("packages/spec-types/fixtures/project-v1.json").read_text())
    document["project_id"] = str(project_id)
    return sealed_document(document, 1, None)


def seed_review_fixture(store: Any, project_id: UUID) -> None:
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, LOCAL_USER_ID)
        if not project.is_fixture or project.status != "created":
            raise ValueError("Seed only a new synthetic concurrency fixture")
        for status in ("ingesting", "planning", "storyboard_review"):
            conn.execute("UPDATE projects SET status=%s WHERE id=%s", (status, project_id))
        append_revision(conn, project_id, fixture_document(project_id), None)


def main() -> None:
    project = api(
        "/v1/synthetic-projects", {"title": "Synthetic revision smoke"}, "POST", uuid4().hex
    )
    identity = project["id"]
    root = f"/v1/projects/{identity}"
    report: dict[str, Any] = {"status": "failed", "model_calls": False}
    try:
        # Trusted synthetic scaffolding only: this does not seed or approve a real plan.
        seed_review_fixture(local_store(), UUID(identity))
        first = api(root + "/draft")
        assert first["version"] == 0 and first["base_revision"] == 1
        scenes = first["document"]["storyboard"]["scenes"]
        original_title = scenes[0]["title"]
        scenes[0]["title"] = "Locally edited title"
        body = {
            "base_revision": 1,
            "expected_version": 0,
            "patch": {"storyboard": {"scenes": scenes}},
        }
        key = uuid4().hex
        saved = api(root + "/draft", body, "PATCH", key)
        assert saved["version"] == 1 and api(root + "/draft", body, "PATCH", key) == saved
        try:
            api(root + "/draft", body, "PATCH", uuid4().hex)
        except HTTPError as error:
            assert error.code == 409
            conflict = json.load(error)["detail"]
            assert conflict["current"]["version"] == 1
            assert any(change["path"].endswith("/title") for change in conflict["diff"]["changes"])
        else:
            raise AssertionError("Stale save unexpectedly succeeded")
        frozen = api(
            root + "/revisions", {"base_revision": 1, "expected_version": 1}, "POST", uuid4().hex
        )
        assert frozen["revision"] == 2
        compared = api(root + "/revision-comparisons?from_revision=1&to_revision=2")
        assert compared["diff"]["total_changes"] > 0
        restored = api(
            root + "/revisions/1/restore",
            {"base_revision": 2, "expected_version": 2},
            "POST",
            uuid4().hex,
        )
        assert restored["revision"] == 3
        final = api(root + "/revisions/3")
        checked_document(final["document"])
        assert final["parent_revision"] == 2 and final["restored_from_revision"] == 1
        assert final["document"]["storyboard"]["scenes"][0]["title"] == original_title
        assert not api(root + "/draft")["dirty"]
        report.update(
            status="passed",
            stale_save_rejected=True,
            replay_preserved=True,
            compared=True,
            restored_as_new_revision=True,
            final_revision=3,
        )
    finally:
        api(root, method="DELETE")
        report["synthetic_project_removed"] = True
        output = Path(".cache/revisions/live-http.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
