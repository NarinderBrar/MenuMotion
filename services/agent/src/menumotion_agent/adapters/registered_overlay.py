"""Explicit, source-cited isotropic registration; no inferred alignment or intensity change."""

import math
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from menumotion_specs.models import Contract

Positive = Annotated[float, Field(gt=0, le=1e6, allow_inf_nan=False)]
Pixel = Annotated[float, Field(ge=0, le=16000000, allow_inf_nan=False)]


class Landmark(Contract):
    reference: list[Pixel] = Field(min_length=2, max_length=2)
    moving: list[Pixel] = Field(min_length=2, max_length=2)


class Registration(Contract):
    version: Literal["registered-overlay-v1"]
    source_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=8
    )
    reference_pixel_size: Positive
    moving_pixel_size: Positive
    unit: Literal["nm", "um", "mm", "m"]
    translation: list[Annotated[float, Field(ge=-16000000, le=16000000)]] = Field(
        min_length=2, max_length=2
    )
    landmarks: list[Landmark] = Field(min_length=2, max_length=8)
    start: Annotated[float, Field(ge=0.05, le=0.85)]
    end: Annotated[float, Field(ge=0.15, le=0.95)]
    narration_anchor: Annotated[str, Field(min_length=1, max_length=160)]

    @property
    def scale(self) -> float:
        return self.moving_pixel_size / self.reference_pixel_size

    @model_validator(mode="after")
    def aligned(self) -> Self:
        if self.end - self.start < 0.1 or not 0.25 <= self.scale <= 4:
            raise ValueError("Overlay requires a positive reveal window and scale ratio 0.25–4")
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("Registration sources must be unique")
        if len({tuple(p.reference) for p in self.landmarks}) < 2:
            raise ValueError("Registration requires distinct paired landmarks")
        for p in self.landmarks:
            if (
                math.dist(
                    p.reference,
                    tuple(
                        self.scale * v + t for v, t in zip(p.moving, self.translation, strict=True)
                    ),
                )
                > 1
            ):
                raise ValueError("Landmark residual exceeds one reference pixel")
        return self


def source_errors(plan: Registration, citations: set[str]) -> list[str]:
    return (
        []
        if set(plan.source_ids) <= citations
        else ["Cite the registration/calibration evidence in this scene"]
    )


def geometry(plan: Registration, sizes: dict[str, tuple[int, int]]) -> dict[str, Any]:
    """Pixel-edge coordinates, x right/y down. Union canvas retains both complete sources."""
    a, b = sizes["figure"], sizes["comparison"]
    for p in plan.landmarks:
        for point, size in ((p.reference, a), (p.moving, b)):
            if not all(0 <= v < limit for v, limit in zip(point, size, strict=True)):
                raise ValueError("Registration landmark lies outside its source image")
    tx, ty = plan.translation
    right, bottom = tx + b[0] * plan.scale, ty + b[1] * plan.scale
    bounds = (min(0, tx), min(0, ty), max(a[0], right), max(a[1], bottom))
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    overlap = max(0.0, min(a[0], right) - max(0.0, tx)) * max(0.0, min(a[1], bottom) - max(0.0, ty))
    if overlap <= 0 or width > a[0] * 5 or height > a[1] * 5:
        raise ValueError("Registered images must overlap within a bounded common field")
    return {"scale": plan.scale, "translation": list(plan.translation), "bounds": list(bounds)}


def opacity(plan: Registration, at: float) -> float:
    # The final 50/50 blend is a display composite, never a quantitative difference.
    return 0.5 * min(1.0, max(0.0, (at - plan.start) / (plan.end - plan.start)))


def composite(images: dict[str, Any], plan: Registration, at: float) -> Any:
    """Bounded rasterization on a common reference-pixel grid, with missing support masked."""
    from PIL import Image

    g = geometry(plan, {k: v.size for k, v in images.items()})
    x0, y0, x1, y1 = g["bounds"]
    # Render display samples only; never allocate a scientific-resolution resampled dataset.
    factor = min(1200 / (x1 - x0), 650 / (y1 - y0))
    size = (max(1, round((x1 - x0) * factor)), max(1, round((y1 - y0) * factor)))
    layers = []
    transforms: list[tuple[str, float, float, float]] = [
        ("figure", 1.0, 0.0, 0.0),
        ("comparison", plan.scale, plan.translation[0], plan.translation[1]),
    ]
    for name, scale, tx, ty in transforms:
        image = images[name].convert("RGBA")
        layers.append(
            image.transform(
                size,
                Image.Transform.AFFINE,
                (
                    1 / factor / scale,
                    0,
                    (x0 - tx) / scale,
                    0,
                    1 / factor / scale,
                    (y0 - ty) / scale,
                ),
                resample=Image.Resampling.BILINEAR,
            )
        )
    base = Image.new("RGBA", size, "#102030")
    base.alpha_composite(layers[0])
    layers[1].putalpha(layers[1].getchannel("A").point(lambda a: round(a * opacity(plan, at))))
    base.alpha_composite(layers[1])
    return base.convert("RGB")
