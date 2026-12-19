"""Build results from frozen, unit-confirmed CSV evidence without scientific dependencies."""

import math
from typing import Any

from menumotion_api.results.npz import BUILDER_VERSION, MAX_COLUMNS, MAX_ROWS, Array, write_result
from menumotion_specs.models import DatasetEvidence


def build_result(dataset: DatasetEvidence, rows: list[dict[str, str]]) -> bytes:
    names = dataset.source.columns
    if not 1 <= len(names) <= MAX_COLUMNS or len(set(names)) != len(names):
        raise ValueError("Expected 1–64 distinct columns")
    if len(rows) > MAX_ROWS:
        raise ValueError("Result exceeds 50000 rows")
    if any(set(row) != set(names) for row in rows):
        raise ValueError("CSV columns differ or rows are ragged")
    columns: dict[str, Array] = {}
    details: dict[str, Any] = {}
    for name in names:
        values = [row[name] for row in rows]
        numbers = []
        numeric = True
        for value in values:
            if not isinstance(value, str):
                raise ValueError("CSV cells must be strings")
            try:
                number = float(value)
            except ValueError:
                numeric = False
                continue
            if not math.isfinite(number):
                raise ValueError("NaN and infinity are forbidden")
            numbers.append(number)
        kind = "number" if numeric else "text"
        columns[name] = numbers if numeric else values
        details[name] = {"unit": dataset.units[name], "kind": kind}
    return write_result(
        {
            "format": "menumotion-result-npz",
            "format_version": 1,
            "dataset_hash": dataset.source.dataset_hash,
            # Carried so every rendered frame can show the evidence label (§7).
            "evidence_label": dataset.evidence_label,
            "columns": details,
            "row_count": len(rows),
            "model_version": None,
            "parameters": {},
            "seed": None,
            "builder_version": BUILDER_VERSION,
            "reference_checks": [],
        },
        columns,
    )
