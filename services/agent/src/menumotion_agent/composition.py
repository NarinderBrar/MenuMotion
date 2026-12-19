"""Bounded, deterministic composition contract and narration timeline (no TTS)."""

import hashlib
import math
import re
from pathlib import Path
from typing import Literal

from menumotion_api.planner.animatic import MotionSketch
from menumotion_api.planner.contracts import MAX_VIDEO_SECONDS
from pydantic import BaseModel, ConfigDict, Field, model_validator

from menumotion_specs.models import Issue, SceneSpec

FPS = 15
# Rendered plates arrive at up to 30 fps; the video-length rule (MAX_VIDEO_SECONDS,
# 480 s since 2026-11-15) sets the input cap, plus the voiceover and figure images.
PLATE_FPS = 30
MAX_INPUTS = int(MAX_VIDEO_SECONDS * PLATE_FPS) + 1 + 30 * 20
WIDTH, HEIGHT = 640, 394
MAX_OUTPUT = 384 * 1024 * 1024  # room for a 480 s 1080p30 final (owner decision 2026-11-15)
MAX_INPUT_TOTAL = 2 * 1024 * 1024 * 1024
BADGE_HEIGHT = 34


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Segment(Strict):
    start: float = Field(ge=0, le=1800)
    end: float = Field(gt=0, le=1800)
    text: str = Field(max_length=16000)

    @model_validator(mode="after")
    def ordered(self) -> "Segment":
        if self.end <= self.start:
            raise ValueError("Segment must have positive duration")
        return self


class Input(Strict):
    name: str = Field(pattern=r"^((plate|figure)-[0-9]+-[0-9]+\.png|voiceover\.wav)$")
    sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    size_bytes: int = Field(gt=0, le=64 * 1024 * 1024)


class Clip(Strict):
    scene: SceneSpec
    frames: list[str] = Field(default_factory=list, max_length=5400)
    fps: int = Field(ge=1, le=60)
    duration: float = Field(gt=0, le=180)
    audio_start: float | None = Field(default=None, ge=0, le=1800)
    motion: MotionSketch | None = None
    figures: dict[str, str] = Field(default_factory=dict, max_length=20)
    stretch: bool = False

    @model_validator(mode="after")
    def valid_visual(self) -> "Clip":
        if self.motion is None and not self.frames:
            raise ValueError("A clip requires frames or an approved motion plan")
        if self.motion:
            required = {obj.figure_id for obj in self.motion.objects if obj.figure_id}
            if required != set(self.figures) or self.frames:
                raise ValueError("Motion figure bindings must exactly match the approved objects")
        elif self.figures:
            raise ValueError("Figure bindings require a motion plan")
        return self


def runtime_version() -> str:
    from menumotion_api import preview_stamp
    from menumotion_api.planner import animatic

    assert animatic.__file__ is not None

    sources = [
        Path(__file__),
        Path(__file__).with_name("compose_sandbox.py"),
        Path(preview_stamp.__file__),
        Path(__file__).with_name("motion_renderer.py"),
        Path(animatic.__file__),
    ]
    return "sha256:" + hashlib.sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()


class Composition(Strict):
    version: Literal["compose-v1"] = "compose-v1"
    runtime: str = Field(default_factory=runtime_version)
    clips: list[Clip] = Field(min_length=1, max_length=30)
    inputs: list[Input] = Field(default_factory=list, max_length=MAX_INPUTS)
    issues: list[Issue] = Field(default_factory=list)
    recording_provenance: str | None = Field(default=None, max_length=8192)
    profile: Literal["legacy", "final"] = "legacy"
    # Owner decision 2026-11-15: the evidence strip and "AI voice" tag are burned in for
    # review renders only. A final-quality render carries them in metadata and the
    # review page, not in the picture.
    badges: bool = True

    @property
    def fps(self) -> int:
        return 30 if self.profile == "final" else FPS

    @property
    def width(self) -> int:
        return 1920 if self.profile == "final" else WIDTH

    @property
    def height(self) -> int:
        return 1080 if self.profile == "final" else HEIGHT

    @property
    def picture_height(self) -> int:
        return self.height - BADGE_HEIGHT if self.badges else self.height

    @model_validator(mode="after")
    def bounded(self) -> "Composition":
        if self.runtime != runtime_version():
            raise ValueError("Composition runtime differs; rebuild services and composition images")
        names = [item.name for item in self.inputs]
        expected = [name for clip in self.clips for name in clip.frames]
        expected.extend(name for clip in self.clips for name in clip.figures.values())
        if any(clip.audio_start is not None for clip in self.clips):
            expected.append("voiceover.wav")
        if len(names) != len(set(names)) or set(names) != set(expected):
            raise ValueError("Composition input set differs")
        if sum(item.size_bytes for item in self.inputs) > MAX_INPUT_TOTAL:
            raise ValueError("Composition inputs exceed 2 GiB")
        if sum(clip.duration for clip in self.clips) > MAX_VIDEO_SECONDS:
            raise ValueError(f"Composition exceeds {MAX_VIDEO_SECONDS:g} seconds")
        return self


def whole_frames(seconds: float) -> float:
    """Round up to whole frames, ignoring float noise (14.333...*15 is 215, not 216)."""
    return math.ceil(round(seconds * FPS, 6)) / FPS


def normalized(text: str) -> str:
    return " ".join(re.findall(r"\w+|[^\w\s.,!?;:]", text.casefold()))


def timing(scene: SceneSpec, segments: list[Segment]) -> tuple[float, float | None, list[Issue]]:
    narration = scene.narration
    warnings = []
    if narration.source == "voiceover":
        segment = next(
            (item for item in segments if abs(item.start - narration.start) < 0.001), None
        )
        if segment is None:
            raise ValueError("Voiceover scene has no matching recording segment start")
        duration = segment.end - segment.start
        if normalized(narration.text) != normalized(segment.text):
            warnings.append(
                Issue(
                    code="narration_recording_mismatch",
                    severity="warning",
                    message="Narration wording no longer matches the uploaded recording transcript",
                    field_path=f"storyboard.scenes.{scene.id}.narration.text",
                )
            )
        return whole_frames(duration), segment.start, warnings
    # An AI voice (or any recording) timed to this scripted scene's start voices it for
    # the scene's planned time; the track holds silence after the speech.
    segment = next((item for item in segments if abs(item.start - narration.start) < 0.001), None)
    if narration.source == "script" and segment is not None:
        planned = max(1.0, narration.end - narration.start)
        return whole_frames(planned), segment.start, warnings
    # Without a recording, a scene lasts its planned time (the timing the author reviewed
    # in the workspace and the length they asked for). A words-per-minute guess cut the
    # microbots video from 180 s to 134 s.
    duration = max(1.0, narration.end - narration.start)
    return whole_frames(duration), None, warnings


def timestamp(seconds: float) -> str:
    millis = round(seconds * 1000)
    hours, millis = divmod(millis, 3600000)
    minutes, millis = divmod(millis, 60000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02}.{millis:03}"


def captions(composition: Composition) -> str:
    lines = ["WEBVTT", ""]
    start = 0.0
    for index, clip in enumerate(composition.clips):
        # Escape WebVTT markup, normalize newlines and prevent cue injection.
        text = " ".join(clip.scene.narration.text.split())
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if text:
            lines.extend(
                [
                    str(index + 1),
                    f"{timestamp(start)} --> {timestamp(start + clip.duration)}",
                    text,
                    "",
                ]
            )
        start += clip.duration
    return "\n".join(lines) + "\n"
