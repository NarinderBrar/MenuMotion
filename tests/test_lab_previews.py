"""Unit tests for Tasks 4.7.8–4.7.9 (no browser, Docker or database needed)."""

import base64
import json
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.lab_thumbnail import (
    THUMBNAIL_SIZE,
    THUMBNAIL_VERSION,
    ThumbnailFailure,
    build_results,
    bundle_digest,
    caption_html,
    failure_check,
    sha256,
    validate_png,
)
from menumotion_api.lab_previews import (
    chapter_identity,
    event_payload,
    thumbnail_request,
    unsupported_details,
    validate_envelope,
)
from menumotion_api.results.npz import write_result
from menumotion_pipeline.queue import JobConflict

DATASET_HASH = "sha256:" + "a" * 64
RESULT_SHA = "sha256:" + "b" * 64
BUNDLE = "sha256:" + "c" * 64


def png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data))
        )

    raw = b"".join(b"\0" + b"\xff" * width * 3 for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def chapter(ident: str, chart: str | None = "speed", **extra: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "id": ident,
        "title": f"Chapter {ident}",
        "viewer_goal": "See speed",
        "preset": {},
        "visible_controls": [],
        "chart": chart,
        "takeaway": "Speed saturates.",
        "evidence_label": "recorded_data",
        "sources": [],
        "unresolved": [],
        "content_hash": "sha256:" + "d" * 64,
    }
    value.update(extra)
    return value


def lab() -> dict[str, Any]:
    return {
        "mode": "data_explorer",
        "template": "csv_explorer@1",
        "model_version": None,
        "evidence_label": "recorded_data",
        "params": [],
        "constants": {},
        "seed": 0,
        "charts": [
            {"id": "speed", "title": "Speed", "dataset_id": "ds_speed", "x": "fuel", "y": ["v"]},
            {"id": "size", "title": "Size", "dataset_id": "ds_size", "x": "r", "y": ["v"]},
        ],
        "chapters": [
            chapter("one"),
            chapter("two", chart="size"),
            chapter(
                "three",
                chart=None,
                unresolved=[
                    {
                        "code": "unsupported_chapter",
                        "severity": "warning",
                        "message": "Swimming paths need a simulator. "
                        "Nearest available alternative: a data explorer chart.",
                    }
                ],
            ),
        ],
        "assumptions": [],
        "reference_cases": [],
    }


EVIDENCE = {
    "items": [
        {
            "id": "ds_speed",
            "kind": "dataset",
            "evidence_label": "recorded_data",
            "source": {"dataset_hash": DATASET_HASH},
        },
        {
            "id": "ds_size",
            "kind": "dataset",
            "evidence_label": "recorded_data",
            "source": {"dataset_hash": DATASET_HASH},
        },
    ]
}
RESULTS = {"ds_speed": RESULT_SHA, "ds_size": "sha256:" + "e" * 64}


def test_identity_changes_only_for_the_edited_chapter() -> None:
    before = lab()
    after = lab()
    after["chapters"][0]["takeaway"] = "Edited takeaway."
    ids = [chapter_identity(before, c, RESULTS, BUNDLE) for c in before["chapters"]]
    new = [chapter_identity(after, c, RESULTS, BUNDLE) for c in after["chapters"]]
    assert ids[0] != new[0]
    assert ids[1:] == new[1:]


def test_identity_ignores_stored_hash_but_tracks_results_bundle_and_shared_lab_fields() -> None:
    spec = lab()
    one = spec["chapters"][0]
    base = chapter_identity(spec, one, RESULTS, BUNDLE)
    assert (
        chapter_identity(spec, {**one, "content_hash": "sha256:" + "f" * 64}, RESULTS, BUNDLE)
        == base
    )
    # Only this chapter's dataset result counts.
    assert chapter_identity(spec, one, {**RESULTS, "ds_size": RESULT_SHA}, BUNDLE) == base
    assert (
        chapter_identity(spec, one, {**RESULTS, "ds_speed": "sha256:" + "0" * 64}, BUNDLE) != base
    )
    assert chapter_identity(spec, one, RESULTS, "sha256:" + "1" * 64) != base
    assert (
        chapter_identity({**spec, "evidence_label": "model_output"}, one, RESULTS, BUNDLE) != base
    )
    edited_chart = {**spec, "charts": [{**spec["charts"][0], "title": "New"}, spec["charts"][1]]}
    assert chapter_identity(edited_chart, one, RESULTS, BUNDLE) != base


def test_unsupported_chapter_reason_and_alternative() -> None:
    details = unsupported_details(lab()["chapters"][2])
    assert details == {
        "reason": "Swimming paths need a simulator.",
        "alternative": "a data explorer chart",
    }
    assert unsupported_details(chapter("x", chart=None)) == {
        "reason": "No lab chart can build this chapter.",
        "alternative": "",
    }
    state = {
        "chapter_id": "three",
        "content_hash": BUNDLE,
        "artifact_id": None,
        "status": "unsupported",
        **details,
    }
    assert event_payload(state) == {
        "chapter_id": "three",
        "content_hash": BUNDLE,
        "artifact_id": None,
        "status": "unsupported",
        "reason": "Swimming paths need a simulator.",
        "alternative": "a data explorer chart",
    }


def test_request_binds_only_this_chapters_dataset() -> None:
    spec = lab()
    request = thumbnail_request(spec, spec["chapters"][0], EVIDENCE, RESULTS, BUNDLE, BUNDLE)
    assert list(request["results"]) == ["ds_speed"]
    assert request["results"]["ds_speed"] == {
        "file": "result-0.npz",
        "sha256": RESULT_SHA,
        "label": "recorded_data",
        "dataset_hash": DATASET_HASH,
    }
    assert [c["id"] for c in request["lab"]["chapters"]] == ["one"]
    assert [c["id"] for c in request["lab"]["charts"]] == ["speed"]
    with pytest.raises(JobConflict):
        thumbnail_request(spec, spec["chapters"][0], EVIDENCE, {}, BUNDLE, BUNDLE)
    illustration = {"items": [{**EVIDENCE["items"][0], "evidence_label": "illustration"}]}
    with pytest.raises(JobConflict):
        thumbnail_request(spec, spec["chapters"][0], illustration, RESULTS, BUNDLE, BUNDLE)


def write_npz(path: Path, dataset_hash: str = DATASET_HASH) -> bytes:
    raw = write_result(
        {
            "format": "menumotion-result-npz",
            "format_version": 1,
            "row_count": 2,
            "columns": {"fuel": {"kind": "number", "unit": "wt%"}},
            "dataset_hash": dataset_hash,
            "builder_version": "canonical-csv-v2",
            "parameters": {},
            "reference_checks": [],
            "model_version": None,
            "seed": None,
            "evidence_label": "recorded_data",
        },
        {"fuel": [1.0, 2.0]},
    )
    path.write_bytes(raw)
    return raw


def test_build_results_checks_hash_and_source(tmp_path: Path) -> None:
    raw = write_npz(tmp_path / "result-0.npz")
    binding = {
        "file": "result-0.npz",
        "sha256": sha256(raw),
        "label": "recorded_data",
        "dataset_hash": DATASET_HASH,
    }
    results = build_results({"results": {"ds": binding}}, tmp_path)
    assert results == {
        "ds": {"label": "recorded_data", "units": {"fuel": "wt%"}, "columns": {"fuel": [1.0, 2.0]}}
    }
    for bad in (
        {**binding, "sha256": RESULT_SHA},
        {**binding, "dataset_hash": "sha256:" + "9" * 64},
        {**binding, "label": "illustration"},
    ):
        with pytest.raises(ThumbnailFailure) as error:
            build_results({"results": {"ds": bad}}, tmp_path)
        assert error.value.code == "lab_results"


def test_caption_escapes_spec_text_and_shows_label() -> None:
    page = caption_html(
        chapter("x", title='<script>alert("x")</script>'), "Recorded data <b>", png(4, 4)
    )
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page
    assert "Recorded data &lt;b&gt;" in page
    assert '<span class="label">Recorded data</span>' in page


def test_png_and_bundle_digest(tmp_path: Path) -> None:
    validate_png(png(*THUMBNAIL_SIZE))
    with pytest.raises(ThumbnailFailure):
        validate_png(png(10, 10))
    (tmp_path / "a.js").write_text("one")
    first = bundle_digest(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    (other / "a.js").write_text("two")
    assert first.startswith("sha256:") and bundle_digest(other) != first
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ThumbnailFailure):
        bundle_digest(empty)


def test_failure_checks_are_fixed_messages() -> None:
    assert failure_check("lab_bundle")["message"] == "Lab bundle differs from the API's lab build"
    assert ThumbnailFailure("anything").code == "lab_render"


def envelope(**report: Any) -> bytes:
    base = {
        "chapter_id": "one",
        "content_hash": BUNDLE,
        "bundle_digest": BUNDLE,
        "thumbnail_version": THUMBNAIL_VERSION,
        "tool_versions": {"playwright": "1.56.0"},
    }
    base.update(report)
    image = base64.b64encode(png(*THUMBNAIL_SIZE)).decode()
    return json.dumps({"report": base, "png": image}).encode()


def test_envelope_identity_is_checked() -> None:
    request = {"chapter_id": "one", "content_hash": BUNDLE, "bundle_digest": BUNDLE}
    image, report = validate_envelope(envelope(), request)
    assert image[:8] == b"\x89PNG\r\n\x1a\n" and report["chapter_id"] == "one"
    for bad in (
        envelope(chapter_id="two"),
        envelope(content_hash=RESULT_SHA),
        envelope(bundle_digest=RESULT_SHA),
        envelope(thumbnail_version="old"),
        b"{}",
        json.dumps({"report": {}, "png": "!!"}).encode(),
    ):
        with pytest.raises(JobConflict):
            validate_envelope(bad, request)


def test_reviewed_simulation_thumbnail_identity_and_no_result_dependency() -> None:
    lab: dict[str, Any] = {
        "mode": "reviewed_simulation",
        "template": "feedback_delay_lab@1",
        "evidence_label": "model_output",
        "params": [],
        "assumptions": [],
        "seed": 42,
        "model_version": "information-horizon-gaussian@1",
        "constants": {"trials": 256},
        "reference_cases": [],
        "charts": [
            {"id": "speed", "dataset_id": "simulation", "x": "timeS", "y": ["feedbackMsdUm2"]}
        ],
        "chapters": [chapter("one", preset={"headingDelayTicks": 0})],
    }
    selected = lab["chapters"][0]
    original = chapter_identity(lab, selected, {}, BUNDLE)
    for key, value in (
        ("seed", 43),
        ("model_version", "different@1"),
        ("constants", {"trials": 128}),
        ("reference_cases", [{"metric": "G"}]),
    ):
        assert chapter_identity({**lab, key: value}, selected, {}, BUNDLE) != original
    assert (
        chapter_identity(lab, {**selected, "preset": {"headingDelayTicks": 1}}, {}, BUNDLE)
        != original
    )
    request = thumbnail_request(lab, selected, {"items": []}, {}, BUNDLE, original)
    assert request["results"] == {}
    assert request["lab"]["seed"] == 42
    assert request["lab"]["chapters"][0]["preset"] == {"headingDelayTicks": 0}
    assert build_results(request, Path("/no-input-files-needed")) == {}
