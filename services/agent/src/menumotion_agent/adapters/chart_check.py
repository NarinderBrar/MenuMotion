"""Exact, ordered artist/source comparisons without NumPy or Matplotlib imports."""

import hashlib
import math
import struct
from collections.abc import Sequence
from typing import Any

from menumotion_api.evidence.derived import fit_saturating
from menumotion_api.results.npz import Array

from menumotion_specs.models import Check, RenderSpec

Points = list[tuple[float, float]]
Series = list[Points]


def arrays_hash(series: Series) -> str:
    raw = bytearray(struct.pack("<I", len(series)))
    for points in series:
        raw.extend(struct.pack("<I", len(points)))
        for x, y in points:
            raw.extend(struct.pack("<dd", x, y))
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def compare_plotted(actual: Series, expected: Series) -> Check:
    return Check(
        code="plotted_values",
        passed=actual == expected,
        message="Artist values exactly match selected source rows and deterministic overlays",
    )


def extract_artists(artists: Sequence[Any]) -> Series:
    result: Series = []
    for artist in artists:
        if hasattr(artist, "get_gid") and artist.get_gid() == "menumotion-band":
            paths = artist.get_paths()
            if not paths:
                result.extend([[], []])
                continue
            if len(paths) != 1:
                raise ValueError("Band must be one continuous source polygon")
            vertices = paths[0].vertices
            count = (len(vertices) - 3) // 2
            if len(vertices) != 2 * count + 3 or count < 1:
                raise ValueError("Unexpected band polygon")
            low = [(float(x), float(y)) for x, y in vertices[1 : count + 1]]
            high = [(float(x), float(y)) for x, y in vertices[count + 2 : -1]][::-1]
            if (
                tuple(vertices[0]) != high[0]
                or tuple(vertices[count + 1]) != high[-1]
                or tuple(vertices[-1]) != high[0]
            ):
                raise ValueError("Unexpected band endpoints")
            result.extend([low, high])
        elif hasattr(artist, "get_offsets"):
            result.append([(float(p[0]), float(p[1])) for p in artist.get_offsets()])
        else:
            result.append(
                [
                    (float(x), float(y))
                    for x, y in zip(artist.get_xdata(), artist.get_ydata(), strict=True)
                ]
            )
    return result


def selected_rows(columns: dict[str, Array], spec: RenderSpec) -> list[int]:
    """Validate numeric coordinates and filter source rows by equality/one-of."""
    params = spec.params
    x_name, y_name = str(params["x"]), str(params["y"])
    names = [x_name, y_name]
    band = params.get("band", [])
    assert isinstance(band, list)
    names.extend(str(v) for v in band)
    group = params.get("group_by")
    filters = params.get("filter", {})
    assert isinstance(filters, dict)
    required = [*names, *filters, *([str(group)] if group is not None else [])]
    if any(name not in columns for name in required):
        raise ValueError("Unknown result column")
    if any(any(type(v) is not float for v in columns[name]) for name in names):
        raise ValueError("Chart coordinates must be numeric")
    rows = [
        i
        for i in range(len(columns[x_name]))
        if all(
            columns[key][i] in value if isinstance(value, list) else columns[key][i] == value
            for key, value in filters.items()
        )
    ]
    if not rows:
        raise ValueError("No selected data")
    return rows


def grouped_rows(columns: dict[str, Array], spec: RenderSpec) -> list[tuple[str, list[int]]]:
    rows = selected_rows(columns, spec)
    group = spec.params.get("group_by")
    x_name = str(spec.params["x"])
    groups: dict[str, list[int]] = {}
    for i in rows:
        key = repr(columns[str(group)][i]) if group is not None else ""
        groups.setdefault(key, []).append(i)
    return [
        (key, sorted(indices, key=lambda i: columns[x_name][i]))
        for key, indices in sorted(groups.items())
    ]


def selected_series(columns: dict[str, Array], spec: RenderSpec, frame: int) -> Series:
    """Ordered lines, band boundaries and fits with absolute-frame reveals."""
    from menumotion_agent.adapters.priority_charts import TEMPLATES, expected

    if spec.template in TEMPLATES:
        return expected(columns, spec, frame)
    params = spec.params
    x_name, y_name = str(params["x"]), str(params["y"])
    band = params.get("band", [])
    assert isinstance(band, list)
    ordered = grouped_rows(columns, spec)
    progress = 1.0 if spec.quality == "still" else min(1.0, (frame + 1) / spec.timing.frames)
    series: Series = []
    for index, (_, indices) in enumerate(ordered):
        if params.get("reveal") == "by_series":
            count = len(indices) if index < math.ceil(len(ordered) * progress) else 0
        else:
            count = math.ceil(len(indices) * progress)
        shown = indices[:count]
        xs = [float(columns[x_name][i]) for i in indices]
        ys = [float(columns[y_name][i]) for i in indices]
        series.append([(float(columns[x_name][i]), float(columns[y_name][i])) for i in shown])
        for name in band:
            series.append(
                [(float(columns[x_name][i]), float(columns[str(name)][i])) for i in shown]
            )
        fit = params.get("fit", "none")
        if fit != "none":
            grid = [min(xs) + (max(xs) - min(xs)) * i / 100 for i in range(101)]
            if fit == "saturating":
                a, b = fit_saturating(xs, ys)
                values = [a * x / (b + x) for x in grid]
            else:
                mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
                variance = sum((x - mean_x) ** 2 for x in xs)
                if not variance:
                    raise ValueError("Linear fit requires distinct x values")
                slope = (
                    sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / variance
                )
                values = [mean_y + slope * (x - mean_x) for x in grid]
            series.append(list(zip(grid, values, strict=True))[: math.ceil(101 * progress)])
    if any(not math.isfinite(v) for points in series for point in points for v in point):
        raise ValueError("Nonfinite chart values")
    return series
