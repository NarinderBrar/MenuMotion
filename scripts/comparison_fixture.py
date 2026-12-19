"""Explicitly synthetic coordinate ramps for source-pixel comparison acceptance."""

import io
import json
from pathlib import Path
from typing import Any

from PIL import Image


def parameters(guided: bool = True) -> dict[str, Any]:
    value: dict[str, Any] = json.loads(
        Path("adapters/manim/examples/image_compare.json").read_text()
    )
    value.update(left_label="Synthetic A", right_label="Synthetic B")
    if not guided:
        value["focus"] = None
    return value


def images() -> dict[str, bytes]:
    result = {}
    for index, (name, size) in enumerate((("figure", (400, 240)), ("comparison", (240, 400)))):
        image = Image.new("RGB", size)
        image.putdata(
            [
                (x * 255 // (size[0] - 1), y * 255 // (size[1] - 1), 80)
                if index == 0
                else (80, x * 255 // (size[0] - 1), y * 255 // (size[1] - 1))
                for y in range(size[1])
                for x in range(size[0])
            ]
        )
        output = io.BytesIO()
        image.save(output, format="PNG")
        result[name] = output.getvalue()
    return result
