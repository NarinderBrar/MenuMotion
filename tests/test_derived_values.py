"""Tests for derived saturating curve values."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import pytest
from menumotion_api.evidence.derived import fit_saturating, saturating_values


def test_fit_saturating_exact_data() -> None:
    x = [0.0, 0.5, 1.0, 2.0, 5.0, 10.0]
    y = [14.0 * xi / (2.0 + xi) for xi in x]

    v_max, k = fit_saturating(x, y)
    assert math.isclose(v_max, 14.0, abs_tol=1e-6)
    assert math.isclose(k, 2.0, abs_tol=1e-6)


def test_fit_saturating_janus_fixture_csv() -> None:
    csv_path = (
        Path(__file__).resolve().parents[1]
        / "evals"
        / "fixtures"
        / "janus-feedback"
        / "package"
        / "data"
        / "speed_vs_fuel.csv"
    )
    with csv_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    derived = saturating_values(
        rows,
        "h2o2_wt_pct",
        "speed_um_per_s",
        unit_v_max="um/s",
        unit_k="wt%",
        source="speed_vs_fuel.csv",
    )

    assert len(derived) == 2
    v_max_derived, k_derived = derived

    assert v_max_derived.symbol == "v_max"
    assert v_max_derived.unit == "um/s"
    assert v_max_derived.source == "speed_vs_fuel.csv"
    assert v_max_derived.relative_tolerance == 0.10
    assert math.isclose(v_max_derived.value, 14.106, abs_tol=0.01)

    assert k_derived.symbol == "K"
    assert k_derived.unit == "wt%"
    assert k_derived.source == "speed_vs_fuel.csv"
    assert k_derived.relative_tolerance == 0.10
    assert math.isclose(k_derived.value, 2.013, abs_tol=0.01)


def test_saturating_values_model_output_and_skips_empty() -> None:
    rows = [
        {"x": "0.0", "y": "0.0"},
        {"x": "", "y": "1.0"},
        {"x": "0.5", "y": ""},
        {"x": "   ", "y": "   "},
        {"x": "1.0", "y": "4.6666667"},
        {"x": "2.0", "y": "7.0"},
        {"x": "5.0", "y": "10.0"},
        {"x": "10.0", "y": "11.6666667"},
    ]
    derived = saturating_values(
        rows,
        "x",
        "y",
        unit_v_max="um/s",
        unit_k="mM",
        source="experiment_data.csv",
        relative_tolerance=0.05,
    )
    assert len(derived) == 2
    v_max_item, k_item = derived

    assert v_max_item.symbol == "v_max"
    assert v_max_item.unit == "um/s"
    assert v_max_item.source == "experiment_data.csv"
    assert v_max_item.relative_tolerance == 0.05
    assert math.isclose(v_max_item.value, 14.0, abs_tol=1e-3)

    assert k_item.symbol == "K"
    assert k_item.unit == "mM"
    assert k_item.source == "experiment_data.csv"
    assert k_item.relative_tolerance == 0.05
    assert math.isclose(k_item.value, 2.0, abs_tol=1e-3)


def test_errors_fewer_than_3_points() -> None:
    with pytest.raises(ValueError):
        fit_saturating([0.0, 1.0], [0.0, 5.0])


def test_errors_all_x_zero() -> None:
    with pytest.raises(ValueError):
        fit_saturating([0.0, 0.0, 0.0], [1.0, 2.0, 3.0])


def test_errors_nan_value() -> None:
    with pytest.raises(ValueError):
        fit_saturating([0.0, float("nan"), 2.0], [0.0, 1.0, 2.0])

    with pytest.raises(ValueError):
        fit_saturating([0.0, 1.0, 2.0], [0.0, float("nan"), 2.0])

    with pytest.raises(ValueError):
        saturating_values(
            [
                {"x": "0.0", "y": "0.0"},
                {"x": "nan", "y": "1.0"},
                {"x": "2.0", "y": "2.0"},
            ],
            "x",
            "y",
            unit_v_max="um/s",
            unit_k="wt%",
            source="test",
        )
