"""Source-preserving two-image views; relative coordinates never imply registration."""

import importlib
import io
import json
import struct
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from menumotion_agent.adapters.layout import text_fit, tier_settings
from menumotion_agent.adapters.registered_overlay import Registration, composite, geometry, opacity
from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.canonical import content_hash
from menumotion_specs.models import Contract, RenderSpec

TEMPLATE = "image_compare@1"
BINDINGS = ("figure", "comparison")
FULL = (0.0, 0.0, 1.0, 1.0)
Fraction = Annotated[float, Field(ge=0, le=1)]


class Focus(Contract):
    region: list[Fraction] = Field(min_length=4, max_length=4)
    start: Fraction
    end: Fraction
    return_start: Fraction
    return_end: Fraction
    narration_anchor: Annotated[str, Field(min_length=1, max_length=160)]

    @model_validator(mode="after")
    def valid(self) -> Self:
        x, y, width, height = self.region
        if not (0.25 <= width <= 0.8 and width == height and x + width <= 1 and y + height <= 1):
            raise ValueError("Use an in-frame square relative region, between 1.25× and 4× zoom")
        if not (
            self.start >= 0.05
            and self.end - self.start >= 0.05
            and self.return_start - self.end >= 0.05
            and self.return_end - self.return_start >= 0.05
            and self.return_end <= 0.95
        ):
            raise ValueError(
                "Zoom, focus hold and return need ordered windows and initial/final holds"
            )
        return self


class Comparison(Contract):
    version: Literal["image-compare-v1"]
    figure_id: Annotated[str, Field(min_length=1, max_length=128)]
    comparison_id: Annotated[str, Field(min_length=1, max_length=128)]
    left_label: Annotated[str, Field(min_length=1, max_length=32)]
    right_label: Annotated[str, Field(min_length=1, max_length=32)]
    focus: Focus | None = None
    registration: Registration | None = None

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if self.registration is not None and self.focus is not None:
            raise ValueError("Registered overlays and relative zoom are separate treatments")
        if self.figure_id == self.comparison_id:
            raise ValueError("Compare two distinct accepted figure sources")
        if self.left_label == self.right_label:
            raise ValueError("Use distinct condition labels")
        if any(
            value != " ".join(value.split()) or not value.isprintable()
            for value in (self.left_label, self.right_label)
        ):
            raise ValueError("Condition labels must be printable single-line text")
        return self


def template() -> TemplateDef:
    root = Comparison.model_json_schema()
    definitions = root.pop("$defs", {})

    def expand(value: Any) -> Any:
        if isinstance(value, list):
            return [expand(v) for v in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            return expand(definitions[value["$ref"].split("/")[-1]])
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key in {"title", "default"}:
                continue
            if key == "properties":
                result[key] = {name: expand(child) for name, child in item.items()}
            elif key == "const":
                result["enum"] = [item]
            else:
                result[key] = expand(item)
        return result

    return TemplateDef(
        name=TEMPLATE,
        data="figure",
        params_schema=dict(expand(root)),
        allowed_labels=("recorded_data", "model_output", "illustration"),
        description="Two source figures with persistent condition labels, preserved "
        "aspect ratios and optional synchronized relative zoom. Inputs figure and "
        "comparison. Optional source-cited isotropic registration with physical pixel sizes "
        "and paired landmarks; otherwise relative views only. No intensity adjustment.",
        representative_time=1.0,
        representative_frame="Both complete source images with condition labels.",
    )


def image_mode(template_name: str | None, params: dict[str, Any], identity: str) -> str | None:
    if template_name == TEMPLATE and identity in (
        params.get("figure_id"),
        params.get("comparison_id"),
    ):
        return "guided" if params.get("focus") or params.get("registration") else "none"
    if template_name == "figure_callout@1" and params.get("figure_id") == identity:
        value = params.get("motion")
        return value if isinstance(value, str) else None
    return None


def validate_plan(spec: RenderSpec, narration: str | None = None) -> list[str]:
    plan = Comparison.model_validate(spec.params)
    width, height = spec.resolution
    font = 32 * 1.81 * width / 1920
    minimum = tier_settings(spec.quality).min_font
    errors = []
    for prefix, label in (("A", plan.left_label), ("B", plan.right_label)):
        if not text_fit(f"{prefix}: {label}", width * 0.44, height * 0.10, font, minimum, 1):
            errors.append("Condition label exceeds its readable panel width")
    focus = plan.focus
    registration = plan.registration
    if registration is not None:
        if narration is not None and narration.count(registration.narration_anchor) != 1:
            errors.append("Overlay reveal needs an exact, unique narration anchor")
        if spec.quality != "still":
            n = spec.timing.frames - 1
            if (registration.end - registration.start) * n < 2 or min(
                registration.start, 1 - registration.end
            ) * n < 1:
                errors.append("Overlay reveal needs two frame intervals and visible reading holds")
    if focus is not None:
        if narration is not None and narration.count(focus.narration_anchor) != 1:
            errors.append("Synchronized zoom needs an exact, unique narration anchor")
        if spec.quality != "still":
            n = spec.timing.frames - 1
            if (
                min(focus.end - focus.start, focus.return_end - focus.return_start) * n < 2
                or min(focus.start, focus.return_start - focus.end, 1 - focus.return_end) * n < 1
            ):
                errors.append("Zoom/return require two frame intervals and visible reading holds")
    return errors


def viewport(plan: Comparison, at: float) -> tuple[float, ...]:
    f = plan.focus
    if f is None or at <= f.start or at >= f.return_end:
        return FULL
    if at <= f.end:
        p = (at - f.start) / (f.end - f.start)
    elif at < f.return_start:
        p = 1.0
    else:
        p = 1 - (at - f.return_start) / (f.return_end - f.return_start)
    p = p * p * (3 - 2 * p)
    return tuple(a + (b - a) * p for a, b in zip(FULL, f.region, strict=True))


def pixel_box(size: tuple[int, int], box: tuple[float, ...]) -> tuple[int, int, int, int]:
    width, height = size
    left, top, w, h = box
    x0, y0 = min(width - 1, round(left * width)), min(height - 1, round(top * height))
    return (
        x0,
        y0,
        min(width, max(x0 + 1, round((left + w) * width))),
        min(height, max(y0 + 1, round((top + h) * height))),
    )


def decode(values: dict[str, bytes]) -> dict[str, Any]:
    Image = importlib.import_module("PIL.Image")
    images = {}
    for name in BINDINGS:
        raw = values[name]
        if len(raw) < 33 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
            raise ValueError("Comparison sources must be PNG images")
        width, height = struct.unpack("!II", raw[16:24])
        if not width or not height or width * height > 16_000_000:
            raise ValueError("Comparison image dimensions exceed limit")
        if raw[24] != 8:
            raise ValueError(
                "Comparison requires reviewed 8-bit source PNGs; no automatic bit-depth conversion"
            )
        with Image.open(io.BytesIO(raw)) as source:
            if source.info.get("icc_profile") or source.getexif().get(274, 1) != 1:
                raise ValueError(
                    "Comparison requires reviewed RGB orientation/colour; "
                    "no implicit profile conversion"
                )
            image = source.convert("RGBA")
            if image.getchannel("A").getextrema() != (255, 255):
                raise ValueError(
                    "Comparison sources must be opaque; no implicit background blending"
                )
            images[name] = image.convert("RGB")
    if sum(im.width * im.height for im in images.values()) > 16_000_000:
        raise ValueError("Comparison sources together exceed 16 million pixels")
    return images


def trace(spec: RenderSpec, sizes: dict[str, tuple[int, int]], frame: int) -> dict[str, Any]:
    plan = Comparison.model_validate(spec.params)
    at = 1.0 if spec.quality == "still" else frame / max(1, spec.timing.frames - 1)
    if plan.registration is not None:
        return {
            "registration": geometry(plan.registration, sizes),
            "opacity": opacity(plan.registration, at),
            "crops": {name: [0, 0, *size] for name, size in sizes.items()},
        }
    box = viewport(
        plan,
        at,
    )
    return {
        "view": list(box),
        "crops": {name: list(pixel_box(size, box)) for name, size in sizes.items()},
    }


class ComparisonView:
    def __init__(self, m: Any, spec: RenderSpec, values: dict[str, bytes]):
        self.m, self.spec = m, spec
        self.plan = Comparison.model_validate(spec.params)
        self.images = decode(values)
        self.sizes = {name: im.size for name, im in self.images.items()}
        if self.plan.registration is not None:
            geometry(self.plan.registration, self.sizes)

    def frame(self, frame: int) -> list[Any]:
        m, plan = self.m, self.plan
        state = trace(self.spec, self.sizes, frame)
        np = importlib.import_module("numpy")
        result = []

        def text(value: str, x: float, y: float, width: float, font: int = 32) -> Any:
            item = m.Text(value, font="DejaVu Sans", font_size=font, color="#e6edf5")
            if item.width > width:
                raise ValueError("Comparison text exceeds its readable box")
            return item.move_to([x, y, 0])

        def picture(image: Any, x: float, y: float, width: float, height: float) -> Any:
            item = m.ImageMobject(np.asarray(image))
            item.scale(min(width / item.width, height / item.height))
            return item.move_to([x, y, 0])

        if plan.registration is not None:
            registration = plan.registration
            at = (
                1.0 if self.spec.quality == "still" else frame / max(1, self.spec.timing.frames - 1)
            )
            result.append(picture(composite(self.images, registration, at), 0, 0.8, 14, 4.6))
            for index, name in enumerate(BINDINGS):
                x = (-3.85, 3.85)[index]
                label = plan.left_label if index == 0 else plan.right_label
                result.append(text(f"{'AB'[index]}: {label}", x, 3.55, 7))
                result.append(picture(self.images[name], x, -2.6, 6, 1.2))
            result.append(
                text(
                    f"Registered overlay · B opacity {state['opacity']:.0%} · display blend",
                    0,
                    -3.6,
                    15,
                    26,
                )
            )
            result.append(
                text(
                    f"A: {registration.reference_pixel_size:g} {registration.unit}/px · "
                    f"B: {registration.moving_pixel_size:g} {registration.unit}/px",
                    0,
                    -4.1,
                    15,
                    26,
                )
            )
            return result

        for index, name in enumerate(BINDINGS):
            x = (-3.85, 3.85)[index]
            label = plan.left_label if index == 0 else plan.right_label
            result.append(text(f"{'AB'[index]}: {label}", x, 3.55, 7.0))
            original = self.images[name]
            image = original.crop(tuple(state["crops"][name]))
            shown = picture(image, x, 0.6 if plan.focus else 0.0, 7.0, 4.4 if plan.focus else 6.0)
            result.extend([shown, m.SurroundingRectangle(shown, buff=0.03, color="#64748b")])
            if plan.focus:
                thumb = picture(original, x, -2.85, 7.0, 1.2)
                result.extend([thumb, text(f"Original {'AB'[index]}", x, -1.95, 7.0, 28)])
                left, top, w, h = state["view"]
                roi = m.Rectangle(
                    width=thumb.width * w, height=thumb.height * h, color="#facc15", stroke_width=2
                )
                roi.move_to(
                    [
                        thumb.get_left()[0] + (left + w / 2) * thumb.width,
                        thumb.get_top()[1] - (top + h / 2) * thumb.height,
                        0,
                    ]
                )
                result.append(roi)
        zoom = 1 / state["view"][2]
        result.append(
            text(f"Relative view {zoom:.1f}× · not spatially registered", 0, -4.0, 15, 28)
        )
        return result


def provenance(
    spec: RenderSpec, sizes: dict[str, tuple[int, int]], indices: list[int]
) -> dict[str, str]:
    return {
        "comparison_plan": content_hash(spec.params),
        "comparison_sources": content_hash({v.name: v.sha256 for v in spec.inputs}),
        "comparison_sizes": json.dumps(sizes, sort_keys=True),
        "comparison_views": json.dumps(
            {str(i): trace(spec, sizes, i) for i in indices}, sort_keys=True
        ),
    }


def verify_provenance(spec: RenderSpec, versions: dict[str, str], indices: list[int]) -> bool:
    try:
        sizes = json.loads(versions["comparison_sizes"])
        if (
            not isinstance(sizes, dict)
            or set(sizes) != set(BINDINGS)
            or any(
                len(v) != 2 or any(type(n) is not int or n < 1 for n in v) for v in sizes.values()
            )
        ):
            return False
        return all(versions.get(k) == v for k, v in provenance(spec, sizes, indices).items())
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        return False
