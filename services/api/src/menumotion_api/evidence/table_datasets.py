"""Verified paper tables as datasets charts can bind.

Rows are rebuilt deterministically from the frozen manuscript parse report, so a table
dataset needs no stored CSV: its ``dataset_hash`` is the hash of its canonical CSV
bytes, and ``frozen_data.frozen_rows`` rebuilds and checks the same bytes on demand.
Only verified tables whose numeric columns all have units become datasets.
"""

import csv
import hashlib
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from menumotion_api.evidence.tables import ExtractedTable, TableVerification, verify_table
from menumotion_api.llm.types import content_hash
from menumotion_specs.models import DatasetAnchor, DatasetEvidence

MAX_TABLES = 40
UNCERTAINTY_SUFFIX = " uncertainty"


@dataclass(frozen=True)
class TableDataset:
    source_id: str
    verification: TableVerification
    dataset: DatasetEvidence
    rows: list[dict[str, str]]
    # Dataset column -> table column index; uncertainty columns are omitted.
    value_columns: dict[str, int]


def page_texts(source: Mapping[str, Any]) -> dict[int, str]:
    """The native PDF text layer per page, in offset order."""
    parts: dict[int, list[tuple[int, str]]] = {}
    for chunk in source["report"].get("chunks", []):
        anchor = chunk.get("anchor") or {}
        if anchor.get("layer") == "native_pdf_text" and isinstance(anchor.get("page"), int):
            parts.setdefault(anchor["page"], []).append(
                (int(anchor.get("offset", 0)), chunk["text"])
            )
    return {page: "".join(text for _, text in sorted(items)) for page, items in parts.items()}


def manuscript_tables(
    sources: Sequence[Mapping[str, Any]],
) -> list[tuple[str, TableVerification]]:
    """(source id, verification) for every extracted manuscript table, in report order."""
    results: list[tuple[str, TableVerification]] = []
    for source in sources:
        if source.get("role") != "manuscript":
            continue
        pages = page_texts(source)
        for index, raw in enumerate(source["report"].get("tables") or []):
            if len(results) >= MAX_TABLES:
                return results
            try:
                table = ExtractedTable(
                    id=f"table-p{raw['page']}-{index + 1}",
                    page=raw["page"],
                    caption=raw.get("caption", ""),
                    headers=raw.get("headers", []),
                    rows=raw.get("rows", []),
                    footnotes=raw.get("footnotes", []),
                )
            except (KeyError, TypeError, ValueError):
                continue
            results.append(
                (str(source["source_id"]), verify_table(table, pages.get(table.page, "")))
            )
    return results


def _names(headers: Sequence[str]) -> list[str]:
    names: list[str] = []
    for index, header in enumerate(headers):
        base = header.strip() or f"Column {index + 1}"
        name, copy = base, 2
        while name in names:
            name, copy = f"{base} ({copy})", copy + 1
        names.append(name)
    return names


def _number(value: float) -> str:
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)


def csv_bytes(columns: Sequence[str], rows: Sequence[Mapping[str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def table_dataset(source_id: str, verification: TableVerification) -> TableDataset | None:
    """A dataset for one verified table, or None when it cannot be used exactly."""
    if not verification.verified or not verification.cells:
        return None
    width = len(verification.column_headers)
    cells = {(cell.row, cell.column): cell for cell in verification.cells}
    body = sorted({cell.row for cell in verification.cells})
    numeric = [
        any(cells[(r, c)].value is not None for r in body if (r, c) in cells) for c in range(width)
    ]
    percent = [
        all(
            cells[(r, c)].unit == "%"
            for r in body
            if (r, c) in cells and cells[(r, c)].value is not None
        )
        for c in range(width)
    ]
    units: list[str] = []
    for column in range(width):
        if not numeric[column]:
            units.append("1")
        elif verification.column_units[column]:
            units.append(str(verification.column_units[column]))
        elif percent[column]:
            units.append("%")
        else:
            return None  # A number without a unit cannot be plotted honestly.
    names = _names(verification.column_headers)
    with_uncertainty = [
        numeric[c] and any(cells[(r, c)].uncertainty is not None for r in body if (r, c) in cells)
        for c in range(width)
    ]
    columns: list[str] = []
    dataset_units: dict[str, str] = {}
    value_columns: dict[str, int] = {}
    for column, name in enumerate(names):
        columns.append(name)
        dataset_units[name] = units[column]
        value_columns[name] = column
        if with_uncertainty[column]:
            columns.append(name + UNCERTAINTY_SUFFIX)
            dataset_units[name + UNCERTAINTY_SUFFIX] = units[column]
    rows: list[dict[str, str]] = []
    for r in body:
        row: dict[str, str] = {}
        for column, name in enumerate(names):
            cell = cells.get((r, column))
            if cell is None:
                row[name] = ""
            elif numeric[column] and cell.value is not None:
                row[name] = _number(cell.value)
            elif numeric[column]:
                row[name] = ""  # A dash or note in a numeric column stays visibly missing.
            else:
                row[name] = cell.text.strip()
            if with_uncertainty[column]:
                uncertainty = cell.uncertainty if cell is not None else None
                row[name + UNCERTAINTY_SUFFIX] = "" if uncertainty is None else _number(uncertainty)
        rows.append(row)
    digest = "sha256:" + hashlib.sha256(csv_bytes(columns, rows)).hexdigest()
    identity = "tb-" + content_hash({"table": digest, "units": dataset_units})[7:31]
    dataset = DatasetEvidence(
        id=identity,
        description=(
            f"Table on page {verification.page} of the manuscript; {len(rows)} rows, "
            "every number checked against the page text."
        ),
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash=digest, columns=columns),
        units=dataset_units,
    )
    return TableDataset(source_id, verification, dataset, rows, value_columns)


def table_datasets(sources: Sequence[Mapping[str, Any]]) -> list[TableDataset]:
    found: list[TableDataset] = []
    for source_id, verification in manuscript_tables(sources):
        result = table_dataset(source_id, verification)
        if result is not None:
            found.append(result)
    return found
