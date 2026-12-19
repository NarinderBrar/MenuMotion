"""Deterministic total-duration requests and pre-generation timing checks."""

import math
import re
from collections.abc import Sequence
from typing import NamedTuple

from menumotion_api.planner.contracts import ProposedScene

# Planned timelines allow rounding and short editorial holds, not a different length.
TIMING_TOLERANCE_FRACTION = 0.05
TIMING_TOLERANCE_SECONDS = 2.0
MAX_NARRATION_WPS = 2.6

_AMOUNT = r"(?P<value>\d+(?:\.\d+)?)\s*[-–]?\s*(?P<unit>seconds?|secs?|s|minutes?|mins?)\b"
_TOTAL = re.compile(
    r"\b(?:(?:target\s+video|(?:total|overall|video)\s+(?:duration|length))"
    r"\s*(?:[:=]|is|of)?\s*|(?:video|film)\s+(?:should\s+|must\s+)?"
    r"(?:last|lasts|be|of|is)\s+)" + _AMOUNT,
    re.I,
)
_VIDEO = re.compile(
    r"\b" + _AMOUNT + r"\s+(?:(?:long|cinematic|scientific|detailed|realistic|3d|2d)\s+)*"
    r"(?:video|film|animation)\b",
    re.I,
)
_LEADING = re.compile(r"^\s*(?:target\s*:\s*)?" + _AMOUNT + r"(?=\s*[,.;\n]|\s*$)", re.I)
_CLOCK = re.compile(r"^\s*(?:target\s*:\s*)?([0-9]):([0-5]\d)\b(?=\s*[,.;\n]|\s*$)", re.I)


class TimingInput(NamedTuple):
    id: str
    duration_s: float
    narration: str


def total_duration_requests(text: str) -> tuple[float, ...]:
    """Only explicit totals; scientific times and scene/shot timestamps are data."""
    text = "\n".join(
        clause
        for clause in re.split(r"(?<=[.!?;])\s+|\n+", text)
        if not re.match(
            r"\s*[-*#\s]*(?:(?:each|first|last)\s+)?(?:scene|shot|fig(?:ure)?\.?)\b", clause, re.I
        )
        and not re.search(
            r"\b(?:do not|don't|never|at least|at most|up to|less than|more than|between)\b"
            r"|\d\s*(?:-|–|to)\s*\d",
            clause,
            re.I,
        )
    )
    found: list[tuple[int, float]] = []
    for pattern in (_TOTAL, _VIDEO, _LEADING):
        for match in pattern.finditer(text):
            value = float(match["value"])
            if math.isfinite(value):
                found.append(
                    (match.start(), value * (60 if match["unit"].lower().startswith("m") else 1))
                )
    clock = _CLOCK.match(text)
    if clock:
        found.append((clock.start(), float(int(clock[1]) * 60 + int(clock[2]))))
    return tuple(dict.fromkeys(value for _, value in sorted(found)))


def duration_conflict(text: str, target: float | None) -> str | None:
    requests = total_duration_requests(text)
    if len(requests) <= 1 and (not requests or target is None or requests[0] == target):
        return None
    written = ", ".join(f"{value:g} s" for value in requests)
    selected = f"Selected video duration is {target:g} s. " if target is not None else ""
    return (
        f"{selected}The Video prompt requests {written}. Choose one total in Preferences "
        "and edit the Video prompt to agree before creating the storyboard."
    )


def timing_problems(scenes: Sequence[ProposedScene | TimingInput], target: float) -> list[str]:
    """Check planned speech and contiguous scene intervals before code/style calls.

    Measured voice length and composition timing must still be checked after synthesis.
    """
    total = sum(scene.duration_s for scene in scenes)
    tolerance = max(TIMING_TOLERANCE_SECONDS, target * TIMING_TOLERANCE_FRACTION)
    problems = []
    if abs(total - target) > tolerance:
        problems.append(
            f"Planned scenes total {total:g} s; selected duration is {target:g} s "
            f"(tolerance ±{tolerance:g} s). Revise scene timing before generating animation."
        )
    for scene in scenes:
        words = len(scene.narration.split())
        if words > scene.duration_s * MAX_NARRATION_WPS:
            problems.append(
                f"Scene {scene.id} has {words} narration words in {scene.duration_s:g} s, "
                f"exceeding {MAX_NARRATION_WPS:g} words/s. Revise narration or timing "
                "before generating animation."
            )
    return problems


MIN_SCENE_SECONDS = 2.0


def rebalance(
    scenes: Sequence[ProposedScene], target: float
) -> tuple[list[ProposedScene], list[str]]:
    """Give scenes whose narration is slightly too fast the time they need.

    Time comes first from the allowed total tolerance, then from scenes with spare time
    (above both their own speech time and MIN_SCENE_SECONDS). Words are never changed,
    speech is never sped up and the total never leaves its tolerance. When the overrun
    cannot be covered, the scenes are returned unchanged and timing_problems reports it.
    Durations stay on a 0.1 s grid.
    """

    def tenths(value: float) -> int:
        return round(value * 10)

    def needed(scene: ProposedScene) -> int:
        return math.ceil(len(scene.narration.split()) / MAX_NARRATION_WPS * 10 - 1e-9)

    durations = [tenths(s.duration_s) for s in scenes]
    deficits = [max(0, needed(s) - d) for s, d in zip(scenes, durations, strict=True)]
    shortfall = sum(deficits)
    if not shortfall:
        return list(scenes), []
    tolerance = tenths(max(TIMING_TOLERANCE_SECONDS, target * TIMING_TOLERANCE_FRACTION))
    growth = max(0, tenths(target) + tolerance - sum(durations))
    spare = [
        0 if deficits[i] else max(0, durations[i] - max(needed(s), tenths(MIN_SCENE_SECONDS)))
        for i, s in enumerate(scenes)
    ]
    if shortfall > growth + sum(spare):
        return list(scenes), []
    from_total = min(shortfall, growth)
    remaining = shortfall - from_total
    donors = []
    for i in sorted(range(len(scenes)), key=lambda i: (-spare[i], i)):
        if not remaining:
            break
        take = min(spare[i], remaining)
        if take:
            durations[i] -= take
            remaining -= take
            donors.append(f"{scenes[i].id} −{take / 10:g} s")
    notes = []
    for i, deficit in enumerate(deficits):
        if deficit:
            durations[i] += deficit
            notes.append(f"{scenes[i].id} +{deficit / 10:g} s")
    adjusted = [
        s.model_copy(update={"duration_s": d / 10}) for s, d in zip(scenes, durations, strict=True)
    ]
    source = ", ".join(donors) if donors else "within the total's tolerance"
    return adjusted, [
        "Scene timing adjusted so narration fits at normal speed: "
        + ", ".join(notes)
        + f" (from {source})."
    ]
