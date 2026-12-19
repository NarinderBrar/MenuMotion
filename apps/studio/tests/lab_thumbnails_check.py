"""Live lab thumbnail check (Tasks 4.7.8–4.7.9); the lead runs this against the stack.

MENUMOTION_WORKSPACE_PROJECT=<T0 uuid> make lab-thumbnails-check

Uses the live database and object store with an in-process API (so it tests this
checkout's code), and the real gVisor `menumotion-labshot:local` sandbox. It renders every
chapter, saves the PNGs under .cache/studio/lab-thumbnails/, then edits one chapter's
takeaway in the draft, checks that only that chapter is re-rendered, and restores the
original takeaway (both edits are ordinary autosaves). Requires migration 020.
"""

import json
import os
import sys
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from menumotion_agent.main import Client, run_once
from menumotion_api.bootstrap import migrate
from menumotion_api.config import Settings
from menumotion_api.jobs import queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import ProfileStore, profile_store
from menumotion_api.projects import ProjectStore, project_store
from menumotion_pipeline.queue import Queue

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / ".cache" / "studio" / "lab-thumbnails"
HEADERS = {"X-MenuMotion-Local-Request": "1"}


def main() -> int:
    project = os.environ.get("MENUMOTION_WORKSPACE_PROJECT", "")
    if not project:
        print("Set MENUMOTION_WORKSPACE_PROJECT to a T0 project with a lab and canonical results")
        return 2
    settings = Settings(
        database_url="postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        s3_endpoint="127.0.0.1:9000",
        s3_access_key="menumotion-local",
        s3_secret_key="local-development-only",
        s3_bucket="menumotion-private",
    )
    migrate(settings.database_url, ROOT / "infra/migrations")
    core = ProjectStore(settings)
    queue = Queue(settings.database_url)
    app = create_app(lambda: None)
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[profile_store] = lambda: ProfileStore(settings.database_url)
    report: dict[str, Any] = {"project": project, "checks": {}, "started": now()}
    OUT.mkdir(parents=True, exist_ok=True)
    base = f"/v1/projects/{project}"
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:

        def call(method: str, path: str, **kwargs: Any) -> Any:
            response = http.request(
                method, path, headers=HEADERS | kwargs.pop("headers", {}), **kwargs
            )
            assert response.status_code < 300, (
                f"{method} {path}: {response.status_code} {response.text}"
            )
            return response.json() if response.content else None

        session = call("POST", "/v1/worker-sessions", json={"pool": "cpu", "project_id": project})[
            "token"
        ]

        class LocalClient(Client):
            def post(
                self, path: str, body: dict[str, object] | None = None, token: str | None = None
            ) -> Any:
                return call(
                    "POST",
                    path,
                    json=body or {},
                    headers={"Authorization": "Bearer " + (token or self.token)},
                )

        def drain() -> int:
            count = 0
            while run_once(LocalClient(session), threading.Event()):
                count += 1
            return count

        first = call("POST", base + "/lab-previews")["chapters"]
        report["initial"] = [
            {k: c.get(k) for k in ("chapter_id", "status", "reason")} for c in first
        ]
        rendered_jobs = drain()
        states = call("GET", base + "/lab-previews")["chapters"]
        report["rendered_jobs"] = rendered_jobs
        report["chapters"] = states
        for state in states:
            if state["status"] == "rendered":
                image = http.get(
                    f"{base}/lab-previews/{state['artifact_id']}/image", headers=HEADERS
                )
                assert image.status_code == 200 and image.content[:8] == b"\x89PNG\r\n\x1a\n"
                (OUT / f"{state['chapter_id']}.png").write_bytes(image.content)
        supported = [s for s in states if s["status"] != "unsupported"]
        assert supported and all(s["status"] == "rendered" for s in supported), states
        report["checks"]["every_supported_chapter_rendered"] = True
        unsupported = [s for s in states if s["status"] == "unsupported"]
        assert all(s.get("alternative") or s.get("reason") for s in unsupported)
        report["checks"]["unsupported_placeholders"] = len(unsupported)

        again = call("POST", base + "/lab-previews")["chapters"]
        assert all(s["status"] in {"rendered", "unsupported"} for s in again)
        assert drain() == 0
        report["checks"]["unchanged_chapters_not_rerendered"] = True

        # Edit one chapter's takeaway; only that chapter may get a new job.
        draft = call("GET", base + "/draft")
        lab = draft["document"]["lab"]
        target = next(c for c in lab["chapters"] if c["chart"] is not None)
        original = target["takeaway"]

        def save_takeaway(text: str) -> None:
            current = call("GET", base + "/draft")
            edited = json.loads(json.dumps(current["document"]["lab"]))
            for chapter in edited["chapters"]:
                if chapter["id"] == target["id"]:
                    chapter["takeaway"] = text
            call(
                "PATCH",
                base + "/draft",
                json={
                    "base_revision": current["base_revision"],
                    "expected_version": current["version"],
                    "patch": {"lab": edited},
                },
                headers={"Idempotency-Key": uuid.uuid4().hex},
            )

        try:
            save_takeaway(f"{original} (thumbnail check {uuid.uuid4().hex[:8]})")
            edited_states = call("POST", base + "/lab-previews")["chapters"]
            pending = [s["chapter_id"] for s in edited_states if s["status"] == "pending"]
            assert pending == [target["id"]], edited_states
            assert drain() == 1
            report["checks"]["edit_rerenders_only_that_chapter"] = target["id"]
        finally:
            save_takeaway(original)
        restored = call("POST", base + "/lab-previews")["chapters"]
        assert all(s["status"] in {"rendered", "unsupported"} for s in restored)
        assert drain() == 0
        report["checks"]["restored_draft_reuses_thumbnail"] = True
        cursor, ready = "0", 0
        while True:
            page = call("GET", f"{base}/events?after={cursor}")
            ready += sum(1 for e in page["events"] if e["type"] == "lab_chapter_preview_ready")
            cursor = page["next_cursor"]
            if not page["has_more"]:
                break
        assert ready >= len(supported) + 1
        report["checks"]["lab_chapter_preview_ready_events"] = ready
    report["finished"] = now()
    (OUT / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report["checks"], indent=2))
    print(f"Thumbnails and report: {OUT}")
    return 0


def now() -> str:
    return datetime.now(UTC).isoformat()


if __name__ == "__main__":
    sys.exit(main())
