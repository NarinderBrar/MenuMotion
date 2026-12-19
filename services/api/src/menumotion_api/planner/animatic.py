"""Bounded motion sketches: data-only plans, never executable drawing code."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from menumotion_api.llm.types import ClosedModel

Coordinate = Annotated[float, Field(ge=0, le=100)]
Ident = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,47}$")]


class SketchObjectBase(ClosedModel):
    id: Ident
    label: str = Field(min_length=1, max_length=60)
    x: Coordinate
    y: Coordinate
    width: float = Field(gt=0, le=80)
    height: float = Field(gt=0, le=60)
    rotation: float = Field(default=0, ge=-720, le=720)
    accent: bool = False
    detail: Literal["plain", "metal", "glass", "particle", "fluid", "field"] = "plain"


class PrimitiveObject(SketchObjectBase):
    shape: Literal["circle", "box", "capsule", "line", "arrow"]
    # Keep accepting null in saved primitives, while forbidding source references.
    figure_id: None = None


class FigureObject(SketchObjectBase):
    shape: Literal["figure"]
    figure_id: str = Field(min_length=1, max_length=128)


# The provider's JSON schema must enforce the same figure binding as validation.
SketchObject = Annotated[PrimitiveObject | FigureObject, Field(discriminator="shape")]


class Keyframe(ClosedModel):
    at: float = Field(ge=0, le=1)
    value: float = Field(ge=-720, le=720)


class SketchTrack(ClosedModel):
    target: Ident
    property: Literal["x", "y", "rotation", "scale", "opacity"]
    keys: list[Keyframe] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def valid_keys(self) -> "SketchTrack":
        if any(a.at >= b.at for a, b in zip(self.keys, self.keys[1:], strict=False)):
            raise ValueError("Sketch keyframe times must increase")
        limits = {"x": (0, 100), "y": (0, 100), "scale": (0.05, 4), "opacity": (0, 1)}
        low, high = limits.get(self.property, (-720, 720))
        if any(not low <= key.value <= high for key in self.keys):
            raise ValueError("Sketch keyframe value exceeds its property's limits")
        return self


class SketchBeat(ClosedModel):
    at: float = Field(ge=0, le=1)
    text: str = Field(min_length=1, max_length=180)


class MotionSketch(ClosedModel):
    description: str = Field(min_length=1, max_length=400)
    objects: list[SketchObject] = Field(min_length=1, max_length=20)
    tracks: list[SketchTrack] = Field(min_length=1, max_length=24)
    beats: list[SketchBeat] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def valid_targets(self) -> "MotionSketch":
        ids = [item.id for item in self.objects]
        if len(ids) != len(set(ids)):
            raise ValueError("Sketch object IDs must be unique")
        bindings = [(track.target, track.property) for track in self.tracks]
        if len(bindings) != len(set(bindings)) or any(target not in ids for target, _ in bindings):
            raise ValueError("Sketch tracks require unique properties on existing objects")
        if any(a.at >= b.at for a, b in zip(self.beats, self.beats[1:], strict=False)):
            raise ValueError("Sketch beats must advance in time")
        if not any(len({key.value for key in track.keys}) > 1 for track in self.tracks):
            raise ValueError("A motion sketch needs a changing visual action")
        return self
