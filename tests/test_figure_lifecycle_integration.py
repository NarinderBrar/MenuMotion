"""Source choices → real sandbox renders → final review → private export.

Planning is a controlled fixture; no model or scientific author approval is claimed.
MENUMOTION_PHASE_E_SOURCES optionally names local parser reports for paper regressions.
"""

import base64
import io
import json
import os
import threading
import time
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_agent.adapters.reference import digest
from menumotion_agent.main import Client, run_once
from menumotion_api.evidence.api import create_preview
from menumotion_api.figure_workflow import initial_workflow
from menumotion_api.intake import FigureEdit, IntakeStart, edit_figure, start_intake
from menumotion_api.jobs import queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import LOCAL_USER_ID, current_local_profile
from menumotion_api.projects import ProjectStore, project_store
from menumotion_api.revision_rules import sealed_document
from menumotion_api.revisions import append_revision
from menumotion_pipeline.queue import Queue
from PIL import Image, ImageDraw
from scripts.check_local_revisions import fixture_document
from test_intake_integration import PROFILE, seed, start_round

from menumotion_specs.canonical import content_hash, seal
from menumotion_specs.models import EvidencePack, FigureTreatment

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make phase-e-integration-check"
)
SOURCES = json.loads(os.environ.get("MENUMOTION_PHASE_E_SOURCES", '["synthetic"]'))


def source_figures(source: str) -> list[dict[str, Any]]:
    if source != "synthetic":
        report = json.loads(Path(source).read_text())
        return list(report["figures"][:3])
    figures = []
    for index, colour in enumerate(("#2585ba", "#e5a329", "#9955bb")):
        image = Image.new("RGB", (360, 240), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((30, 30, 330, 200), outline=colour, width=8)
        draw.text((40, 80), f"Synthetic panel {index + 1}", fill="black")
        draw.line((240, 210, 320, 210), fill="black", width=4)
        output = io.BytesIO()
        image.save(output, format="PNG")
        raw = output.getvalue()
        figures.append(
            {
                "png_base64": base64.b64encode(raw).decode(),
                "sha256": digest(raw),
                "caption": f"Figure {index + 1}. Synthetic source-preservation fixture.",
                "page": 1,
                "bbox": {"l": 0, "t": 0, "r": 1, "b": 1},
                "width": 360,
                "height": 240,
            }
        )
    return figures


@pytest.mark.parametrize("source", SOURCES)
def test_figure_choices_survive_render_review_export_and_redo(
    core: ProjectStore, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    figures = source_figures(source)
    assert len(figures) == 3
    manuscript = None
    if source != "synthetic":
        report = json.loads(Path(source).read_text())
        pdf = Path(report["paper_pdf"]).read_bytes()
        assert digest(pdf) == report["paper_sha256"]
        manuscript = (pdf, {k: v for k, v in report.items() if k != "figures"})
    pid, upload, _, _ = seed(core, figures=figures, manuscript=manuscript)
    queue = Queue(core.settings.database_url)
    current = start_intake(pid, IntakeStart(upload_id=upload), PROFILE, queue, core)
    accepted = current["report"]["figures"]
    choices: dict[str, FigureTreatment] = {}
    selected: tuple[FigureTreatment, ...] = ("original", "animate_original", "exclude")
    for figure, treatment in zip(accepted, selected, strict=True):
        current = edit_figure(
            pid,
            FigureEdit(revision=current["revision"], figure_id=figure["id"], treatment=treatment),
            PROFILE,
            core,
        )
        choices[figure["id"]] = treatment
    frozen = start_round(pid, core)
    bundle = create_preview(
        pid,
        UUID(str(frozen["planning_request"]["intake_id"])),
        LOCAL_USER_ID,
        core,
        "phase-e-evidence",
    )
    items = [item for item in bundle["document"]["pack"]["items"] if item["kind"] == "figure"]
    assert len(items) == 3  # Excluded evidence remains available outside the video.
    by_hash = {item["artifact"]["sha256"]: item for item in items}
    # Intake IDs and evidence IDs are deliberately different contracts.
    treatments = {by_hash[f["sha256"]]["id"]: choices[f["id"]] for f in accepted}
    document = fixture_document(pid)
    document["evidence"]["items"].extend(items)
    document["evidence"] = seal(EvidencePack.model_validate(document["evidence"])).model_dump(
        mode="json"
    )
    template = document["storyboard"]["scenes"][0]
    scenes = []
    for index, figure in enumerate(accepted[:2]):
        item = by_hash[figure["sha256"]]
        scene = deepcopy(template)
        scene.update(
            id=f"source-{index}",
            title=f"Source panel {index + 1}",
            evidence_label="illustration",
            sources=[{"evidence_id": item["id"], "anchor": item["source"]}],
            narration={"source": "silent", "text": "", "start": index * 2, "end": index * 2 + 2},
            overlays=[],
            unresolved=[],
            visual={
                "adapter": "manim",
                "template": "figure_callout@1",
                "params": {
                    "figure_id": item["id"],
                    "motion": "none" if index == 0 else "guided",
                },
            },
        )
        scenes.append(scene)
    document["storyboard"]["scenes"] = scenes
    document = sealed_document(initial_workflow(document, treatments, []), 1, None)
    with core.connection() as raw_conn:
        conn: Any = raw_conn
        conn.execute("UPDATE projects SET status='storyboard_review' WHERE id=%s", (pid,))
        # This fixture's two silent 2 s scenes cannot meet a selectable total (60-480 s),
        # and figure choices, not duration, are under test: drop the intake default so
        # the render duration gate (video_duration.duration_problem) has no target.
        conn.execute(
            "UPDATE intake_sessions SET report=report #- '{video,target_duration_s}' "
            "WHERE project_id=%s",
            (pid,),
        )
        append_revision(conn, pid, document, None)
    # Only the historical plan summary is stubbed. Approval, current-choice checks,
    # snapshots, queues, workers, adapters, composition and review execute normally.
    monkeypatch.setattr("menumotion_api.production.read_plan", lambda *_: {"document": {}})
    app = create_app(lambda: None)
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[current_local_profile] = lambda: PROFILE
    output = Path(".cache/phase-e") / ("synthetic" if source == "synthetic" else Path(source).stem)
    output.mkdir(parents=True, exist_ok=True)
    for index, figure in enumerate(figures):
        (output / f"source-{index}.png").write_bytes(base64.b64decode(figure["png_base64"]))
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        root = f"/v1/projects/{pid}"
        headers = {"X-MenuMotion-Local-Request": "1"}

        def post(path: str, body: Any = None) -> Any:
            response = http.post(
                path, json=body or {}, headers={**headers, "Idempotency-Key": uuid4().hex}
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

        def worker() -> LocalClient:
            token = post("/v1/worker-sessions", {"pool": "cpu", "project_id": str(pid)})["token"]
            return LocalClient(token)

        post(root + "/previews", {"draft_version": 0})
        for _ in scenes:
            assert run_once(worker(), threading.Event())
        previews = http.get(root + "/previews").json()["previews"]
        assert all(p["status"] == "rendered" for p in previews)
        for index, preview in enumerate(previews):
            (output / f"preview-{index}.png").write_bytes(http.get(preview["artifact_url"]).content)

        def approval() -> dict[str, Any]:
            draft = http.get(root + "/draft").json()
            return {
                "base_revision": draft["base_revision"],
                "expected_version": draft["version"],
                "narration_mode": "silent",
                # Local renders default to the 640x360 preview tier (owner, 2026-11-18),
                # and final approval refuses a preview; an author asks for final first.
                "quality": "final",
            }

        def change_treatment(treatment: FigureTreatment) -> dict[str, Any]:
            changed_choices = {**treatments, by_hash[accepted[1]["sha256"]]["id"]: treatment}
            version = approval()
            version.pop("narration_mode")
            version.pop("quality")
            response = http.patch(
                root + "/draft",
                json={
                    **version,
                    "patch": {"storyboard": {"figure_workflow": {"choices": changed_choices}}},
                },
                headers={**headers, "Idempotency-Key": uuid4().hex},
            )
            assert response.status_code == 200, response.text
            return cast(dict[str, Any], response.json())

        unsupported = change_treatment("animate")
        requested = next(
            p
            for p in unsupported["document"]["storyboard"]["figure_workflow"]["proposals"]
            if p["figure_id"] == by_hash[accepted[1]["sha256"]]["id"]
        )
        assert requested["requested_treatment"] == requested["proposed_treatment"] == "animate"
        assert requested["readiness"] != "ready_for_review"
        assert http.post(root + "/approve", json=approval(), headers=headers).status_code == 409
        change_treatment("animate_original")
        body = approval()
        cancelled = post(root + "/approve", body)
        post(root + f"/production/{cancelled['run_id']}/cancel")
        assert core.get(pid).status == "storyboard_review"
        run = post(root + "/approve", approval())
        # A repeat approval cannot create another active generation.
        assert http.post(root + "/approve", json=body, headers=headers).status_code == 409
        # Exhaust a genuine leased attempt before exercising the owner retry route.
        failed = queue.lease(queue.session("cpu", pid))
        assert failed is not None
        with core.connection() as raw_conn:
            conn = raw_conn
            conn.execute("UPDATE jobs SET max_attempts=1 WHERE id=%s", (failed["id"],))
        queue.fail(UUID(str(failed["id"])), str(failed["token"]))
        failed_scene = next(
            scene["id"]
            for scene in document["storyboard"]["scenes"]
            if scene["content_hash"] == failed["spec"]["scene_content_hash"]
        )
        # Images rebuilt after approval: the run's immutable jobs carry the old adapter
        # version, so retry explains how to recover instead of re-queuing doomed jobs.
        with monkeypatch.context() as stub:
            stub.setattr(
                "menumotion_api.production.get_adapter",
                lambda name: SimpleNamespace(version="rebuilt"),
            )
            stale = http.post(
                root + f"/production/{run['run_id']}/retry/{failed_scene}", headers=headers
            )
        assert stale.status_code == 409 and "Render again" in stale.text
        post(root + f"/production/{run['run_id']}/retry/{failed_scene}")

        def finish(*, cancel_composition: bool = False) -> dict[str, Any]:
            nonlocal run
            deadline = time.monotonic() + 900
            while time.monotonic() < deadline:
                status = http.get(root + "/production").json()
                if core.get(pid).status == "final_review":
                    return cast(dict[str, Any], status)
                active = next(r for r in status["runs"] if r["id"] == run["run_id"])
                if cancel_composition and active["composition_hash"]:
                    post(root + f"/production/{run['run_id']}/cancel")
                    run = post(root + "/approve", approval())
                    cancel_composition = False
                assert run_once(worker(), threading.Event()), status
            raise AssertionError("Phase E production exceeded 15 minutes")

        status = finish(cancel_composition=True)
        candidate_id = status["candidates"][0]["id"]
        candidate = http.get(root + f"/candidates/{candidate_id}").json()
        assert content_hash(candidate["manifest"]) == candidate["content_hash"]
        assert len(candidate["manifest"]["scenes"]) == 2
        with core.connection() as raw_conn:
            conn = raw_conn
            snapshot = conn.execute(
                "SELECT document,graph FROM production_snapshots WHERE run_id=%s",
                (UUID(run["run_id"]),),
            ).fetchone()
        assert snapshot is not None
        assert (
            snapshot["document"]["storyboard"]["figure_workflow"]
            == document["storyboard"]["figure_workflow"]
        )
        assert snapshot["document"]["evidence"] == document["evidence"]
        video_url = root + f"/candidates/{candidate_id}/video.mp4"
        video = http.get(video_url)
        assert video.status_code == 200 and video.headers["cache-control"] == "no-store"
        assert digest(video.content) == candidate["manifest"]["composition"]["video.mp4"]["sha256"]
        (output / "video.mp4").write_bytes(video.content)
        (output / "candidate.json").write_text(json.dumps(candidate, indent=2))
        assert http.post(root + "/final-review/approve", headers=headers).status_code == 409
        for scene in scenes:
            post(
                root + f"/final-review/scenes/{scene['id']}/accept",
                {"comment": "Automated fixture workflow check; no author scientific acceptance."},
            )
        assert post(root + "/final-review/approve")["final_approval"]
        post(root + "/final-review/scenes/source-1/redo")
        draft = http.get(root + "/draft").json()
        edited = deepcopy(draft["document"]["storyboard"]["scenes"])
        edited[1]["title"] = "Revised source view"
        patch = {**approval(), "patch": {"storyboard": {"scenes": edited}}}
        patch.pop("narration_mode")
        patch.pop("quality")
        saved = http.patch(
            root + "/draft", json=patch, headers={**headers, "Idempotency-Key": uuid4().hex}
        )
        assert saved.status_code == 200, saved.text
        assert (
            http.patch(
                root + "/draft", json=patch, headers={**headers, "Idempotency-Key": uuid4().hex}
            ).status_code
            == 409
        )
        rerun = post(root + "/approve", approval())
        with core.connection() as raw_conn:
            conn = raw_conn
            updated = conn.execute(
                "SELECT graph FROM production_snapshots WHERE run_id=%s", (UUID(rerun["run_id"]),)
            ).fetchone()
        assert updated is not None
        assert updated["graph"]["source-0"]["keys"] == snapshot["graph"]["source-0"]["keys"]
        assert updated["graph"]["source-0"]["cached"] == len(updated["graph"]["source-0"]["keys"])
        assert updated["graph"]["source-1"]["keys"] != snapshot["graph"]["source-1"]["keys"]
        finish()
        assert http.get(video_url).content == video.content
        review = http.get(root + "/final-review").json()
        assert [s["accepted"] for s in review["scenes"]] == [True, False]
        assert review["final_approval"] is None
        report = {
            "status": "passed",
            "source": source,
            "model_calls": False,
            "controlled_plan": True,
            "parser": "synthetic" if source == "synthetic" else report["preparation"],
            "author_acceptance": "pending",
            "candidate_sha256": candidate["content_hash"],
            "video_sha256": digest(video.content),
            "checks": [
                "intake_choices",
                "excluded_evidence_retained",
                "sandbox_previews",
                "cancel_and_restart",
                "retry",
                "unsupported_reconstruction_blocks_without_substitution",
                "snapshot_choices",
                "private_export",
                "final_review",
                "stale_edit",
                "selective_cache",
                "historical_candidate",
            ],
        }
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
