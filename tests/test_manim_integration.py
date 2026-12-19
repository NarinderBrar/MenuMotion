"""Opt-in real queue, gVisor and object-storage checks for all Manim tiers."""

import io
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_agent.adapters.harness import execute_chunk
from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.manim_adapter import ManimAdapter, png_matches
from menumotion_agent.adapters.reference import ReferenceAdapter, digest
from menumotion_agent.adapters.sdk import RenderResult
from menumotion_agent.main import Client, run_once
from menumotion_api.jobs import queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import ProfileStore, profile_store
from menumotion_api.projects import ProjectStore, project_store
from menumotion_api.render_jobs import reference_spec
from menumotion_pipeline.queue import Queue
from scripts.comparison_fixture import images, parameters

from menumotion_specs.models import ArtifactRef, RenderSpec, Timing


def image_available() -> bool:
    if os.environ.get("MENUMOTION_INTEGRATION") != "1":
        return False
    try:
        return (
            subprocess.run(
                ["docker", "image", "inspect", "menumotion-manim:local"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(
    not image_available(),
    reason="Requires MENUMOTION_INTEGRATION=1 and menumotion-manim:local",
)


@pytest.mark.parametrize(
    "template",
    [
        "cargo_transport@1",
        "title_card@1",
        "flow_chain@1",
        "figure_callout@1",
        "equation_build@1",
        "image_compare@1",
        "image_compare_static",
        "image_compare_registered",
        "linear_model_explain@1",
    ],
)
@pytest.mark.parametrize("quality", ["still", "preview", "final"])
def test_manim_queue_and_cache(
    core: ProjectStore,
    tmp_path: Path,
    template: str,
    quality: Literal["still", "preview", "final"],
) -> None:
    project = core.create("Synthetic Manim integration", is_fixture=True)
    adapter = ManimAdapter()
    tier = tier_settings(quality)
    parameter_sets: dict[str, dict[str, Any]] = {
        "cargo_transport@1": json.loads(
            Path("adapters/manim/examples/cargo_transport.json").read_text()
        ),
        "title_card@1": {"title": "Synthetic title", "subtitle": "Fixture only"},
        "flow_chain@1": {"items": ["Input", "Model", "Output"]},
        "figure_callout@1": {"callouts": ["Peak"], "region": [0.2, 0.2, 0.4, 0.4]},
        "equation_build@1": {},
        "linear_model_explain@1": json.loads(
            Path("adapters/manim/examples/linear_model_explain.json").read_text()
        ),
    }
    comparison = template.startswith("image_compare")
    params = parameters(template == "image_compare@1") if comparison else parameter_sets[template]
    if template == "image_compare_registered":
        params = json.loads(Path("adapters/manim/examples/registered_overlay.json").read_text())
    if comparison:
        template = "image_compare@1"
    inputs = []
    if comparison:
        for name, data in images().items():
            artifact = core.put_artifact(
                project.id, data, mime="image/png", kind="original", producer="comparison-fixture"
            )
            params[name + "_id"] = str(artifact.id)
            inputs.append(ArtifactRef(name=name, sha256=artifact.sha256))
    if template in {"figure_callout@1", "equation_build@1", "linear_model_explain@1"}:
        name = "figure" if template == "figure_callout@1" else "equation"
        if name == "figure":
            reference = ReferenceAdapter()
            result = execute_chunk(
                reference, reference.plan(reference_spec())[0], tmp_path, tmp_path
            )
            data = (tmp_path / result.files[0].path).read_bytes()
        else:
            data = b"y=2x+1" if template == "linear_model_explain@1" else b"E=mc^2"
        artifact_id = uuid4()
        sha = digest(data)
        key = f"projects/{project.id}/objects/{sha[7:]}"
        mime = "image/png" if name == "figure" else "text/plain"
        core.store.put_object(
            core.settings.s3_bucket, key, io.BytesIO(data), len(data), content_type=mime
        )
        with core.connection() as conn:
            conn.execute(
                "INSERT INTO artifacts "
                "(id,project_id,sha256,object_key,mime,size_bytes,kind,producer) "
                "VALUES (%s,%s,%s,%s,%s,%s,'original','manim-test-fixture')",
                (artifact_id, project.id, sha, key, mime, len(data)),
            )
        params[name + "_id"] = str(artifact_id)
        inputs = [ArtifactRef(name=name, sha256=sha)]
    spec = RenderSpec(
        adapter="manim",
        adapter_version=adapter.version,
        template=template,
        params=params,
        inputs=inputs,
        timing=Timing(fps=tier.fps, frames=tier.frames),
        quality=quality,
        resolution=list(tier.resolution),
        alpha=False,
        seed=42,
    )
    chunks = adapter.plan(spec)
    queue = Queue(core.settings.database_url)
    app = create_app(lambda: None)
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[profile_store] = lambda: ProfileStore(core.settings.database_url)
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        headers = {"X-MenuMotion-Local-Request": "1"}
        path = f"/v1/projects/{project.id}/render-chunks"
        session = http.post(
            "/v1/worker-sessions",
            json={"pool": "cpu", "project_id": str(project.id)},
            headers=headers,
        ).json()["token"]

        class LocalClient(Client):
            def post(
                self, path: str, body: dict[str, object] | None = None, token: str | None = None
            ) -> Any:
                response = http.post(
                    path,
                    json=body or {},
                    headers={
                        **headers,
                        "Authorization": "Bearer " + (token or self.token),
                    },
                )
                assert response.status_code < 300, response.text
                return response.json() if response.content else None

        client = LocalClient(session)
        for chunk in chunks:
            first = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
            assert first.status_code == 200, first.text
            assert first.json()["cache_hit"] is False
            pending = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
            assert pending.json()["job_id"] == first.json()["job_id"]
            assert run_once(client, threading.Event())
            second = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
            assert second.status_code == 200, second.text
            assert second.json()["cache_hit"] is True, second.text
            assert second.json()["cache_key"] == first.json()["cache_key"]
            render = RenderResult.model_validate_json(json.dumps(second.json()["result"]["render"]))
            assert all(check.passed for check in render.checks)
            assert len(render.files) == chunk.end_frame - chunk.start_frame
            with core.connection() as conn:
                for item in render.files:
                    row = conn.execute(
                        "SELECT object_key,producer FROM artifacts "
                        "WHERE project_id=%s AND sha256=%s",
                        (project.id, item.sha256),
                    ).fetchone()
                    assert row is not None and row["producer"] == "manim-render-v1"
                    response = core.store.get_object(
                        core.settings.s3_bucket, str(row["object_key"])
                    )
                    try:
                        content = response.read()
                        assert digest(content) == item.sha256
                        assert png_matches(content, spec)
                    finally:
                        response.close()
                        response.release_conn()
        assert queue.lease(session) is None
        with core.connection() as conn:
            assert conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE project_id=%s", (project.id,)
            ).fetchone() == {"n": len(chunks)}


@pytest.mark.parametrize("quality", ["still", "storyboard", "preview", "final"])
def test_generated_manim_canned_source_in_offline_sandbox(
    tmp_path: Path, quality: Literal["still", "storyboard", "preview", "final"]
) -> None:
    """A fixed fixture script exercises the code route without any model calls."""
    from menumotion_agent.adapters.code_policy import code_hash
    from menumotion_agent.adapters.manim_code import ManimCodeAdapter
    from menumotion_agent.adapters.sdk import Chunk
    from menumotion_agent.ingest_runner import run_ingest

    from menumotion_specs.models import CodeFallback, CodeScene, StyleGuide

    code = """from manim import *
class GeneratedScene(Scene):
    def construct(self):
        self.camera.background_color = "#101827"
        label = Text("Fixture", font="DejaVu Sans", color="#ffffff")
        self.play(FadeIn(label), run_time=0.5)
        self.wait(1.5)
"""
    payload = CodeScene(
        code=code,
        code_hash=code_hash(code),
        facts=["Fixture"],
        duration_s=2,
        style=StyleGuide(
            background="#101827",
            foreground="#ffffff",
            palette=["#38bdf8", "#f97316"],
            font="DejaVu Sans",
            direction="Synthetic fixture",
        ),
        fallback=CodeFallback(
            adapter="manim", template="title_card@1", params={"title": "Fixture"}
        ),
        attempts=1,
    )
    adapter = ManimCodeAdapter()
    tier = tier_settings(quality)
    spec = RenderSpec(
        adapter="manim_code",
        adapter_version=adapter.version,
        template="generated_manim@1",
        params=payload.model_dump(mode="json"),
        inputs=[],
        timing=Timing(fps=tier.fps, frames=1 if quality == "still" else 4),
        quality=quality,
        resolution=list(tier.resolution),
        alpha=False,
        seed=42,
    )
    inputs, output = tmp_path / "input", tmp_path / "output"
    inputs.mkdir()
    output.mkdir()
    chunk = Chunk(spec=spec, start_frame=0, end_frame=spec.timing.frames)
    (inputs / "request.json").write_text(chunk.model_dump_json())
    manifest = run_ingest(
        inputs,
        output,
        lambda: None,
        threading.Event(),
        image="menumotion-manim:local",
        memory="2g",
        timeout_seconds=180,
        output_size="16m",
    )
    assert manifest["status"] == "accepted", manifest
    files = [f for f in manifest["files"] if f["path"].endswith(".png")]
    assert len(files) == spec.timing.frames
    for entry in files:
        content = (output / "files" / entry["sha256"][7:]).read_bytes()
        assert png_matches(content, spec)
    # The storyboard slideshow (one frame per ~5 s) ships as preview.mp4 (2026-11-20).
    if quality == "storyboard":
        video = next(entry for entry in manifest["files"] if entry["path"] == "preview.mp4")
        raw = (output / "files" / video["sha256"][7:]).read_bytes()
        assert raw[4:8] == b"ftyp"
