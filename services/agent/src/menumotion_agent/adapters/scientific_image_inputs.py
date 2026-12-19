"""Trusted scientific TIFF input contract for source-preserving production views.

Native detector values are never rescaled to a per-image range. A display PNG is an
explicit derived preview of the immutable source, identified by its own digest.
"""

import hashlib
import io
import struct
from dataclasses import dataclass
from typing import Any, Self

from PIL import Image, TiffImagePlugin
from pydantic import Field, model_validator

from menumotion_agent.adapters.layout import MAX_INPUT_BYTES
from menumotion_specs.models import Contract

MAX_BYTES = MAX_INPUT_BYTES
MAX_PIXELS = 1024 * 1024
VERSION = "scientific-tiff-input-v1"


class DisplayWindow(Contract):
    low: int = Field(ge=0, le=65535)
    high: int = Field(ge=0, le=65535)

    @model_validator(mode="after")
    def increasing(self) -> Self:
        if self.low >= self.high:
            raise ValueError("Display window must be increasing")
        return self


@dataclass(frozen=True)
class NativeFrame:
    width: int
    height: int
    pixels: tuple[int, ...]
    source_sha256: str


def sha256(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def read_frame(raw: bytes, expected_sha256: str) -> NativeFrame:
    if not 8 <= len(raw) <= MAX_BYTES:
        raise ValueError("Scientific TIFF must be bounded to the sandbox input limit")
    if sha256(raw) != expected_sha256:
        raise ValueError("Scientific image source hash differs")
    if raw[:4] not in (b"II*\x00", b"MM\x00*"):
        raise ValueError("Only classic TIFF input is supported")
    with Image.open(io.BytesIO(raw)) as image:
        if not isinstance(image, TiffImagePlugin.TiffImageFile):
            raise ValueError("Require TIFF image input")
        if image.n_frames != 1:
            raise ValueError(
                "Provide one TIFF frame; stacks and temporal inference are unsupported"
            )
        if not 0 < image.width * image.height <= MAX_PIXELS:
            raise ValueError("Scientific TIFF exceeds one million pixels")
        tags = image.tag_v2
        bits = tags.get(258)
        if bits != (16,) or tags.get(277, 1) != 1 or tags.get(339, (1,)) not in (1, (1,)):
            raise ValueError("Require one unsigned 16-bit sample per pixel")
        if tags.get(262) != 1 or tags.get(274, 1) != 1 or image.info.get("icc_profile"):
            raise ValueError(
                "Require reviewed MINISBLACK orientation and no implicit ICC conversion"
            )
        if image.mode not in ("I;16", "I;16L", "I;16B"):
            raise ValueError("Unsupported scientific TIFF pixel encoding")
        image.load()
        count = image.width * image.height
        pixels = struct.unpack(
            (">" if image.mode == "I;16B" else "<") + f"{count}H", image.tobytes()
        )
        return NativeFrame(image.width, image.height, pixels, expected_sha256)


def display_values(frame: NativeFrame, window: DisplayWindow) -> bytes:
    span = window.high - window.low
    # Integer nearest rounding, ties upward; never per-image normalization.
    return bytes(
        (2 * (min(window.high, max(window.low, value)) - window.low) * 255 + span) // (2 * span)
        for value in frame.pixels
    )


def display_png(frame: NativeFrame, window: DisplayWindow) -> bytes:
    image = Image.frombytes("L", (frame.width, frame.height), display_values(frame, window))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def native_bytes(frame: NativeFrame) -> bytes:
    return struct.pack(f"<{len(frame.pixels)}H", *frame.pixels)


def preview(
    raw: bytes, expected_sha256: str, window: DisplayWindow
) -> tuple[bytes, dict[str, Any]]:
    frame = read_frame(raw, expected_sha256)
    png = display_png(frame, window)
    report = {
        "contract_version": VERSION,
        "source_sha256": frame.source_sha256,
        "native_pixel_sha256_le_uint16": sha256(native_bytes(frame)),
        "source_dimensions": [frame.width, frame.height],
        "native_bit_depth": 16,
        "native_value_range": [min(frame.pixels), max(frame.pixels)],
        "native_value_semantics": "uncalibrated detector digital values",
        "window": window.model_dump(),
        "display_mapping": "clip to declared window; linear map to uint8; nearest, ties upward",
        "clipped_below": sum(value < window.low for value in frame.pixels),
        "clipped_above": sum(value > window.high for value in frame.pixels),
        "pixel_count": len(frame.pixels),
        "display_png_sha256": sha256(png),
        "display_only": True,
        "spatial_resampling": "none",
        "physical_pixel_size": None,
        "calibration_status": "not reviewed; no physical scale is asserted",
        "production_template_available": True,
        "production_template": "native_microscopy@1",
    }
    return png, report
