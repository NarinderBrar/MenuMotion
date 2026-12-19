"""Check saved affine-model pixels against source values using independently detected axes."""

import json
from pathlib import Path
from typing import Any

from menumotion_agent.adapters.linear_model_actions import ModelPlan, state_at
from PIL import Image

from menumotion_specs.models import RenderSpec
from scripts.check_explain_actions import curve_pixel


def check_frame(path: Path, spec: RenderSpec, at: float) -> dict[str, Any]:
    plan = ModelPlan.model_validate(spec.params)
    progress = state_at(plan, at)["curve"]
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        width, height = rgb.size

        def axis_pixel(x: int, y: int) -> bool:
            value = rgb.getpixel((x, y))
            assert isinstance(value, tuple)
            return min(value) > 120 and max(value) - min(value) < 35

        # Detect the actual axis strokes rather than assume Manim's text-layout offset.
        left = max(
            range(int(width * 0.51), int(width * 0.62)),
            key=lambda x: sum(
                axis_pixel(x, y) for y in range(int(height * 0.22), int(height * 0.6))
            ),
        )
        bottom = max(
            range(int(height * 0.6), int(height * 0.75)),
            key=lambda y: sum(
                axis_pixel(x, y) for x in range(int(width * 0.65), int(width * 0.85))
            ),
        )
        x_length, y_length = width * 6 / 16, height * 4.4 / 9
        x0, x1 = plan.x_range
        y_values = (plan.slope * x0 + plan.intercept, plan.slope * x1 + plan.intercept)
        spread = max(y_values) - min(y_values)
        low, high = min(y_values) - spread * 0.1, max(y_values) + spread * 0.1
        errors = []
        if progress > 0:
            for fraction in (progress * 0.25, progress * 0.75):
                source_x = x0 + fraction * (x1 - x0)
                source_y = plan.slope * source_x + plan.intercept
                expected_x = left + fraction * x_length
                expected_y = bottom - (source_y - low) / (high - low) * y_length
                matches = []
                for dy in range(-5, 6):
                    for dx in range(-5, 6):
                        pixel = rgb.getpixel((round(expected_x) + dx, round(expected_y) + dy))
                        assert isinstance(pixel, tuple)
                        if curve_pixel((pixel[0], pixel[1], pixel[2])):
                            matches.append((dx * dx + dy * dy) ** 0.5)
                if not matches or min(matches) > 3:
                    raise AssertionError(f"{path}: curve misses source ({source_x}, {source_y})")
                errors.append(min(matches))
        return {
            "progress": progress,
            "axes_px": [left, bottom],
            "max_value_position_error_px": max(errors, default=0),
        }


def main() -> None:
    root = Path(".cache/explain-actions/linear_model_explain")
    report = []
    for tier in ("still", "preview", "final"):
        directory = root / tier
        spec = RenderSpec.model_validate_json((directory / "spec.json").read_bytes())
        frames = [
            check_frame(
                directory / f"frame-{i:06}.png",
                spec,
                1.0 if tier == "still" else i / (spec.timing.frames - 1),
            )
            for i in range(spec.timing.frames)
        ]
        report.append({"quality": tier, "frames": frames})
    (root / "source-values-report.json").write_text(json.dumps(report, indent=2))
    print("PASS: model source values match actual curve positions at all tiers")


if __name__ == "__main__":
    main()
