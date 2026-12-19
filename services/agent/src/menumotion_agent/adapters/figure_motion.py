"""Camera motion over an author figure (rich video plan C). Pure Python, no Manim.

The figure's pixels are never changed: the video wipes the figure in, then a virtual
camera crops and zooms to one panel per callout, and finally pulls back to the whole
figure with every callout visible. Panels come from blank gutters in the figure's
ink profile, or from the plan's `region` when it gives one.
"""

from collections.abc import Sequence

Box = tuple[float, float, float, float]  # normalized left, top, width, height
FULL: Box = (0.0, 0.0, 1.0, 1.0)

GUTTER_INK = 0.004  # a row/column with less ink than this fraction is blank
MIN_GUTTER = 0.012  # of the figure's size
MIN_PANEL = 0.12  # of the figure's size, per axis
WIPE_S = 1.2
MOVE_S = 0.9
MAX_ZOOM = 2.2  # never crop below 1/MAX_ZOOM of the figure per axis
MARGIN = 0.04  # breathing room around a focused panel
DRIFT_SIDE = 0.62  # crop size for figures without detectable panels (1.6x zoom)


def smooth(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def _spans(profile: Sequence[float]) -> list[tuple[float, float]]:
    """Inked spans along one axis, split at blank gutters, as fractions of the axis."""
    size = len(profile)
    if size == 0:
        return [(0.0, 1.0)]
    gutter = max(1, round(size * MIN_GUTTER))
    spans, start, blank = [], None, 0
    for index, ink in enumerate(profile):
        if ink >= GUTTER_INK:
            if start is None:
                start = index
            blank = 0
        elif start is not None:
            blank += 1
            if blank >= gutter:
                spans.append((start, index - blank + 1))
                start, blank = None, 0
    if start is not None:
        spans.append((start, size - blank))
    kept = [(a / size, b / size) for a, b in spans if (b - a) / size >= MIN_PANEL]
    return kept or [(0.0, 1.0)]


def detect_panels(rows: Sequence[float], columns: Sequence[float]) -> list[Box]:
    """Panels in reading order from per-row and per-column ink fractions."""
    panels = [
        (left, top, right - left, bottom - top)
        for top, bottom in _spans(rows)
        for left, right in _spans(columns)
    ]
    return panels if len(panels) > 1 else [FULL]


def focus_targets(panels: list[Box], count: int, region: Box | None) -> list[Box]:
    """One camera target per callout: the plan's region, else panels in order."""
    if count == 0:
        return []
    if region is not None:
        return [region] * count
    if panels == [FULL]:
        # No clear panels: zoom in and travel left to right across the figure, one
        # stop per callout (reading order for a plot's axis and curve).
        side = DRIFT_SIDE
        if count == 1:
            return [((1 - side) / 2, (1 - side) / 2, side, side)]
        return [((1 - side) * i / (count - 1), (1 - side) / 2, side, side) for i in range(count)]
    return [panels[i % len(panels)] for i in range(count)]


def frame_box(target: Box) -> Box:
    """Crop box around `target` (plus margin) with the figure's own aspect ratio.

    The crop is shown in the figure's display box, so keeping the figure's aspect
    means a zoom never distorts it. Clamped inside the figure and to MAX_ZOOM.
    """
    left, top, width, height = target
    cx, cy = left + width / 2, top + height / 2
    width = max(width * (1 + 2 * MARGIN), 1 / MAX_ZOOM)
    height = max(height * (1 + 2 * MARGIN), 1 / MAX_ZOOM)
    # Same aspect as the figure means equal normalized width and height.
    side = min(1.0, max(width, height))
    left = min(max(0.0, cx - side / 2), 1.0 - side)
    top = min(max(0.0, cy - side / 2), 1.0 - side)
    return (left, top, side, side)


def blend(a: Box, b: Box, k: float) -> Box:
    if k <= 0.0:
        return a
    if k >= 1.0:
        return b
    return tuple(x + (y - x) * k for x, y in zip(a, b, strict=True))  # type: ignore[return-value]


def schedule(duration: float, count: int) -> tuple[float, float, list[float]]:
    """(wipe end, pull-back start, focus start per callout) in seconds."""
    wipe = min(WIPE_S, duration * 0.12)
    back = duration * 0.85 if count else duration
    first = wipe + min(0.6, duration * 0.05)
    span = max(0.0, back - first)
    return wipe, back, [first + span * i / count for i in range(count)]


def camera(t: float, duration: float, targets: list[Box]) -> tuple[Box, int | None]:
    """Camera box (relative to the full figure box) and the focused callout at time t."""
    if not targets:
        return FULL, None
    _, back, starts = schedule(duration, len(targets))
    if t >= back:
        last = targets[-1]
        return blend(last, FULL, smooth((t - back) / MOVE_S)), None
    active = max((i for i, s in enumerate(starts) if t >= s), default=None)
    if active is None:
        return FULL, None
    previous = FULL if active == 0 else targets[active - 1]
    k = smooth((t - starts[active]) / MOVE_S)
    return blend(previous, targets[active], k), active


def callout_alpha(index: int, t: float, duration: float, count: int, still: bool) -> float:
    """Each callout fades in when the camera reaches its panel and then stays."""
    if still:
        return 1.0
    _, _, starts = schedule(duration, count)
    return smooth((t - starts[index]) / 0.5)


def wipe_fraction(t: float, duration: float, still: bool) -> float:
    if still:
        return 1.0
    wipe, _, _ = schedule(duration, 0)
    return smooth(t / wipe) if wipe > 0 else 1.0
