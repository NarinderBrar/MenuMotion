"""Cell-by-cell checks for extracted paper tables."""

from __future__ import annotations

import pytest
from menumotion_api.evidence.tables import (
    ExtractedTable,
    column_values,
    compare_series,
    parse_cell,
    verify_table,
)


@pytest.mark.parametrize(
    ("text", "value", "uncertainty", "marks", "is_percent"),
    [
        ("12", 12.0, None, [], False),
        ("-0.5", -0.5, None, [], False),
        ("−0.5", -0.5, None, [], False),
        ("–0.5", -0.5, None, [], False),
        (".5", 0.5, None, [], False),
        ("1,234.5", 1234.5, None, [], False),
        ("1.2e-3", 0.0012, None, [], False),
        ("1.2E3", 1200.0, None, [], False),
        ("1.2×10^-3", 0.0012, None, [], False),
        ("1.2 × 10−3", 0.0012, None, [], False),
        ("1.2x10^3", 1200.0, None, [], False),
        ("1.2×103", 1200.0, None, [], False),
        ("12%", 12.0, None, [], True),
        ("12.3 ± 0.4", 12.3, 0.4, [], False),
        ("12.3 +/- 0.4", 12.3, 0.4, [], False),
        ("12.3 (0.4)", 12.3, 0.4, [], False),
        ("12.3a", 12.3, None, ["a"], False),
        ("12.3*†", 12.3, None, ["*", "†"], False),
        ("12.3 (0.4)§", 12.3, 0.4, ["§"], False),
        ("12%*", 12.0, None, ["*"], True),
        ("words", None, None, [], False),
        ("—", None, None, [], False),
        ("n/a", None, None, [], False),
        ("", None, None, [], False),
    ],
)
def test_parse_cell(
    text: str,
    value: float | None,
    uncertainty: float | None,
    marks: list[str],
    is_percent: bool,
) -> None:
    parsed_value, parsed_uncertainty, parsed_marks, parsed_percent = parse_cell(text)
    if value is None:
        assert parsed_value is None
    else:
        assert parsed_value == pytest.approx(value)
    if uncertainty is None:
        assert parsed_uncertainty is None
    else:
        assert parsed_uncertainty == pytest.approx(uncertainty)
    assert parsed_marks == marks
    assert parsed_percent is is_percent


def test_clean_table_with_two_header_rows_verifies() -> None:
    table = ExtractedTable(
        id="t1",
        page=3,
        caption=" speeds ",
        headers=[["Time (s)", "Speed (μm/s)"], ["Time (s)", "Speed (μm/s)"]],
        rows=[["0", "1.5"], ["1", "2.5"]],
    )
    page_text = "Table 1. Time (s) Speed (μm/s) 0 1.5 1 2.5"

    verification = verify_table(table, page_text)

    assert verification.verified is True
    assert verification.issues == []
    assert verification.column_headers == ["Time (s)", "Speed (μm/s)"]
    assert verification.column_units == ["s", "μm/s"]
    assert [cell.value for cell in verification.cells] == [0.0, 1.5, 1.0, 2.5]
    assert all(cell.found_in_page for cell in verification.cells)


def test_misaligned_row_is_reported() -> None:
    table = ExtractedTable(
        id="t2",
        page=1,
        headers=[["A (s)", "B (s)"]],
        rows=[["1", "2"], ["3"]],
    )

    verification = verify_table(table, "A (s) B (s) 1 2 3")

    assert verification.verified is False
    issue = next(i for i in verification.issues if i.code == "table_misaligned")
    assert issue.severity == "error"
    assert "r1" in issue.message
    assert issue.field_path == "tables/t2"


def test_cell_missing_from_page_text_is_reported() -> None:
    table = ExtractedTable(
        id="t3",
        page=2,
        headers=[["Value (s)"]],
        rows=[["12.3"]],
    )

    verification = verify_table(table, "Table shows only 9.9 on this page.")

    assert verification.verified is False
    assert verification.cells[0].found_in_page is False
    issue = next(i for i in verification.issues if i.code == "table_cell_unverified")
    assert issue.severity == "warning"
    assert issue.field_path == "tables/t3/r0/c0"


def test_numeric_column_without_unit_warns() -> None:
    table = ExtractedTable(
        id="t4",
        page=1,
        headers=[["Count"]],
        rows=[["7"]],
    )

    verification = verify_table(table, "Count 7")

    assert verification.verified is True
    issue = next(i for i in verification.issues if i.code == "table_unit_missing")
    assert issue.severity == "warning"
    assert verification.column_units == [None]


def test_footnote_marks_without_footnotes_warn() -> None:
    table = ExtractedTable(
        id="t5",
        page=1,
        headers=[["Count (s)"]],
        rows=[["12.3a"]],
    )

    verification = verify_table(table, "Table: Count (s) 12.3")

    cell = verification.cells[0]
    assert cell.value == pytest.approx(12.3)
    assert cell.footnote_marks == ["a"]
    assert cell.found_in_page is True
    assert verification.verified is True
    issue = next(i for i in verification.issues if i.code == "table_footnote_missing")
    assert issue.severity == "warning"
    assert issue.field_path == "tables/t5/r0/c0"


def test_micro_variants_are_equivalent() -> None:
    table = ExtractedTable(
        id="t6",
        page=1,
        headers=[["Speed (µm/s)"]],
        rows=[["1.5"], ["µm/s"]],
    )

    verification = verify_table(table, "Speed (μm/s) 1.5 μm/s")

    assert verification.column_headers == ["Speed (μm/s)"]
    assert verification.column_units == ["μm/s"]
    assert verification.cells[1].found_in_page is True
    assert verification.verified is True


def test_percent_cell_uses_percent_unit() -> None:
    table = ExtractedTable(
        id="t7",
        page=1,
        headers=[["Share"]],
        rows=[["12%"]],
    )

    verification = verify_table(table, "Share 12%")

    assert verification.cells[0].value == pytest.approx(12.0)
    assert verification.cells[0].unit == "%"
    assert verification.verified is True
    assert all(i.code != "table_unit_missing" for i in verification.issues)


def test_empty_table_is_reported() -> None:
    table = ExtractedTable(id="t8", page=1, headers=[], rows=[])

    verification = verify_table(table, "")

    assert verification.verified is False
    issue = next(i for i in verification.issues if i.code == "table_empty")
    assert issue.severity == "error"


def test_compare_series_match_length_and_value_mismatches() -> None:
    table = ExtractedTable(
        id="t9",
        page=1,
        headers=[["Value (s)"]],
        rows=[["1.0"], ["2.0"]],
    )
    verification = verify_table(table, "Value (s) 1.0 2.0")

    assert verification.verified is True
    assert column_values(verification, 0) == [1.0, 2.0]
    assert compare_series(verification, 0, [1.0, 2.0]) == []
    assert compare_series(verification, 0, [1.0, 2.0000001]) == []

    length_issues = compare_series(verification, 0, [1.0])
    assert [issue.code for issue in length_issues] == ["table_series_length"]

    mismatch_issues = compare_series(verification, 0, [1.0, 3.0])
    assert len(mismatch_issues) == 1
    assert mismatch_issues[0].code == "table_series_mismatch"
    assert mismatch_issues[0].severity == "error"
    assert "r1" in mismatch_issues[0].message
    assert mismatch_issues[0].field_path == "tables/t9/r1/c0"


def test_compare_series_rejects_unverified_table() -> None:
    table = ExtractedTable(
        id="t10",
        page=1,
        headers=[["Value (s)"]],
        rows=[["5.0"]],
    )
    verification = verify_table(table, "nothing relevant here")

    issues = compare_series(verification, 0, [5.0])

    assert [issue.code for issue in issues] == ["table_unverified"]
    assert issues[0].severity == "error"


@pytest.mark.parametrize(
    "cell,page,found",
    [
        ("1.2", "Speeds were 11.25 and 1.23 μm/s.", False),
        ("5", "Run 15 took 50 s and 2.5 h.", False),
        ("1.2", "The mean was 1.2, lower than before.", True),
        ("12.3a", "Mean 12.3 for group A.", True),
        ("1,234", "A total of 1,234 cells.", True),
        ("-0.5", "Offset −0.5 V.", True),
    ],
)
def test_page_matching_needs_whole_numbers(cell: str, page: str, found: bool) -> None:
    table = ExtractedTable(id="t9", page=1, headers=[["Value (s)"]], rows=[[cell]])
    assert verify_table(table, page).cells[0].found_in_page is found
