"""Pure verification of tables extracted from paper PDFs."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from menumotion_specs.models import Issue

_BASE = r"(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)"
_SIGN = r"[+\-]"
_SCI = r"(?:[eE][+\-]?\d+)"
_X10 = r"(?:\s*[×x]\s*10\s*\^?\s*[+\-]?\s*\d+)"
_NUMBER = rf"{_SIGN}?{_BASE}(?:{_SCI}|{_X10})?"
_PLAIN_RE = re.compile(_NUMBER)
_UNCERTAINTY_RE = re.compile(rf"(?P<value>{_NUMBER})\s*(?:±|\+/-)\s*(?P<uncertainty>{_NUMBER})")
_PARENS_RE = re.compile(rf"(?P<value>{_NUMBER})\s*\(\s*(?P<uncertainty>{_NUMBER})\s*\)")
_X10_SUB_RE = re.compile(r"[×x]\s*10\s*\^?\s*([+\-]?)\s*(\d+)")
_BRACKET_RE = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]")
_MARKS = frozenset("*†‡§")
_LETTERS = frozenset("abcdef")
_EXTRA_SPACES = ("\u2009", "\u00a0", "\u202f", "\u2002", "\u2003")


def _normalize(text: str) -> str:
    normalized = text.replace("\u2212", "-").replace("\u2013", "-")
    normalized = normalized.replace("\u00b5", "\u03bc")
    for space in _EXTRA_SPACES:
        normalized = normalized.replace(space, " ")
    return re.sub(r"\s+", " ", normalized).strip()


@dataclass(frozen=True)
class _ParsedParts:
    number: str | None
    uncertainty: str | None
    marks: list[str]
    is_percent: bool


def _parse_parts(text: str) -> _ParsedParts:
    remaining = _normalize(text)
    marks: list[str] = []
    is_percent = False
    letter_seen = False

    while remaining:
        last = remaining[-1]
        if last in _MARKS:
            marks.append(last)
            remaining = remaining[:-1].rstrip()
            continue
        if last == "%":
            is_percent = True
            remaining = remaining[:-1].rstrip()
            continue
        if last in _LETTERS and not letter_seen and len(remaining) >= 2 and remaining[-2].isdigit():
            marks.append(last)
            letter_seen = True
            remaining = remaining[:-1].rstrip()
            continue
        break

    marks.reverse()
    match = _UNCERTAINTY_RE.fullmatch(remaining)
    if match is None:
        match = _PARENS_RE.fullmatch(remaining)
    if match is not None:
        return _ParsedParts(
            number=match.group("value"),
            uncertainty=match.group("uncertainty"),
            marks=marks,
            is_percent=is_percent,
        )
    if _PLAIN_RE.fullmatch(remaining) is None:
        return _ParsedParts(None, None, marks, is_percent)
    return _ParsedParts(remaining, None, marks, is_percent)


def _to_float(token: str) -> float:
    compact = token.replace(" ", "").replace(",", "")
    compact = _X10_SUB_RE.sub(lambda match: f"e{match.group(1)}{match.group(2)}", compact)
    return float(compact)


def parse_cell(text: str) -> tuple[float | None, float | None, list[str], bool]:
    """(value, uncertainty, footnote_marks, is_percent)."""
    parts = _parse_parts(text)
    value = _to_float(parts.number) if parts.number is not None else None
    uncertainty = _to_float(parts.uncertainty) if parts.uncertainty is not None else None
    return value, uncertainty, parts.marks, parts.is_percent


def _occurs(needle: str, page: str) -> bool:
    """Whole-token match: "1.2" must not be found inside "11.25" or "1.23"."""
    if not needle:
        return False
    pattern = r"(?<![\d.,])" + re.escape(needle) + r"(?![\d]|[.,]\d)"
    return re.search(pattern, page) is not None


def _found_in_page(text: str, page_text: str, value: float | None) -> bool:
    cell = _normalize(text)
    page = _normalize(page_text)
    if _occurs(cell, page):
        return True
    if value is None:
        return False
    number = _parse_parts(text).number
    if number is None:
        return False
    candidates = dict.fromkeys((_normalize(number), _normalize(number).replace(",", "")))
    return any(_occurs(candidate, page) for candidate in candidates)


def _join_headers(cells: list[str]) -> str:
    parts: list[str] = []
    for cell in cells:
        cleaned = _normalize(cell)
        if not cleaned or (parts and parts[-1] == cleaned):
            continue
        parts.append(cleaned)
    return " / ".join(parts)


def _unit_from_header(header: str) -> str | None:
    unit: str | None = None
    for match in _BRACKET_RE.finditer(header):
        unit = match.group(1) if match.group(1) is not None else match.group(2)
    if unit is None:
        return None
    return _normalize(unit) or None


class ExtractedTable(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=128)
    page: int = Field(ge=1)
    caption: str = ""
    headers: list[list[str]]
    rows: list[list[str]]
    footnotes: list[str] = Field(default_factory=list)


class VerifiedCell(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    row: int
    column: int
    header: str
    text: str
    value: float | None
    uncertainty: float | None
    unit: str | None
    footnote_marks: list[str]
    found_in_page: bool


class TableVerification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    table_id: str
    page: int
    verified: bool
    column_headers: list[str]
    column_units: list[str | None]
    cells: list[VerifiedCell]
    issues: list[Issue]


def _result(
    table: ExtractedTable,
    issues: list[Issue],
    headers: list[str],
    units: list[str | None],
    cells: list[VerifiedCell],
) -> TableVerification:
    errors = any(issue.severity in {"error", "critical"} for issue in issues)
    numeric_found = all(cell.found_in_page for cell in cells if cell.value is not None)
    return TableVerification(
        table_id=table.id,
        page=table.page,
        verified=not errors and numeric_found,
        column_headers=headers,
        column_units=units,
        cells=cells,
        issues=issues,
    )


def verify_table(table: ExtractedTable, page_text: str) -> TableVerification:
    """Check every extracted cell against the page text and report issues."""
    base = f"tables/{table.id}"
    issues: list[Issue] = []
    column_count = max((len(row) for row in (*table.headers, *table.rows)), default=0)

    if not table.rows or column_count == 0:
        issues.append(
            Issue(
                code="table_empty",
                severity="error",
                message=f"Table {table.id!r} has no body rows or no columns.",
                field_path=base,
            )
        )
        return _result(table, issues, [], [], [])

    bad_rows: list[str] = []
    for index, header in enumerate(table.headers):
        if len(header) != column_count:
            bad_rows.append(f"h{index}")
    for index, row in enumerate(table.rows):
        if len(row) != column_count:
            bad_rows.append(f"r{index}")
    if bad_rows:
        issues.append(
            Issue(
                code="table_misaligned",
                severity="error",
                message=(
                    f"Rows do not match the {column_count}-column width: {', '.join(bad_rows)}."
                ),
                field_path=base,
            )
        )

    headers = [
        _join_headers([row[column] for row in table.headers if column < len(row)])
        for column in range(column_count)
    ]
    units = [_unit_from_header(header) for header in headers]

    cells: list[VerifiedCell] = []
    numeric_columns: list[bool] = [False] * column_count
    percent_columns: list[bool] = [False] * column_count
    for row_index, row in enumerate(table.rows):
        for column in range(min(len(row), column_count)):
            text = row[column]
            value, uncertainty, marks, is_percent = parse_cell(text)
            found = _found_in_page(text, page_text, value)
            cell = VerifiedCell(
                row=row_index,
                column=column,
                header=headers[column],
                text=text,
                value=value,
                uncertainty=uncertainty,
                unit="%" if is_percent else units[column],
                footnote_marks=marks,
                found_in_page=found,
            )
            cells.append(cell)
            if value is not None:
                numeric_columns[column] = True
            if is_percent:
                percent_columns[column] = True

            path = f"{base}/r{row_index}/c{column}"
            if marks and not table.footnotes:
                issues.append(
                    Issue(
                        code="table_footnote_missing",
                        severity="warning",
                        message=(
                            f"Cell {text!r} has footnote mark(s) "
                            f"{', '.join(marks)} but no footnotes are defined."
                        ),
                        field_path=path,
                    )
                )
            if value is not None and not found:
                issues.append(
                    Issue(
                        code="table_cell_unverified",
                        severity="warning",
                        message=f"Cell {text!r} was not found on page {table.page}.",
                        field_path=path,
                    )
                )

    for column, has_numeric in enumerate(numeric_columns):
        if has_numeric and units[column] is None and not percent_columns[column]:
            issues.append(
                Issue(
                    code="table_unit_missing",
                    severity="warning",
                    message=(
                        f"Column {headers[column] or column + 1} has numeric values but no unit."
                    ),
                    field_path=base,
                )
            )

    return _result(table, issues, headers, units, cells)


def column_values(verification: TableVerification, column: int) -> list[float | None]:
    """Parsed body values for one column, in row order."""
    return [cell.value for cell in verification.cells if cell.column == column]


def compare_series(
    verification: TableVerification, column: int, values: list[float], *, rel_tol: float = 1e-6
) -> list[Issue]:
    """Issues when a chart series differs from the verified table column."""
    base = f"tables/{verification.table_id}"
    if not verification.verified:
        return [
            Issue(
                code="table_unverified",
                severity="error",
                message=f"Table {verification.table_id!r} is not verified.",
                field_path=base,
            )
        ]

    actual = column_values(verification, column)
    if len(actual) != len(values):
        return [
            Issue(
                code="table_series_length",
                severity="error",
                message=(
                    f"Chart series has {len(values)} values but column {column} has {len(actual)}."
                ),
                field_path=base,
            )
        ]

    issues: list[Issue] = []
    for row, (expected, value) in enumerate(zip(actual, values, strict=True)):
        if expected is not None and math.isclose(expected, value, rel_tol=rel_tol, abs_tol=1e-12):
            continue
        issues.append(
            Issue(
                code="table_series_mismatch",
                severity="error",
                message=(
                    f"Chart series value at r{row} ({value:g}) differs from "
                    f"verified table value {expected!r}."
                ),
                field_path=f"{base}/r{row}/c{column}",
            )
        )
    return issues
