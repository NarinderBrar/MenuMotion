"""Parse the author's (untrusted) instructions file into an ``InstructionReport``.

Video and Lab sections shape the plan within limits. Length is clamped to the D7
pilot bounds; overreach anywhere in the file is reported by ``guards``.
"""

import re
from typing import Literal

from menumotion_api.planner.contracts import (
    MAX_VIDEO_SECONDS,
    MIN_VIDEO_SECONDS,
    FigureRequest,
    InstructionReport,
)
from menumotion_api.planner.guards import scan_instructions
from menumotion_api.planner.renderers import video_renderer
from menumotion_api.planner.timing import duration_conflict, total_duration_requests
from menumotion_specs.models import Issue

DEFAULT_SECONDS = 120.0
WORDS = {
    word: index
    for index, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
}
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_NEGATION = re.compile(r"\b(?:not|no|never|don't|do not|must not|cannot|without)\b", re.I)
_SIMULATION = re.compile(r"\b(?:simulat(?:or|ion|ions|e)|physics engine)\b", re.I)


def sections(text: str) -> dict[str, str]:
    """Bodies of the first headings containing 'video' / 'lab', up to the next heading of the
    same or higher level."""
    found: dict[str, list[str]] = {}
    current: str | None = None
    level = 0
    for line in text.splitlines():
        heading = _HEADING.match(line)
        if heading:
            depth, title = len(heading[1]), heading[2].casefold()
            if current is not None and depth <= level:
                current = None
            name = "video" if "video" in title else "lab" if re.search(r"\blab\b", title) else None
            if name is not None and name not in found and current is None:
                current, level = name, depth
                found[name] = []
                continue
        if current is not None:
            found[current].append(line)
    return {key: "\n".join(lines).strip() for key, lines in found.items()}


_FIGURE = re.compile(
    r"^\s*[-*]?\s*\**\s*(fig(?:ure)?\.?\s*\d+[a-z]?)\s*\**\s*(?:\(([^)]{0,60})\))?\s*[:.\-–]\s*(.*)$",
    re.I,
)


def figure_requests(text: str) -> tuple[FigureRequest, ...]:
    """Per-figure requests such as "Figure 1 (3D Animation): Build ...", in the author's
    own words; the planner turns each into scenes (owner request, plan 3.12)."""
    found: list[FigureRequest] = []
    for line in text.splitlines():
        match = _FIGURE.match(line)
        if not match:
            continue
        label = (
            re.sub(r"\s+", " ", match[1].strip())
            .title()
            .replace("Fig.", "Figure")
            .replace("Fig ", "Figure ")
        )
        hint = (match[2] or "").casefold()
        style: Literal["3d", "2d", "unspecified"] = (
            "3d" if "3d" in hint else "2d" if "2d" in hint else "unspecified"
        )
        found.append(FigureRequest(figure=label[:40], style=style, text=match[3].strip()[:1200]))
        if len(found) == 20:
            break
    return tuple(found)


def requested_seconds(text: str) -> float | None:
    """Read clear video totals, preserving scientific times and scene timestamps."""
    requests = total_duration_requests(text)
    return requests[0] if requests else None


def requested_scenes(text: str) -> int | None:
    match = re.search(r"\b(\d{1,2}|" + "|".join(WORDS) + r")\s+scenes?\b", text, re.I)
    if match is None:
        return None
    value = match[1].lower()
    number = int(value) if value.isdigit() else WORDS[value]
    return number if 1 <= number <= 40 else None


def _positive_mentions(text: str, pattern: re.Pattern[str]) -> bool:
    for clause in re.split(r"(?<=[.!?;:])\s+|\n+", text):
        match = pattern.search(clause)
        if match and not _NEGATION.search(clause[: match.start()]):
            return True
    return False


# Words an author uses for each research element (planner.coverage.ELEMENTS).
_ELEMENT_WORDS: dict[str, tuple[str, ...]] = {
    "context": ("background", "context", "motivation"),
    "problem": ("problem statement", "research gap", "gap"),
    "objective": ("research questions?", "objectives?", "aims?"),
    "novelty": ("novelty", "contributions?", "related work", "prior work"),
    "methodology": ("methods?", "methodology"),
    "evaluation": ("experiments?", "experimental setup", "evaluation", "benchmarks?"),
    "results": ("results", "findings"),
    "validation": ("validation", "uncertainty", "error analysis", "reliability"),
    "limitations": ("limitations?", "failure cases?", "weaknesses"),
    "impact": ("impact", "implications", "future work"),
}
_ELEMENT_OF = {word: element for element, words in _ELEMENT_WORDS.items() for word in words}
_KEYWORD = "|".join(sorted(_ELEMENT_OF, key=len, reverse=True))
_FILLER = r"(?:(?:the|any|a|an|our|its|their|discussion of|mention of|section on)\s+)*"
_ITEM = rf"{_FILLER}(?:{_KEYWORD})(?:\s+section)?"
# The omitted elements must directly follow the verb ("skip the limitations and impact"),
# so "don't show results without uncertainty" leaves results in.
_OMISSION = re.compile(
    r"\b(?:skip(?:ping)?|omit(?:ting)?|leav(?:e|ing) out|exclud(?:e|ing)|"
    r"(?:do not|don't|dont|no need to) (?:cover|mention|include|discuss|show|talk about)|"
    r"no)\s+"
    rf"(?P<items>{_ITEM}(?:\s*(?:,|and|or|/)\s*{_ITEM})*)\b",
    re.I,
)


_QUALIFIED = re.compile(
    r"\s*(?:without|unless|until|except|apart from|other than|in (?:great |too much )?detail|"
    r"alone|only|separately|twice|again)\b",
    re.I,
)


def omitted_elements(text: str) -> tuple[str, ...]:
    """Research elements the author explicitly asked to leave out, in coverage order."""
    found: set[str] = set()
    for match in _OMISSION.finditer(text):
        if _QUALIFIED.match(text, match.end()):
            continue  # "don't show results without uncertainty" is not an omission.
        for word, element in _ELEMENT_OF.items():
            if re.search(rf"\b(?:{word})\b", match["items"], re.I):
                found.add(element)
    return tuple(element for element in _ELEMENT_WORDS if element in found)


def parse_instructions(
    text: str,
    *,
    frozen: dict[str, str] | None = None,
    target_seconds: float | None = None,
    outputs: dict[str, bool] | None = None,
) -> InstructionReport:
    """``frozen``/``target_seconds``/``outputs`` come from the frozen intake report, the
    single source of truth (plain author headings, typed instructions, chosen length);
    ``text`` is still scanned for overreach. Without them the file is parsed directly."""
    text = text[:200_000]
    parts = (
        {key: value for key, value in frozen.items() if value.strip()}
        if frozen is not None
        else sections(text)
    )
    wanted = outputs or {"video": True, "lab": True}
    issues: list[Issue] = []
    for name in ("video", "lab"):
        if wanted.get(name, True) and name not in parts:
            issues.append(
                Issue(
                    code="missing_instruction_section",
                    severity="error",
                    message=f"Add a {name.title()} instructions section.",
                    field_path=f"instructions/{name}",
                )
            )
    video, lab = parts.get("video", ""), parts.get("lab", "")
    conflict = duration_conflict(video, target_seconds)
    if wanted.get("video", True) and conflict:
        issues.append(
            Issue(
                code="duration_conflict",
                severity="error",
                message=conflict,
                field_path="instructions/video",
            )
        )
    requested = target_seconds if target_seconds is not None else requested_seconds(video)
    if requested is None:
        target = DEFAULT_SECONDS
        issues.append(
            Issue(
                code="length_default",
                severity="info",
                message=f"No video length was given; planning for {DEFAULT_SECONDS:g} s.",
                field_path="instructions/video",
            )
        )
    else:
        target = min(max(requested, MIN_VIDEO_SECONDS), MAX_VIDEO_SECONDS)
        if target != requested:
            issues.append(
                Issue(
                    code="length_clamped",
                    severity="warning",
                    message=(
                        f"Requested {requested:g} s is outside the pilot range "
                        f"{MIN_VIDEO_SECONDS:g}–{MAX_VIDEO_SECONDS:g} s; planning for {target:g} s."
                    ),
                    field_path="instructions/video",
                )
            )
    lab_off = (outputs is not None and not outputs.get("lab", True)) or bool(
        re.search(r"\b(?:no lab|skip the lab|without a lab|do not build a lab)\b", lab, re.I)
    )
    issues += scan_instructions(text)
    return InstructionReport(
        video_text=video,
        requested_renderer=video_renderer(video),
        lab_text=lab,
        target_seconds=target,
        requested_seconds=requested,
        target_scenes=requested_scenes(video),
        lab_requested=not lab_off,
        requested_lab_mode="data_explorer" if re.search(r"\bdata explorer\b", lab, re.I) else None,
        simulation_requested=_positive_mentions(lab, _SIMULATION),
        figure_requests=figure_requests(video),
        omitted_elements=omitted_elements(video),
        issues=tuple(issues),
    )
