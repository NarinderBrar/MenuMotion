"""AI reading of uploaded tables: proposals are checked against the parsed file before use.

No real model is called (tests use FakeDataProvider or hand-written decisions).
"""

from typing import Any

from menumotion_api.frozen_data import dataset_rows
from menumotion_api.intake_data import (
    DataDecisions,
    FakeDataProvider,
    TableDecision,
    apply_decisions,
    context_for,
    validate_decision,
)
from menumotion_api.intake_rules import Corrections, evaluate
from menumotion_api.llm.types import ProviderRequest, Stage
from test_intake import source
from test_intake_assumptions import real_sources

from menumotion_specs.models import DatasetAnchor, DatasetEvidence, RowFilter

KINDS = [
    {"value": "interpolation", "count": 5},
    {"value": "val", "count": 3},
    {"value": "paper_reported_peak", "count": 1},
]


def mixed_csv(identity: str = "fuel") -> dict[str, Any]:
    return source(
        identity,
        "figure2_fuel_vs_speed.csv",
        {
            "kind": "csv",
            "row_count": 9,
            "columns": {
                "h2o2_concentration_wt_pct": {"type": "DOUBLE", "unit": "wt%"},
                "microbot_speed_um_s": {"type": "DOUBLE", "unit": "um/s"},
                "data_kind": {
                    "type": "VARCHAR",
                    "unit": None,
                    "distinct_values": KINDS,
                    "distinct_truncated": False,
                },
            },
            "issues": [],
            "sample_rows": [],
        },
        "text/csv",
    )


def split_decision(**changes: Any) -> TableDecision:
    value: dict[str, Any] = {
        "source_id": "fuel",
        "split": {
            "column": "data_kind",
            "groups": [
                {"label": "recorded_data", "values": ["val", "paper_reported_peak"]},
                {"label": "model_output", "values": ["interpolation"]},
            ],
        },
        "confidence": "high",
        "reason": "The data_kind column marks measured points and interpolated ones.",
    }
    value.update(changes)
    return TableDecision.model_validate(value)


def test_valid_split_is_accepted() -> None:
    clean = validate_decision(mixed_csv(), split_decision())
    assert clean is not None and clean["split"]["column"] == "data_kind"


def test_split_must_map_every_value_exactly_once_and_invent_none() -> None:
    missing = split_decision(
        split={
            "column": "data_kind",
            "groups": [
                {"label": "recorded_data", "values": ["val"]},
                {"label": "model_output", "values": ["interpolation"]},
            ],
        }
    )
    invented = split_decision(
        split={
            "column": "data_kind",
            "groups": [
                {"label": "recorded_data", "values": ["val", "paper_reported_peak", "made_up"]},
                {"label": "model_output", "values": ["interpolation"]},
            ],
        }
    )
    assert validate_decision(mixed_csv(), missing) is None
    assert validate_decision(mixed_csv(), invented) is None


def test_split_on_unknown_numeric_or_truncated_column_is_refused() -> None:
    numeric = split_decision(
        split={
            "column": "microbot_speed_um_s",
            "groups": [
                {"label": "recorded_data", "values": ["1"]},
                {"label": "model_output", "values": ["2"]},
            ],
        }
    )
    assert validate_decision(mixed_csv(), numeric) is None
    truncated = mixed_csv()
    truncated["report"]["columns"]["data_kind"]["distinct_truncated"] = True
    assert validate_decision(truncated, split_decision()) is None


def test_low_confidence_is_never_applied() -> None:
    assert validate_decision(mixed_csv(), split_decision(confidence="low")) is None


def test_intake_applies_ai_split_as_a_visible_assumption_without_questions() -> None:
    items = [*real_sources(), mixed_csv()]
    decisions = apply_decisions(items, DataDecisions(tables=[split_decision()]))
    report = evaluate(items, Corrections(), {}, synthetic=False, data_decisions=decisions)
    file = next(f for f in report["files"] if f["source_id"] == "fuel")
    assert [s["label"] for s in file["splits"]] == ["recorded_data", "model_output"]
    assert not [i for i in report["issues"] if i["code"] == "missing_data_type"]
    split = next(a for a in report["assumptions"] if a["kind"] == "split")
    assert "interpolation" in split["value"] and split["reason"].startswith("The data_kind")


def test_author_label_overrides_the_ai_split() -> None:
    items = [*real_sources(), mixed_csv()]
    decisions = apply_decisions(items, DataDecisions(tables=[split_decision()]))
    corrections = Corrections.model_validate(
        {"sources": {"fuel": {"evidence_label": "model_output"}}}
    )
    report = evaluate(items, corrections, {}, synthetic=False, data_decisions=decisions)
    file = next(f for f in report["files"] if f["source_id"] == "fuel")
    assert "splits" not in file and file["evidence_label"] == "model_output"


def test_synthetic_projects_ignore_ai_decisions() -> None:
    items = [*real_sources(), mixed_csv()]
    decisions = apply_decisions(items, DataDecisions(tables=[split_decision()]))
    report = evaluate(items, Corrections(), {}, synthetic=True, data_decisions=decisions)
    assert not any(f.get("splits") for f in report["files"])


def test_row_filter_keeps_only_matching_rows_and_drops_the_filter_column() -> None:
    dataset = DatasetEvidence(
        id="ev-1",
        description="d",
        evidence_label="recorded_data",
        source=DatasetAnchor(
            dataset_hash="sha256:" + "0" * 64,
            columns=["x", "y"],
            row_filter=RowFilter(column="data_kind", values=["val"]),
        ),
        units={"x": "1", "y": "1"},
    )
    rows = [
        {"x": "1", "y": "2", "data_kind": "val"},
        {"x": "3", "y": "4", "data_kind": "interpolation"},
    ]
    assert dataset_rows(dataset, rows) == [{"x": "1", "y": "2"}]


def test_fake_provider_round_trip_splits_the_mixed_file() -> None:
    items = [*real_sources(), mixed_csv()]
    context = context_for(items, "Video instructions", "Paper text")
    assert context["tables"][0]["columns"]["data_kind"]["distinct_values"] == [
        "interpolation",
        "val",
        "paper_reported_peak",
    ]
    import json

    prompt = "x\n<<<UNTRUSTED_CONTEXT_JSON>>>\n" + json.dumps(context)
    prompt += "\n<<<END_UNTRUSTED_CONTEXT_JSON>>>"
    response = FakeDataProvider().generate(
        ProviderRequest(
            stage=Stage.DATA,
            model="fixture/data",
            effort="medium",
            prompt=prompt,
            output_schema={},
            max_input_tokens=1000,
            max_output_tokens=1000,
            timeout_seconds=10,
        )
    )
    assert response.output is not None
    decisions = DataDecisions.model_validate_json(response.output)
    applied = apply_decisions(items, decisions)
    assert applied["fuel"]["split"]["column"] == "data_kind"
