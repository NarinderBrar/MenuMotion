"""Unit extraction and CSV diagnostics use explicit policy, never expected answers."""

import hashlib
import json
from pathlib import Path

import pytest
from menumotion_agent.parsing import column_unit, csv_profile, dictionary_sections
from menumotion_api.parsing import ParsePolicy, cache_key
from pydantic import ValidationError


@pytest.mark.parametrize(
    "column,description,unit,source",
    [
        ("speed_um_per_s", "artificial speed in μm/s", "µm/s", "column_name"),
        ("time_s", "elapsed time in seconds", "s", "column_name"),
        ("capture_rate", "capture fractions in [0,1]", "1", "data_dictionary"),
        ("speed", "artificial summary (unit unspecified)", None, "unresolved"),
        ("distance", "position in μm", "µm", "data_dictionary"),
        ("temperature_C", "temperature, 25 °C", "°C", "column_name"),
        ("distance_um", "elapsed time in seconds", None, "conflict"),
    ],
)
def test_unit_provenance_is_explicit(
    column: str, description: str, unit: str | None, source: str
) -> None:
    assert column_unit(column, description) == (unit, source)


def test_dictionary_units_are_scoped_to_the_named_dataset() -> None:
    data = dictionary_sections(
        "### data/first.csv\ndistance: position in μm.\n"
        "### data/second.csv\ndistance: elapsed time in seconds.\n"
    )
    assert column_unit("distance", data["data/first.csv"]["distance"])[0] == "µm"
    assert column_unit("distance", data["data/second.csv"]["distance"])[0] == "s"


def test_later_noise_commentary_cannot_change_temperature_units() -> None:
    data = dictionary_sections(
        "### observations.csv\ntemperature_C: assigned temperature, 24 °C. Noise SD = 0.3 μm/s.\n"
    )
    assert data["observations.csv"]["temperature_C"] == "assigned temperature, 24 °C."
    assert column_unit("temperature_C", data["observations.csv"]["temperature_C"]) == (
        "°C",
        "column_name",
    )


def test_cache_identity_includes_runtime_dictionary_policy_and_project_context() -> None:
    source = {"path": "data.csv", "sha256": "sha256:" + hashlib.sha256(b"synthetic").hexdigest()}
    first = cache_key(source, "runtime-a", {}, "dictionary-a")
    assert first != cache_key(source, "runtime-b", {}, "dictionary-a")
    assert first != cache_key(source, "runtime-a", {}, "dictionary-b")
    assert first != cache_key(source, "runtime-a", {"upper_bounds": {"speed": 100}}, "dictionary-a")
    # Project ownership is an additional SQL predicate; cache keys alone grant no access.


@pytest.mark.parametrize("policy", [{"upper_bounds": {"speed": float("inf")}}, {"unknown": True}])
def test_invalid_profile_policy_is_refused(policy: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ParsePolicy.model_validate(policy)


def test_duckdb_reports_exact_dirty_rows_and_no_implicit_physical_limit(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    path = tmp_path / "data.csv"
    path.write_text("speed_um_per_s\n\n\n-1\n-2\n1000\n5\n")
    # Blank single-column records can be empty records; use a populated ID column.
    path.write_text("id,speed_um_per_s\n1,\n2,\n3,-1\n4,-2\n5,1000\n6,5\n")
    result = csv_profile(
        path,
        "data.csv",
        {},
        {"upper_bounds": {"speed_um_per_s": 100}, "lower_bounds": {"speed_um_per_s": 0}},
    )
    issue = next(
        item
        for item in result["issues"]
        if item["code"] == "dirty_csv" and item["column"] == "speed_um_per_s"
    )
    assert issue["null_data_rows"] == [1, 2]
    assert issue["negative_data_rows"] == [3, 4]
    assert issue["outlier_data_rows"] == [5] and issue["outlier_threshold"] == 100
    neutral = csv_profile(path, "data.csv", {}, {})
    assert neutral["columns"]["speed_um_per_s"]["outlier_data_rows"] == []


def test_duckdb_missing_unit_stays_unresolved(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    path = tmp_path / "data.csv"
    path.write_text("particle_id,speed\n1,4\n2,5\n")
    result = csv_profile(
        path,
        "data.csv",
        {"data.csv": {"speed": "artificial particle summary (unit unspecified)"}},
        {},
    )
    assert {"code": "missing_unit", "column": "speed", "confirmation_blocked": True} in result[
        "issues"
    ]
    assert result["columns"]["speed"]["unit"] is None


def test_csv_column_text_is_never_sql(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    path = tmp_path / "data.csv"
    path.write_text('"x""; DROP TABLE data;--_s"\n1\n2\n')
    result = csv_profile(path, "data.csv", {}, {})
    assert result["row_count"] == 2


def test_parser_reports_each_file_as_a_one_line_status(tmp_path: Path) -> None:
    from menumotion_agent.parsing import parse_sources, progress_writer

    models = tmp_path / "models"
    models.mkdir()
    (models / "runtime.json").write_text('{"runtime_version": "test"}')
    root = tmp_path / "input"
    root.mkdir()
    text = b"Plain notes"
    sha = hashlib.sha256(text).hexdigest()
    (root / sha).write_bytes(text)
    sources = [
        {
            "source_id": "a",
            "sha256": "sha256:" + "0" * 64,
            "path": "paper.pdf",
            "cached_report": {"kind": "pdf", "issues": [], "chunks": []},
        },
        {"source_id": "b", "sha256": "sha256:" + sha, "path": "dir/notes.txt"},
    ]
    seen: list[str] = []
    parse_sources({"sources": sources}, root, models, seen.append)
    assert seen == ["Reading notes.txt (2 of 2)", "Packing the results"]

    output = tmp_path / "output"
    output.mkdir()
    progress_writer(output)("x" * 500)
    assert len(json.loads((output / "progress.json").read_text())["message"]) == 200


def test_table_grid_repeats_spanned_header_text_and_flags_header_rows() -> None:
    from types import SimpleNamespace

    from menumotion_agent.parsing import table_grid

    def cell(text: str, r0: int, r1: int, c0: int, c1: int, header: bool = False) -> object:
        return SimpleNamespace(
            text=text,
            start_row_offset_idx=r0,
            end_row_offset_idx=r1,
            start_col_offset_idx=c0,
            end_col_offset_idx=c1,
            column_header=header,
        )

    grid, header = table_grid(
        [
            cell("Speed (μm/s)", 0, 1, 0, 2, header=True),
            cell("mean", 1, 2, 0, 1, header=True),
            cell("sd", 1, 2, 1, 2, header=True),
            cell(" 12.3 ", 2, 3, 0, 1),
            cell("0.4", 2, 3, 1, 2),
        ],
        3,
        2,
    )
    assert grid == [["Speed (μm/s)", "Speed (μm/s)"], ["mean", "sd"], ["12.3", "0.4"]]
    assert header == [True, True, False]
