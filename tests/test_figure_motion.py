"""Source figures survive PDF evidence binding and the shared motion/final pipeline."""

import base64
import hashlib
import io
from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_agent.composition import Clip, Composition
from menumotion_agent.motion_renderer import MotionRenderer, sample
from menumotion_api.compose import ComposeRequest, build_composition
from menumotion_api.evidence.local import figure_candidates
from menumotion_api.evidence.rules import Proposal, build
from menumotion_api.parsing_figures import figure_sources, save_figures
from menumotion_api.planner.animatic import MotionSketch
from menumotion_api.planner.prompt import EXAMPLE_OUTPUT
from menumotion_api.production import graph_estimate
from menumotion_api.projects import ProjectStore
from menumotion_api.revision_rules import checked_document, sealed_document
from menumotion_pipeline.queue import JobConflict
from PIL import Image
from scripts.check_local_revisions import fixture_document

from menumotion_specs.canonical import seal
from menumotion_specs.models import EvidencePack


def motion() -> MotionSketch:
    return MotionSketch.model_validate(EXAMPLE_OUTPUT["scenes"][0]["sketch"])


def figure_report() -> tuple[dict[str, Any], bytes]:
    image = Image.new("RGB", (80, 40), "red")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    raw = buffer.getvalue()
    caption = "Figure 1. A synthetic source image."
    return {
        "kind": "pdf",
        "extractable_text": True,
        "pages": 1,
        "chunks": [{"text": caption, "anchor": {"page": 1}}],
        "figures": [
            {
                "page": 1,
                "caption": caption,
                "bbox": {"l": 10, "t": 20, "r": 90, "b": 60},
                "width": 80,
                "height": 40,
                "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
                "png_base64": base64.b64encode(raw).decode(),
            }
        ],
    }, raw


def test_detailed_renderer_executes_the_same_keyframes(tmp_path: Any) -> None:
    sketch = motion()
    renderer = MotionRenderer(sketch, 960, 506, "Synthetic motion")
    assert sample(sketch, 0)[1]["x"] == 30
    assert sample(sketch, 0.2)[1]["x"] == 70
    assert renderer.frame(0).tobytes() != renderer.frame(0.2).tobytes()
    assert renderer.frame(1).size == (960, 506)
    document = checked_document(fixture_document(uuid4()))
    composition = Composition(
        profile="final",
        clips=[
            Clip(scene=document.storyboard.scenes[0], frames=[], motion=sketch, fps=30, duration=2)
        ],
    )
    assert (composition.width, composition.height, composition.fps) == (1920, 1080, 30)


def test_parser_figure_bytes_are_validated_before_storage() -> None:
    report, _ = figure_report()
    report["figures"][0]["sha256"] = "sha256:" + "0" * 64
    conn, store = MagicMock(), MagicMock()
    with pytest.raises(JobConflict, match="Invalid extracted"):
        save_figures(
            conn, store, uuid4(), {"sha256": "source", "artifact_id": str(uuid4())}, report
        )
    conn.execute.assert_not_called()
    store.store.put_object.assert_not_called()


def test_motion_production_does_not_fall_back_to_text_plates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = checked_document(fixture_document(uuid4()))
    scene = doc.storyboard.scenes[0]
    # A source-backed non-chart scene renders directly from its approved motion.
    assert scene.visual is not None
    scene.visual.adapter = "manim"
    scene.visual.template = "title_card@1"
    bound = {
        scene.id: {"content_hash": scene.content_hash, "sketch": motion().model_dump(mode="json")}
    }
    monkeypatch.setattr("menumotion_api.production.approved_motion_plans", lambda *_: bound)
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    result = graph_estimate(conn, MagicMock(), uuid4(), doc, presentation="schematic")
    node = result["graph"][scene.id]
    assert node["chunks"] == [] and node["keys"] == [] and node["motion"] == bound[scene.id]


def test_extracted_figure_enters_evidence_and_final_composition(core: ProjectStore) -> None:
    project = core.create("Synthetic extracted figure and final motion", is_fixture=True)
    original = core.put_artifact(
        project.id,
        b"%PDF synthetic source",
        mime="application/pdf",
        kind="original",
        producer="synthetic-test",
    )
    report, raw = figure_report()
    source = {
        "source_id": str(uuid4()),
        "artifact_id": str(original.id),
        "sha256": original.sha256,
        "role": "manuscript",
        "path": "paper.pdf",
        "report": report,
    }
    with core.connection() as conn:
        saved = save_figures(conn, core, project.id, source, report)
    assert "png_base64" not in saved["figures"][0]
    source["report"] = saved
    sources = figure_sources([source])
    result = build(sources, Proposal(candidates=figure_candidates(sources)), synthetic=False)
    figures = [item for item in result["pack"]["items"] if item["kind"] == "figure"]
    assert len(figures) == 1 and figures[0]["artifact"]["sha256"] == saved["figures"][0]["sha256"]
    document = fixture_document(project.id)
    document["evidence"]["items"].extend(figures)
    document["evidence"] = seal(EvidencePack.model_validate(document["evidence"])).model_dump(
        mode="json"
    )
    scene = document["storyboard"]["scenes"][0]
    scene["sources"].append({"evidence_id": figures[0]["id"], "anchor": figures[0]["source"]})
    document = sealed_document(document, 1, None)
    doc = checked_document(document)
    planned = motion().model_dump(mode="json")
    planned["objects"].append(
        {
            "id": "source",
            "shape": "figure",
            "figure_id": figures[0]["id"],
            "label": "Original figure",
            "x": 70,
            "y": 40,
            "width": 40,
            "height": 40,
        }
    )
    item = doc.storyboard.scenes[0]
    bound = {item.id: {"content_hash": item.content_hash, "sketch": planned}}
    with core.connection() as conn:
        composition, transfers = build_composition(
            conn,
            project.id,
            doc,
            ComposeRequest(draft_version=0, plates={item.id: []}),
            motions=bound,
        )
    assert composition.profile == "final" and composition.clips[0].motion is not None
    assert len(composition.clips[0].figures) == 1 and len(transfers) == 1
    assert composition.inputs[0].sha256 == "sha256:" + hashlib.sha256(raw).hexdigest()
    # A stale motion must not be silently substituted with a text render.
    bad = deepcopy(bound)
    bad[item.id]["content_hash"] = "old-hash"
    with core.connection() as conn, pytest.raises(JobConflict, match="differs"):
        build_composition(
            conn,
            project.id,
            doc,
            ComposeRequest(draft_version=0, plates={item.id: []}),
            motions=bad,
        )
