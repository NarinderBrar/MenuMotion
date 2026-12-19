"""Two-column PDFs: `pdftotext -layout` prints columns side by side, so evidence uses
Docling's reading order for those pages (found on the first real paper, 2026-11-12)."""

from typing import Any

from menumotion_api.evidence.rules import page_segments, side_by_side_columns

LEFT = [
    "The tubular microbots were rolled up from",
    "thin films of titanium, iron and platinum.",
] * 6
RIGHT = ["Bubbles of oxygen leave the rear opening", "and push the microbot forward in fuel."] * 6
TWO_COLUMNS = "\n".join(f"{a}        {b}" for a, b in zip(LEFT, RIGHT, strict=True))
ONE_COLUMN = "\n".join(LEFT + RIGHT)


def report(native: str) -> dict[str, Any]:
    return {
        "chunks": [
            {"text": "The tubular microbots were rolled up.", "anchor": {"page": 1, "bbox": {}}},
            {"text": "Bubbles push the microbot forward.", "anchor": {"page": 1, "bbox": {}}},
            {"text": native, "anchor": {"page": 1, "offset": 0, "layer": "native_pdf_text"}},
        ]
    }


def test_side_by_side_columns_are_detected_and_single_columns_are_not() -> None:
    assert side_by_side_columns(TWO_COLUMNS)
    assert not side_by_side_columns(ONE_COLUMN)


def test_two_column_pages_use_layout_items_and_single_column_pages_keep_native_text() -> None:
    assert page_segments(report(TWO_COLUMNS), 1) == [
        "The tubular microbots were rolled up.",
        "Bubbles push the microbot forward.",
    ]
    assert page_segments(report(ONE_COLUMN), 1) == [ONE_COLUMN]
