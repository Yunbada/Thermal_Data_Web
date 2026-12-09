from __future__ import annotations

import math

import numpy as np
from scipy import signal


def median_positive_dt(time_values: np.ndarray) -> float:
    """Return the median positive finite sample interval.

    The helper intentionally mirrors the validation used by the existing TK2
    analyzers so moving shared logic here does not change numerical behavior.
    """
    values = np.asarray(time_values, dtype=float)
    diff = np.diff(values)
    valid = diff[np.isfinite(diff) & (diff > 0)]
    if valid.size < 2:
        raise ValueError("시간 간격을 계산할 수 없습니다.")
    dt = float(np.median(valid))
    if not math.isfinite(dt) or dt <= 0:
        raise ValueError("계산된 시간 간격이 올바르지 않습니다.")
    return dt


def fft_window(name: str, length: int, *, strict: bool = True) -> np.ndarray:
    """Build one of the FFT windows already supported by TK2 Analysis.

    ``strict=False`` preserves the legacy Modulation behavior where an unknown
    name falls back to boxcar. Other analyzers remain strict and raise.
    """
    key = str(name).casefold()
    if key == "hann":
        return signal.windows.hann(length, sym=False)
    if key == "hamming":
        return signal.windows.hamming(length, sym=False)
    if key == "blackman":
        return signal.windows.blackman(length, sym=False)
    if key in {"boxcar", "rectangular", "none"}:
        return signal.windows.boxcar(length)
    if not strict:
        return signal.windows.boxcar(length)
    raise ValueError(f"지원하지 않는 window입니다: {name}")


def complex_projection(
    values: np.ndarray,
    time: np.ndarray,
    frequency_hz: float,
    window: np.ndarray,
) -> complex:
    """Exact-frequency complex projection using a common zero-time origin."""
    relative_time = np.asarray(time, dtype=float) - float(time[0])
    kernel = np.exp(-2j * np.pi * float(frequency_hz) * relative_time)
    return complex(np.sum(np.asarray(values, dtype=float) * window * kernel))


def wrap_delay(delay: float, period: float) -> float:
    """Wrap a periodic delay to the interval [-T/2, T/2)."""
    return float((float(delay) + float(period) / 2.0) % float(period) - float(period) / 2.0)


def circular_delay_difference(delay_a: float, delay_b: float, period: float) -> float:
    """Smallest absolute difference between two delays on one period."""
    if not (
        math.isfinite(float(delay_a))
        and math.isfinite(float(delay_b))
        and math.isfinite(float(period))
        and float(period) > 0
    ):
        return float("nan")
    return abs(wrap_delay(float(delay_a) - float(delay_b), float(period)))


def coherence_at_frequency(
    reference: np.ndarray,
    target: np.ndarray,
    fs: float,
    frequency_hz: float,
    *,
    detrend: str | bool = False,
    clip: bool = True,
) -> tuple[float, float]:
    """Welch coherence at the bin nearest ``frequency_hz``.

    Segment sizing exactly follows the existing Phase/Band/Modulation code.
    ``detrend`` and ``clip`` are explicit because legacy analyzers intentionally
    use slightly different coherence preprocessing.
    """
    reference = np.asarray(reference, dtype=float)
    target = np.asarray(target, dtype=float)
    n = len(reference)
    if n < 64:
        return float("nan"), float("nan")

    target_nperseg = min(4096, max(64, n // 3))
    power = int(math.floor(math.log2(target_nperseg)))
    nperseg = min(n, 2**power)
    if nperseg < 32:
        return float("nan"), float("nan")

    frequencies, coherence = signal.coherence(
        reference,
        target,
        fs=float(fs),
        window="hann",
        nperseg=nperseg,
        noverlap=nperseg // 2,
        detrend=detrend,
    )
    if frequencies.size == 0:
        return float("nan"), float("nan")

    index = int(np.argmin(np.abs(frequencies - float(frequency_hz))))
    value = float(coherence[index])
    if clip:
        value = float(np.clip(value, 0.0, 1.0)) if math.isfinite(value) else float("nan")
    return value, float(frequencies[index])
