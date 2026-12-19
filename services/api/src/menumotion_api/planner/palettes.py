"""Hand-picked palette families, chosen in code so every video gets a new look.

Owner, 2026-11-20 (token plan Step 3, items 6-8): models kept returning the same safe
dark-navy Okabe-Ito palette, so the palette is no longer the model's choice. One family
is picked per project from the author's Look preference, the paper's field and a
project seed, skipping the palettes of the owner's last few projects. The style model
then writes only the direction (motion, composition, mood) inside it.

Every family meets text contrast of 7:1 or better (foreground on background) and 3:1 or
better for each of its four accents on the background, and its accents stay apart under
normal vision and simulated protanopia, deuteranopia and tritanopia (`separation` of 8
or more). Tests check every entry.
"""

import hashlib
import math
from dataclasses import dataclass
from typing import Literal

Look = Literal["surprise", "light", "dark", "paper"]
Mood = Literal["any", "warm", "cool", "muted", "vivid"]

FIELDS = ("biology", "chemistry", "physics", "engineering", "medicine", "earth", "computing")


@dataclass(frozen=True)
class Palette:
    id: str
    tone: Literal["light", "dark"]
    moods: frozenset[str]
    fields: frozenset[str]
    background: str
    foreground: str
    accents: tuple[str, ...]
    font: str = "DejaVu Sans"


def _p(
    id: str,
    tone: Literal["light", "dark"],
    moods: str,
    fields: str,
    background: str,
    foreground: str,
    accents: str,
    font: str = "DejaVu Sans",
) -> Palette:
    return Palette(
        id,
        tone,
        frozenset(moods.split()),
        frozenset(fields.split()),
        background,
        foreground,
        tuple(accents.split()),
        font,
    )


PALETTES: tuple[Palette, ...] = (
    # Dark families.
    _p("midnight-okabe", "dark", "cool", "physics engineering computing",
       "#0B1220", "#F2F4F8", "#56B4E9 #E69F00 #F0E442 #CC79A7"),
    _p("graphite-tol", "dark", "muted cool", "computing engineering physics",
       "#1B1D22", "#EDEDED", "#4477AA #EE6677 #CCBB44 #66CCEE"),
    _p("deep-teal", "dark", "cool vivid", "biology earth chemistry",
       "#06201F", "#E8F4F2", "#5FD3C6 #F2A65A #E5E059 #C792EA"),
    _p("aubergine", "dark", "warm vivid", "chemistry medicine biology",
       "#1E1229", "#F5EEF8", "#FFB000 #648FFF #DC267F #7FD4C1"),
    _p("forest-night", "dark", "warm", "biology earth",
       "#0F1A12", "#EEF5EC", "#A6D96A #74ADD1 #F46D43 #E6F598"),
    _p("ocean-ink", "dark", "cool vivid", "earth physics biology",
       "#081A2B", "#EAF2FA", "#4FC3F7 #FFB74D #81C784 #F06292"),
    _p("charcoal-ember", "dark", "warm", "engineering chemistry physics",
       "#181514", "#F4EFEA", "#F28E2B #4E79A7 #59A14F #EDC948"),
    _p("slate-cool", "dark", "cool muted", "medicine computing earth",
       "#152028", "#E6EEF3", "#76D7C4 #F7DC6F #F1948A #BB8FCE"),
    _p("cocoa", "dark", "warm muted", "biology chemistry medicine",
       "#1F1712", "#F6EEE6", "#E8A33D #5DA9E9 #9CCC65 #E57373"),
    _p("navy-vivid", "dark", "vivid cool", "physics computing engineering",
       "#0A0F2C", "#F0F3FF", "#00B3FF #FF8A00 #FFD600 #FF4FA0"),
    _p("plum-muted", "dark", "muted warm", "medicine biology",
       "#231A26", "#EFE7F0", "#C3A6D9 #E3B778 #8FC1B5 #E59A9A"),
    _p("steel-mono", "dark", "muted cool", "engineering computing",
       "#16191D", "#E9ECEF", "#8AB4F8 #FDD663 #81C995 #F28B82"),
    # Light families.
    _p("paper-okabe", "light", "muted", "biology medicine chemistry physics",
       "#FBFAF7", "#1C1C1C", "#0072B2 #D55E00 #007A5A #A8558A", "DejaVu Serif"),
    _p("cream-tol", "light", "warm muted", "biology earth medicine",
       "#FFF8EC", "#22201C", "#33669A #AA3377 #1E7A2E #2A7F9E", "DejaVu Serif"),
    _p("snow-ibm", "light", "vivid cool", "computing engineering physics",
       "#FFFFFF", "#161616", "#0F62FE #DA1E28 #198038 #B28600"),
    _p("mist-blue", "light", "cool", "medicine physics computing",
       "#F1F6FB", "#14222E", "#1F5A96 #C2410C #15803D #9333EA"),
    _p("sand-warm", "light", "warm", "earth chemistry engineering",
       "#F7F1E5", "#2A2118", "#9A3412 #1D4ED8 #15803D #A21CAF"),
    _p("sage-light", "light", "muted warm", "biology earth",
       "#EEF3EC", "#1D2A1F", "#2F6B3A #2F5DA8 #8A5A00 #7A3E8E"),
    _p("lavender-light", "light", "cool muted", "medicine chemistry biology",
       "#F5F2FA", "#221B2E", "#5B3E96 #C05621 #1F7A6D #2B6CB0"),
    _p("porcelain-vivid", "light", "vivid", "chemistry engineering physics",
       "#FAFBFF", "#101322", "#0061FF #E5530A #00875A #7B1FA2"),
    _p("linen-muted", "light", "muted warm", "earth biology medicine",
       "#F4EFE9", "#2B2622", "#A0522D #5B7F4A #8E5A8A #B07D2B", "DejaVu Serif"),
    _p("ice-cool", "light", "cool", "physics earth engineering",
       "#EFF8FA", "#0F2A33", "#332288 #117733 #1A85FF #AA3377"),
    _p("peach-warm", "light", "warm vivid", "medicine biology chemistry",
       "#FFF3EA", "#2A1A12", "#CC6677 #882255 #E66100 #4477AA"),
    _p("chalk-mono", "light", "muted", "computing physics engineering",
       "#F7F7F5", "#1A1A1A", "#4477AA #CC6677 #997700 #332288"),
)  # fmt: skip

BY_ID = {palette.id: palette for palette in PALETTES}
BY_BACKGROUND = {palette.background.upper(): palette.id for palette in PALETTES}
RECENT_LIMIT = 5

# Words that place a paper in a field, for the field tag. Plain and deterministic.
FIELD_WORDS = {
    "biology": ("cell", "protein", "dna", "rna", "gene", "enzyme", "bacteria", "tissue",
                "organism", "neuron", "molecular", "origami", "kinesin", "motor protein"),
    "chemistry": ("catalyst", "reaction", "synthesis", "molecule", "polymer", "solvent",
                  "chemical", "electrochem", "crystal"),
    "physics": ("quantum", "optical", "laser", "photon", "magnetic", "field", "plasma",
                "particle", "wave", "spectroscopy"),
    "engineering": ("robot", "device", "fabricat", "actuator", "sensor", "circuit",
                    "control", "microbot", "manufactur"),
    "medicine": ("patient", "clinical", "tumour", "tumor", "drug", "therapy", "disease",
                 "diagnos", "cancer", "imaging"),
    "earth": ("climate", "ocean", "soil", "geolog", "atmospher", "ecolog", "river",
              "glacier", "species"),
    "computing": ("algorithm", "neural network", "learning", "dataset", "model training",
                  "software", "compute", "gradient"),
}  # fmt: skip


def paper_field(text: str) -> str | None:
    """The field whose words appear most in the brief, or None when nothing matches."""
    lowered = text.lower()
    scores = {
        field: sum(lowered.count(word) for word in words) for field, words in FIELD_WORDS.items()
    }
    best = max(scores, key=lambda field: scores[field])
    return best if scores[best] else None


def recent_palette_ids(backgrounds: list[str]) -> list[str]:
    """Library ids of the owner's recent projects, recognised by their background."""
    return [BY_BACKGROUND[value.upper()] for value in backgrounds if value.upper() in BY_BACKGROUND]


def pick_palette(
    seed: str,
    *,
    look: Look = "surprise",
    mood: Mood = "any",
    field: str | None = None,
    recent: list[str] | tuple[str, ...] = (),
) -> Palette:
    """One deterministic palette per seed (the project id). Narrows by look and mood,
    prefers the paper's field, and skips the last RECENT_LIMIT palettes when anything
    else is left. "paper" keeps a light, print-like family."""
    candidates = list(PALETTES)
    if look in ("light", "paper"):
        candidates = [p for p in candidates if p.tone == "light"]
    elif look == "dark":
        candidates = [p for p in candidates if p.tone == "dark"]
    if look == "paper":
        printed = [p for p in candidates if "muted" in p.moods or p.font == "DejaVu Serif"]
        candidates = printed or candidates
    if mood != "any":
        candidates = [p for p in candidates if mood in p.moods] or candidates
    skip = set(list(recent)[:RECENT_LIMIT])
    fresh = [p for p in candidates if p.id not in skip] or candidates
    if field:
        fitting = [p for p in fresh if field in p.fields]
        fresh = fitting or fresh
    digest = int(hashlib.sha256(seed.encode()).hexdigest(), 16)
    return sorted(fresh, key=lambda p: p.id)[digest % len(fresh)]


# --- Accessibility checks (used by tests and by `checked`) -------------------------


def _channels(hex_colour: str) -> tuple[float, float, float]:
    value = hex_colour.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return r, g, b


def _linear(channel: float) -> float:
    return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4


def luminance(hex_colour: str) -> float:
    r, g, b = (_linear(c) for c in _channels(hex_colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


# Machado et al. (2009) full-severity simulation matrices, applied in linear RGB.
CVD = {
    "protanopia": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216),
                   (-0.003882, -0.048116, 1.051998)),
    "deuteranopia": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413),
                     (-0.011820, 0.042940, 0.968881)),
    "tritanopia": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602),
                   (0.004733, 0.691367, 0.303900)),
}  # fmt: skip


def _lab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = (min(1.0, max(0.0, c)) for c in rgb)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def _simulate(hex_colour: str, kind: str | None) -> tuple[float, float, float]:
    linear = tuple(_linear(c) for c in _channels(hex_colour))
    if kind is None:
        return linear  # type: ignore[return-value]
    m = CVD[kind]
    return tuple(sum(m[row][i] * linear[i] for i in range(3)) for row in range(3))  # type: ignore[return-value]


def separation(accents: tuple[str, ...]) -> float:
    """Smallest Lab distance between any two accents, under normal vision and each
    simulated colour-vision deficiency. Larger is easier to tell apart."""
    smallest = math.inf
    for kind in (None, *CVD):
        labs = [_lab(_simulate(colour, kind)) for colour in accents]
        for i, a in enumerate(labs):
            for b in labs[i + 1 :]:
                smallest = min(smallest, math.dist(a, b))
    return smallest
