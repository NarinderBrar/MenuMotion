"""Voice-driven scene timing (rich video plan item A, 2026-11-15).

The AI voice speaks each scene at natural speed. New jobs preserve the planned hold
and extend it when speech plus a pause needs longer. Historical jobs retain their
speech-only timing policy. Scenes are laid end to end from 0 s. The Kokoro
sandbox (infra/tts/tts_sandbox.py) mirrors these constants; the API recomputes the
layout from the reported speech lengths and accepts only an exact match.
"""

import math
from typing import Any

from menumotion_api.planner.contracts import MAX_VIDEO_SECONDS

TAIL_S = 0.8  # pause after speech before the next scene
MIN_SCENE_S = 4.0
# The final tier renders at 30 fps with at most 1,800 frames per scene.
MAX_SCENE_S = 60.0
FRAME_RATE = 15  # whole preview frames; also whole frames at the 30 fps final tier


def scene_frames(
    speech_s: float, planned_s: float, has_text: bool, preserve_planned: bool = False
) -> int:
    """Whole-frame speech/hold length, with planned holds preserved by the new policy."""
    wanted = speech_s + TAIL_S if has_text else planned_s
    if preserve_planned:
        wanted = max(wanted, planned_s)
    frames = math.ceil(round(wanted * FRAME_RATE, 6))
    return max(frames, round(MIN_SCENE_S * FRAME_RATE))


def natural_layout(
    lines: list[dict[str, Any]],
    speech: dict[str, float],
    *,
    preserve_planned: bool = False,
) -> list[dict[str, Any]]:
    """Contiguous [{scene_id, start, end}] for `lines` given each spoken scene's length.

    Raises ValueError when a scene or the whole video exceeds its limit.
    """
    timeline, cursor = [], 0
    for line in lines:
        has_text = bool(line["text"].strip())
        frames = scene_frames(
            speech.get(line["scene_id"], 0.0), line["planned_s"], has_text, preserve_planned
        )
        if frames > MAX_SCENE_S * FRAME_RATE:
            raise ValueError(
                f"Scene {line['scene_id']} needs {frames / FRAME_RATE:.1f} s; "
                f"split it so each scene is at most {MAX_SCENE_S:g} s"
            )
        timeline.append(
            {
                "scene_id": line["scene_id"],
                # Exact multiples of 1/FRAME_RATE; JSON and jsonb keep them bit-exact.
                "start": cursor / FRAME_RATE,
                "end": (cursor + frames) / FRAME_RATE,
            }
        )
        cursor += frames
    if cursor > MAX_VIDEO_SECONDS * FRAME_RATE:
        raise ValueError(
            f"Narration needs {cursor / FRAME_RATE:.0f} s; the limit is {MAX_VIDEO_SECONDS:g} s"
        )
    return timeline


def natural_lines(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Timing-free voice job lines: every scene, in order, with its planned hold."""
    return [
        {
            "scene_id": scene["id"],
            "text": scene["narration"]["text"],
            "planned_s": round(
                float(scene["narration"]["end"]) - float(scene["narration"]["start"]), 6
            ),
        }
        for scene in document["storyboard"]["scenes"]
    ]


def draft_timeline(document: dict[str, Any]) -> list[dict[str, Any]]:
    """The draft's own scene timing, comparable to a voiced timeline."""
    return [
        {
            "scene_id": scene["id"],
            "start": float(scene["narration"]["start"]),
            "end": float(scene["narration"]["end"]),
        }
        for scene in document["storyboard"]["scenes"]
    ]


def retimed(document: dict[str, Any], timeline: list[dict[str, Any]]) -> dict[str, Any]:
    """A copy of `document` whose scene narration timing follows `timeline`."""
    by_id = {item["scene_id"]: item for item in timeline}
    scenes = []
    for scene in document["storyboard"]["scenes"]:
        item = by_id[scene["id"]]
        narration = {**scene["narration"], "start": item["start"], "end": item["end"]}
        scenes.append({**scene, "narration": narration})
    return {**document, "storyboard": {**document["storyboard"], "scenes": scenes}}
