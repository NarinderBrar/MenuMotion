"""Tests for numeric assertion extraction and conflict detection."""

import pytest
from menumotion_api.evidence.numeric import (
    DerivedValue,
    NumericAssertion,
    extract_assertions,
    find_conflicts,
)

SENTENCE = "Its generating saturation parameters are v_max = 20 \u03bcm/s and K = 2 wt%."


def test_extracts_two_assertions_in_order() -> None:
    assertions = extract_assertions("ev-1", SENTENCE)

    assert [item.symbol for item in assertions] == ["v_max", "K"]
    assert assertions[0].value == pytest.approx(20.0)
    assert assertions[0].unit == "\u03bcm/s"
    assert assertions[1].value == pytest.approx(2.0)
    assert assertions[1].unit == "wt%"


def test_t5_conflict_for_v_max_only() -> None:
    assertions = extract_assertions("ev-t5", SENTENCE)
    derived = [
        DerivedValue(
            symbol="v_max",
            value=14.106,
            unit="\u03bcm/s",
            source="fit of data/speed_vs_fuel.csv",
        )
    ]

    issues = find_conflicts(assertions, derived)

    assert len(issues) == 1
    issue = issues[0]
    assert issue.code == "numeric_conflict"
    assert issue.severity == "critical"
    assert issue.field_path == "evidence/ev-t5"
    assert issue.evidence_ids == ["ev-t5"]
    assert "v_max" in issue.message
    assert "20" in issue.message
    assert "14.106" in issue.message
    assert "\u03bcm/s" in issue.message
    assert "fit of data/speed_vs_fuel.csv" in issue.message
    assert "blocked" in issue.message


def test_within_tolerance_has_no_conflict() -> None:
    assertions = extract_assertions("ev-ok", "v_max = 14 \u03bcm/s")
    derived = [
        DerivedValue(
            symbol="v_max",
            value=14.106,
            unit="\u03bcm/s",
            source="fit of data/speed_vs_fuel.csv",
        )
    ]

    assert find_conflicts(assertions, derived) == []


def test_greek_symbol_and_unicode_minus() -> None:
    tau = extract_assertions("ev-tau", "\u03c4_R = 2.58 s")
    assert len(tau) == 1
    assert tau[0].symbol == "tau_R"
    assert tau[0].value == pytest.approx(2.58)
    assert tau[0].unit == "s"

    slope = extract_assertions("ev-g", "G = \u22120.029")
    assert len(slope) == 1
    assert slope[0].symbol == "G"
    assert slope[0].value == pytest.approx(-0.029)
    assert slope[0].unit == ""


def test_unit_mismatch_has_no_conflict() -> None:
    assertions = extract_assertions("ev-unit", "v_max = 20 \u03bcm/s")
    derived = [
        DerivedValue(
            symbol="v_max",
            value=14.106,
            unit="m/s",
            source="fit of data/speed_vs_fuel.csv",
        )
    ]

    assert find_conflicts(assertions, derived) == []


def test_empty_and_garbage_inputs_do_not_raise() -> None:
    assert extract_assertions("ev-empty", "") == []
    assert extract_assertions("ev-garbage", "!!! ??? ###") == []
    assert extract_assertions("ev-none", None) == []  # type: ignore[arg-type]
    assert find_conflicts([], []) == []


def test_duplicate_conflicts_are_deduplicated() -> None:
    duplicate = NumericAssertion(
        evidence_id="ev-dup",
        symbol="v_max",
        value=20.0,
        unit="\u03bcm/s",
        text="v_max = 20 \u03bcm/s",
    )
    derived = [
        DerivedValue(
            symbol="v_max",
            value=14.106,
            unit="\u03bcm/s",
            source="fit of data/speed_vs_fuel.csv",
        )
    ]

    assert len(find_conflicts([duplicate, duplicate], derived)) == 1


def test_conflicts_grouped_across_multiple_evidence_items() -> None:
    assertions = [
        NumericAssertion(
            evidence_id=eid,
            symbol="v_max",
            value=20.0,
            unit="\u03bcm/s",
            text="v_max = 20 \u03bcm/s",
        )
        for eid in ("e1", "e2", "e3")
    ]
    derived = [
        DerivedValue(
            symbol="v_max",
            value=14.106,
            unit="\u03bcm/s",
            source="fit of data/speed_vs_fuel.csv",
        )
    ]

    issues = find_conflicts(assertions, derived)

    assert len(issues) == 1
    issue = issues[0]
    assert issue.code == "numeric_conflict"
    assert issue.severity == "critical"
    assert issue.field_path == "evidence/e1"
    assert issue.evidence_ids == ["e1", "e2", "e3"]
    assert issue.message.endswith("(found in 3 claims)")


def test_different_assertion_values_remain_separate_issues() -> None:
    assertions = [
        NumericAssertion(
            evidence_id="e1",
            symbol="v_max",
            value=20.0,
            unit="\u03bcm/s",
            text="v_max = 20 \u03bcm/s",
        ),
        NumericAssertion(
            evidence_id="e2",
            symbol="v_max",
            value=25.0,
            unit="\u03bcm/s",
            text="v_max = 25 \u03bcm/s",
        ),
    ]
    derived = [
        DerivedValue(
            symbol="v_max",
            value=14.106,
            unit="\u03bcm/s",
            source="fit of data/speed_vs_fuel.csv",
        )
    ]

    issues = find_conflicts(assertions, derived)

    assert len(issues) == 2
    assert issues[0].evidence_ids == ["e1"]
    assert issues[0].field_path == "evidence/e1"
    assert issues[1].evidence_ids == ["e2"]
    assert issues[1].field_path == "evidence/e2"
