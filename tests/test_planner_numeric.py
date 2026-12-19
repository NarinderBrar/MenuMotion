"""Numeric planning checks use synthetic evidence and in-memory CSV rows only."""

from unittest.mock import Mock

import pytest
from menumotion_api.planner import numeric_check

from menumotion_specs.models import EvidencePack

HASH = "sha256:" + "a" * 64


def pack(value: int = 20, unit: str = "µm/s", count: int = 1) -> EvidencePack:
    return EvidencePack.model_validate(
        {
            "items": [
                {
                    "kind": "claim",
                    "id": "claim",
                    "statement": f"v_max = {value} μm/s; K = 2 wt%",
                    "evidence_label": "model_output",
                    "source": {"artifact_hash": HASH, "page": 1, "quote": "Synthetic assertion"},
                },
                *[
                    {
                        "kind": "dataset",
                        "id": f"data{i}",
                        "description": "Synthetic speed",
                        "evidence_label": "model_output",
                        "source": {"dataset_hash": HASH, "columns": ["x", "y"]},
                        "units": {"x": "wt%", "y": unit},
                    }
                    for i in range(count)
                ],
            ]
        }
    )


def rows() -> list[dict[str, str]]:
    return [{"x": str(x), "y": str(14.1 * x / (2 + x))} for x in (0.5, 1, 2, 4, 8, 16)]


@pytest.mark.parametrize("value,expected", [(20, 1), (14, 0)])
def test_saturating_conflict(value: int, expected: int) -> None:
    issues = numeric_check.numeric_issues(pack(value), lambda _: rows())
    assert len(issues) == expected
    if issues:
        assert issues[0].severity == "critical"
        assert issues[0].code == "numeric_conflict"
        assert "v_max = 20 μm/s" in issues[0].message
        assert "v_max = 14.1" in issues[0].message


def test_unit_mismatch_does_not_read_rows() -> None:
    reader = Mock(side_effect=AssertionError("Unexpected read"))
    assert numeric_check.numeric_issues(pack(unit="m/s"), reader) == []
    reader.assert_not_called()


def test_no_assertions_does_not_fit() -> None:
    evidence = pack()
    evidence.items = [item for item in evidence.items if item.kind != "claim"]
    reader = Mock(side_effect=AssertionError("Unexpected read"))
    assert numeric_check.numeric_issues(evidence, reader) == []


def test_dataset_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = Mock(return_value=[])
    monkeypatch.setattr(numeric_check, "PROVIDERS", (provider,))
    reader = Mock(return_value=rows())
    numeric_check.numeric_issues(pack(count=20), reader)
    assert reader.call_count == provider.call_count == numeric_check.MAX_DATASETS


def test_pair_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    evidence = pack()
    dataset = evidence.items[1]
    assert dataset.kind == "dataset"
    dataset.source.columns = [f"x{i}" for i in range(10)] + [f"y{i}" for i in range(10)]
    dataset.units = {
        name: "wt%" if name.startswith("x") else "μm/s" for name in dataset.source.columns
    }
    provider = Mock(return_value=[])
    monkeypatch.setattr(numeric_check, "PROVIDERS", (provider,))
    numeric_check.numeric_issues(evidence, lambda _: rows())
    assert provider.call_count == numeric_check.MAX_COLUMN_PAIRS
