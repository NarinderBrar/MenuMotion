"""Pure preview identity, representative frames, deterministic stamping and timing."""

import struct
import zlib
from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api.preview_stamp import LABELS, block, pixels, stamp
from menumotion_api.previews import changed_scenes, materialize, still_chunk, timeline
from menumotion_api.render_jobs import reference_spec, render_identity
from menumotion_api.revision_rules import checked_document, sealed_document
from scripts.check_local_revisions import fixture_document

from menumotion_specs.models import ArtifactRef, EvidenceLabel


def png(mode: int = 0, alpha: bool = False) -> bytes:
    width, height, channels = 512, 3, 4 if alpha else 3
    # Use a constant image so filter encodings can be computed independently.
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width * channels):
            left = 91 if x >= channels else 0
            up = 91 if y else 0
            corner = 91 if y and x >= channels else 0
            if mode == 4:
                p = left + up - corner
                candidates = (left, up, corner)
                prediction = min(candidates, key=lambda value: abs(p - value))
            else:
                prediction = (0, left, up, (left + up) // 2)[mode]
            row.append((91 - prediction) & 255)
        rows.append(bytes([mode]) + row)
    return (
        b"\x89PNG\r\n\x1a\n"
        + block(b"IHDR", struct.pack("!IIBBBBB", width, height, 8, 6 if alpha else 2, 0, 0, 0))
        + block(b"IDAT", zlib.compress(b"".join(rows)))
        + block(b"IEND", b"")
    )


@pytest.mark.parametrize("mode", range(5))
@pytest.mark.parametrize("alpha", [True, False])
def test_stamp_decodes_every_filter_preserves_pixels(mode: int, alpha: bool) -> None:
    original = png(mode, alpha)
    width, height, channels, image = pixels(original)
    stamped = stamp(original, "recorded_data")
    assert stamp(original, "recorded_data") == stamped
    w, h, c, result = pixels(stamped)
    assert (w, h, c) == (width, height + 33, channels)
    assert image == bytes([91]) * (width * height * channels)
    assert result[: len(image)] == image
    assert len(set(result[len(image) :])) > 1  # visible lettering and background


def test_labels_are_closed_and_stamp_bytes_differ() -> None:
    assert len({stamp(png(), label) for label in LABELS}) == 4
    with pytest.raises(KeyError):
        stamp(png(), "Trust me")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        stamp(b"bad PNG", "illustration")
    corrupt = bytearray(png())
    corrupt[-1] ^= 1
    with pytest.raises(ValueError):
        stamp(bytes(corrupt), "illustration")


def test_hash_diff_and_timeline_preserve_order_and_duration() -> None:
    document = fixture_document(uuid4())
    one = document["storyboard"]["scenes"][0]
    two = deepcopy(one)
    two["id"] = "second"
    two["narration"] = {**two["narration"], "start": 10.0, "end": 12.5}
    one["narration"] = {**one["narration"], "start": 0.0, "end": 10.0}
    document["storyboard"]["scenes"] = [one, two]
    original = checked_document(sealed_document(document, 1, None))
    known = {(s.id, str(s.content_hash)) for s in original.storyboard.scenes}
    assert changed_scenes(original.storyboard.scenes, known) == []
    document["storyboard"]["scenes"][0]["visual"]["params"]["title"] = "Changed parameter"
    updated = checked_document(sealed_document(document, 1, None))
    assert [s.id for s in changed_scenes(updated.storyboard.scenes, known)] == [one["id"]]
    timeline_result = timeline(list(reversed(original.storyboard.scenes)), [])
    assert timeline_result["duration_s"] == 12.5
    assert [c["duration_s"] for c in timeline_result["clips"]] == [2.5, 10.0]
    assert [c["start_s"] for c in timeline_result["clips"]] == [0.0, 2.5]
    assert all(c["artifact_url"] is None for c in timeline_result["clips"])


def test_representative_still_and_canonical_chart_binding() -> None:
    scene = checked_document(fixture_document(uuid4())).storyboard.scenes[0]
    assert scene.visual is not None
    visual = scene.visual.model_copy(
        update={"adapter": "manim", "template": "title_card@1", "params": {"title": "A title"}}
    )
    scene = scene.model_copy(update={"visual": visual, "evidence_label": "illustration"})
    chunk, frame = still_chunk(MagicMock(), uuid4(), scene)
    assert (chunk.spec.quality, chunk.start_frame, chunk.end_frame) == ("still", 0, 1)
    assert frame["time_s"] == 1.0
    visual = visual.model_copy(
        update={
            "adapter": "matplotlib",
            "template": "line_reveal@1",
            "params": {"dataset_id": "data", "x": "time", "y": "value"},
            "results_ref": ArtifactRef(name="npz", sha256="sha256:" + "a" * 64),
        }
    )
    scene = scene.model_copy(update={"visual": visual, "evidence_label": "model_output"})
    chunk, frame = still_chunk(MagicMock(), uuid4(), scene)
    assert chunk.spec.inputs[0].name == "results"
    assert chunk.spec.inputs[0].sha256 == visual.results_ref.sha256  # type: ignore[union-attr]
    assert chunk.spec.results_ref is None
    assert chunk.spec.resolution == [960, 540]
    with pytest.raises(ValueError, match="results_ref"):
        still_chunk(
            MagicMock(),
            uuid4(),
            scene.model_copy(update={"visual": visual.model_copy(update={"results_ref": None})}),
        )


def test_scene_hash_is_part_of_render_cache_identity() -> None:
    from menumotion_agent.adapters.sdk import Chunk

    chunk = Chunk(spec=reference_spec(), start_frame=0, end_frame=1)
    assert render_identity(chunk, "sha256:" + "a" * 64) == render_identity(
        chunk, "sha256:" + "a" * 64
    )
    assert (
        len(
            {
                render_identity(chunk),
                render_identity(chunk, "sha256:" + "a" * 64),
                render_identity(chunk, "sha256:" + "b" * 64),
            }
        )
        == 3
    )


@pytest.mark.parametrize("label", list(LABELS))
def test_ready_event_uses_validated_label_and_scene_hash(label: EvidenceLabel) -> None:
    conn, store = MagicMock(), MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    row: dict[str, Any] = {
        "project_id": uuid4(),
        "scene_id": "scene",
        "content_hash": "sha256:" + "a" * 64,
        "evidence_label": label,
        "frame": {"index": 0, "time_s": 1},
    }
    materialize(conn, store, row, png())
    event = conn.execute.call_args.args
    assert "scene_preview_ready" in event[0]
    payload = event[1][1].obj
    assert payload["evidence_label"] == label
    assert payload["content_hash"] == row["content_hash"]
    assert set(payload) == {"scene_id", "content_hash", "artifact_id", "evidence_label", "frame"}
    stored = store.store.put_object.call_args.args[2].getvalue()
    # No evidence strip on preview stills (owner, 2026-11-20); the label is metadata.
    assert stored == png()


def test_evidence_figure_identifier_resolves_to_owned_immutable_input() -> None:
    from menumotion_api.previews import bind_visual_inputs

    from menumotion_specs.models import ArtifactRef, FigureEvidence, PageAnchor

    document = checked_document(fixture_document(uuid4()))
    scene = document.storyboard.scenes[0]
    assert scene.visual is not None
    artifact_id = uuid4()
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {"id": artifact_id}
    source = document.evidence.items[0].source
    assert isinstance(source, PageAnchor)
    figure = FigureEvidence(
        id="figure-1",
        caption="Schematic",
        evidence_label="illustration",
        source=source,
        artifact=ArtifactRef(name="figure", sha256="sha256:" + "a" * 64),
    )
    document = document.model_copy(
        update={"evidence": document.evidence.model_copy(update={"items": [figure]})}
    )
    scene = scene.model_copy(
        update={
            "visual": scene.visual.model_copy(
                update={"template": "figure_callout@1", "params": {"figure_id": "figure-1"}}
            )
        }
    )
    bound = bind_visual_inputs(conn, MagicMock(), uuid4(), scene, document)
    assert bound.visual is not None and bound.visual.params["figure_id"] == str(artifact_id)
    assert scene.visual is not None and scene.visual.params["figure_id"] == "figure-1"
    assert bound.content_hash == scene.content_hash


def test_render_layout_error_identifies_scene_and_template() -> None:
    scene = checked_document(fixture_document(uuid4())).storyboard.scenes[0]
    assert scene.visual is not None
    scene = scene.model_copy(
        update={
            "title": "Long label test",
            "evidence_label": "illustration",
            "visual": scene.visual.model_copy(
                update={
                    "adapter": "manim",
                    "template": "concept_sketch@1",
                    "params": {
                        "title": "Sketch",
                        "shot": "A synthetic object.",
                        "elements": ["x" * 40],
                    },
                }
            ),
        }
    )
    with pytest.raises(ValueError, match="Long label test.*concept_sketch@1.*sketch_element_fit"):
        still_chunk(MagicMock(), uuid4(), scene)
