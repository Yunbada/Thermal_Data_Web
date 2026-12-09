from __future__ import annotations

import math


def centered_range(
    minimum: float,
    maximum: float,
    mean: float,
    padding_fraction: float = 0.06,
) -> tuple[float, float]:
    """Return a Y range whose mean lies exactly at the visual center.

    The range remains in the signal's original units; no normalization or
    shifting is applied to the data itself.  This is useful for dual-Y plots
    where different variables need their means aligned to the same screen
    height while preserving each axis' real values.
    """
    values = (float(minimum), float(maximum), float(mean))
    if not all(math.isfinite(v) for v in values):
        return 0.0, 1.0

    half_span = max(abs(mean - minimum), abs(maximum - mean))
    if half_span == 0:
        half_span = max(abs(mean) * 0.04, 1.0)
    half_span *= 1.0 + max(0.0, float(padding_fraction))
    return mean - half_span, mean + half_span
