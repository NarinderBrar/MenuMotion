"""Scientific TIFF input bounds and declared whole-image display semantics."""

import io
import struct

import pytest
from PIL import Image, TiffImagePlugin
from scripts.scientific_image_inputs import DisplayWindow, preview, read_frame, sha256


def tiff(mode: str = "I;16", *, stack: bool = False, orientation: int = 1) -> bytes:
    image = Image.frombytes(
        mode, (3, 2), struct.pack(">6H" if mode == "I;16B" else "<6H", 0, 100, 200, 300, 400, 65535)
    )
    output = io.BytesIO()
    tags = TiffImagePlugin.ImageFileDirectory_v2()
    tags[274] = orientation
    image.save(
        output, format="TIFF", tiffinfo=tags, save_all=stack, append_images=[image] if stack else []
    )
    return output.getvalue()


@pytest.mark.parametrize("mode", ["I;16", "I;16B"])
def test_native_values_and_endianness_are_preserved(mode: str) -> None:
    raw = tiff(mode)
    frame = read_frame(raw, sha256(raw))
    assert frame.pixels == (0, 100, 200, 300, 400, 65535)
    assert (frame.width, frame.height) == (3, 2)
    png, report = preview(raw, sha256(raw), DisplayWindow(low=100, high=400))
    with Image.open(io.BytesIO(png)) as image:
        assert [image.getpixel((x, y)) for y in range(2) for x in range(3)] == [
            0,
            0,
            85,
            170,
            255,
            255,
        ]
    assert report["clipped_below"] == report["clipped_above"] == 1
    assert report["spatial_resampling"] == "none"
    assert report["physical_pixel_size"] is None
    assert report["production_template_available"]
    assert report["production_template"] == "native_microscopy@1"


def test_fixed_window_is_shared_between_sources_not_autoscaled() -> None:
    raw = tiff()
    first, _ = preview(raw, sha256(raw), DisplayWindow(low=0, high=65535))
    second, _ = preview(raw, sha256(raw), DisplayWindow(low=100, high=400))
    assert first != second
    assert read_frame(raw, sha256(raw)).pixels[-1] == 65535


@pytest.mark.parametrize("low,high", [(4, 4), (5, 4), (-1, 4), (0, 65536)])
def test_invalid_windows_are_refused(low: int, high: int) -> None:
    with pytest.raises(ValueError):
        DisplayWindow(low=low, high=high)


def test_source_identity_stacks_orientation_and_bit_depth_are_refused() -> None:
    raw = tiff()
    with pytest.raises(ValueError, match="hash"):
        read_frame(raw, "sha256:" + "0" * 64)
    for bad in (tiff(stack=True), tiff(orientation=3)):
        with pytest.raises(ValueError):
            read_frame(bad, sha256(bad))
    output = io.BytesIO()
    Image.new("L", (2, 2)).save(output, format="TIFF")
    with pytest.raises(ValueError, match="16-bit"):
        read_frame(output.getvalue(), sha256(output.getvalue()))
    with pytest.raises(ValueError, match="classic TIFF"):
        read_frame(b"not a TIFF" * 10, sha256(b"not a TIFF" * 10))
