"""Conservative, dependency-free layout and input checks for reviewed Manim scenes."""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from menumotion_specs.models import Check, RenderSpec

MAX_EQUATION_LENGTH = 2048
MAX_INPUT_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class Tier:
    resolution: tuple[int, int]
    fps: int
    frames: int
    min_font: int


# Owner, 2026-11-20: the storyboard shows each generated scene as one frame per ~5 s
# (rendered internally at 5 fps and sampled); the local render is the full animation
# at 30 fps, still 640x360 until release (2026-11-18).
STORYBOARD_SECONDS_PER_FRAME = 5
TIERS = {
    "still": Tier((960, 540), 30, 1, 24),
    "storyboard": Tier((640, 360), 5, 1, 16),
    "preview": Tier((640, 360), 30, 30, 16),
    "final": Tier((1920, 1080), 30, 60, 48),
}


# Frames per render job. Each job pays for a sandbox start and a scene build, so
# 4 frames at 1080p (the original budget) becomes up to 32 at smaller sizes: every job
# keeps about the same pixel work inside the sandbox deadline (2026-11-16: a 272 s
# preview was ~1,000 jobs of 4 frames each).
BASE_CHUNK_FRAMES = 4
MAX_CHUNK_FRAMES = 32


def storyboard_frames(duration_s: float) -> int:
    """Frames a storyboard preview shows: one per ~5 s, at least one, within one job."""
    return max(1, min(MAX_CHUNK_FRAMES, math.ceil(duration_s / STORYBOARD_SECONDS_PER_FRAME)))


def storyboard_times(duration_s: float, count: int) -> list[float]:
    """Sample times at the middle of each equal window, so a fade-in or fade-out at the
    scene's edges is never judged as a blank frame."""
    return [(index + 0.5) * duration_s / count for index in range(count)]


def chunk_frames(resolution: tuple[int, int] | list[int]) -> int:
    width, height = resolution
    return max(1, min(MAX_CHUNK_FRAMES, BASE_CHUNK_FRAMES * 1920 * 1080 // (width * height)))


def tier_settings(quality: Literal["still", "storyboard", "preview", "final"]) -> Tier:
    return TIERS[quality]


# DejaVu Sans averages about 0.55 em per glyph for mixed text; 0.6 leaves headroom.
# The renderer measures the real width afterwards and refuses any overflow.
AVERAGE_ADVANCE = 0.6
MAX_LINES = 2


def line_chars(width: float, font_size: float) -> int:
    """Characters per wrapped line at this box width and font size."""
    return max(1, math.floor(width / (font_size * AVERAGE_ADVANCE)))


def word_pieces(word: str, limit: int) -> list[str] | None:
    """A word that fits stays whole; a longer one breaks after hyphens or slashes
    ("bio-realistic" -> "bio-", "realistic"). None if a piece still can't fit."""
    if len(word) <= limit:
        return [word]
    pieces: list[str] = []
    current = ""
    for part in re.findall(r"[^-/]+[-/]*|[-/]+", word):
        if current and len(current + part) > limit:
            pieces.append(current)
            current = part
        else:
            current += part
    pieces.append(current)
    return pieces if all(len(piece) <= limit for piece in pieces) else None


def wrap(text: str, width: float, font_size: float) -> list[str] | None:
    """Greedy word wrap shared by validation and rendering; None if a word cannot fit."""
    limit = line_chars(width, font_size)
    lines: list[str] = []
    for paragraph in text.split("\n"):
        current = ""
        for word in paragraph.split():
            pieces = word_pieces(word, limit)
            if pieces is None:
                return None
            for index, piece in enumerate(pieces):
                joiner = " " if index == 0 else ""  # pieces of one word join directly
                candidate = f"{current}{joiner}{piece}" if current else piece
                if len(candidate) <= limit:
                    current = candidate
                else:
                    lines.append(current)
                    current = piece
        lines.append(current)
    return lines


def text_fit(
    text: str,
    width: float,
    height: float,
    font_size: float,
    minimum: int,
    max_lines: int = MAX_LINES,
) -> bool:
    """Fits after word wrapping to at most ``max_lines`` lines with 1.4 line leading."""
    lines = wrap(text, width, font_size) if text.strip() else None
    return (
        lines is not None
        and font_size >= minimum
        and len(lines) <= max_lines
        and len(lines) * font_size * 1.4 <= height
        and all(char.isprintable() or char == "\n" for char in text)
    )


def region_inside(region: object) -> bool:
    """Region is normalized [left, top, width, height], relative to the image."""
    if not isinstance(region, list) or len(region) != 4:
        return False
    if any(type(v) not in (int, float) for v in region):
        return False
    x, y, width, height = region
    return bool(
        all(math.isfinite(v) and 0 <= v <= 1 for v in region)
        and width > 0
        and height > 0
        and x + width <= 1
        and y + height <= 1
    )


# No TeX I/O, macro definitions, packages, environments or shell escapes. Only
# reviewed math commands are accepted; latex still runs inside the offline sandbox.
MATH_COMMANDS = frozenset(
    "frac dfrac tfrac sqrt sum prod int iint lim sin cos tan log ln exp "
    "alpha beta gamma delta epsilon theta lambda mu nu pi rho sigma tau phi psi omega "
    "Gamma Delta Theta Lambda Pi Sigma Phi Psi Omega "
    "left right cdot times div pm mp le leq ge geq ne neq approx equiv infty "
    "partial nabla vec hat bar dot ddot overline underline mathrm mathbf mathit "
    "text quad qquad thinspace operatorname begin end matrix pmatrix bmatrix "
    "cases aligned underbrace overbrace to in notin subset forall exists "
    "langle rangle lvert rvert vert Vert".split()
)


def equation_checks(text: str) -> list[Check]:
    commands = re.findall(r"\\([A-Za-z]+)", text)
    safe = (
        0 < len(text) <= MAX_EQUATION_LENGTH
        and bool(text.strip())
        and all(c.isprintable() or c in "\n\t" for c in text)
        and set(commands) <= MATH_COMMANDS
        and "%" not in text
        and "^^" not in text
        and "\\begin" not in text
        and "\\end" not in text
    )
    return [Check(code="equation_input", passed=safe, message="Bounded math-only LaTeX checked")]


# Pixel text boxes (width, height) per role, shared by validation and rendering.
TEXT_BOXES = {
    "title": lambda w, h: (w * 0.86, h * 0.35),
    "subtitle": lambda w, h: (w * 0.86, h * 0.25),
    "flow": lambda w, h: (w * 0.70, h * 0.70),
    "callout": lambda w, h: (w * 0.28, h * 0.15),
    "stage_title": lambda w, h: (w * 0.86, h * 0.14),
    "sketch_title": lambda w, h: (w * 0.86, h * 0.20),
    "sketch_shot": lambda w, h: (w * 0.86, h * 0.26),
    "sketch_element": lambda w, h: (w * 0.28, h * 0.14),
    "sketch_camera": lambda w, h: (w * 0.28, h * 0.14),
    "sketch_tag": lambda w, h: (w * 0.62, h * 0.14),
}
TEXT_LINES = {"title": MAX_LINES, "subtitle": MAX_LINES, "flow": 1, "callout": MAX_LINES}


# One caption box per stage: the 14-unit row (of 16) split by the stage count.
def _stage_box(count: int) -> Callable[[float, float], tuple[float, float]]:
    return lambda w, h: (w * 0.875 / count * 0.97, h * 0.36)


for _count in range(2, 7):
    TEXT_BOXES[f"stage_label_{_count}"] = _stage_box(_count)
TEXT_LINES.update({"stage_title": 2, **{f"stage_label_{n}": 5 for n in range(2, 7)}})
TEXT_LINES.update(
    {
        "sketch_title": 3,
        "sketch_shot": 4,
        "sketch_element": 2,
        "sketch_camera": 2,
        "sketch_tag": 2,
    }
)
TEXT_SCALE = {"title": 1.6, "subtitle": 1.0, "flow": 1.0, "callout": 1.0}


def layout_checks(spec: RenderSpec) -> list[Check]:
    tier = tier_settings(spec.quality)
    width, height = spec.resolution
    font = tier.min_font
    checks = []

    def fit(
        code: str,
        texts: list[str],
        available_width: float,
        available_height: float,
        max_lines: int = MAX_LINES,
        font_size: float | None = None,
    ) -> None:
        target_font = font if font_size is None else font_size
        failing = [
            t
            for t in texts
            if not text_fit(t, available_width, available_height, target_font, font, max_lines)
        ]
        message = (
            "Text does not fit" if failing else "Text fits"
        ) + " the safe frame at the tier's minimum legible font size"
        if failing:
            # Name the real limits so an automatic repair (or the author) can meet them:
            # a total length target alone can't fix one word longer than a line.
            limit = line_chars(available_width, target_font)
            lines = min(max_lines, max(1, int(available_height // (target_font * 1.4))))
            message += f" ({limit} characters per line, at most {lines} lines"
            long_words = [w for t in failing for w in t.split() if word_pieces(w, limit) is None]
            if long_words:
                message += f"; too long for one line: {', '.join(repr(w) for w in long_words[:3])}"
            message += ")"
        checks.append(Check(code=code, passed=not failing, message=message))

    if spec.template == "stage_sequence@1":
        stages = spec.params.get("stages")
        titles = [str(spec.params["title"])] if spec.params.get("title") else []
        fit("stage_title_fit", titles, *TEXT_BOXES["stage_title"](width, height), 2)
        labels = [str(v) for v in stages] if isinstance(stages, list) else []
        role = f"stage_label_{min(6, max(2, len(labels)))}"
        fit("stage_label_fit", labels, *TEXT_BOXES[role](width, height), 5)
    if spec.template == "concept_sketch@1":
        elements = spec.params.get("elements")
        texts = {
            "sketch_title": [str(spec.params.get("title", ""))],
            "sketch_shot": [str(spec.params["shot"])] if spec.params.get("shot") else [],
            "sketch_element": [str(v) for v in elements] if isinstance(elements, list) else [],
            "sketch_camera": ["Camera: " + str(spec.params["camera"])]
            if spec.params.get("camera")
            else [],
            "sketch_tag": ["CONCEPT SKETCH · 3D comes later"],
        }
        for role, values in texts.items():
            fit(role + "_fit", values, *TEXT_BOXES[role](width, height), TEXT_LINES[role])
    if spec.template == "title_card@1":
        fit(
            "title_fit",
            [str(spec.params.get("title", ""))],
            *TEXT_BOXES["title"](width, height),
            font_size=font * TEXT_SCALE["title"],
        )
        subtitle = spec.params.get("subtitle")
        if subtitle:
            fit("subtitle_fit", [str(subtitle)], *TEXT_BOXES["subtitle"](width, height))
    if spec.template == "flow_chain@1":
        items = spec.params.get("items")
        valid = isinstance(items, list) and 2 <= len(items) <= 6
        checks.append(Check(code="flow_count", passed=valid, message="Flow has two to six items"))
        if isinstance(items, list) and valid:
            box_width, box_height = TEXT_BOXES["flow"](width, height)
            fit("flow_fit", [str(v) for v in items], box_width, box_height / len(items), 1)
    if spec.template == "figure_callout@1":
        if "region" in spec.params:
            checks.append(
                Check(
                    code="callout_region",
                    passed=region_inside(spec.params["region"]),
                    message="Region lies inside the supplied figure",
                )
            )
        callouts = spec.params.get("callouts", [])
        if isinstance(callouts, list):
            fit("callout_fit", [str(v) for v in callouts], *TEXT_BOXES["callout"](width, height))
    return checks


def callout_edge_offsets(count: int, height: float) -> list[float]:
    """Top-to-bottom inset targets along the figure edge, without inferred regions."""
    return [height * (0.5 - (index + 1) / (count + 1)) for index in range(count)]
