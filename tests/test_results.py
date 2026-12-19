"""Canonical bytes shared by scene and lab readers, using no NumPy dependency."""

import copy
import io
import json
import math
import struct
import zipfile
from pathlib import Path
from typing import Any

import pytest
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import npy, read_npy, read_result, write_result
from menumotion_api.results.service import bind_scene_results

from menumotion_specs.models import ArtifactRef, DatasetAnchor, DatasetEvidence

FIXTURE = Path("packages/lab-runtime/tests/fixtures/recorded.npz")
ROWS = [{"time": "0", "label": "α"}, {"time": "0.5", "label": "🧪"}, {"time": "1", "label": ""}]


def dataset() -> DatasetEvidence:
    return DatasetEvidence(
        id="recorded",
        description="Tiny recorded example",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "a" * 64, columns=["time", "label"]),
        units={"time": "s", "label": "1"},
    )


def test_round_trip_determinism_and_cross_language_fixture() -> None:
    raw = build_result(dataset(), ROWS)
    assert raw == build_result(dataset(), [dict(reversed(list(row.items()))) for row in ROWS])
    assert raw == FIXTURE.read_bytes()
    metadata, columns = read_result(raw)
    assert columns == {"time": [0.0, 0.5, 1.0], "label": ["α", "🧪", ""]}
    assert metadata == {
        "format": "menumotion-result-npz",
        "format_version": 1,
        "dataset_hash": "sha256:" + "a" * 64,
        "evidence_label": "recorded_data",
        "columns": {
            "label": {"kind": "text", "unit": "1"},
            "time": {"kind": "number", "unit": "s"},
        },
        "row_count": 3,
        "model_version": None,
        "parameters": {},
        "seed": None,
        "builder_version": "canonical-csv-v2",
        "reference_checks": [],
    }
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.namelist() == sorted(archive.namelist())
        for info in archive.infolist():
            assert info.compress_type == zipfile.ZIP_STORED
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.extra == b""


@pytest.mark.parametrize("value", ["NaN", "inf", "-Infinity", "1e999"])
def test_nonfinite_rejected_even_in_mixed_text_column(value: str) -> None:
    with pytest.raises(ValueError, match="NaN"):
        build_result(dataset(), [{"time": value, "label": "text"}])


@pytest.mark.parametrize("rows", [[{"time": "1"}], [{"time": "1", "label": "x", "extra": "2"}]])
def test_ragged_rejected(rows: list[dict[str, str]]) -> None:
    with pytest.raises(ValueError, match="ragged"):
        build_result(dataset(), rows)


def test_bounds_and_column_names() -> None:
    with pytest.raises(ValueError, match="50000"):
        build_result(dataset(), [ROWS[0]] * 50001)
    wide = dataset()
    wide.source.columns = [f"c{i}" for i in range(65)]
    wide.units = dict.fromkeys(wide.source.columns, "1")
    with pytest.raises(ValueError, match="64"):
        build_result(wide, [])
    bad = dataset()
    bad.source.columns = ["../bad"]
    bad.units = {"../bad": "1"}
    with pytest.raises(ValueError):
        build_result(bad, [{"../bad": "1"}])


def test_text_inference_and_empty_columns() -> None:
    _, columns = read_result(build_result(dataset(), [{"time": "n/a", "label": "42"}]))
    assert columns == {"time": ["n/a"], "label": [42.0]}
    metadata, columns = read_result(build_result(dataset(), []))
    assert metadata["row_count"] == 0 and columns == {"time": [], "label": []}


def test_paper_table_grouped_headings_round_trip() -> None:
    heading = "Horizontal (prototypical) / Neutral"
    table = dataset()
    table.source.columns = [heading]
    table.units = {heading: "ms"}
    raw = build_result(table, [{heading: "530.25"}])
    assert raw == Path("packages/lab-runtime/tests/fixtures/grouped-heading.npz").read_bytes()
    metadata, columns = read_result(raw)
    assert columns == {heading: [530.25]}
    assert metadata["columns"][heading]["unit"] == "ms"


@pytest.mark.parametrize("heading", ["/absolute", "a/../bad", "a/./bad", "a//bad", "C:/bad"])
def test_result_headings_cannot_create_unsafe_archive_paths(heading: str) -> None:
    table = dataset()
    table.source.columns = [heading]
    table.units = {heading: "1"}
    with pytest.raises(ValueError, match="column metadata"):
        build_result(table, [{heading: "1"}])


def test_numeric_encoder_rejects_text_and_nonfinite() -> None:
    for values in (["bad"], [math.inf], [math.nan]):
        with pytest.raises(ValueError):
            npy(values, "number")
    assert read_npy(npy(["", "e\u0301", "🧪"], "text")) == ("text", ["", "e\u0301", "🧪"])
    with pytest.raises(ValueError):
        npy(["a\0b"], "text")


def test_reader_rejects_invalid_dtype_shape_payload_and_versions() -> None:
    raw = npy([1.0], "number")
    for invalid in (
        raw[:-1],
        raw.replace(b"<f8", b"<i8"),
        raw.replace(b"(1,)", b"(2,)"),
        raw[:6] + b"\x02\x00" + raw[8:],
    ):
        with pytest.raises(ValueError):
            read_npy(invalid)
    poisoned = raw[:-8] + struct.pack("<d", math.inf)
    with pytest.raises(ValueError):
        read_npy(poisoned)
    metadata, columns = read_result(FIXTURE.read_bytes())
    metadata["format_version"] = 2
    with pytest.raises(ValueError):
        write_result(metadata, columns)
    for raw_npz in (b"not a zip", FIXTURE.read_bytes()[:-1]):
        with pytest.raises(ValueError):
            read_result(raw_npz)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("metadata.json", json.dumps(metadata))
        archive.writestr("time.npy", raw)
    with pytest.raises(ValueError):
        read_result(buffer.getvalue())


def test_binding_copies_document_and_preserves_unmatched_scenes() -> None:
    document: dict[str, Any] = {
        "storyboard": {
            "scenes": [
                {"visual": {"params": {"dataset_id": "recorded"}}},
                {"visual": {"params": {"dataset_id": "other"}}},
                {"visual": None},
            ]
        },
        "lab": {"charts": [{"dataset_id": "recorded"}]},
    }
    before = copy.deepcopy(document)
    ref = ArtifactRef(name="canonical", sha256="sha256:" + "b" * 64)
    bound = bind_scene_results(document, {"recorded": ref})
    assert document == before
    assert bound["storyboard"]["scenes"][0]["visual"]["results_ref"] == ref.model_dump()
    assert bound["storyboard"]["scenes"][1:] == document["storyboard"]["scenes"][1:]
    bound["lab"]["charts"].clear()
    assert document == before


def test_results_carry_the_dataset_evidence_label() -> None:
    from menumotion_api.results.build import build_result
    from menumotion_api.results.npz import read_result

    from menumotion_specs.models import DatasetAnchor, DatasetEvidence

    dataset = DatasetEvidence(
        id="d1",
        description="Synthetic rows",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "e" * 64, columns=["x"]),
        units={"x": "1"},
    )
    metadata, _ = read_result(build_result(dataset, [{"x": "1"}, {"x": "2"}]))
    assert metadata["evidence_label"] == "recorded_data"
    assert metadata["builder_version"] == "canonical-csv-v2"
