from __future__ import annotations

import numpy as np


def _clip_monotonic(
    x: np.ndarray,
    y: np.ndarray,
    x_range: tuple[float, float] | None,
    margin: int = 2,
) -> tuple[np.ndarray, np.ndarray]:
    """Clip a monotonic-X series to the visible X range without copying more than needed."""
    if x_range is None or x.size < 2:
        return x, y
    lo, hi = sorted((float(x_range[0]), float(x_range[1])))
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return x, y

    diffs = np.diff(x)
    if not np.all(diffs >= 0):
        return x, y

    start = max(0, int(np.searchsorted(x, lo, side="left")) - margin)
    stop = min(x.size, int(np.searchsorted(x, hi, side="right")) + margin)
    if stop <= start:
        return x[:0], y[:0]
    return x[start:stop], y[start:stop]


def minmax_downsample(
    x: np.ndarray,
    y: np.ndarray,
    max_points: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Peak-preserving downsampling for Viewer rendering only.

    Each bucket retains both its local minimum and maximum in acquisition order,
    so narrow Heater spikes remain visible.  Analysis code never calls this
    function and continues to use the full-resolution Dataset arrays.
    """
    n = int(x.size)
    max_points = max(16, int(max_points))
    if n <= max_points:
        return x, y

    # Two extrema per bucket plus the two endpoints.
    bucket_count = max(1, (max_points - 2) // 2)
    edges = np.linspace(0, n, bucket_count + 1, dtype=np.int64)
    selected: list[int] = [0]

    for left, right in zip(edges[:-1], edges[1:]):
        left_i, right_i = int(left), int(right)
        if right_i <= left_i:
            continue
        segment = y[left_i:right_i]
        if segment.size == 0:
            continue
        finite = np.isfinite(segment)
        if not finite.any():
            continue
        finite_idx = np.flatnonzero(finite)
        finite_values = segment[finite]
        min_idx = left_i + int(finite_idx[int(np.argmin(finite_values))])
        max_idx = left_i + int(finite_idx[int(np.argmax(finite_values))])
        if min_idx <= max_idx:
            selected.extend((min_idx, max_idx))
        else:
            selected.extend((max_idx, min_idx))

    selected.append(n - 1)
    idx = np.asarray(selected, dtype=np.int64)
    idx = np.unique(idx)
    if idx.size > max_points:
        # This should be rare (mainly duplicate bucket boundaries). Keep an
        # evenly spaced subset while retaining both endpoints.
        keep = np.linspace(0, idx.size - 1, max_points, dtype=np.int64)
        idx = idx[keep]
    return x[idx], y[idx]


def prepare_display_data(
    x: np.ndarray,
    y: np.ndarray,
    *,
    x_range: tuple[float, float] | None = None,
    pixel_width: int = 1200,
    points_per_pixel: float = 1.25,
    minimum_points: int = 600,
    maximum_points: int = 2200,
) -> tuple[np.ndarray, np.ndarray]:
    """Return a clipped, peak-preserving display representation of one curve."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.size != y.size:
        raise ValueError("x and y must have the same length")
    if x.size == 0:
        return x, y

    clipped_x, clipped_y = _clip_monotonic(x, y, x_range)
    if clipped_x.size == 0:
        return clipped_x, clipped_y

    target = int(max(1, pixel_width) * float(points_per_pixel))
    target = max(int(minimum_points), min(int(maximum_points), target))
    return minmax_downsample(clipped_x, clipped_y, target)


def zscore_for_display(
    x: np.ndarray,
    y: np.ndarray,
    *,
    reference_range: tuple[float, float] | None = None,
) -> tuple[np.ndarray, float, float, int]:
    """Standardize one Viewer series for display only.

    The mean/std are calculated independently for each Dataset × Variable
    series.  ``reference_range`` limits only the samples used to estimate
    mean/std; the returned standardized array keeps the full input length.
    Analysis engines never call this helper.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.size != y.size:
        raise ValueError("x and y must have the same length")
    if y.size == 0:
        raise ValueError("empty series")

    finite = np.isfinite(x) & np.isfinite(y)
    reference = finite.copy()
    if reference_range is not None:
        lo, hi = sorted((float(reference_range[0]), float(reference_range[1])))
        if not (np.isfinite(lo) and np.isfinite(hi) and lo < hi):
            raise ValueError("invalid reference range")
        reference &= (x >= lo) & (x <= hi)

    values = y[reference]
    if values.size < 2:
        raise ValueError("not enough finite samples in normalization range")

    mean = float(np.mean(values))
    std = float(np.std(values, ddof=0))
    tolerance = max(1e-12, abs(mean) * 1e-12)
    if not np.isfinite(std) or std <= tolerance:
        raise ValueError("series is constant or has negligible variation")

    standardized = np.full(y.shape, np.nan, dtype=float)
    standardized[finite] = (y[finite] - mean) / std
    return standardized, mean, std, int(values.size)
