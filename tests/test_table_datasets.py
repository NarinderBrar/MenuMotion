"""Verified paper tables become chart datasets; charts drawn from them match the cells."""

from typing import Any

import pytest
from menumotion_api.evidence.rules import Proposal, build
from menumotion_api.evidence.table_datasets import table_datasets
from menumotion_api.frozen_data import frozen_rows
from menumotion_api.planner.instructions import omitted_elements
from menumotion_api.planner.source_review import table_chart_issues

from menumotion_specs.models import (
    EvidencePack,
    Narration,
    SceneSpec,
    Visual,
)

PAGE = (
    "Table 2. Accuracy by method. Method Speed (μm/s) Accuracy (%) "
    "Ours 12.3 ± 0.4 91.5 Baseline 9.8 ± 0.6 87.25"
)


def manuscript(tables: list[dict[str, Any]], page_text: str = PAGE) -> dict[str, Any]:
    return {
        "source_id": "00000000-0000-4000-8000-000000000001",
        "role": "manuscript",
        "path": "paper.pdf",
        "sha256": "sha256:" + "1" * 64,
        "report": {
            "chunks": [
                {"text": page_text, "anchor": {"page": 3, "offset": 0, "layer": "native_pdf_text"}}
            ],
            "tables": tables,
        },
    }


def accuracy_table(**override: Any) -> dict[str, Any]:
    return {
        "page": 3,
        "caption": "Table 2. Accuracy by method.",
        "headers": [["Method", "Speed (μm/s)", "Accuracy (%)"]],
        "rows": [["Ours", "12.3 ± 0.4", "91.5"], ["Baseline", "9.8 ± 0.6", "87.25"]],
        "footnotes": [],
        **override,
    }


def test_verified_table_becomes_a_dataset_with_units_and_uncertainty() -> None:
    [table] = table_datasets([manuscript([accuracy_table()])])
    dataset = table.dataset
    assert dataset.id.startswith("tb-")
    assert dataset.evidence_label == "recorded_data"
    assert dataset.source.columns == [
        "Method",
        "Speed (μm/s)",
        "Speed (μm/s) uncertainty",
        "Accuracy (%)",
    ]
    assert dataset.units == {
        "Method": "1",
        "Speed (μm/s)": "μm/s",
        "Speed (μm/s) uncertainty": "μm/s",
        "Accuracy (%)": "%",
    }
    assert table.rows == [
        {
            "Method": "Ours",
            "Speed (μm/s)": "12.3",
            "Speed (μm/s) uncertainty": "0.4",
            "Accuracy (%)": "91.5",
        },
        {
            "Method": "Baseline",
            "Speed (μm/s)": "9.8",
            "Speed (μm/s) uncertainty": "0.6",
            "Accuracy (%)": "87.25",
        },
    ]
    # Deterministic: the same report always yields the same dataset identity and hash.
    assert table_datasets([manuscript([accuracy_table()])])[0].dataset == dataset


@pytest.mark.parametrize(
    "override,page",
    [
        ({"rows": [["Ours", "12.3 ± 0.4", "91.5"], ["Baseline", "9.8 ± 0.6", "88.0"]]}, PAGE),
        ({"headers": [["Method", "Speed", "Accuracy (%)"]]}, PAGE),
        ({"rows": [["Ours", "12.3 ± 0.4"], ["Baseline", "9.8 ± 0.6", "87.25"]]}, PAGE),
    ],
    ids=["number-not-on-page", "numeric-column-without-unit", "misaligned"],
)
def test_unverifiable_tables_are_not_datasets(override: dict[str, Any], page: str) -> None:
    assert table_datasets([manuscript([accuracy_table(**override)], page)]) == []


def test_evidence_build_adds_table_datasets_for_real_papers_only() -> None:
    sources = [manuscript([accuracy_table()])]
    real = build(sources, Proposal(), synthetic=False)
    fixture = build(sources, Proposal(), synthetic=True)
    real_ids = [item["id"] for item in real["pack"]["items"] if item["kind"] == "dataset"]
    fixture_ids = [item["id"] for item in fixture["pack"]["items"] if item["kind"] == "dataset"]
    assert real_ids == [table_datasets(sources)[0].dataset.id]
    assert fixture_ids == []


def test_frozen_rows_rebuilds_table_rows_without_a_stored_csv() -> None:
    sources = [manuscript([accuracy_table()])]
    [table] = table_datasets(sources)
    inputs = {"pack": EvidencePack(items=[table.dataset]), "sources": sources}
    rows_for = frozen_rows(None, None, None, inputs)  # type: ignore[arg-type]
    assert rows_for(table.dataset.id) == table.rows


def chart(dataset_id: str, y: str, **extra: Any) -> SceneSpec:
    return SceneSpec(
        id="s1",
        title="Speed",
        evidence_label="recorded_data",
        narration=Narration(source="voiceover", start=0, end=2, text="Speed by method."),
        sources=[],
        visual=Visual(
            adapter="matplotlib",
            template="line_chart@1",
            params={"dataset_id": dataset_id, "x": "Method", "y": y, **extra},
        ),
    )


def test_table_chart_matches_verified_cells() -> None:
    [table] = table_datasets([manuscript([accuracy_table()])])
    rows = table.rows
    assert (
        table_chart_issues([chart(table.dataset.id, "Speed (μm/s)")], [table], lambda _: rows) == []
    )


def test_table_chart_that_differs_from_the_cells_is_an_error() -> None:
    [table] = table_datasets([manuscript([accuracy_table()])])
    tampered = [dict(row) for row in table.rows]
    tampered[1]["Accuracy (%)"] = "88.0"
    issues = table_chart_issues(
        [chart(table.dataset.id, "Accuracy (%)")], [table], lambda _: tampered
    )
    assert [(i.code, i.severity, i.field_path) for i in issues] == [
        ("table_series_mismatch", "error", "scenes/s1/visual/params/y")
    ]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Skip the limitations and impact.", ("limitations", "impact")),
        ("Please do not cover related work or future work.", ("novelty", "impact")),
        ("No limitations section.", ("limitations",)),
        ("Leave out the background, focus on findings.", ("context",)),
        ("Show the experiments; omit error analysis.", ("validation",)),
        ("Don't show results without uncertainty.", ()),
        ("Do not mention the methods in detail but show results.", ()),
        ("Keep it under 3 minutes, no more than 5 scenes.", ()),
        ("Explain the limitations clearly.", ()),
    ],
)
def test_author_omissions_are_read_strictly(text: str, expected: tuple[str, ...]) -> None:
    assert omitted_elements(text) == expected
