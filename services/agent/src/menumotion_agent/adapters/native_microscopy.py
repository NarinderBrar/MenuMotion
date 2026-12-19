"""Native uint16 microscopy TIFFs as bounded, source-preserving guided views."""

import hashlib
import importlib
import io
import json
from typing import Annotated, Any, Literal, Self

from PIL import Image
from pydantic import Field, model_validator

from menumotion_agent.adapters.layout import text_fit
from menumotion_agent.adapters.scientific_image_inputs import (
    DisplayWindow,
    display_png,
    preview,
    read_frame,
)
from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.canonical import content_hash
from menumotion_specs.models import Contract, Hash, Identifier, RenderSpec

TEMPLATE = "native_microscopy@1"
VERSION = "native-microscopy-v1"
BINDING = "source"
FULL = (0.0, 0.0, 1.0, 1.0)
Fraction = Annotated[float, Field(ge=0, le=1)]
Label = Annotated[str, Field(min_length=1, max_length=80)]
MD5 = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Action = Literal["reveal_whole_source", "guided_focus", "return_whole_source"]


def _default_actions() -> list[Action]:
    return ["reveal_whole_source", "guided_focus", "return_whole_source"]


class Focus(Contract):
    """Relative, isotropic view; it never establishes registration or physical scale."""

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


class MicroscopyBinding(Contract):
    """Immutable source, declared display mapping and its one supported guided view."""

    version: Literal["native-microscopy-v1"]
    figure_id: Identifier
    source_artifact_id: Identifier = "unbound"
    source_owner: Literal["project-private"] = "project-private"
    source_label: Label
    repository_file_id: Annotated[int, Field(ge=1)]
    repository_md5: MD5
    dataset_doi: Label
    dataset_version: Label
    paper_sha256: Hash
    source_sha256: Hash
    source_dimensions: list[Annotated[int, Field(ge=1)]] = Field(min_length=2, max_length=2)
    native_pixel_sha256_le_uint16: Hash
    native_value_range: list[Annotated[int, Field(ge=0, le=65535)]] = Field(
        min_length=2, max_length=2
    )
    display_png_sha256: Hash
    window: DisplayWindow
    clipped_below: Annotated[int, Field(ge=0)]
    clipped_above: Annotated[int, Field(ge=0)]
    source_kind: Literal["original_image"] = "original_image"
    display_kind: Literal["derived_display_preview"] = "derived_display_preview"
    physical_pixel_size: None = None
    calibration_status: Literal["not reviewed; no physical scale is asserted"] = (
        "not reviewed; no physical scale is asserted"
    )
    actions: list[Action] = Field(
        default_factory=_default_actions,
        min_length=3,
        max_length=3,
    )
    focus: Focus
    ending_state: Literal["whole_source_with_context"] = "whole_source_with_context"

    @model_validator(mode="after")
    def valid(self) -> Self:
        if self.source_label != " ".join(self.source_label.split()) or not (
            self.source_label.isprintable()
        ):
            raise ValueError("Source label must be printable single-line text")
        if (
            self.actions != ["reveal_whole_source", "guided_focus", "return_whole_source"]
            or self.native_value_range[0] > self.native_value_range[1]
        ):
            raise ValueError("Microscopy actions and native range must be ordered")
        return self


def _schema() -> dict[str, Any]:
    text = {"type": "string", "minLength": 0, "maxLength": 100000}
    unit = {"type": "integer", "minimum": 0, "maximum": 65535}
    fraction = {"type": "number", "minimum": 0, "maximum": 1}
    hash_text = text
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "version": {"enum": [VERSION]},
            "figure_id": text,
            "source_artifact_id": text,
            "source_owner": {"enum": ["project-private"]},
            "source_label": text,
            "repository_file_id": {"type": "integer", "minimum": 1},
            "repository_md5": text,
            "dataset_doi": text,
            "dataset_version": text,
            "paper_sha256": hash_text,
            "source_sha256": hash_text,
            "source_dimensions": {
                "type": "array",
                "items": {"type": "integer", "minimum": 1},
                "minItems": 2,
                "maxItems": 2,
            },
            "native_pixel_sha256_le_uint16": hash_text,
            "native_value_range": {
                "type": "array",
                "items": unit,
                "minItems": 2,
                "maxItems": 2,
            },
            "display_png_sha256": hash_text,
            "window": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"low": unit, "high": unit},
                "required": ["low", "high"],
            },
            "clipped_below": {"type": "integer", "minimum": 0},
            "clipped_above": {"type": "integer", "minimum": 0},
            "source_kind": {"enum": ["original_image"]},
            "display_kind": {"enum": ["derived_display_preview"]},
            "physical_pixel_size": {"type": "null"},
            "calibration_status": {"enum": ["not reviewed; no physical scale is asserted"]},
            "actions": {
                "type": "array",
                "items": {
                    "enum": [
                        "reveal_whole_source",
                        "guided_focus",
                        "return_whole_source",
                    ]
                },
                "minItems": 3,
                "maxItems": 3,
            },
            "focus": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "region": {
                        "type": "array",
                        "items": fraction,
                        "minItems": 4,
                        "maxItems": 4,
                    },
                    "start": fraction,
                    "end": fraction,
                    "return_start": fraction,
                    "return_end": fraction,
                    "narration_anchor": text,
                },
                "required": [
                    "region",
                    "start",
                    "end",
                    "return_start",
                    "return_end",
                    "narration_anchor",
                ],
            },
            "ending_state": {"enum": ["whole_source_with_context"]},
        },
        "required": [
            "version",
            "figure_id",
            "source_label",
            "repository_file_id",
            "repository_md5",
            "dataset_doi",
            "dataset_version",
            "paper_sha256",
            "source_sha256",
            "source_dimensions",
            "native_pixel_sha256_le_uint16",
            "native_value_range",
            "display_png_sha256",
            "window",
            "clipped_below",
            "clipped_above",
            "focus",
        ],
    }


def template() -> TemplateDef:
    return TemplateDef(
        name=TEMPLATE,
        data="figure",
        params_schema=_schema(),
        allowed_labels=("recorded_data",),
        description="One reviewed native uint16 microscopy TIFF: declared display window, "
        "source-preserving relative focus with whole-source return. No pixel edits, scale, "
        "calibration, registration, motion or reconstruction. Input: source.",
        representative_time=1.0,
        representative_frame="Whole source in the declared display window.",
    )


def binding_params(
    *,
    figure_id: str,
    report: dict[str, Any],
    paper_sha256: str,
    repository_file_id: int,
    repository_md5: str,
    dataset_doi: str,
    dataset_version: str,
    source_label: str,
    focus: dict[str, Any],
    source_artifact_id: str = "unbound",
) -> dict[str, Any]:
    """Build the strict params from a verified source report; never from a figure panel."""
    return MicroscopyBinding(
        version="native-microscopy-v1",
        figure_id=figure_id,
        source_artifact_id=source_artifact_id,
        source_label=source_label,
        repository_file_id=repository_file_id,
        repository_md5=repository_md5,
        dataset_doi=dataset_doi,
        dataset_version=dataset_version,
        paper_sha256=paper_sha256,
        source_sha256=report["source_sha256"],
        source_dimensions=report["source_dimensions"],
        native_pixel_sha256_le_uint16=report["native_pixel_sha256_le_uint16"],
        native_value_range=report["native_value_range"],
        display_png_sha256=report["display_png_sha256"],
        window=DisplayWindow.model_validate(report["window"]),
        clipped_below=report["clipped_below"],
        clipped_above=report["clipped_above"],
        focus=Focus.model_validate(focus),
    ).model_dump(mode="json")


def image_mode(template_name: str | None, params: dict[str, Any], identity: str) -> str | None:
    if template_name == TEMPLATE and params.get("figure_id") == identity:
        return "guided" if params.get("focus") else None
    return None


def validate_plan(
    spec: RenderSpec, narration: str | None = None, *, require_bound: bool = False
) -> list[str]:
    plan = MicroscopyBinding.model_validate(spec.params)
    errors: list[str] = []
    if len(spec.inputs) != 1 or spec.inputs[0].name != BINDING:
        errors.append("Bind exactly one private native microscopy source")
    elif spec.inputs[0].visibility != "private" or spec.inputs[0].sha256 != plan.source_sha256:
        errors.append("Native source must be a private artifact with the declared hash")
    if require_bound and plan.source_artifact_id == "unbound":
        errors.append("Native source must be bound to a project-owned artifact")
    width, height = spec.resolution
    if not text_fit(plan.source_label, width * 0.9, height * 0.12, 30, 24, 1):
        errors.append("Source label exceeds its readable width")
    focus = plan.focus
    if narration is not None and narration.count(focus.narration_anchor) != 1:
        errors.append("Guided view needs an exact, unique narration anchor")
    if spec.quality != "still":
        n = spec.timing.frames - 1
        if (
            min(focus.end - focus.start, focus.return_end - focus.return_start) * n < 2
            or min(focus.start, focus.return_start - focus.end, 1 - focus.return_end) * n < 1
        ):
            errors.append("Focus and return need two frame intervals and visible reading holds")
    return errors


def _view(focus: Focus, at: float) -> tuple[float, float, float, float]:
    if at <= focus.start or at >= focus.return_end:
        return FULL
    if at <= focus.end:
        p = (at - focus.start) / (focus.end - focus.start)
    elif at < focus.return_start:
        p = 1.0
    else:
        p = 1 - (at - focus.return_start) / (focus.return_end - focus.return_start)
    p = p * p * (3 - 2 * p)
    return (
        FULL[0] + (focus.region[0] - FULL[0]) * p,
        FULL[1] + (focus.region[1] - FULL[1]) * p,
        FULL[2] + (focus.region[2] - FULL[2]) * p,
        FULL[3] + (focus.region[3] - FULL[3]) * p,
    )


def _pixel_box(
    size: tuple[int, int], box: tuple[float, float, float, float]
) -> tuple[int, int, int, int]:
    width, height = size
    left, top, w, h = box
    x0, y0 = min(width - 1, round(left * width)), min(height - 1, round(top * height))
    return (
        x0,
        y0,
        min(width, max(x0 + 1, round((left + w) * width))),
        min(height, max(y0 + 1, round((top + h) * height))),
    )


def decode_source(plan: MicroscopyBinding, raw: bytes) -> Image.Image:
    if hashlib.md5(raw, usedforsecurity=False).hexdigest() != plan.repository_md5:
        raise ValueError("Native microscopy source differs from its repository checksum")
    _, report = preview(raw, plan.source_sha256, plan.window)
    png = display_png(read_frame(raw, plan.source_sha256), plan.window)
    for field in (
        "native_pixel_sha256_le_uint16",
        "source_dimensions",
        "native_value_range",
        "display_png_sha256",
        "clipped_below",
        "clipped_above",
    ):
        if report[field] != getattr(plan, field):
            raise ValueError("Native microscopy source differs from its declared binding")
    with Image.open(io.BytesIO(png)) as image:
        if image.mode != "L" or image.info.get("icc_profile") or image.getexif().get(274, 1) != 1:
            raise ValueError("Declared display preview must be an unchanged L-mode PNG")
        return image.convert("RGB")


def decode(spec: RenderSpec, values: dict[str, bytes]) -> dict[str, Image.Image]:
    if set(values) != {BINDING}:
        raise ValueError("Native microscopy requires exactly one source input")
    plan = MicroscopyBinding.model_validate(spec.params)
    return {BINDING: decode_source(plan, values[BINDING])}


def trace(spec: RenderSpec, size: tuple[int, int], frame: int) -> dict[str, Any]:
    plan = MicroscopyBinding.model_validate(spec.params)
    at = 1.0 if spec.quality == "still" else frame / max(1, spec.timing.frames - 1)
    view = _view(plan.focus, at)
    return {
        "view": list(view),
        "crops": {BINDING: list(_pixel_box(size, view))},
        "ending_state": plan.ending_state if at >= plan.focus.return_end else "guided_view",
    }


class MicroscopyView:
    def __init__(self, m: Any, spec: RenderSpec, image: Image.Image) -> None:
        self.m, self.spec = m, spec
        self.plan = MicroscopyBinding.model_validate(spec.params)
        self.image = image

    def frame(self, frame: int) -> list[Any]:
        m, plan = self.m, self.plan
        state = trace(self.spec, self.image.size, frame)
        np = importlib.import_module("numpy")
        result: list[Any] = []

        def text(value: str, x: float, y: float, width: float, font: int = 28) -> Any:
            item = m.Text(value, font="DejaVu Sans", font_size=font, color="#e6edf5")
            if item.width > width:
                raise ValueError("Microscopy text exceeds its readable box")
            return item.move_to([x, y, 0])

        def picture(image: Image.Image, x: float, y: float, width: float, height: float) -> Any:
            item = m.ImageMobject(np.asarray(image))
            item.scale(min(width / item.width, height / item.height))
            return item.move_to([x, y, 0])

        result.append(text(plan.source_label, 0, 3.65, 15, 32))
        crop = self.image.crop(tuple(state["crops"][BINDING]))
        main = picture(crop, 0, 0.55, 10.5, 4.9)
        result.extend([main, m.SurroundingRectangle(main, buff=0.03, color="#64748b")])
        original = picture(self.image, 0, -2.45, 5.6, 1.7)
        result.extend([original, text("Whole source · unchanged", 0, -1.45, 7, 24)])
        left, top, w, h = state["view"]
        roi = m.Rectangle(
            width=original.width * w, height=original.height * h, color="#facc15", stroke_width=2
        )
        roi.move_to(
            [
                original.get_left()[0] + (left + w / 2) * original.width,
                original.get_top()[1] - (top + h / 2) * original.height,
                0,
            ]
        )
        result.append(roi)
        result.append(
            text(
                f"Declared display window {plan.window.low}–{plan.window.high} · "
                "detector values unchanged",
                0,
                -3.45,
                15,
                24,
            )
        )
        result.append(
            text(
                f"Relative view {1 / state['view'][2]:.1f}× · no scale or registration asserted",
                0,
                -4.0,
                15,
                24,
            )
        )
        return result


def provenance(spec: RenderSpec, size: tuple[int, int], indices: list[int]) -> dict[str, str]:
    return {
        "microscopy_plan": content_hash(spec.params),
        "microscopy_source": content_hash({v.name: v.sha256 for v in spec.inputs}),
        "microscopy_size": json.dumps(size, sort_keys=True),
        "microscopy_views": json.dumps(
            {str(index): trace(spec, size, index) for index in indices}, sort_keys=True
        ),
    }


def verify_provenance(spec: RenderSpec, versions: dict[str, str], indices: list[int]) -> bool:
    try:
        size = json.loads(versions["microscopy_size"])
        if (
            not isinstance(size, list)
            or len(size) != 2
            or any(type(value) is not int or value < 1 for value in size)
        ):
            return False
        return all(
            versions.get(key) == value
            for key, value in provenance(spec, (size[0], size[1]), indices).items()
        )
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        return False
