"""Live T10: real preview plates, synthetic WAV, gVisor MP4, owner fetch and edit warning."""

import io
import json
import os
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_agent.adapters.reference import digest
from menumotion_agent.main import Client, run_once
from menumotion_api.jobs import queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import ProfileStore, profile_store
from menumotion_api.projects import ProjectStore, project_store
from menumotion_api.revisions import append_revision
from menumotion_pipeline.queue import Queue
from psycopg.types.json import Jsonb
from scripts.check_local_revisions import fixture_document

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1",
    reason="Requires local PostgreSQL/S3, Docker/runsc and rebuilt render/compose images",
)


def test_cancelled_composition_restarts_without_rewriting_old_job(core: ProjectStore) -> None:
    from menumotion_api.compose import enqueue_composition
    from scripts.check_local_revisions import seed_review_fixture
    from test_composition import request

    project = core.create("Synthetic cancelled composition", is_fixture=True)
    seed_review_fixture(core, project.id)
    queue = Queue(core.settings.database_url)
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        first = enqueue_composition(conn, queue, project.id, request(), [])
        conn.execute("UPDATE jobs SET status='cancelled' WHERE id=%s", (first["job_id"],))
        restarted = enqueue_composition(conn, queue, project.id, request(), [])
        assert restarted["content_hash"] == first["content_hash"]
        assert restarted["job_id"] != first["job_id"]
        assert restarted["status"] == "queued"
        assert enqueue_composition(conn, queue, project.id, request(), []) == restarted
        assert (
            conn.execute("SELECT status FROM jobs WHERE id=%s", (first["job_id"],)).fetchone()[
                "status"
            ]
            == "cancelled"
        )


@pytest.mark.parametrize("with_alternative", [False, True])
def test_t10_composition(core: ProjectStore, with_alternative: bool) -> None:
    expected = json.loads(Path("evals/variants/janus-feedback/T10.json").read_text())["expected"]
    reference = json.loads(
        Path("evals/fixtures/janus-feedback-voiceover/reference.json").read_text()
    )
    raw = Path("evals/fixtures/janus-feedback-voiceover/voiceover.wav").read_bytes()
    assert digest(raw) == "sha256:" + expected["audio_sha256"]
    project = core.create("T10 synthetic composition", is_fixture=True)
    document = fixture_document(project.id)
    template = document["storyboard"]["scenes"][0]
    scenes = []
    for index, segment in enumerate(reference["segments"]):
        item = deepcopy(template)
        item.update(id=f"voice-{index}", title=f"T10 scene {index}", evidence_label="illustration")
        item["visual"] = {
            "adapter": "compositor",
            "template": "reference_card@1",
            "params": {"colour": 0x336699 + index * 256},
        }
        item["narration"] = {
            "source": "voiceover",
            "start": segment["start_s"],
            "end": segment["end_s"],
            "text": segment["text"],
        }
        item["overlays"] = [{"kind": "text", "items": ["Synthetic T10 fixture"], "at": 0}]
        if with_alternative:
            from menumotion_api.scene_versions import select_alternative

            item = select_alternative(item)
        scenes.append(item)
    document["storyboard"]["scenes"] = scenes
    audio_id = uuid4()
    key = f"projects/{project.id}/objects/{digest(raw)[7:]}"
    core.store.put_object(
        core.settings.s3_bucket, key, io.BytesIO(raw), len(raw), content_type="audio/wav"
    )
    with core.connection() as conn:
        for status in ("ingesting", "planning", "storyboard_review"):
            conn.execute("UPDATE projects SET status=%s WHERE id=%s", (status, project.id))
        append_revision(conn, project.id, document, None)
        conn.execute(
            "INSERT INTO artifacts(id,project_id,sha256,object_key,mime,size_bytes,kind,"
            "classification,producer,tool_versions) VALUES (%s,%s,%s,%s,'audio/wav',%s,"
            "'original','private','t10-fixture',%s)",
            (
                audio_id,
                project.id,
                digest(raw),
                key,
                len(raw),
                Jsonb({"provenance": reference["provenance"]}),
            ),
        )
    queue = Queue(core.settings.database_url)
    app = create_app(lambda: None)
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[profile_store] = lambda: ProfileStore(core.settings.database_url)
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        root = f"/v1/projects/{project.id}"
        headers = {"X-MenuMotion-Local-Request": "1"}

        def post(path: str, body: Any) -> Any:
            response = http.post(
                path, json=body, headers={**headers, "Idempotency-Key": uuid4().hex}
            )
            assert response.status_code < 300, response.text
            return response.json()

        class LocalClient(Client):
            def post(
                self, path: str, body: dict[str, object] | None = None, token: str | None = None
            ) -> Any:
                response = http.post(
                    path,
                    json=body or {},
                    headers={**headers, "Authorization": "Bearer " + (token or self.token)},
                )
                assert response.status_code < 300, response.text
                return response.json() if response.content else None

        session = post("/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)})[
            "token"
        ]
        client = LocalClient(session)
        prepared = post(root + "/composition-plates", {"draft_version": 0})
        for _ in prepared["renders"]:
            assert run_once(client, threading.Event())
        body = {
            "draft_version": 0,
            "plates": prepared["plates"],
            "voiceover_artifact_id": str(audio_id),
            "segments": [
                {"start": s["start_s"], "end": s["end_s"], "text": s["text"]}
                for s in reference["segments"]
            ],
        }
        requested = post(root + "/compositions", body)
        assert [issue["code"] for issue in requested["issues"]] == [expected["issue"]]
        assert post(root + "/compositions", body)["job_id"] == requested["job_id"]
        assert run_once(client, threading.Event())
        ready = http.get(root + "/compositions").json()["compositions"][0]
        assert ready["status"] == "succeeded"
        path = root + "/compositions/" + ready["content_hash"]
        video = http.get(path + "/video.mp4")
        assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"
        partial = http.get(path + "/video.mp4", headers={"Range": "bytes=4-31"})
        assert partial.status_code == 206 and partial.content == video.content[4:32]
        assert partial.headers["content-range"] == f"bytes 4-31/{len(video.content)}"
        assert video.headers["cache-control"] == "no-store"
        report = http.get(path + "/composition.json").json()
        assert abs(report["duration_s"] - expected["duration_s"]) <= expected["timing_tolerance_s"]
        # No burned-in evidence strip on any render (owner, 2026-11-20).
        assert report["badge_samples"] == []
        assert report["loudness"] == "loudnorm=I=-16:TP=-1.5:LRA=11:linear=false"
        assert "ffmpeg" in report["tool_versions"]
        vtt = http.get(path + "/captions.vtt").text
        assert "00:01:45.000 --> 00:02:05.000" in vtt
        assert post(root + "/compositions", body)["artifacts"] == ready["artifacts"]
        assert not run_once(client, threading.Event())
        # A different project cannot fetch this private output.
        other = core.create("Other synthetic project", is_fixture=True)
        assert (
            http.get(
                f"/v1/projects/{other.id}/compositions/{ready['content_hash']}/video.mp4"
            ).status_code
            == 404
        )
        draft = http.get(root + "/draft").json()
        edited = draft["document"]["storyboard"]["scenes"]
        edited[0]["narration"]["text"] = expected["edited_text_probe"]
        response = http.patch(
            root + "/draft",
            headers={**headers, "Idempotency-Key": uuid4().hex},
            json={
                "base_revision": 1,
                "expected_version": 0,
                "patch": {"storyboard": {"scenes": edited}},
            },
        )
        assert response.status_code == 200, response.text
        checked = http.get(
            root + f"/composition-narration?draft_version=1&voiceover_artifact_id={audio_id}"
        )
        assert checked.status_code == 200, checked.text
        assert checked.json()["issues"][0]["code"] == "narration_recording_mismatch"
        assert checked.json()["issues"][0]["severity"] == "warning"
        # Stale draft cannot request another composition.
        assert http.post(root + "/compositions", json=body, headers=headers).status_code == 409
        destination = Path(".cache/composition/T10")
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "video.mp4").write_bytes(video.content)
        (destination / "captions.vtt").write_text(vtt)
        (destination / "report.json").write_text(json.dumps(report, indent=2) + "\n")
