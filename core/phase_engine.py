from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd
from scipy import signal

from .dataset import Dataset, TIME_COLUMN
from .fft_engine import FFTAnalyzer, FFTSettings
from .signal_utils import (
    circular_delay_difference,
    coherence_at_frequency,
    complex_projection,
    fft_window,
    median_positive_dt,
    wrap_delay,
)


@dataclass(frozen=True)
class PhaseSettings:
    """Settings for phase/time-delay analysis.

    Positive delay means the compared signal occurs *after* the reference.
    Negative delay means the compared signal leads the reference.
    """

    frequency_source: str = "dominant"  # dominant | peak_rank | manual
    reference_peak_rank: int = 1
    manual_frequency_hz: float = 0.03
    detrend_type: str = "linear"
    window_name: str = "hann"
    min_period_sec: float = 0.2
    max_period_sec: float = 200.0
    peak_prominence_ratio: float = 0.03
    minimum_peak_distance_bins: int = 2
    max_reference_peaks: int = 10

    def validate(self) -> None:
        if self.frequency_source not in {"dominant", "peak_rank", "manual"}:
            raise ValueError("지원하지 않는 frequency source입니다.")
        if self.reference_peak_rank < 1:
            raise ValueError("Reference Peak #은 1 이상이어야 합니다.")
        if self.manual_frequency_hz <= 0:
            raise ValueError("Manual frequency는 0보다 커야 합니다.")
        if self.min_period_sec <= 0 or self.max_period_sec <= 0:
            raise ValueError("주기 범위는 0보다 커야 합니다.")
        if self.min_period_sec >= self.max_period_sec:
            raise ValueError("최소 주기는 최대 주기보다 작아야 합니다.")
        if self.peak_prominence_ratio < 0:
            raise ValueError("Peak prominence 비율은 0 이상이어야 합니다.")
        if self.minimum_peak_distance_bins < 1:
            raise ValueError("Peak distance는 1 이상이어야 합니다.")


@dataclass
class PhaseAnalysisResult:
    dataset_name: str
    reference_column: str
    compare_columns: list[str]
    table: pd.DataFrame
    reference_peak_table: pd.DataFrame
    time: np.ndarray
    display_signals: dict[str, np.ndarray]
    detrended_signals: dict[str, np.ndarray]
    sample_interval: float
    sample_frequency: float
    start: float
    end: float
    duration: float
    target_frequency_hz: float
    target_period_sec: float
    frequency_source_text: str


class PhaseAnalyzer:
    """Compare simultaneous TK2 signals on one common time grid.

    The FFT phase calculation uses an exact-frequency complex projection on
    aligned, detrended signals.  This avoids mixing a refined FFT peak value
    with a neighbouring discrete FFT-bin phase.  Cross-correlation is computed
    independently and restricted to ±T/2 around the selected oscillation
    period to avoid selecting an equivalent delay one or more periods away.
    """

    def __init__(self, settings: PhaseSettings | None = None):
        self.settings = settings or PhaseSettings()
        self.settings.validate()

    @staticmethod
    def _selected_series(
        dataset: Dataset,
        column: str,
        start: float | None,
        end: float | None,
    ) -> tuple[np.ndarray, np.ndarray]:
        if column not in dataset.data.columns:
            raise KeyError(f"'{column}' 열이 없습니다.")
        frame = pd.DataFrame(
            {
                "time": pd.to_numeric(dataset.data[TIME_COLUMN], errors="coerce"),
                "value": pd.to_numeric(dataset.data[column], errors="coerce"),
            }
        ).dropna(subset=["time", "value"])
        if start is not None:
            frame = frame[frame["time"] >= float(start)]
        if end is not None:
            frame = frame[frame["time"] <= float(end)]
        frame = (
            frame.sort_values("time")
            .groupby("time", as_index=False, sort=True)["value"]
            .mean()
        )
        if len(frame) < 16:
            raise ValueError(f"'{column}'의 선택 범위에 유효 데이터가 16개 미만입니다.")
        return frame["time"].to_numpy(dtype=float), frame["value"].to_numpy(dtype=float)

    @staticmethod
    def _median_dt(time_values: np.ndarray) -> float:
        return median_positive_dt(time_values)

    def _common_grid(
        self,
        dataset: Dataset,
        columns: list[str],
        start: float | None,
        end: float | None,
    ) -> tuple[np.ndarray, float, dict[str, np.ndarray]]:
        raw: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        starts: list[float] = []
        ends: list[float] = []
        for column in columns:
            t, y = self._selected_series(dataset, column, start, end)
            raw[column] = (t, y)
            starts.append(float(t[0]))
            ends.append(float(t[-1]))

        common_start = max(starts)
        common_end = min(ends)
        if common_start >= common_end:
            raise ValueError("선택한 변수들의 공통 시간 구간이 없습니다.")

        ref_t = raw[columns[0]][0]
        ref_t = ref_t[(ref_t >= common_start) & (ref_t <= common_end)]
        dt = self._median_dt(ref_t)
        grid = np.arange(common_start, common_end + dt * 0.5, dt, dtype=float)
        if grid.size < 32:
            raise ValueError("공통 보간 후 데이터가 32개 미만입니다.")

        aligned: dict[str, np.ndarray] = {}
        for column, (t, y) in raw.items():
            aligned[column] = np.interp(grid, t, y).astype(float, copy=False)
        return grid, dt, aligned

    def _window(self, length: int) -> np.ndarray:
        return fft_window(self.settings.window_name, length, strict=True)

    def _reference_fft(
        self,
        dataset: Dataset,
        reference_column: str,
        start: float,
        end: float,
    ):
        fft_settings = FFTSettings(
            min_period_sec=self.settings.min_period_sec,
            max_period_sec=self.settings.max_period_sec,
            detrend_type=self.settings.detrend_type,
            window_name=self.settings.window_name,
            standardize_before_fft=False,
            peak_prominence_ratio=self.settings.peak_prominence_ratio,
            minimum_peak_distance_bins=self.settings.minimum_peak_distance_bins,
            top_peak_count=self.settings.max_reference_peaks,
        )
        return FFTAnalyzer(fft_settings).analyze(dataset, reference_column, start, end)

    def _resolve_frequency(
        self,
        dataset: Dataset,
        reference_column: str,
        start: float,
        end: float,
    ) -> tuple[float, str, pd.DataFrame]:
        source = self.settings.frequency_source
        if source == "manual":
            frequency = float(self.settings.manual_frequency_hz)
            try:
                peak_table = self._reference_fft(dataset, reference_column, start, end).peak_table
            except Exception:
                # Manual-frequency analysis should not depend on successful
                # reference peak detection. The peak table is supplementary.
                peak_table = pd.DataFrame()
            return frequency, f"Manual frequency: {frequency:g} Hz", peak_table

        reference_fft = self._reference_fft(dataset, reference_column, start, end)
        peak_table = reference_fft.peak_table.copy()
        if peak_table.empty:
            raise ValueError("Reference signal에서 FFT peak를 찾지 못했습니다.")
        rank = 1 if source == "dominant" else int(self.settings.reference_peak_rank)
        selected = peak_table[peak_table["순위"] == rank]
        if selected.empty:
            raise ValueError(
                f"Reference Peak #{rank}이 없습니다. 검출된 peak는 {len(peak_table)}개입니다."
            )
        frequency = float(selected.iloc[0]["Refined Frequency (Hz)"])
        if source == "dominant":
            text = f"Reference dominant peak (#1): {frequency:.6g} Hz"
        else:
            text = f"Reference Peak #{rank}: {frequency:.6g} Hz"
        return frequency, text, peak_table

    @staticmethod
    def _complex_projection(
        values: np.ndarray,
        time: np.ndarray,
        frequency_hz: float,
        window: np.ndarray,
    ) -> complex:
        return complex_projection(values, time, frequency_hz, window)

    @staticmethod
    def _wrap_delay(delay: float, period: float) -> float:
        return wrap_delay(delay, period)

    @classmethod
    def _circular_delay_difference(cls, delay_a: float, delay_b: float, period: float) -> float:
        return circular_delay_difference(delay_a, delay_b, period)

    @staticmethod
    def _normalise(values: np.ndarray) -> np.ndarray:
        finite = np.asarray(values, dtype=float)
        std = float(np.std(finite, ddof=1))
        if not math.isfinite(std) or std <= 0:
            return np.zeros_like(finite)
        return (finite - float(np.mean(finite))) / std

    @staticmethod
    def _refine_correlation_peak(correlation: np.ndarray, index: int) -> float:
        """Parabolic sub-sample offset relative to an integer lag index."""
        if index <= 0 or index >= len(correlation) - 1:
            return 0.0
        left = float(correlation[index - 1])
        center = float(correlation[index])
        right = float(correlation[index + 1])
        denominator = left - 2.0 * center + right
        if not math.isfinite(denominator) or abs(denominator) < 1e-30:
            return 0.0
        return float(np.clip(0.5 * (left - right) / denominator, -0.5, 0.5))

    def _cross_correlation_delay(
        self,
        reference: np.ndarray,
        target: np.ndarray,
        dt: float,
        period: float,
    ) -> tuple[float, float]:
        ref = self._normalise(reference)
        tar = self._normalise(target)
        if not np.any(ref) or not np.any(tar):
            return float("nan"), float("nan")

        corr = signal.correlate(tar, ref, mode="full", method="fft")
        lags = signal.correlation_lags(len(tar), len(ref), mode="full")
        lag_sec = lags.astype(float) * dt
        allowed = np.abs(lag_sec) <= (period / 2.0 + dt * 0.51)
        if not np.any(allowed):
            return float("nan"), float("nan")

        allowed_indices = np.flatnonzero(allowed)
        local = corr[allowed]
        best_full_index = int(allowed_indices[int(np.nanargmax(local))])
        sub_offset = self._refine_correlation_peak(corr, best_full_index)
        refined_lag_samples = float(lags[best_full_index]) + sub_offset
        delay_sec = refined_lag_samples * dt
        delay_sec = self._wrap_delay(delay_sec, period)

        # Pearson r at the nearest integer shift. Positive lag = target lags ref.
        lag = int(round(refined_lag_samples))
        if lag > 0:
            a, b = ref[:-lag], tar[lag:]
        elif lag < 0:
            a, b = ref[-lag:], tar[:lag]
        else:
            a, b = ref, tar
        if len(a) < 3:
            coefficient = float("nan")
        else:
            coefficient = float(np.corrcoef(a, b)[0, 1])
        return float(delay_sec), coefficient

    @staticmethod
    def _coherence_at_frequency(
        reference: np.ndarray,
        target: np.ndarray,
        fs: float,
        frequency_hz: float,
    ) -> tuple[float, float]:
        return coherence_at_frequency(
            reference, target, fs, frequency_hz, detrend=False, clip=True
        )

    def analyze(
        self,
        dataset: Dataset,
        reference_column: str,
        compare_columns: list[str],
        *,
        start: float | None = None,
        end: float | None = None,
    ) -> PhaseAnalysisResult:
        self.settings.validate()
        compare_columns = [c for c in compare_columns if c != reference_column]
        if not compare_columns:
            raise ValueError("Reference와 비교할 변수를 1개 이상 선택하세요.")

        columns = [reference_column] + list(dict.fromkeys(compare_columns))
        time, dt, aligned = self._common_grid(dataset, columns, start, end)
        actual_start = float(time[0])
        actual_end = float(time[-1])
        duration = actual_end - actual_start
        if duration <= 0:
            raise ValueError("분석 시간 길이가 0 이하입니다.")

        frequency_hz, source_text, peak_table = self._resolve_frequency(
            dataset, reference_column, actual_start, actual_end
        )
        if frequency_hz <= 0:
            raise ValueError("분석 frequency는 0보다 커야 합니다.")
        fs = 1.0 / dt
        if frequency_hz >= fs / 2.0:
            raise ValueError(
                f"선택 frequency({frequency_hz:g} Hz)가 Nyquist frequency({fs/2:g} Hz) 이상입니다."
            )
        period = 1.0 / frequency_hz
        if period > duration:
            raise ValueError(
                f"선택 period({period:.3f} sec)가 분석 구간({duration:.3f} sec)보다 깁니다."
            )

        detrended: dict[str, np.ndarray] = {}
        display: dict[str, np.ndarray] = {}
        for column in columns:
            y = signal.detrend(aligned[column], type=self.settings.detrend_type)
            detrended[column] = np.asarray(y, dtype=float)
            display[column] = self._normalise(detrended[column])

        window = self._window(len(time))
        reference_projection = self._complex_projection(
            detrended[reference_column], time, frequency_hz, window
        )
        if abs(reference_projection) <= 1e-30:
            raise ValueError("선택 frequency에서 Reference signal의 복소 진폭이 0에 가깝습니다.")

        rows: list[dict[str, object]] = []
        for column in columns:
            target_projection = self._complex_projection(
                detrended[column], time, frequency_hz, window
            )
            relative = target_projection * np.conj(reference_projection)
            phase_rad = float(np.angle(relative))
            phase_deg = float(np.degrees(phase_rad))
            phase_delay = self._wrap_delay(
                -phase_rad / (2.0 * np.pi * frequency_hz), period
            )

            if column == reference_column:
                xcorr_delay = 0.0
                corr_coeff = 1.0
                coherence = 1.0
                coherence_frequency = frequency_hz
            else:
                xcorr_delay, corr_coeff = self._cross_correlation_delay(
                    detrended[reference_column], detrended[column], dt, period
                )
                coherence, coherence_frequency = self._coherence_at_frequency(
                    detrended[reference_column], detrended[column], fs, frequency_hz
                )

            raw_delay_difference = (
                abs(float(phase_delay) - float(xcorr_delay))
                if math.isfinite(float(xcorr_delay))
                else float("nan")
            )
            # Delay is periodic with the selected oscillation period. Around
            # ±T/2 (≈ ±180°), +T/2 and -T/2 describe essentially the same
            # phase location. Compare the two delay estimates on that circular
            # domain instead of reporting an artificial ~1-period mismatch.
            delay_difference = self._circular_delay_difference(
                float(phase_delay), float(xcorr_delay), period
            )
            rows.append(
                {
                    "Reference": reference_column,
                    "Compared": column,
                    "Frequency (Hz)": frequency_hz,
                    "Period (sec)": period,
                    "Cycles in range": duration / period,
                    "Relative Phase (deg)": phase_deg,
                    "FFT Phase Delay (sec)": phase_delay,
                    "Cross-corr Delay (sec)": xcorr_delay,
                    "Cross-corr r": corr_coeff,
                    "Coherence": coherence,
                    "Coherence Bin (Hz)": coherence_frequency,
                    "|Delay difference| (sec)": delay_difference,
                    "Raw |Delay difference| (sec)": raw_delay_difference,
                    "Interpretation": (
                        "Reference"
                        if column == reference_column
                        else ("Compared lags" if phase_delay > 0 else "Compared leads" if phase_delay < 0 else "In phase")
                    ),
                }
            )

        table = pd.DataFrame(rows)
        return PhaseAnalysisResult(
            dataset_name=dataset.name,
            reference_column=reference_column,
            compare_columns=compare_columns,
            table=table,
            reference_peak_table=peak_table,
            time=time,
            display_signals=display,
            detrended_signals=detrended,
            sample_interval=dt,
            sample_frequency=fs,
            start=actual_start,
            end=actual_end,
            duration=duration,
            target_frequency_hz=frequency_hz,
            target_period_sec=period,
            frequency_source_text=source_text,
        )
