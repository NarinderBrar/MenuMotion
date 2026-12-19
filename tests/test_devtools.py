"""Compact developer tooling: summaries, lane states and image verdicts."""

import struct
import zlib
from pathlib import Path

from scripts.compare_images import compare, encode_png
from scripts.verify import mypy_summary, node_summary, pytest_summary


def test_pytest_summary_keeps_counts_and_failing_tests() -> None:
    output = "..F\nFAILED tests/test_a.py::test_x - assert 1\n= 1 failed, 2 passed in 0.5s =\n"
    summary, details = pytest_summary(output, 1)
    assert summary == "1 failed, 2 passed"
    assert details == ["tests/test_a.py::test_x"]
    assert pytest_summary("3 passed, 1 skipped in 1.0s\n", 0) == ("3 passed, 1 skipped", [])


def test_node_and_mypy_summaries() -> None:
    output = "ℹ pass 5\nℹ fail 0\nℹ pass 2\nℹ fail 1\n      Tests  32 passed (32)\n"
    summary, _ = node_summary(output, 1)
    assert summary == "node 7 passed, 1 failed; vitest 32 passed (32)"
    line, errors = mypy_summary("a.py:3: error: bad  [x]\nFound 1 error in 1 file\n", 1)
    assert line.startswith("Found 1 error") and errors == ["a.py:3: error: bad  [x]"]


def image(path: Path, width: int, height: int, colour: tuple[int, int, int]) -> Path:
    pixels = bytes(colour) * width * height
    path.write_bytes(encode_png(width, height, pixels))
    return path


def striped(path: Path, width: int, height: int, invert: bool = False) -> Path:
    rows = []
    for y in range(height):
        value = 255 if ((y // 4) % 2 == 0) != invert else 0
        rows.append(bytes((value, value, value)) * width)
    path.write_bytes(encode_png(width, height, b"".join(rows)))
    return path


def test_identical_images_pass_and_inverted_fail(tmp_path: Path) -> None:
    a = striped(tmp_path / "a.png", 32, 32)
    same = compare(a, a)
    assert (same.verdict, same.changed_fraction, same.ssim) == ("pass", 0.0, 1.0)
    inverted = compare(a, striped(tmp_path / "b.png", 32, 32, invert=True), tmp_path / "d")
    assert inverted.verdict == "fail" and inverted.changed_fraction == 1.0
    assert inverted.diff and Path(inverted.diff).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_resized_and_blank_images_fail(tmp_path: Path) -> None:
    a = striped(tmp_path / "a.png", 32, 32)
    assert compare(a, striped(tmp_path / "small.png", 16, 16)).resized
    blank = compare(a, image(tmp_path / "blank.png", 32, 32, (255, 255, 255)))
    assert blank.blank and blank.verdict == "fail"


def test_encoded_png_header() -> None:
    data = encode_png(2, 1, b"\x00\x00\x00\xff\xff\xff")
    assert data[12:16] == b"IHDR" and struct.unpack("!II", data[16:24]) == (2, 1)
    assert zlib.decompress(data[41 : 41 + struct.unpack("!I", data[33:37])[0]])
