"""Opt-in actual queue/sandbox → stamped still/event → one-scene invalidation."""

import csv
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
from menumotion_api.preview_stamp import pixels
from menumotion_api.profile import ProfileStore, profile_store
from menumotion_api.projects import ProjectStore, project_store
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import read_result
from menumotion_api.revisions import append_revision
from menumotion_pipeline.queue import Queue
from psycopg.types.json import Jsonb
from scripts.check_local_revisions import fixture_document

from menumotion_specs.models import DatasetAnchor, DatasetEvidence

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1",
    reason="Requires local stack and menumotion-render:local",
)


@pytest.mark.parametrize("adapter", ["compositor", "matplotlib"])
def test_scene_previews_queue_cache_event_edit(core: ProjectStore, adapter: str) -> None:
    project = core.create("Synthetic still previews", is_fixture=True)
    document = fixture_document(project.id)
    first = document["storyboard"]["scenes"][0]
    first["evidence_label"] = "illustration"
    first["visual"] = {
        "adapter": "compositor",
        "template": "reference_card@1",
        "params": {"colour": 0x336699},
    }
    if adapter == "matplotlib":
        fixture = Path("evals/fixtures/janus-feedback/package/data/speed_vs_fuel.csv")
        with fixture.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        dataset = DatasetEvidence(
            id="speed",
            description="Staging CSV fixture",
            evidence_label="model_output",
            source=DatasetAnchor(dataset_hash=digest(fixture.read_bytes()), columns=list(rows[0])),
            units={
                "particle_id": "1",
                "h2o2_wt_pct": "wt%",
                "speed_um_per_s": "um/s",
                "n_frames": "1",
                "temperature_C": "degC",
            },
        )
        raw = build_result(dataset, rows)
        metadata, columns = read_result(raw)
        assert columns["speed_um_per_s"] == [float(row["speed_um_per_s"]) for row in rows]
        artifact_id, sha = uuid4(), digest(raw)
        key = f"projects/{project.id}/objects/{sha[7:]}"
        core.store.put_object(
            core.settings.s3_bucket,
            key,
            io.BytesIO(raw),
            len(raw),
            content_type="application/x-npz",
        )
        with core.connection() as conn:
            conn.execute(
                "INSERT INTO artifacts "
                "(id,project_id,sha256,object_key,mime,size_bytes,kind,producer) "
                "VALUES (%s,%s,%s,%s,'application/x-npz',%s,'derived','canonical-csv-v1')",
                (artifact_id, project.id, sha, key, len(raw)),
            )
            conn.execute(
                "INSERT INTO canonical_results "
                "(project_id,dataset_hash,builder_version,artifact_id,sha256,metadata) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (
                    project.id,
                    metadata["dataset_hash"],
                    metadata["builder_version"],
                    artifact_id,
                    sha,
                    Jsonb(metadata),
                ),
            )
        first["evidence_label"] = "model_output"
        first["visual"] = {
            "adapter": "matplotlib",
            "template": "line_reveal@1",
            "params": {"dataset_id": "speed", "x": "h2o2_wt_pct", "y": "speed_um_per_s"},
            "results_ref": {"name": "canonical", "sha256": sha},
        }
    second = deepcopy(first)
    second["id"] = "second"
    second["narration"] = {
        **second["narration"],
        "start": first["narration"]["end"],
        "end": first["narration"]["end"] + 3,
    }
    document["storyboard"]["scenes"] = [first, second]
    with core.connection() as conn:
        for status in ("ingesting", "planning", "storyboard_review"):
            conn.execute("UPDATE projects SET status=%s WHERE id=%s", (status, project.id))
        append_revision(conn, project.id, document, None)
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

        requested = post(root + "/previews", {"draft_version": 0})
        assert all(p["status"] == "queued" for p in requested["previews"])
        post(root + "/previews", {"draft_version": 0})
        session = post("/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)})[
            "token"
        ]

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

        client = LocalClient(session)
        assert run_once(client, threading.Event())
        assert run_once(client, threading.Event())
        ready = http.get(root + "/previews").json()
        assert all(p["status"] == "rendered" for p in ready["previews"])
        for preview in ready["previews"]:
            still = http.get(preview["artifact_url"])
            assert still.status_code == 200
            # No evidence strip under the still (owner, 2026-11-20).
            assert pixels(still.content)[:3] == (
                (512, 288, 3) if adapter == "compositor" else (960, 540, 3)
            )
        post(root + "/previews", {"draft_version": 0})
        assert queue.lease(session) is None
        with core.connection() as conn:
            count = conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE project_id=%s", (project.id,)
            ).fetchone()
            assert count is not None and count["n"] == 2
            events: Any = conn.execute(
                "SELECT payload FROM project_events WHERE project_id=%s "
                "AND event_type='scene_preview_ready'",
                (project.id,),
            ).fetchall()
            assert len(events) == 2
            assert set(events[0]["payload"]) == {
                "scene_id",
                "content_hash",
                "artifact_id",
                "evidence_label",
                "frame",
            }
        draft = http.get(root + "/draft").json()
        scenes = draft["document"]["storyboard"]["scenes"]
        if adapter == "compositor":
            scenes[0]["visual"]["params"]["colour"] += 1
        else:
            scenes[0]["visual"]["params"]["reveal"] = "by_series"
        response = http.patch(
            root + "/draft",
            headers={**headers, "Idempotency-Key": uuid4().hex},
            json={
                "base_revision": 1,
                "expected_version": 0,
                "patch": {"storyboard": {"scenes": scenes}},
            },
        )
        assert response.status_code == 200, response.text
        edited = post(root + "/previews", {"draft_version": 1})
        assert [p["status"] for p in edited["previews"]] == ["queued", "rendered"]
        assert edited["previews"][1]["artifact_id"] == ready["previews"][1]["artifact_id"]
        assert run_once(client, threading.Event())
        assert queue.lease(session) is None
        # Revision freeze changes worker fence but preserves completed scene stills.
        post(root + "/revisions", {"base_revision": 1, "expected_version": 1})
        assert all(p["status"] == "rendered" for p in post(root + "/previews", {})["previews"])


@pytest.mark.parametrize("registered", [False, True])
def test_comparison_binds_two_owned_cited_sources(core: ProjectStore, registered: bool) -> None:
    from menumotion_api.previews import bind_visual_inputs, still_chunk
    from menumotion_api.revision_rules import checked_document
    from scripts.comparison_fixture import images, parameters
    from test_image_compare import NARRATION, sources

    from menumotion_specs.models import FigureEvidence, Narration, SceneSpec, SourceRef, Visual

    project = core.create("Synthetic comparison binding", is_fixture=True)
    document = checked_document(fixture_document(project.id))
    figures = [
        item
        for item in sources().items
        if isinstance(item, FigureEvidence) and item.id in {"figure-a", "figure-b"}
    ]
    artifacts = []
    for figure, raw in zip(figures, images().values(), strict=True):
        artifact = core.put_artifact(
            project.id, raw, mime="image/png", kind="original", producer="comparison-fixture"
        )
        figure.artifact.sha256 = artifact.sha256
        artifacts.append(artifact)
    document.evidence.items.extend(figures)
    params = parameters()
    narration = NARRATION
    if registered:
        params = json.loads(Path("adapters/manim/examples/registered_overlay.json").read_text())
        params["registration"]["source_ids"] = ["figure-a"]
        narration = "Reveal the registered overlay."
    shot = SceneSpec(
        id="comparison",
        title="Synthetic comparison",
        evidence_label=figures[0].evidence_label,
        sources=[SourceRef(evidence_id=f.id, anchor=f.source) for f in figures],
        narration=Narration(source="script", start=0, end=10, text=narration),
        visual=Visual(adapter="manim", template="image_compare@1", params=params),
    )
    with core.connection() as conn:
        bound = bind_visual_inputs(conn, core, project.id, shot, document)
        assert bound.visual and shot.visual
        assert bound.visual.params["figure_id"] == str(artifacts[0].id)
        assert bound.visual.params["comparison_id"] == str(artifacts[1].id)
        assert shot.visual.params["figure_id"] == "figure-a"
        chunk, _ = still_chunk(conn, project.id, bound)
        assert [item.name for item in chunk.spec.inputs] == ["figure", "comparison"]
        assert [item.sha256 for item in chunk.spec.inputs] == [a.sha256 for a in artifacts]
        with pytest.raises(ValueError, match="cite"):
            bind_visual_inputs(
                conn, core, project.id, shot.model_copy(update={"sources": []}), document
            )
        other = core.create("Other comparison fixture", is_fixture=True)
        with pytest.raises(ValueError, match="unavailable"):
            bind_visual_inputs(conn, core, other.id, shot, document)
        if registered:
            invalid = {
                **params,
                "registration": {**params["registration"], "source_ids": ["uncited"]},
            }
            with pytest.raises(ValueError, match="calibration"):
                bind_visual_inputs(
                    conn,
                    core,
                    project.id,
                    shot.model_copy(
                        update={
                            "visual": Visual(
                                adapter="manim", template="image_compare@1", params=invalid
                            )
                        }
                    ),
                    document,
                )
        original = figures[1].artifact.sha256
        corrupt = core.put_artifact(
            project.id,
            b"invalid image",
            mime="image/png",
            kind="original",
            producer="comparison-fixture",
        )
        figures[1].artifact.sha256 = corrupt.sha256
        with pytest.raises(ValueError, match="PNG"):
            bind_visual_inputs(conn, core, project.id, shot, document)
        figures[1].artifact.sha256 = original


def test_affine_model_preflight_binds_only_its_cited_equation(core: ProjectStore) -> None:
    from menumotion_api.previews import bind_visual_inputs, still_chunk
    from menumotion_api.revision_rules import checked_document
    from test_planner_rules import pack

    from menumotion_specs.models import EquationEvidence, Narration, SceneSpec, SourceRef, Visual

    project = core.create("Synthetic affine equation binding", is_fixture=True)
    document = checked_document(fixture_document(project.id))
    equation = next(i for i in pack().items if isinstance(i, EquationEvidence)).model_copy(
        update={"expression": "y=2x+1", "evidence_label": "model_output"}
    )
    document.evidence.items.append(equation)
    params = json.loads(Path("adapters/manim/examples/linear_model_explain.json").read_text())
    params["equation_id"] = equation.id
    shot = SceneSpec(
        id="affine",
        title="Synthetic affine model",
        evidence_label="model_output",
        sources=[SourceRef(evidence_id=equation.id, anchor=equation.source)],
        narration=Narration(
            source="script",
            start=0,
            end=10,
            text="Rearrange the model. Draw the computed curve.",
        ),
        visual=Visual(adapter="manim", template="linear_model_explain@1", params=params),
    )
    with core.connection() as conn:
        bound = bind_visual_inputs(conn, core, project.id, shot, document)
        chunk, _ = still_chunk(conn, project.id, bound)
        assert chunk.spec.inputs[0].sha256 == digest(b"y=2x+1")
        assert shot.visual and shot.visual.params["equation_id"] == equation.id
        with pytest.raises(ValueError, match="cite"):
            bind_visual_inputs(
                conn, core, project.id, shot.model_copy(update={"sources": []}), document
            )
        for changes, expected in (
            ({"slope": 3}, "coefficients"),
            ({"equation_id": str(uuid4())}, "cited source equation"),
        ):
            invalid = shot.model_copy(
                update={
                    "visual": Visual(
                        adapter="manim",
                        template="linear_model_explain@1",
                        params={**params, **changes},
                    )
                }
            )
            with pytest.raises(ValueError, match=expected):
                bind_visual_inputs(conn, core, project.id, invalid, document)
