"""Real uploads assume clear metadata while preserving author and parser evidence."""

from copy import deepcopy
from typing import Any

import pytest
from menumotion_api.intake_rules import VERSION, Corrections, SourceCorrection, evaluate
from test_intake import clean_sources, source


def real_sources() -> list[dict[str, Any]]:
    items = clean_sources()[:2]
    items[0]["path"] = "Magnetic Control of Tubular Catalytic Microbots.pdf"
    items[1]["report"]["chunks"][0]["text"] = "## Video\nDescribe.\n## Lab\nExplore."
    return items


def dataset(identity: str, path: str, columns: list[str]) -> dict[str, Any]:
    return source(
        identity,
        path,
        {
            "kind": "csv",
            "columns": {name: {"type": "DOUBLE", "unit": None} for name in columns},
            "issues": [
                {"code": "missing_unit", "column": name, "confirmation_blocked": True}
                for name in columns
            ],
        },
        "text/csv",
    )


def test_microbots_upload_is_ready_with_twelve_visible_assumptions() -> None:
    items = real_sources()
    items.append(source("script", "voiceover.txt", {"kind": "text"}, "text/plain"))
    for index in range(7):
        columns = (
            ["loaded_particles_count"] if index < 2 else ["nanoplate_count"] if index == 2 else []
        )
        items.append(
            dataset(
                str(index),
                f"figure_{index}_paper_points.csv"
                if index < 4
                else f"figure_{index}_interpolated.csv",
                columns,
            )
        )
    original = deepcopy(items)
    report = evaluate(items, Corrections(), {}, synthetic=False)
    assert report["ready"] and report["issues"] == []
    assert report["version"] == VERSION
    assert len(report["assumptions"]) == 12
    assert [a["kind"] for a in report["assumptions"]].count("role") == 2
    assert [a["kind"] for a in report["assumptions"]].count("unit") == 3
    assert [a["kind"] for a in report["assumptions"]].count("evidence_label") == 7
    by_id = {file["source_id"]: file for file in report["files"]}
    for assumption in report["assumptions"]:
        _, identity, *suffix = assumption["field"].split("/")
        file = by_id[identity]
        assert assumption["path"] == file["path"]
        assert assumption["reason"]
        if suffix[0] == "units":
            assert file["columns"][suffix[1]]["unit"] == assumption["value"] == "count"
            assert file["columns"][suffix[1]]["unit_source"] == "assumed"
        else:
            assert file[suffix[0]] == assumption["value"]
            provenance = "role_provenance" if suffix[0] == "role" else "evidence_provenance"
            assert file[provenance] == "assumed"
    assert by_id["paper"]["role"] == "manuscript"
    assert by_id["script"]["role"] == "supporting_text"
    assert not report["voiceover"]
    assert items == original
    synthetic = evaluate(items, Corrections(), {})
    assert "assumptions" not in synthetic
    assert synthetic["version"] == "intake-local-v1"
    assert {"ambiguous_role", "missing_unit", "missing_data_type", "missing_manuscript"} <= {
        issue["code"] for issue in synthetic["issues"]
    }


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("PAPER-Points.csv", "recorded_data"),
        ("a.Measured data.csv", "recorded_data"),
        ("measurements.csv", "recorded_data"),
        ("experimental.csv", "recorded_data"),
        ("raw.csv", "recorded_data"),
        ("interpolation.csv", "model_output"),
        ("a_SIMULATED.csv", "model_output"),
        ("theoretical.fit.csv", "model_output"),
        ("data.csv", None),
        ("metadata.csv", None),
        ("paper_interpolated.csv", None),
        ("raw_prediction.csv", None),
        ("directory_paper/unknown.csv", None),
    ],
)
def test_dataset_filename_tokens(path: str, expected: str | None) -> None:
    report = evaluate(
        [*real_sources(), dataset("csv", path, [])], Corrections(), {}, synthetic=False
    )
    assert report["files"][-1]["evidence_label"] == expected
    assert report["ready"] == (expected is not None)
    assert any(i["code"] == "missing_data_type" for i in report["issues"]) == (expected is None)


@pytest.mark.parametrize(
    "name", ["n", "count", "n_items", "num_items", "number_of_items", "X_COUNT"]
)
def test_count_patterns(name: str) -> None:
    report = evaluate(
        [*real_sources(), dataset("csv", "raw.csv", [name])], Corrections(), {}, synthetic=False
    )
    assert report["ready"]
    assert report["files"][-1]["columns"][name]["unit"] == "count"


def test_unknown_units_conflicts_and_nonnumeric_counts_remain_unresolved() -> None:
    data = dataset("csv", "raw.csv", ["speed", "item_count", "n", "count"])
    data["report"]["issues"].append(
        {"code": "unit_conflict", "column": "item_count", "confirmation_blocked": True}
    )
    data["report"]["columns"]["n"]["type"] = "VARCHAR"
    # No missing-unit parser issue means no unit assumption.
    data["report"]["issues"] = [p for p in data["report"]["issues"] if p["column"] != "count"]
    report = evaluate([*real_sources(), data], Corrections(), {}, synthetic=False)
    assert not report["ready"]
    assert not any(a["kind"] == "unit" for a in report["assumptions"])
    assert len(report["issues"]) == 4


def test_author_corrections_and_global_declaration_win() -> None:
    items = real_sources()
    items[1]["report"]["chunks"][0]["text"] += "\nAll model-output CSVs."
    items.extend(
        [
            dataset("data", "paper_points.csv", ["item_count"]),
            dataset("other", "paper_points.csv", []),
            source("script", "transcript.txt", {"kind": "text"}, "text/plain"),
        ]
    )
    corrections = Corrections(
        sources={
            "paper": SourceCorrection(role="supporting_text"),
            "script": SourceCorrection(role="background_references"),
            "data": SourceCorrection(evidence_label="illustration", units={"item_count": "1"}),
        }
    )
    original = corrections.model_dump()
    report = evaluate(items, corrections, {}, synthetic=False)
    assert report["assumptions"] == []
    assert report["files"][0]["role"] == "supporting_text"
    assert report["files"][0]["role_provenance"] == "user"
    assert report["files"][2]["evidence_label"] == "illustration"
    assert report["files"][2]["evidence_provenance"] == "user"
    assert report["files"][2]["columns"]["item_count"]["unit_source"] == "user"
    assert report["files"][3]["evidence_label"] == "model_output"
    assert report["files"][3]["evidence_provenance"] == "explicit_instructions"
    assert corrections.model_dump() == original


@pytest.mark.parametrize(
    "name", ["VOICEOVER.txt", "my_narration.md", "script.txt", "transcript.txt"]
)
def test_narration_text_roles(name: str) -> None:
    items = [*real_sources(), source("script", name, {"kind": "text"}, "text/plain")]
    report = evaluate(items, Corrections(), {}, synthetic=False)
    assert report["ready"]
    assert report["files"][-1]["role"] == "supporting_text"


@pytest.mark.parametrize("match", ["filename", "first_page", "none", "both", "second_page"])
def test_multiple_pdfs_require_unique_title_match(match: str) -> None:
    items = real_sources()
    title = "Magnetic Control of Tubular Catalytic Microbots"
    items[1]["report"]["chunks"][0]["text"] += f"\nPaper title: {title}"
    items.append(source("other", "Appendix.pdf", {"kind": "pdf"}, "application/pdf"))
    if match != "filename":
        items[0]["path"] = "unknown.pdf"
    if match in {"first_page", "both", "second_page"}:
        items[0]["report"]["chunks"] = [
            {"text": title, "anchor": {"page": 2 if match == "second_page" else 1}}
        ]
    if match == "both":
        items[-1]["report"]["chunks"] = [{"text": title, "anchor": {"page": 1}}]
    report = evaluate(items, Corrections(), {}, synthetic=False)
    selected = match in {"filename", "first_page"}
    assert (report["files"][0]["role"] == "manuscript") == selected
    assert any(i["code"] == "missing_manuscript" for i in report["issues"]) != selected
    assert report["files"][-1]["role"] is None


def test_existing_manuscript_prevents_another_manuscript_assumption() -> None:
    items = real_sources()
    items.append(source("other", "other.pdf", {"kind": "pdf"}, "application/pdf"))
    corrections = Corrections(sources={"other": SourceCorrection(role="manuscript")})
    report = evaluate(items, corrections, {}, synthetic=False)
    assert report["assumptions"] == []
    assert report["files"][0]["role"] is None
    assert report["files"][-1]["role"] == "manuscript"


@pytest.mark.parametrize("use_text", [False, True])
def test_explicit_short_paper_title_matches_filename_or_first_page(use_text: bool) -> None:
    items = real_sources()
    items[0]["path"] = "unknown.pdf" if use_text else "Microbot Control.pdf"
    items[0]["report"]["chunks"] = [{"text": "Microbot Control", "anchor": {"page": 1}}]
    items[1]["report"]["chunks"][0]["text"] += "\nPaper: Microbot Control"
    if not use_text:
        items[0]["report"]["chunks"] = []
    items.append(source("other", "Appendix.pdf", {"kind": "pdf"}, "application/pdf"))
    report = evaluate(items, Corrections(), {}, synthetic=False)
    assert report["files"][0]["role"] == "manuscript"
