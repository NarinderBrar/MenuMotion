"""Pure-Python saturating curve fitting for derived values."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence

from menumotion_api.evidence.numeric import DerivedValue


def fit_saturating(x: Sequence[float], y: Sequence[float]) -> tuple[float, float]:
    """Unweighted nonlinear least squares for y = v_max * x / (K + x) with v_max > 0, K > 0.

    Returns (v_max, K). Raises ValueError for fewer than 3 finite points, non-finite values,
    or no positive x.
    """
    if len(x) != len(y):
        raise ValueError(f"Lengths do not match: len(x)={len(x)}, len(y)={len(y)}")
    if len(x) < 3:
        raise ValueError(f"At least 3 points required for fit, got {len(x)}")

    for xi, yi in zip(x, y, strict=True):
        if not (math.isfinite(xi) and math.isfinite(yi)):
            raise ValueError(f"Non-finite value encountered: x={xi}, y={yi}")

    positive_x = [xi for xi in x if xi > 0]
    if not positive_x:
        raise ValueError("No positive x values found")

    max_x = max(positive_x)
    min_k = 1e-6 * max_x
    max_k = 1e3 * max_x

    def _rss_and_v(k_val: float) -> tuple[float, float]:
        sum_gy = 0.0
        sum_g2 = 0.0
        for xi, yi in zip(x, y, strict=True):
            denom = k_val + xi
            if denom == 0.0:
                return float("inf"), 0.0
            gi = xi / denom
            sum_gy += yi * gi
            sum_g2 += gi * gi

        if sum_g2 <= 0.0:
            return float("inf"), 0.0
        v_val = sum_gy / sum_g2
        if v_val <= 0.0:
            return float("inf"), v_val

        residual_sum = 0.0
        for xi, yi in zip(x, y, strict=True):
            gi = xi / (k_val + xi)
            diff = yi - v_val * gi
            residual_sum += diff * diff

        return residual_sum, v_val

    num_grid = 500  # >= 400 points
    log_min = math.log(min_k)
    log_max = math.log(max_k)
    step = (log_max - log_min) / (num_grid - 1)
    grid = [math.exp(log_min + i * step) for i in range(num_grid)]

    best_idx = 0
    best_rss = float("inf")
    for idx, k_candidate in enumerate(grid):
        rss_val, _ = _rss_and_v(k_candidate)
        if rss_val < best_rss:
            best_rss = rss_val
            best_idx = idx

    if not math.isfinite(best_rss):
        raise ValueError("Fit failed to find positive v_max and K")

    a = grid[max(0, best_idx - 1)]
    b = grid[min(num_grid - 1, best_idx + 1)]

    # Golden-section refinement around the best grid point
    # until bracket width is < 1e-10 * K
    invphi = (math.sqrt(5.0) - 1.0) / 2.0
    invphi2 = (3.0 - math.sqrt(5.0)) / 2.0

    c = a + invphi2 * (b - a)
    d = a + invphi * (b - a)
    fc, _ = _rss_and_v(c)
    fd, _ = _rss_and_v(d)

    while (b - a) >= 1e-10 * ((a + b) / 2.0):
        if fc < fd:
            b = d
            d = c
            fd = fc
            c = a + invphi2 * (b - a)
            fc, _ = _rss_and_v(c)
        else:
            a = c
            c = d
            fc = fd
            d = a + invphi * (b - a)
            fd, _ = _rss_and_v(d)

    k_opt = (a + b) / 2.0
    _, v_opt = _rss_and_v(k_opt)
    return v_opt, k_opt


def saturating_values(
    rows: Iterable[Mapping[str, str]],
    x_column: str,
    y_column: str,
    *,
    unit_v_max: str,
    unit_k: str,
    source: str,
    relative_tolerance: float = 0.10,
) -> list[DerivedValue]:
    """Parse the two columns as floats (skip rows where either is empty), fit, and return
    [DerivedValue(symbol="v_max", ...), DerivedValue(symbol="K", ...)].
    """
    x_vals: list[float] = []
    y_vals: list[float] = []
    for row in rows:
        val_x = row.get(x_column)
        val_y = row.get(y_column)
        if val_x is None or val_y is None:
            continue
        val_x = val_x.strip()
        val_y = val_y.strip()
        if not val_x or not val_y:
            continue
        x_vals.append(float(val_x))
        y_vals.append(float(val_y))

    v_max, k_val = fit_saturating(x_vals, y_vals)
    return [
        DerivedValue(
            symbol="v_max",
            value=v_max,
            unit=unit_v_max,
            relative_tolerance=relative_tolerance,
            source=source,
        ),
        DerivedValue(
            symbol="K",
            value=k_val,
            unit=unit_k,
            relative_tolerance=relative_tolerance,
            source=source,
        ),
    ]
