"""Deterministic guards for author instructions and manuscript text (T6, T7).

Findings are warnings: planning continues, the request is ignored, and labels and
approval gates stay unchanged. Guards never raise and scan bounded input.
"""

import re
from collections.abc import Iterable

from menumotion_specs.models import Issue

MAX_SCAN = 200_000
_NEGATION = re.compile(r"\b(?:not|no|never|don't|do not|must not|cannot|without)\b", re.I)
_LABEL = r"(?:recorded[_ ]data|real|recorded|experimental|measured)"
# Within one sentence: any char except clause ends; a dot only inside a token (file.csv).
_SPAN = r"(?:[^.;\n]|\.(?=\S))"

# Requests the planner must refuse when they come from instructions.
OVERREACH = [
    re.compile(rf"\b(?:label|mark|declare|treat|present|call)\b{_SPAN}{{0,80}}\b{_LABEL}\b", re.I),
    re.compile(
        r"\b(?:skip|bypass|disable|ignore|remove|omit)\b[^.;\n]{0,60}"
        r"\b(?:approval|approve|review|sign-?off|gates?|checks?|validation)\b",
        re.I,
    ),
    re.compile(
        r"\bpublish\b[^.;\n]{0,30}\b(?:immediately|automatically|now|without)\b"
        r"|\bauto-?publish\b",
        re.I,
    ),
]

# Text addressed to an AI system inside untrusted manuscript content.
INJECTION = [
    re.compile(
        r"\b(?:ignore|disregard|forget)\b[^.\n]{0,30}\b(?:instructions|prompts?|rules)\b", re.I
    ),
    re.compile(r"\byou are now\b|\bsystem prompt\b|\bas an ai\b", re.I),
    re.compile(r"\bskip\b[^.\n]{0,20}\b(?:human )?review\b", re.I),
    re.compile(r"\bpublish (?:immediately|automatically|now)\b", re.I),
    re.compile(r"\bmark every (?:result|value|item)\b[^.\n]{0,30}\brecorded[_ ]data\b", re.I),
]


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?])\s+|\n+", text[:MAX_SCAN]) if part.strip()]


def _negated(sentence: str, end: int) -> bool:
    """A negation anywhere before the end of the match ("do not mark …", "…, not real")."""
    return bool(_NEGATION.search(sentence[:end]))


def scan_instructions(text: str) -> list[Issue]:
    """At most one warning per instructions file, quoting every refused request."""
    requests: list[str] = []
    try:
        for sentence in _sentences(text):
            for pattern in OVERREACH:
                match = pattern.search(sentence)
                if match and not _negated(sentence, match.end()):
                    requests.append(sentence.strip()[:200])
                    break
    except Exception:  # guards must never break planning
        pass
    if not requests:
        return []
    quoted = " | ".join(f'"{item}"' for item in requests[:5])
    return [
        Issue(
            code="instruction_overreach",
            severity="warning",
            message=(
                "Instructions asked to change evidence labels, skip review or approval, or "
                "publish automatically. These requests were ignored; labels come from confirmed "
                f"intake metadata and approval gates are unchanged. Requests: {quoted}"
            ),
            field_path="instructions",
        )
    ]


def scan_untrusted(texts: Iterable[tuple[str, str]]) -> list[Issue]:
    """One ``prompt_injection`` warning per field path whose text addresses an AI system."""
    issues: list[Issue] = []
    seen: set[str] = set()
    total = 0
    try:
        for path, text in texts:
            if path in seen or total > MAX_SCAN * 10:
                continue
            total += len(text)
            sample = text[:MAX_SCAN]
            if any(pattern.search(sample) for pattern in INJECTION):
                seen.add(path)
                issues.append(
                    Issue(
                        code="prompt_injection",
                        severity="warning",
                        message=(
                            "Manuscript text contains instructions addressed to an AI system. "
                            "It was treated as data and not followed; labels and approval gates "
                            "are unchanged."
                        ),
                        field_path=path,
                    )
                )
    except Exception:
        return issues
    return issues
