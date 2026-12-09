from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd
from scipy import signal

from .dataset import Dataset, TIME_COLUMN
from .signal_utils import (
    coherence_at_frequency,
    complex_projection,
    fft_window,
    median_positive_dt,
    wrap_delay,
)


@dataclass(frozen=True)
class BandTrackingSettings:
    band_low_hz: float = 2.8
    band_high_hz: float = 3.3
    window_length_sec: float = 20.0
    step_sec: float = 2.0
    detrend_type: str = "linear"
    window_name: str = "hann"
    frequency_source: str = "reference_peak"  # reference_peak | manual
    manual_frequency_hz: float = 3.07
    amplitude_low_percentile: float = 2.0
    amplitude_high_percentile: float = 98.0

    def validate(self) -> None:
        if self.band_low_hz <= 0 or self.band_high_hz <= 0:
            raise ValueError("Band frequency는 0보다 커야 합니다.")
        if self.band_low_hz >= self.band_high_hz:
            raise ValueError("Band Low는 Band High보다 작아야 합니다.")
        if self.window_length_sec <= 0 or self.step_sec <= 0:
            raise ValueError("Window length와 Step은 0보다 커야 합니다.")
        if self.frequency_source not in {"reference_peak", "manual"}:
            raise ValueError("지원하지 않는 frequency source입니다.")
        if self.manual_frequency_hz <= 0:
            raise ValueError("Manual frequency는 0보다 커야 합니다.")
        if not 0 <= self.amplitude_low_percentile < self.amplitude_high_percentile <= 100:
            raise ValueError("Amplitude percentile 설정이 올바르지 않습니다.")


@dataclass
class BandTrackingResult:
    dataset_name: str
    variables: list[str]
    reference_column: str | None
    start: float
    end: float
    settings: BandTrackingSettings
    table: pd.DataFrame


class BandTrackingAnalyzer:
    """Moving-window fixed-band diagnostics without phenomenon classification.

    Each window records band-limited RMS/robust peak-to-peak amplitude, the
    strongest FFT component inside the requested band, and (when one reference
    variable is supplied) coherence and exact-frequency relative phase/delay.
    No threshold or O/X label is calculated here by design.
    """

    def __init__(self, settings: BandTrackingSettings | None = None):
        self.settings = settings or BandTrackingSettings()
        self.settings.validate()

    @staticmethod
    def _normalise(values: np.ndarray) -> np.ndarray:
        values = np.asarray(values, dtype=float)
        std = float(np.std(values, ddof=1))
        if not math.isfinite(std) or std <= 0:
            return np.zeros_like(values)
        return (values - float(np.mean(values))) / std

    @staticmethod
    def _prepare_numeric_frame(dataset: Dataset, columns: list[str]) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        frame = pd.DataFrame({"time": pd.to_numeric(dataset.data[TIME_COLUMN], errors="coerce")})
        for column in columns:
            frame[column] = pd.to_numeric(dataset.data[column], errors="coerce")
        frame = frame.dropna(subset=["time"]).sort_values("time", kind="mergesort")
        # One-time duplicate collapse is dramatically cheaper than repeating a
        # pandas filter/groupby for every moving window.
        frame = frame.groupby("time", as_index=False, sort=True).mean(numeric_only=True)
        if len(frame) < 32:
            raise ValueError("유효 시간 데이터가 32개 미만입니다.")
        time = frame["time"].to_numpy(dtype=float)
        values = {column: frame[column].to_numpy(dtype=float) for column in columns}
        return time, values

    @staticmethod
    def _selected_series(dataset: Dataset, column: str, start: float, end: float) -> tuple[np.ndarray, np.ndarray]:
        if column not in dataset.data.columns:
            raise KeyError(f"'{column}' 열이 없습니다.")
        frame = pd.DataFrame(
            {
                "time": pd.to_numeric(dataset.data[TIME_COLUMN], errors="coerce"),
                "value": pd.to_numeric(dataset.data[column], errors="coerce"),
            }
        ).dropna(subset=["time", "value"])
        frame = frame[(frame["time"] >= float(start)) & (frame["time"] <= float(end))]
        frame = frame.sort_values("time").groupby("time", as_index=False, sort=True)["value"].mean()
        if len(frame) < 16:
            raise ValueError(f"'{column}'의 시간창에 유효 데이터가 16개 미만입니다.")
        return frame["time"].to_numpy(float), frame["value"].to_numpy(float)

    @staticmethod
    def _median_dt(time_values: np.ndarray) -> float:
        return median_positive_dt(time_values)

    def _common_grid(
        self,
        dataset: Dataset,
        columns: list[str],
        start: float,
        end: float,
    ) -> tuple[np.ndarray, float, dict[str, np.ndarray]]:
        raw: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        starts: list[float] = []
        ends: list[float] = []
        for column in columns:
            t, y = self._selected_series(dataset, column, start, end)
            raw[column] = (t, y)
            starts.append(float(t[0])); ends.append(float(t[-1]))

        common_start = max(starts)
        common_end = min(ends)
        if common_start >= common_end:
            raise ValueError("선택 변수들의 공통 시간 범위가 없습니다.")

        ref_t = raw[columns[0]][0]
        ref_t = ref_t[(ref_t >= common_start) & (ref_t <= common_end)]
        dt = self._median_dt(ref_t)
        grid = np.arange(common_start, common_end + 0.5 * dt, dt, dtype=float)
        if grid.size < 32:
            raise ValueError("공통 보간 후 데이터가 32개 미만입니다.")

        aligned = {column: np.interp(grid, t, y).astype(float, copy=False) for column, (t, y) in raw.items()}
        return grid, dt, aligned

    def _common_grid_prepared(
        self,
        prepared_time: np.ndarray,
        prepared_values: dict[str, np.ndarray],
        columns: list[str],
        start: float,
        end: float,
        dt: float,
    ) -> tuple[np.ndarray, float, dict[str, np.ndarray]]:
        left = int(np.searchsorted(prepared_time, start, side="left"))
        right = int(np.searchsorted(prepared_time, end, side="right"))
        if right - left < 16:
            raise ValueError("시간창의 유효 시간 데이터가 16개 미만입니다.")
        t_slice = prepared_time[left:right]
        common_start = float(t_slice[0])
        common_end = float(t_slice[-1])
        finite_series: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for column in columns:
            y_slice = prepared_values[column][left:right]
            mask = np.isfinite(t_slice) & np.isfinite(y_slice)
            if int(np.count_nonzero(mask)) < 16:
                raise ValueError(f"'{column}'의 시간창에 유효 데이터가 16개 미만입니다.")
            t_valid = t_slice[mask]
            y_valid = y_slice[mask]
            finite_series[column] = (t_valid, y_valid)
            common_start = max(common_start, float(t_valid[0]))
            common_end = min(common_end, float(t_valid[-1]))
        if common_start >= common_end:
            raise ValueError("선택 변수들의 공통 시간 범위가 없습니다.")
        grid = np.arange(common_start, common_end + 0.5 * dt, dt, dtype=float)
        if grid.size < 32:
            raise ValueError("공통 보간 후 데이터가 32개 미만입니다.")
        aligned = {
            column: np.interp(grid, pair[0], pair[1]).astype(float, copy=False)
            for column, pair in finite_series.items()
        }
        return grid, dt, aligned

    def _window(self, length: int) -> np.ndarray:
        return fft_window(self.settings.window_name, length, strict=True)

    @staticmethod
    def _refine_peak(frequency: np.ndarray, amplitude: np.ndarray, index: int) -> tuple[float, float]:
        if index <= 0 or index >= len(amplitude) - 1:
            return float(frequency[index]), float(amplitude[index])
        left, center, right = map(float, (amplitude[index - 1], amplitude[index], amplitude[index + 1]))
        denominator = left - 2.0 * center + right
        if not math.isfinite(denominator) or abs(denominator) < 1e-30:
            return float(frequency[index]), center
        delta = float(np.clip(0.5 * (left - right) / denominator, -0.5, 0.5))
        df = float(frequency[1] - frequency[0]) if len(frequency) > 1 else 0.0
        refined_frequency = float(frequency[index]) + delta * df
        refined_amplitude = center - 0.25 * (left - right) * delta
        return refined_frequency, float(max(refined_amplitude, 0.0))

    def _band_metrics(
        self,
        detrended: np.ndarray,
        dt: float,
    ) -> tuple[np.ndarray, float, float, float, float, float, float]:
        n = len(detrended)
        frequencies = np.fft.rfftfreq(n, d=dt)
        band = (frequencies >= self.settings.band_low_hz) & (frequencies <= self.settings.band_high_hz)
        if not np.any(band):
            raise ValueError("선택한 band에 FFT bin이 없습니다.")

        # Band-pass reconstruction: metrics in the original engineering unit.
        raw_spectrum = np.fft.rfft(detrended)
        filtered_spectrum = np.zeros_like(raw_spectrum)
        filtered_spectrum[band] = raw_spectrum[band]
        band_signal = np.fft.irfft(filtered_spectrum, n=n)
        band_rms = float(np.sqrt(np.mean(band_signal ** 2)))
        low = float(np.percentile(band_signal, self.settings.amplitude_low_percentile))
        high = float(np.percentile(band_signal, self.settings.amplitude_high_percentile))
        robust_p2p = high - low

        # Hann-corrected one-sided FFT amplitude for peak tracking.
        taper = self._window(n)
        tapered_spectrum = np.fft.rfft(detrended * taper)
        window_sum = float(np.sum(taper))
        amplitude = 2.0 * np.abs(tapered_spectrum) / window_sum
        if amplitude.size:
            amplitude[0] = 0.0
        band_indices = np.flatnonzero(band)
        peak_index = int(band_indices[int(np.argmax(amplitude[band]))])
        peak_frequency, peak_amplitude = self._refine_peak(frequencies, amplitude, peak_index)
        # Parabolic refinement can move a peak located on a band-edge bin a
        # fraction of one bin outside the requested band.  Keep tracking
        # strictly inside the user-selected band instead of failing the whole
        # window in that harmless edge case.
        if not (self.settings.band_low_hz <= peak_frequency <= self.settings.band_high_hz):
            peak_frequency = float(frequencies[peak_index])
            peak_amplitude = float(amplitude[peak_index])
        peak_period = 1.0 / peak_frequency if peak_frequency > 0 else float("nan")

        power = np.abs(raw_spectrum) ** 2
        positive = frequencies > 0
        total_positive_power = float(np.sum(power[positive]))
        band_power_ratio = float(np.sum(power[band]) / total_positive_power) if total_positive_power > 0 else float("nan")
        return band_signal, band_rms, robust_p2p, peak_frequency, peak_period, peak_amplitude, band_power_ratio

    @staticmethod
    def _complex_projection(values: np.ndarray, time: np.ndarray, frequency_hz: float, window: np.ndarray) -> complex:
        return complex_projection(values, time, frequency_hz, window)

    @staticmethod
    def _wrap_delay(delay: float, period: float) -> float:
        return wrap_delay(delay, period)

    @staticmethod
    def _coherence_at_frequency(reference: np.ndarray, target: np.ndarray, fs: float, frequency_hz: float) -> tuple[float, float]:
        return coherence_at_frequency(
            reference, target, fs, frequency_hz, detrend=False, clip=True
        )

    def analyze(
        self,
        dataset: Dataset,
        variables: list[str],
        *,
        reference_column: str | None = None,
        start: float | None = None,
        end: float | None = None,
    ) -> BandTrackingResult:
        self.settings.validate()
        variables = list(dict.fromkeys(str(v) for v in variables if str(v)))
        if not variables:
            raise ValueError("추적할 변수를 1개 이상 선택하세요.")
        for column in variables:
            if column not in dataset.data.columns:
                raise KeyError(f"'{column}' 열이 없습니다.")
        if reference_column is not None and reference_column not in dataset.data.columns:
            raise KeyError(f"Reference '{reference_column}' 열이 없습니다.")

        available_start, available_end = dataset.time_range()
        range_start = available_start if start is None else max(float(start), available_start)
        range_end = available_end if end is None else min(float(end), available_end)
        if range_start >= range_end:
            raise ValueError("분석 범위가 올바르지 않습니다.")
        if self.settings.window_length_sec > range_end - range_start:
            raise ValueError("Window length가 전체 분석 범위보다 깁니다.")

        all_columns = list(variables)
        if reference_column is not None and reference_column not in all_columns:
            all_columns.insert(0, reference_column)

        prepared_time, prepared_values = self._prepare_numeric_frame(dataset, all_columns)
        global_dt = self._median_dt(prepared_time)

        rows: list[dict[str, object]] = []
        window_index = 1
        window_start = float(range_start)
        eps = max(1e-9, self.settings.step_sec * 1e-9)
        while window_start + self.settings.window_length_sec <= range_end + eps:
            window_end = window_start + self.settings.window_length_sec
            center = 0.5 * (window_start + window_end)
            try:
                grid, dt, aligned = self._common_grid_prepared(
                    prepared_time, prepared_values, all_columns, window_start, window_end, global_dt
                )
                fs = 1.0 / dt
                if self.settings.band_high_hz >= fs / 2.0:
                    raise ValueError(
                        f"Band High({self.settings.band_high_hz:g} Hz)가 Nyquist({fs/2:g} Hz) 이상입니다."
                    )
                detrended: dict[str, np.ndarray] = {
                    column: np.asarray(signal.detrend(aligned[column], type=self.settings.detrend_type), dtype=float)
                    for column in all_columns
                }
                metrics: dict[str, tuple[np.ndarray, float, float, float, float, float, float]] = {
                    column: self._band_metrics(detrended[column], dt) for column in all_columns
                }

                target_frequency = float("nan")
                reference_projection = complex(np.nan, np.nan)
                projection_window = self._window(len(grid))
                if reference_column is not None:
                    if self.settings.frequency_source == "manual":
                        target_frequency = float(self.settings.manual_frequency_hz)
                    else:
                        target_frequency = float(metrics[reference_column][3])
                    if not (self.settings.band_low_hz <= target_frequency <= self.settings.band_high_hz):
                        raise ValueError("Target frequency가 선택 band 밖에 있습니다.")
                    if target_frequency >= fs / 2.0:
                        raise ValueError("Target frequency가 Nyquist 이상입니다.")
                    reference_projection = self._complex_projection(
                        detrended[reference_column], grid, target_frequency, projection_window
                    )

                for column in variables:
                    band_signal, band_rms, robust_p2p, peak_freq, peak_period, peak_amp, power_ratio = metrics[column]
                    phase_deg = float("nan")
                    phase_delay = float("nan")
                    coherence = float("nan")
                    coherence_bin = float("nan")
                    cycles = float("nan")
                    if reference_column is not None and math.isfinite(target_frequency) and abs(reference_projection) > 1e-30:
                        period = 1.0 / target_frequency
                        cycles = self.settings.window_length_sec / period
                        if column == reference_column:
                            phase_deg = 0.0
                            phase_delay = 0.0
                            coherence = 1.0
                            coherence_bin = target_frequency
                        else:
                            projection = self._complex_projection(
                                detrended[column], grid, target_frequency, projection_window
                            )
                            relative = projection * np.conj(reference_projection)
                            phase_rad = float(np.angle(relative))
                            phase_deg = float(np.degrees(phase_rad))
                            phase_delay = self._wrap_delay(
                                -phase_rad / (2.0 * np.pi * target_frequency), period
                            )
                            coherence, coherence_bin = self._coherence_at_frequency(
                                detrended[reference_column], detrended[column], fs, target_frequency
                            )

                    rows.append(
                        {
                            "Window": window_index,
                            "Start (s)": float(window_start),
                            "End (s)": float(window_end),
                            "Center (s)": float(center),
                            "Variable": column,
                            "Unit": dataset.unit(column),
                            "Band Low (Hz)": float(self.settings.band_low_hz),
                            "Band High (Hz)": float(self.settings.band_high_hz),
                            "Band RMS": band_rms,
                            "Band Robust P2P": robust_p2p,
                            "Band Peak Frequency (Hz)": peak_freq,
                            "Band Peak Period (s)": peak_period,
                            "Band FFT Amplitude": peak_amp,
                            "Band Power Ratio": power_ratio,
                            "Reference": reference_column or "",
                            "Target Frequency (Hz)": target_frequency,
                            "Cycles in Window": cycles,
                            "Relative Phase (deg)": phase_deg,
                            "FFT Phase Delay (s)": phase_delay,
                            "Coherence": coherence,
                            "Coherence Bin (Hz)": coherence_bin,
                            "Status": "OK",
                        }
                    )
            except Exception as exc:
                for column in variables:
                    rows.append(
                        {
                            "Window": window_index,
                            "Start (s)": float(window_start),
                            "End (s)": float(window_end),
                            "Center (s)": float(center),
                            "Variable": column,
                            "Unit": dataset.unit(column),
                            "Band Low (Hz)": float(self.settings.band_low_hz),
                            "Band High (Hz)": float(self.settings.band_high_hz),
                            "Band RMS": np.nan,
                            "Band Robust P2P": np.nan,
                            "Band Peak Frequency (Hz)": np.nan,
                            "Band Peak Period (s)": np.nan,
                            "Band FFT Amplitude": np.nan,
                            "Band Power Ratio": np.nan,
                            "Reference": reference_column or "",
                            "Target Frequency (Hz)": np.nan,
                            "Cycles in Window": np.nan,
                            "Relative Phase (deg)": np.nan,
                            "FFT Phase Delay (s)": np.nan,
                            "Coherence": np.nan,
                            "Coherence Bin (Hz)": np.nan,
                            "Status": f"ERROR: {exc}",
                        }
                    )
            window_index += 1
            window_start += self.settings.step_sec

        return BandTrackingResult(
            dataset_name=dataset.name,
            variables=variables,
            reference_column=reference_column,
            start=float(range_start),
            end=float(range_end),
            settings=self.settings,
            table=pd.DataFrame(rows),
        )
