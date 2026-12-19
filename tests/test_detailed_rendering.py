"""Production routing and multimodal planning contracts, without real model calls."""

import base64
import io
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from menumotion_agent.adapters.blender_adapter import BLENDER_VERSION, BlenderAdapter
from menumotion_agent.adapters.diagram_templates import valid_graph
from menumotion_agent.adapters.manim_adapter import schema_accepts
from menumotion_agent.adapters.sdk import Adapter, OutputFile, RenderResult
from menumotion_api.llm.types import PROMPT_SYSTEM_MAX, ImageInput, Stage
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.detailed_scenes import plan_detailed_scenes
from menumotion_api.planner.figure_analysis import image_input
from menumotion_api.planner.prompt import EXAMPLE_OUTPUT, system_prompt
from menumotion_api.planner.video_skills import cinematic_instructions, skill_provenance
from menumotion_api.planning_failure import PlanningStageError
from menumotion_api.production import graph_estimate
from menumotion_api.revision_rules import checked_document, sealed_document
from menumotion_pipeline.queue import JobConflict
from PIL import Image
from pydantic import ValidationError
from scripts.check_local_revisions import fixture_document

from menumotion_specs.models import RenderSpec, Timing


def blender_spec() -> RenderSpec:
    return RenderSpec(
        adapter="blender",
        adapter_version=BlenderAdapter().version,
        template="hero_object_closeup@1",
        # Realistic (Cycles) final frames are one per chunk; shaded is tested below.
        params={"object": "tube_motor", "cargo_count": 5, "render_style": "realistic"},
        timing=Timing(fps=30, frames=91),
        quality="final",
        resolution=[1920, 1080],
        alpha=False,
        inputs=[],
        seed=42,
    )


def test_blender_runtime_and_absolute_chunks() -> None:
    adapter = BlenderAdapter()
    assert isinstance(adapter, Adapter)
    spec = blender_spec()
    assert adapter.validate(spec) == []
    chunks = adapter.plan(spec)
    assert [(c.start_frame, c.end_frame) for c in chunks][-1] == (90, 91)
    assert all(c.end_frame - c.start_frame == 1 for c in chunks)
    assert sum(c.end_frame - c.start_frame for c in chunks) == 91
    assert adapter.estimate(spec).frames == 91
    for params in (
        {"object": "arbitrary"},
        {"object": "tube_motor", "cargo_count": True},
        {"object": "tube_motor", "cargo_count": 1.5},
        {"object": "tube_motor", "python": "anything"},
    ):
        assert adapter.validate(spec.model_copy(update={"params": params}))


def test_blender_verification_accepts_the_official_lts_suffix_only() -> None:
    adapter = BlenderAdapter()
    result = RenderResult(
        files=[
            OutputFile(
                name="frame-0", path="frame-000000.png", sha256="sha256:" + "a" * 64, size_bytes=100
            )
        ],
        tool_versions={"adapter": adapter.version, "blender": BLENDER_VERSION + " LTS"},
        logs_digest="sha256:" + "b" * 64,
    )
    assert all(check.passed for check in adapter.verify(result, blender_spec()))
    result.tool_versions["blender"] = "different"
    assert not all(check.passed for check in adapter.verify(result, blender_spec()))


def test_closed_schema_checks_enums_and_topology() -> None:
    assert schema_accepts("orbit", {"enum": ["orbit", "static"]})
    assert not schema_accepts("fake", {"enum": ["orbit", "static"]})
    assert not schema_accepts(True, {"type": "integer", "minimum": 0, "maximum": 24})
    params = {"nodes": [{"id": "a"}, {"id": "b"}], "edges": [{"source": "a", "target": "b"}]}
    assert valid_graph(params)
    assert not valid_graph({**params, "edges": [{"source": "a", "target": "c"}]})
    assert not valid_graph({**params, "nodes": [{"id": "a"}, {"id": "a"}]})


def test_production_executes_blender_for_full_scene_without_motion_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import menumotion_api.production as production

    raw = fixture_document(uuid4())
    scene = raw["storyboard"]["scenes"][0]
    scene["visual"] = {
        "adapter": "blender",
        "template": "hero_object_closeup@1",
        "params": {"object": "tube_motor", "camera": "orbit", "render_style": "realistic"},
    }
    scene["evidence_label"] = "illustration"
    scene["narration"] = {"source": "silent", "text": "", "start": 0, "end": 12}
    raw["storyboard"]["scenes"] = [scene]
    doc = checked_document(sealed_document(raw, 1, None))

    class Connection:
        def execute(self, *args: Any) -> Any:
            return self

        def fetchone(self) -> None:
            return None

    def forbidden(*args: Any) -> None:
        raise AssertionError("Detailed production must not load schematic overrides")

    monkeypatch.setattr(production, "approved_motion_plans", forbidden)
    graph = graph_estimate(Connection(), None, uuid4(), doc, quality="final")["graph"]  # type: ignore[arg-type]
    node = graph[scene["id"]]
    assert node["renderer"] == "blender" and "motion" not in node
    assert len(node["chunks"]) == 360
    assert node["chunks"][-1]["end_frame"] == 360
    assert node["chunks"][0]["spec"]["resolution"] == [1920, 1080]
    preview = graph_estimate(Connection(), None, uuid4(), doc, quality="preview")["graph"][  # type: ignore[arg-type]
        scene["id"]
    ]
    assert preview["renderer"] == "blender" and "motion" not in preview
    assert preview["chunks"][0]["spec"]["resolution"] == [640, 360]
    assert preview["chunks"][0]["spec"]["timing"] == {"fps": 30, "frames": 360}
    assert preview["chunks"][0]["spec"]["quality"] == "preview"
    assert len(preview["chunks"]) == 90 and preview["keys"] != node["keys"]
    assert doc.storyboard.scenes[0].visual is not None
    unavailable = doc.storyboard.scenes[0].model_copy(
        update={"visual": doc.storyboard.scenes[0].visual.model_copy(update={"adapter": "threejs"})}
    )
    unsupported = doc.model_copy(
        update={"storyboard": doc.storyboard.model_copy(update={"scenes": [unavailable]})}
    )
    with pytest.raises(JobConflict, match="renderer is unavailable"):
        graph_estimate(Connection(), None, uuid4(), unsupported)  # type: ignore[arg-type]


def test_image_attachment_resizes_hashes_and_rejects_changed_bytes() -> None:
    data = io.BytesIO()
    Image.new("RGB", (2400, 1200), "navy").save(data, format="PNG")
    image = image_input(data.getvalue(), "figure-1")
    with Image.open(io.BytesIO(base64.b64decode(image.data_base64))) as decoded:
        assert decoded.size == (1600, 800)
    with pytest.raises(ValidationError, match="identity"):
        ImageInput.model_validate({**image.model_dump(), "sha256": "sha256:" + "0" * 64})
    with pytest.raises(ValidationError):
        ImageInput.model_validate({**image.model_dump(), "data_base64": "not base64"})


def test_detail_calls_are_independent_and_preserve_narration() -> None:
    original = deepcopy(EXAMPLE_OUTPUT["scenes"][0])
    shots = [
        {
            "id": original["id"],
            "title": original["title"],
            "narration": original["narration"],
            "duration_s": original["duration_s"],
            "evidence_ids": original["evidence_ids"],
            "visual_intent": "A source-backed mechanism",
        }
    ]

    class Fake:
        changed = False

        def __init__(self) -> None:
            self.calls: list[tuple[Any, ...]] = []

        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            assert kwargs == {"skills": ("scientific-video-director",)}
            self.calls.append(args)
            result: dict[str, Any] = (
                {"scenes": shots} if len(self.calls) == 1 else {"scene": original}
            )
            if self.changed and len(self.calls) > 1:
                result = deepcopy(result)
                result["scene"]["narration"] = "A different claim"
            return {"id": uuid4(), "status": "succeeded", "result": result}

    gateway = Fake()
    proposal, ids = plan_detailed_scenes(
        gateway,  # type: ignore[arg-type]
        uuid4(),
        uuid4(),
        "synthetic-key",
        stub_catalog(),
        {},
    )
    assert proposal.scenes[0].narration == original["narration"]
    assert gateway.calls[0][3] == Stage.PLAN and len(ids) == 2
    assert gateway.calls[0][2] != gateway.calls[1][2]
    assert "requested_shot" in gateway.calls[1][5]
    assert "Scientific guidance [shot_list;" in gateway.calls[0][4].system
    assert "Scientific guidance [scenes;" in gateway.calls[1][4].system
    assert "Static images do not establish dynamics" in gateway.calls[1][4].system
    invalid = Fake()
    invalid.changed = True
    with pytest.raises(PlanningStageError):
        plan_detailed_scenes(
            invalid,  # type: ignore[arg-type]
            uuid4(),
            uuid4(),
            "synthetic-key",
            stub_catalog(),
            {},
        )


def test_skill_sources_are_versioned_and_prompt_prefixes_fit() -> None:
    provenance = skill_provenance()
    # ai-video-generator external skill removed; sources list is now empty
    assert provenance["sources"] == []
    assert "version" in provenance
    assert "Blender" in cinematic_instructions()
    for part in (None, "key_topics", "scenes", "lab", "page"):
        assert len(system_prompt(stub_catalog(), part).system) < PROMPT_SYSTEM_MAX - 300


def test_render_window_refills_without_requeueing_completed_or_failed_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import menumotion_api.production as production

    chunks = BlenderAdapter().plan(blender_spec())
    graph = {
        "scene": {
            "keys": [f"key-{i}" for i in range(len(chunks))],
            "chunks": [c.model_dump(mode="json") for c in chunks],
            "content_hash": "scene-hash",
        }
    }
    calls = []

    class Connection:
        def execute(self, query: str, params: Any) -> Any:
            self.cached = "FROM render_cache" in query
            return self

        def fetchall(self) -> list[dict[str, Any]]:
            if self.cached:
                return [{"cache_key": "key-0"}]
            return [
                {"key": "key-0", "status": "succeeded"},
                {"key": "key-1", "status": "failed"},
                {"key": "key-2", "status": "leased"},
            ]

    monkeypatch.setattr(
        production,
        "enqueue_render",
        lambda *args, **kwargs: calls.append((args[3].start_frame, kwargs["queue_position"])),
    )
    production.queue_render_window(Connection(), None, uuid4(), graph, revision=1)  # type: ignore[arg-type]
    assert len(calls) == 7
    assert calls[0] == (3, 1) and calls[-1] == (9, 7)


def test_codex_image_attachment_is_scoped_to_ephemeral_scratch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api.llm.codex_provider import run_cli
    from menumotion_api.llm.types import ProviderRequest

    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "navy").save(buffer, format="PNG")
    attachment = image_input(buffer.getvalue(), "figure-1")
    scratch_paths = []
    monkeypatch.setattr(
        "menumotion_api.llm.codex_provider.shutil.which", lambda _: "/usr/bin/codex"
    )

    def transport(command: tuple[str, ...], payload: bytes, timeout: int, cwd: str) -> bytes:
        path = Path(command[command.index("--image") + 1])
        assert path.parent == Path(cwd)
        assert path.read_bytes() == base64.b64decode(attachment.data_base64)
        assert attachment.data_base64.encode() not in payload
        scratch_paths.append(path)
        return b"synthetic"

    monkeypatch.setattr("menumotion_api.llm.codex_provider.run_command", transport)
    request = ProviderRequest(
        stage=Stage.FIGURE_ANALYSIS,
        model="gpt-6.1-sol",
        effort="low",
        prompt="Inspect images\n<<<UNTRUSTED_CONTEXT_JSON>>>\n{}",
        output_schema={},
        max_input_tokens=4000,
        max_output_tokens=100,
        timeout_seconds=30,
        images=(attachment,),
    )
    assert run_cli(request) == b"synthetic"
    assert all(not path.exists() for path in scratch_paths)


def test_blender_scenes_are_shaded_unless_realistic_is_chosen() -> None:
    # Owner request (2026-11-18): Cycles only when the author enables it per scene.
    adapter = BlenderAdapter()

    def spec(**params: Any) -> RenderSpec:
        return RenderSpec(
            adapter="blender",
            adapter_version=adapter.version,
            template="hero_object_closeup@1",
            params={"object": "tube_motor", **params},
            inputs=[],
            quality="final",
            resolution=[1920, 1080],
            timing=Timing(fps=30, frames=8),
            alpha=False,
            seed=42,
        )

    assert not adapter.validate(spec(render_style="shaded"))
    assert adapter.validate(spec(render_style="photoreal"))
    assert len(adapter.plan(spec())) == 2
    assert len(adapter.plan(spec(render_style="shaded"))) == 2
    assert len(adapter.plan(spec(render_style="realistic"))) == 8
    assert (
        adapter.estimate(spec()).seconds < adapter.estimate(spec(render_style="realistic")).seconds
    )


def test_realistic_generated_blender_previews_use_short_chunks() -> None:
    # Owner run 2026-11-26: 32-frame Cycles preview chunks overran the sandbox limit.
    from types import SimpleNamespace

    from menumotion_agent.adapters.blender_code import REALISTIC_PREVIEW_FRAMES, frame_limit

    def limit(quality: str, style: str, resolution: list[int]) -> int:
        spec = SimpleNamespace(quality=quality, resolution=resolution)
        return frame_limit(spec, SimpleNamespace(render_style=style))  # type: ignore[arg-type]

    assert limit("preview", "shaded", [640, 360]) == 32
    assert limit("preview", "realistic", [640, 360]) == REALISTIC_PREVIEW_FRAMES
    assert limit("final", "realistic", [1920, 1080]) == 1
    assert limit("final", "shaded", [1920, 1080]) == 4
