from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd
from scipy import signal
from scipy.fft import rfft, rfftfreq

from .dataset import Dataset, TIME_COLUMN


@dataclass(frozen=True)
class FFTSettings:
    min_period_sec: float = 0.2
    max_period_sec: float = 200.0
    detrend_type: str = "linear"
    window_name: str = "hann"
    standardize_before_fft: bool = False
    peak_prominence_ratio: float = 0.03
    minimum_peak_distance_bins: int = 2
    top_peak_count: int = 5

    def validate(self) -> None:
        if self.min_period_sec <= 0 or self.max_period_sec <= 0:
            raise ValueError("주기 범위는 0보다 커야 합니다.")
        if self.min_period_sec >= self.max_period_sec:
            raise ValueError("최소 주기는 최대 주기보다 작아야 합니다.")
        if self.peak_prominence_ratio < 0:
            raise ValueError("Peak prominence 비율은 0 이상이어야 합니다.")
        if self.minimum_peak_distance_bins < 1 or self.top_peak_count < 1:
            raise ValueError("Peak distance와 저장 peak 개수는 1 이상이어야 합니다.")


@dataclass
class FFTResult:
    column: str
    unit: str
    uniform_time: np.ndarray
    original_values: np.ndarray
    detrended_values: np.ndarray
    fft_input_values: np.ndarray
    windowed_values: np.ndarray
    standardized_before_fft: bool
    standardization_scale: float
    frequency: np.ndarray
    amplitude: np.ndarray
    complex_spectrum: np.ndarray
    band_mask: np.ndarray
    peak_table: pd.DataFrame
    sample_interval: float
    sample_frequency: float
    duration: float
    frequency_resolution: float
    mean_value: float
    standard_deviation: float
    minimum_value: float
    maximum_value: float

    @property
    def dominant_period(self) -> float | None:
        if self.peak_table.empty:
            return None
        return float(self.peak_table.iloc[0]["Refined Period (s)"])

    @property
    def dominant_frequency(self) -> float | None:
        if self.peak_table.empty:
            return None
        return float(self.peak_table.iloc[0]["Refined Frequency (Hz)"])


@dataclass
class MovingFFTResult:
    column: str
    window_length_sec: float
    step_sec: float
    table: pd.DataFrame


class FFTAnalyzer:
    def __init__(self, settings: FFTSettings | None = None):
        self.settings = settings or FFTSettings()
        self.settings.validate()

    @staticmethod
    def _selected_time_data(dataset: Dataset, column: str, start: float | None, end: float | None) -> pd.DataFrame:
        selected = pd.DataFrame(
            {
                "time": pd.to_numeric(dataset.data[TIME_COLUMN], errors="coerce"),
                "value": pd.to_numeric(dataset.data[column], errors="coerce"),
            }
        ).dropna(subset=["time", "value"])
        if start is not None:
            selected = selected[selected["time"] >= float(start)]
        if end is not None:
            selected = selected[selected["time"] <= float(end)]
        selected = selected.sort_values("time").groupby("time", as_index=False, sort=True)["value"].mean()
        if len(selected) < 10:
            raise ValueError(f"'{column}'의 선택 시간 범위에서 유효한 데이터가 10개 미만입니다.")
        return selected

    @staticmethod
    def _create_uniform_time(time_values: np.ndarray) -> tuple[np.ndarray, float]:
        differences = np.diff(time_values)
        valid = differences[np.isfinite(differences) & (differences > 0)]
        if len(valid) < 2:
            raise ValueError("시간 간격을 계산할 수 없습니다.")
        sample_interval = float(np.median(valid))
        if not math.isfinite(sample_interval) or sample_interval <= 0:
            raise ValueError("계산된 시간 간격이 올바르지 않습니다.")
        uniform_time = np.arange(float(time_values[0]), float(time_values[-1]) + sample_interval * 0.5, sample_interval, dtype=float)
        if len(uniform_time) < 10:
            raise ValueError("보간 후 FFT 데이터가 10개 미만입니다.")
        return uniform_time, sample_interval

    def _make_window(self, length: int) -> np.ndarray:
        name = self.settings.window_name.casefold()
        if name == "hann":
            return signal.windows.hann(length, sym=False)
        if name in {"boxcar", "rectangular", "none"}:
            return signal.windows.boxcar(length)
        if name == "hamming":
            return signal.windows.hamming(length, sym=False)
        if name == "blackman":
            return signal.windows.blackman(length, sym=False)
        raise ValueError(f"지원하지 않는 window입니다: {self.settings.window_name}")

    @staticmethod
    def _refine_peak(frequency: np.ndarray, amplitude: np.ndarray, index: int) -> tuple[float, float]:
        if index <= 0 or index >= len(amplitude) - 1:
            return float(frequency[index]), float(amplitude[index])
        left, center, right = map(float, (amplitude[index - 1], amplitude[index], amplitude[index + 1]))
        denominator = left - 2.0 * center + right
        if not math.isfinite(denominator) or abs(denominator) < 1e-30:
            return float(frequency[index]), center
        delta = float(np.clip(0.5 * (left - right) / denominator, -0.5, 0.5))
        frequency_step = float(frequency[1] - frequency[0])
        refined_frequency = float(frequency[index]) + delta * frequency_step
        refined_amplitude = center - 0.25 * (left - right) * delta
        return refined_frequency, float(max(refined_amplitude, 0.0))

    def _find_peak_table(self, frequency: np.ndarray, amplitude: np.ndarray, band_mask: np.ndarray) -> pd.DataFrame:
        band_indices = np.flatnonzero(band_mask)
        if len(band_indices) == 0:
            raise ValueError("지정한 주기 범위에 FFT 데이터가 없습니다.")
        band_amplitude = amplitude[band_indices]
        maximum_amplitude = float(np.nanmax(band_amplitude))
        columns = ["순위", "FFT Bin Frequency (Hz)", "Refined Frequency (Hz)", "Refined Period (s)", "Amplitude", "Peak-to-Peak", "Prominence"]
        if not math.isfinite(maximum_amplitude) or maximum_amplitude <= 0:
            return pd.DataFrame(columns=columns)
        prominence = maximum_amplitude * self.settings.peak_prominence_ratio
        local_peaks, properties = signal.find_peaks(
            band_amplitude,
            prominence=prominence,
            distance=self.settings.minimum_peak_distance_bins,
        )
        if len(local_peaks) == 0:
            local_peaks = np.array([int(np.nanargmax(band_amplitude))])
            peak_prominences = np.array([maximum_amplitude])
        else:
            peak_prominences = properties["prominences"]
        rows: list[dict[str, float]] = []
        for local_index, peak_prominence in zip(local_peaks, peak_prominences):
            full_index = int(band_indices[local_index])
            refined_frequency, refined_amplitude = self._refine_peak(frequency, amplitude, full_index)
            if refined_frequency <= 0:
                continue
            rows.append(
                {
                    "FFT Bin Frequency (Hz)": float(frequency[full_index]),
                    "Refined Frequency (Hz)": refined_frequency,
                    "Refined Period (s)": 1.0 / refined_frequency,
                    "Amplitude": refined_amplitude,
                    "Peak-to-Peak": 2.0 * refined_amplitude,
                    "Prominence": float(peak_prominence),
                }
            )
        table = pd.DataFrame(rows)
        if table.empty:
            return pd.DataFrame(columns=columns)
        table = table.sort_values("Amplitude", ascending=False).head(self.settings.top_peak_count).reset_index(drop=True)
        table.insert(0, "순위", np.arange(1, len(table) + 1))
        return table

    def analyze(self, dataset: Dataset, column: str, start: float | None = None, end: float | None = None) -> FFTResult:
        self.settings.validate()
        if column not in dataset.data.columns:
            raise KeyError(f"'{column}' 열이 없습니다.")
        selected = self._selected_time_data(dataset, column, start, end)
        original_time = selected["time"].to_numpy(dtype=float)
        original_values = selected["value"].to_numpy(dtype=float)
        uniform_time, sample_interval = self._create_uniform_time(original_time)
        interpolated = np.interp(uniform_time, original_time, original_values)
        detrended = signal.detrend(interpolated, type=self.settings.detrend_type)
        scale = 1.0
        if self.settings.standardize_before_fft:
            scale = float(np.std(detrended, ddof=1))
            if not math.isfinite(scale) or scale <= 0:
                raise ValueError(f"'{column}'은 표준편차가 0이므로 표준화 FFT를 수행할 수 없습니다.")
            fft_input = detrended / scale
        else:
            fft_input = detrended.copy()
        window = self._make_window(len(fft_input))
        windowed = fft_input * window
        complex_spectrum = rfft(windowed)
        frequency = rfftfreq(len(windowed), d=sample_interval)
        window_sum = float(np.sum(window))
        if window_sum <= 0:
            raise ValueError("FFT window 보정값이 0 이하입니다.")
        amplitude = 2.0 * np.abs(complex_spectrum) / window_sum
        if len(amplitude):
            amplitude[0] = 0.0
        duration = float(uniform_time[-1] - uniform_time[0])
        if duration <= 0:
            raise ValueError("FFT 분석 시간이 0 이하입니다.")
        effective_max_period = min(self.settings.max_period_sec, duration)
        if effective_max_period <= self.settings.min_period_sec:
            raise ValueError(f"선택 시간 길이({duration:.3f} s)가 최소 분석 주기({self.settings.min_period_sec:g} s)에 비해 너무 짧습니다.")
        min_freq = 1.0 / effective_max_period
        max_freq = 1.0 / self.settings.min_period_sec
        band_mask = (frequency >= min_freq) & (frequency <= max_freq) & (frequency > 0)
        if not np.any(band_mask):
            raise ValueError(f"'{column}'의 지정 주기 범위에 FFT bin이 없습니다.")
        peak_table = self._find_peak_table(frequency, amplitude, band_mask)
        finite = interpolated[np.isfinite(interpolated)]
        return FFTResult(
            column=column,
            unit=dataset.unit(column),
            uniform_time=uniform_time,
            original_values=interpolated,
            detrended_values=detrended,
            fft_input_values=fft_input,
            windowed_values=windowed,
            standardized_before_fft=self.settings.standardize_before_fft,
            standardization_scale=scale,
            frequency=frequency,
            amplitude=amplitude,
            complex_spectrum=complex_spectrum,
            band_mask=band_mask,
            peak_table=peak_table,
            sample_interval=sample_interval,
            sample_frequency=1.0 / sample_interval,
            duration=duration,
            frequency_resolution=1.0 / duration,
            mean_value=float(np.mean(finite)),
            standard_deviation=float(np.std(finite, ddof=1)),
            minimum_value=float(np.min(finite)),
            maximum_value=float(np.max(finite)),
        )

    def analyze_moving(
        self,
        dataset: Dataset,
        column: str,
        window_length_sec: float,
        step_sec: float,
        start: float | None = None,
        end: float | None = None,
    ) -> MovingFFTResult:
        """Run the same FFT analysis repeatedly over a moving time window.

        v0.4 returns one row *per detected peak per window* rather than only
        the strongest peak.  Peak ranking is amplitude-based within each
        window and is limited by ``FFTSettings.top_peak_count``.  This keeps
        the FFT calculation identical to :meth:`analyze`; the moving engine
        only repeats it over different time ranges.
        """
        if window_length_sec <= 0 or step_sec <= 0:
            raise ValueError("Window length와 Step은 0보다 커야 합니다.")
        available_start, available_end = dataset.time_range()
        range_start = available_start if start is None else max(float(start), available_start)
        range_end = available_end if end is None else min(float(end), available_end)
        if range_start >= range_end:
            raise ValueError("분석 범위가 올바르지 않습니다.")
        if window_length_sec > (range_end - range_start):
            raise ValueError("Window length가 전체 분석 범위보다 깁니다.")

        rows: list[dict[str, float | int | str]] = []
        idx = 1
        window_start = range_start
        eps = max(1e-9, step_sec * 1e-9)
        while window_start + window_length_sec <= range_end + eps:
            window_end = window_start + window_length_sec
            center = 0.5 * (window_start + window_end)
            try:
                result = self.analyze(dataset, column, window_start, window_end)
                peaks = result.peak_table.head(self.settings.top_peak_count)

                if peaks.empty:
                    rows.append(
                        {
                            "Window": idx,
                            "Start (s)": window_start,
                            "End (s)": window_end,
                            "Center (s)": center,
                            "Peak #": np.nan,
                            "Frequency (Hz)": np.nan,
                            "Period (s)": np.nan,
                            "Amplitude": np.nan,
                            "Peak-to-Peak": np.nan,
                            "Prominence": np.nan,
                            "Cycles in Window": np.nan,
                            "Frequency Resolution (Hz)": result.frequency_resolution,
                            "Std": result.standard_deviation,
                            "Mean": result.mean_value,
                            "Status": "NO PEAK",
                        }
                    )
                else:
                    for _, peak in peaks.iterrows():
                        period = float(peak["Refined Period (s)"])
                        rows.append(
                            {
                                "Window": idx,
                                "Start (s)": window_start,
                                "End (s)": window_end,
                                "Center (s)": center,
                                "Peak #": int(peak["순위"]),
                                "Frequency (Hz)": float(peak["Refined Frequency (Hz)"]),
                                "Period (s)": period,
                                "Amplitude": float(peak["Amplitude"]),
                                "Peak-to-Peak": float(peak["Peak-to-Peak"]),
                                "Prominence": float(peak["Prominence"]),
                                "Cycles in Window": float(window_length_sec / period) if period > 0 else np.nan,
                                "Frequency Resolution (Hz)": result.frequency_resolution,
                                "Std": result.standard_deviation,
                                "Mean": result.mean_value,
                                "Status": "OK",
                            }
                        )
            except Exception as exc:
                rows.append(
                    {
                        "Window": idx,
                        "Start (s)": window_start,
                        "End (s)": window_end,
                        "Center (s)": center,
                        "Peak #": np.nan,
                        "Frequency (Hz)": np.nan,
                        "Period (s)": np.nan,
                        "Amplitude": np.nan,
                        "Peak-to-Peak": np.nan,
                        "Prominence": np.nan,
                        "Cycles in Window": np.nan,
                        "Frequency Resolution (Hz)": np.nan,
                        "Std": np.nan,
                        "Mean": np.nan,
                        "Status": f"ERROR: {exc}",
                    }
                )
            idx += 1
            window_start += step_sec

        return MovingFFTResult(
            column=column,
            window_length_sec=float(window_length_sec),
            step_sec=float(step_sec),
            table=pd.DataFrame(rows),
        )

    @staticmethod
    def calculate_phase_table(columns: list[str], results: dict[str, FFTResult]) -> pd.DataFrame:
        if not columns:
            return pd.DataFrame()
        reference = results[columns[0]]
        if reference.peak_table.empty:
            return pd.DataFrame()
        target_frequency = float(reference.peak_table.iloc[0]["Refined Frequency (Hz)"])
        target_period = 1.0 / target_frequency
        reference_index = int(np.argmin(np.abs(reference.frequency - target_frequency)))
        reference_complex = reference.complex_spectrum[reference_index]
        rows = []
        for column in columns:
            result = results[column]
            target_index = int(np.argmin(np.abs(result.frequency - target_frequency)))
            actual_frequency = float(result.frequency[target_index])
            target_complex = result.complex_spectrum[target_index]
            phase_rad = float(np.angle(target_complex * np.conj(reference_complex)))
            phase_deg = float(np.degrees(phase_rad))
            if actual_frequency <= 0:
                delay = np.nan
            else:
                delay = -phase_rad / (2.0 * np.pi * actual_frequency)
                actual_period = 1.0 / actual_frequency
                delay = (delay + actual_period / 2.0) % actual_period - actual_period / 2.0
            rows.append(
                {
                    "Reference": columns[0],
                    "Compared": column,
                    "Reference Dominant Frequency (Hz)": target_frequency,
                    "Reference Dominant Period (s)": target_period,
                    "Used FFT Bin Frequency (Hz)": actual_frequency,
                    "Relative Phase (deg)": phase_deg,
                    "Delay Relative to Reference (s)": delay,
                }
            )
        return pd.DataFrame(rows)
