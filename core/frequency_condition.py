from __future__ import annotations

from dataclasses import dataclass
import math
from collections import defaultdict
from typing import Iterable

import numpy as np
import pandas as pd
from scipy import signal

from .dataset import Dataset, TIME_COLUMN


@dataclass(frozen=True)
class FrequencyConditionSettings:
    """Settings for condition-resolved frequency statistics.

    This analyzer is intentionally descriptive.  It maps spectral strength to
    measured operating conditions and does not calculate an O/X phenomenon
    label or any classification score.
    """

    frequency_low_hz: float = 0.2
    frequency_high_hz: float = 4.8
    frequency_grid_hz: float = 0.05
    window_length_sec: float = 20.0
    step_sec: float = 2.0
    detrend_type: str = "linear"
    window_name: str = "hann"
    target_mode: str = "both"  # frequency, band, or both; applies to the 2-D condition map
    selected_frequency_hz: float = 3.07
    selected_band_low_hz: float = 2.8
    selected_band_high_hz: float = 3.3
    condition_x_bin_width: float = 0.5
    condition_y_bin_width: float = 1.0
    minimum_windows_per_cell: int = 1

    def validate(self) -> None:
        if self.frequency_low_hz <= 0 or self.frequency_high_hz <= 0:
            raise ValueError("Frequency range는 0보다 커야 합니다.")
        if self.frequency_low_hz >= self.frequency_high_hz:
            raise ValueError("Frequency Low는 High보다 작아야 합니다.")
        if self.frequency_grid_hz <= 0:
            raise ValueError("Frequency grid는 0보다 커야 합니다.")
        if self.window_length_sec <= 0 or self.step_sec <= 0:
            raise ValueError("Window와 Step은 0보다 커야 합니다.")
        if self.detrend_type not in {"linear", "constant"}:
            raise ValueError("Detrend는 linear 또는 constant만 지원합니다.")
        if self.window_name.casefold() not in {"hann", "hamming", "blackman", "boxcar", "rectangular", "none"}:
            raise ValueError("지원하지 않는 Window 함수입니다.")
        if self.target_mode not in {"frequency", "band", "both"}:
            raise ValueError("2-D target mode는 frequency, band, both 중 하나여야 합니다.")
        if self.target_mode in {"frequency", "both"}:
            if self.selected_frequency_hz <= 0:
                raise ValueError("Selected frequency는 0보다 커야 합니다.")
        if self.target_mode in {"band", "both"}:
            if self.selected_band_low_hz <= 0 or self.selected_band_high_hz <= 0:
                raise ValueError("Selected band는 0보다 커야 합니다.")
            if self.selected_band_low_hz >= self.selected_band_high_hz:
                raise ValueError("Selected Band Low는 High보다 작아야 합니다.")
        if self.condition_x_bin_width <= 0 or self.condition_y_bin_width <= 0:
            raise ValueError("Condition bin width는 0보다 커야 합니다.")
        if self.minimum_windows_per_cell < 1:
            raise ValueError("Minimum windows per cell은 1 이상이어야 합니다.")


@dataclass
class FrequencyConditionResult:
    dataset_names: list[str]
    signal_variables: list[str]
    condition_x: str
    condition_y: str
    settings: FrequencyConditionSettings
    effective_frequency_high_hz: float
    window_table: pd.DataFrame
    condition_frequency_table: pd.DataFrame
    condition_2d_table: pd.DataFrame


class FrequencyConditionAnalyzer:
    """Map frequency content against arbitrary numeric operating conditions.

    Outputs are aggregated by measured condition bins.  No legacy phenomenon
    threshold, event marker, image label, K-means class, or O/X state is used.
    """

    def __init__(self, settings: FrequencyConditionSettings | None = None):
        self.settings = settings or FrequencyConditionSettings()
        self.settings.validate()

    def _window(self, length: int) -> np.ndarray:
        name = self.settings.window_name.casefold()
        if name == "hann":
            return signal.windows.hann(length, sym=False)
        if name == "hamming":
            return signal.windows.hamming(length, sym=False)
        if name == "blackman":
            return signal.windows.blackman(length, sym=False)
        return signal.windows.boxcar(length)

    @staticmethod
    def _median_dt(time_values: np.ndarray) -> float:
        diff = np.diff(np.asarray(time_values, dtype=float))
        diff = diff[np.isfinite(diff) & (diff > 0)]
        if diff.size < 2:
            raise ValueError("시간 간격을 계산할 수 없습니다.")
        dt = float(np.median(diff))
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError("계산된 시간 간격이 올바르지 않습니다.")
        return dt

    @staticmethod
    def _bin_center(value: float, width: float) -> float:
        return float(math.floor(float(value) / float(width)) * float(width) + 0.5 * float(width))

    @staticmethod
    def _bin_label(center: float, width: float) -> str:
        lo = center - 0.5 * width
        hi = center + 0.5 * width
        return f"{lo:g}~{hi:g}"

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

    @staticmethod
    def _prepare_frame(dataset: Dataset, columns: Iterable[str]) -> pd.DataFrame:
        cols = list(dict.fromkeys(str(c) for c in columns))
        frame = pd.DataFrame({TIME_COLUMN: pd.to_numeric(dataset.data[TIME_COLUMN], errors="coerce")})
        for column in cols:
            if column not in dataset.data.columns:
                raise KeyError(f"Dataset '{dataset.name}'에 '{column}' 열이 없습니다.")
            frame[column] = pd.to_numeric(dataset.data[column], errors="coerce")
        frame = frame.dropna(subset=[TIME_COLUMN]).sort_values(TIME_COLUMN, kind="mergesort")
        frame = frame.groupby(TIME_COLUMN, as_index=False, sort=True).mean(numeric_only=True)
        if len(frame) < 32:
            raise ValueError(f"Dataset '{dataset.name}'의 유효 시간 데이터가 32개 미만입니다.")
        return frame

    def _signal_metrics(
        self,
        time_grid: np.ndarray,
        values: np.ndarray,
        effective_high_hz: float,
        frequency_grid: np.ndarray,
    ) -> dict[str, object]:
        dt = float(np.median(np.diff(time_grid)))
        fs = 1.0 / dt
        detrended = np.asarray(signal.detrend(values, type=self.settings.detrend_type), dtype=float)
        n = len(detrended)
        frequencies = np.fft.rfftfreq(n, d=dt)
        positive = frequencies > 0
        analysis = positive & (frequencies >= self.settings.frequency_low_hz) & (frequencies <= effective_high_hz)
        if not np.any(analysis):
            raise ValueError("선택 Frequency range에 FFT bin이 없습니다.")

        raw_spectrum = np.fft.rfft(detrended)
        raw_power = np.abs(raw_spectrum) ** 2

        taper = self._window(n)
        tapered_spectrum = np.fft.rfft(detrended * taper)
        denom = float(np.sum(taper))
        if denom <= 0:
            raise ValueError("Window normalization을 계산할 수 없습니다.")
        amplitude = 2.0 * np.abs(tapered_spectrum) / denom
        if amplitude.size:
            amplitude[0] = 0.0

        analysis_indices = np.flatnonzero(analysis)
        dominant_idx = int(analysis_indices[int(np.argmax(amplitude[analysis]))])
        dominant_frequency, dominant_amplitude = self._refine_peak(frequencies, amplitude, dominant_idx)
        dominant_frequency = float(np.clip(dominant_frequency, self.settings.frequency_low_hz, effective_high_hz))

        selected_frequency_amplitude = float("nan")
        if self.settings.target_mode in {"frequency", "both"}:
            selected_frequency_amplitude = float(np.interp(self.settings.selected_frequency_hz, frequencies, amplitude))

        band_rms = float("nan")
        band_peak_frequency = float("nan")
        band_peak_amplitude = float("nan")
        band_power_ratio = float("nan")
        if self.settings.target_mode in {"band", "both"}:
            band = (
                positive
                & (frequencies >= self.settings.selected_band_low_hz)
                & (frequencies <= self.settings.selected_band_high_hz)
            )
            if not np.any(band):
                raise ValueError("Selected band에 FFT bin이 없습니다.")
            band_indices = np.flatnonzero(band)
            band_peak_idx = int(band_indices[int(np.argmax(amplitude[band]))])
            band_peak_frequency, band_peak_amplitude = self._refine_peak(frequencies, amplitude, band_peak_idx)
            band_peak_frequency = float(np.clip(
                band_peak_frequency,
                self.settings.selected_band_low_hz,
                self.settings.selected_band_high_hz,
            ))

            filtered_spectrum = np.zeros_like(raw_spectrum)
            filtered_spectrum[band] = raw_spectrum[band]
            band_signal = np.fft.irfft(filtered_spectrum, n=n)
            band_rms = float(np.sqrt(np.mean(band_signal ** 2)))
            positive_power = float(np.sum(raw_power[positive]))
            band_power_ratio = float(np.sum(raw_power[band]) / positive_power) if positive_power > 0 else float("nan")

        grid_amplitude = np.interp(frequency_grid, frequencies, amplitude, left=np.nan, right=np.nan)
        return {
            "frequency_grid_amplitude": grid_amplitude,
            "dominant_frequency_hz": dominant_frequency,
            "dominant_amplitude": dominant_amplitude,
            "selected_frequency_amplitude": selected_frequency_amplitude,
            "selected_band_rms": band_rms,
            "selected_band_peak_frequency_hz": band_peak_frequency,
            "selected_band_peak_amplitude": band_peak_amplitude,
            "selected_band_power_ratio": band_power_ratio,
        }

    def analyze(
        self,
        datasets: list[Dataset],
        signal_variables: list[str],
        *,
        condition_x: str,
        condition_y: str,
        start: float | None = None,
        end: float | None = None,
    ) -> FrequencyConditionResult:
        self.settings.validate()
        datasets = list(datasets)
        if not datasets:
            raise ValueError("Dataset을 하나 이상 선택하세요.")
        signal_variables = list(dict.fromkeys(str(v) for v in signal_variables if str(v)))
        if not signal_variables:
            raise ValueError("Signal variable을 하나 이상 선택하세요.")
        if not condition_x or not condition_y:
            raise ValueError("Condition X/Y 변수를 선택하세요.")

        required = list(dict.fromkeys([condition_x, condition_y, *signal_variables]))
        prepared: list[tuple[Dataset, pd.DataFrame, float]] = []
        nyquists: list[float] = []
        for dataset in datasets:
            if TIME_COLUMN not in dataset.data.columns:
                raise KeyError(f"Dataset '{dataset.name}'에 시간 열이 없습니다.")
            frame = self._prepare_frame(dataset, required)
            dt = self._median_dt(frame[TIME_COLUMN].to_numpy(float))
            prepared.append((dataset, frame, dt))
            nyquists.append(0.5 / dt)

        common_nyquist = min(nyquists) * (1.0 - 1e-9)
        effective_high = min(float(self.settings.frequency_high_hz), common_nyquist)
        if effective_high <= self.settings.frequency_low_hz:
            raise ValueError(
                f"공통 Nyquist 때문에 유효 Frequency High({effective_high:g} Hz)가 Low 이하입니다."
            )
        if self.settings.target_mode in {"frequency", "both"} and self.settings.selected_frequency_hz > common_nyquist:
            raise ValueError(
                f"Selected frequency({self.settings.selected_frequency_hz:g} Hz)가 공통 Nyquist({common_nyquist:g} Hz)를 벗어납니다."
            )
        if self.settings.target_mode in {"band", "both"} and self.settings.selected_band_high_hz > common_nyquist:
            raise ValueError(
                f"Selected Band High({self.settings.selected_band_high_hz:g} Hz)가 공통 Nyquist({common_nyquist:g} Hz)를 벗어납니다."
            )

        frequency_grid = np.arange(
            self.settings.frequency_low_hz,
            effective_high + 0.5 * self.settings.frequency_grid_hz,
            self.settings.frequency_grid_hz,
            dtype=float,
        )
        frequency_grid = frequency_grid[frequency_grid <= effective_high + 1e-12]
        if frequency_grid.size < 2:
            raise ValueError("Frequency grid가 너무 적습니다. Grid spacing을 줄이세요.")

        window_rows: list[dict[str, object]] = []
        # key -> [count, sum, sum_sq, peak_count]
        cf_acc: dict[tuple[str, float, float], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
        cf_window_count: dict[tuple[str, float], int] = defaultdict(int)
        # key -> [count, selected_amp_sum, band_rms_sum, band_peak_amp_sum,
        #         band_peak_freq_sum, band_power_ratio_sum, dominant_freq_sum]
        c2_acc: dict[tuple[str, float, float], list[float]] = defaultdict(lambda: [0.0] * 7)

        total_windows = 0
        for dataset, frame, dt in prepared:
            time_values = frame[TIME_COLUMN].to_numpy(float)
            available_start = float(time_values[0])
            available_end = float(time_values[-1])
            range_start = available_start if start is None else max(float(start), available_start)
            range_end = available_end if end is None else min(float(end), available_end)
            if range_start >= range_end or self.settings.window_length_sec > range_end - range_start:
                continue

            x_values = frame[condition_x].to_numpy(float)
            y_values = frame[condition_y].to_numpy(float)
            signal_arrays = {v: frame[v].to_numpy(float) for v in signal_variables}
            window_start = range_start
            window_index = 1
            eps = max(1e-9, self.settings.step_sec * 1e-9)
            while window_start + self.settings.window_length_sec <= range_end + eps:
                window_end = window_start + self.settings.window_length_sec
                left = int(np.searchsorted(time_values, window_start, side="left"))
                right = int(np.searchsorted(time_values, window_end, side="right"))
                if right - left >= 16:
                    t_slice = time_values[left:right]
                    x_slice = x_values[left:right]
                    y_slice = y_values[left:right]
                    x_finite = x_slice[np.isfinite(x_slice)]
                    y_finite = y_slice[np.isfinite(y_slice)]
                    if x_finite.size and y_finite.size:
                        x_mean = float(np.mean(x_finite))
                        y_mean = float(np.mean(y_finite))
                        x_center = self._bin_center(x_mean, self.settings.condition_x_bin_width)
                        y_center = self._bin_center(y_mean, self.settings.condition_y_bin_width)
                        grid = np.arange(float(t_slice[0]), float(t_slice[-1]) + 0.5 * dt, dt, dtype=float)
                        if grid.size >= 32:
                            total_windows += 1
                            for variable in signal_variables:
                                values_slice = signal_arrays[variable][left:right]
                                mask = np.isfinite(t_slice) & np.isfinite(values_slice)
                                if int(np.count_nonzero(mask)) < 16:
                                    window_rows.append({
                                        "Dataset": dataset.name,
                                        "Window": window_index,
                                        "Start (s)": float(window_start),
                                        "End (s)": float(window_end),
                                        "Center (s)": 0.5 * (window_start + window_end),
                                        "Signal": variable,
                                        "Signal Unit": dataset.unit(variable),
                                        "Condition X": condition_x,
                                        "Condition X Unit": dataset.unit(condition_x),
                                        "Condition X Mean": x_mean,
                                        "Condition X Bin Center": x_center,
                                        "Condition Y": condition_y,
                                        "Condition Y Unit": dataset.unit(condition_y),
                                        "Condition Y Mean": y_mean,
                                        "Condition Y Bin Center": y_center,
                                        "Status": "ERROR: 유효 Signal 데이터가 16개 미만",
                                    })
                                    continue
                                aligned = np.interp(grid, t_slice[mask], values_slice[mask])
                                try:
                                    metrics = self._signal_metrics(grid, aligned, effective_high, frequency_grid)
                                except Exception as exc:
                                    window_rows.append({
                                        "Dataset": dataset.name,
                                        "Window": window_index,
                                        "Start (s)": float(window_start),
                                        "End (s)": float(window_end),
                                        "Center (s)": 0.5 * (window_start + window_end),
                                        "Signal": variable,
                                        "Signal Unit": dataset.unit(variable),
                                        "Condition X": condition_x,
                                        "Condition X Unit": dataset.unit(condition_x),
                                        "Condition X Mean": x_mean,
                                        "Condition X Bin Center": x_center,
                                        "Condition Y": condition_y,
                                        "Condition Y Unit": dataset.unit(condition_y),
                                        "Condition Y Mean": y_mean,
                                        "Condition Y Bin Center": y_center,
                                        "Status": f"ERROR: {exc}",
                                    })
                                    continue

                                dominant_frequency = float(metrics["dominant_frequency_hz"])
                                nearest_peak_grid = float(frequency_grid[int(np.argmin(np.abs(frequency_grid - dominant_frequency)))])
                                grid_amplitude = np.asarray(metrics["frequency_grid_amplitude"], dtype=float)
                                cf_window_count[(variable, x_center)] += 1
                                for f_value, amplitude_value in zip(frequency_grid, grid_amplitude):
                                    if not math.isfinite(float(amplitude_value)):
                                        continue
                                    acc = cf_acc[(variable, x_center, float(f_value))]
                                    amp = float(amplitude_value)
                                    acc[0] += 1.0
                                    acc[1] += amp
                                    acc[2] += amp * amp
                                    if abs(float(f_value) - nearest_peak_grid) <= self.settings.frequency_grid_hz * 0.25:
                                        acc[3] += 1.0

                                acc2 = c2_acc[(variable, x_center, y_center)]
                                acc2[0] += 1.0
                                if self.settings.target_mode in {"frequency", "both"}:
                                    acc2[1] += float(metrics["selected_frequency_amplitude"])
                                if self.settings.target_mode in {"band", "both"}:
                                    acc2[2] += float(metrics["selected_band_rms"])
                                    acc2[3] += float(metrics["selected_band_peak_amplitude"])
                                    acc2[4] += float(metrics["selected_band_peak_frequency_hz"])
                                    acc2[5] += float(metrics["selected_band_power_ratio"])
                                acc2[6] += dominant_frequency

                                window_rows.append({
                                    "Dataset": dataset.name,
                                    "Window": window_index,
                                    "Start (s)": float(window_start),
                                    "End (s)": float(window_end),
                                    "Center (s)": 0.5 * (window_start + window_end),
                                    "Signal": variable,
                                    "Signal Unit": dataset.unit(variable),
                                    "Condition X": condition_x,
                                    "Condition X Unit": dataset.unit(condition_x),
                                    "Condition X Mean": x_mean,
                                    "Condition X Bin Center": x_center,
                                    "Condition Y": condition_y,
                                    "Condition Y Unit": dataset.unit(condition_y),
                                    "Condition Y Mean": y_mean,
                                    "Condition Y Bin Center": y_center,
                                    "Dominant Frequency (Hz)": dominant_frequency,
                                    "Dominant FFT Amplitude": float(metrics["dominant_amplitude"]),
                                    "2-D Target Mode": self.settings.target_mode,
                                    "Selected Frequency (Hz)": float(self.settings.selected_frequency_hz) if self.settings.target_mode in {"frequency", "both"} else float("nan"),
                                    "Selected Frequency FFT Amplitude": float(metrics["selected_frequency_amplitude"]),
                                    "Selected Band Low (Hz)": float(self.settings.selected_band_low_hz) if self.settings.target_mode in {"band", "both"} else float("nan"),
                                    "Selected Band High (Hz)": float(self.settings.selected_band_high_hz) if self.settings.target_mode in {"band", "both"} else float("nan"),
                                    "Selected Band RMS": float(metrics["selected_band_rms"]),
                                    "Selected Band Peak Frequency (Hz)": float(metrics["selected_band_peak_frequency_hz"]),
                                    "Selected Band Peak FFT Amplitude": float(metrics["selected_band_peak_amplitude"]),
                                    "Selected Band Power Ratio": float(metrics["selected_band_power_ratio"]),
                                    "Status": "OK",
                                })
                window_index += 1
                window_start += self.settings.step_sec

        if not window_rows:
            raise ValueError("분석 가능한 이동 시간창이 없습니다.")

        cf_rows: list[dict[str, object]] = []
        for (variable, x_center, frequency_hz), acc in sorted(cf_acc.items(), key=lambda item: (item[0][0], item[0][1], item[0][2])):
            count = int(acc[0])
            if count < self.settings.minimum_windows_per_cell:
                continue
            window_count = int(cf_window_count[(variable, x_center)])
            mean_amp = acc[1] / count
            rms_amp = math.sqrt(acc[2] / count)
            peak_occurrence = acc[3] / window_count if window_count > 0 else float("nan")
            cf_rows.append({
                "Signal": variable,
                "Signal Unit": datasets[0].unit(variable),
                "Condition X": condition_x,
                "Condition X Unit": datasets[0].unit(condition_x),
                "Condition X Bin Center": x_center,
                "Condition X Bin": self._bin_label(x_center, self.settings.condition_x_bin_width),
                "Frequency (Hz)": frequency_hz,
                "Window Count": count,
                "Mean FFT Amplitude": mean_amp,
                "RMS FFT Amplitude": rms_amp,
                "Dominant Peak Occurrence Ratio": peak_occurrence,
            })

        c2_rows: list[dict[str, object]] = []
        for (variable, x_center, y_center), acc in sorted(c2_acc.items(), key=lambda item: (item[0][0], item[0][1], item[0][2])):
            count = int(acc[0])
            if count < self.settings.minimum_windows_per_cell:
                continue
            c2_rows.append({
                "Signal": variable,
                "Signal Unit": datasets[0].unit(variable),
                "Condition X": condition_x,
                "Condition X Unit": datasets[0].unit(condition_x),
                "Condition X Bin Center": x_center,
                "Condition X Bin": self._bin_label(x_center, self.settings.condition_x_bin_width),
                "Condition Y": condition_y,
                "Condition Y Unit": datasets[0].unit(condition_y),
                "Condition Y Bin Center": y_center,
                "Condition Y Bin": self._bin_label(y_center, self.settings.condition_y_bin_width),
                "Window Count": count,
                "2-D Target Mode": self.settings.target_mode,
                "Mean Selected Frequency FFT Amplitude": acc[1] / count if self.settings.target_mode in {"frequency", "both"} else float("nan"),
                "Mean Selected Band RMS": acc[2] / count if self.settings.target_mode in {"band", "both"} else float("nan"),
                "Mean Selected Band Peak FFT Amplitude": acc[3] / count if self.settings.target_mode in {"band", "both"} else float("nan"),
                "Mean Selected Band Peak Frequency (Hz)": acc[4] / count if self.settings.target_mode in {"band", "both"} else float("nan"),
                "Mean Selected Band Power Ratio": acc[5] / count if self.settings.target_mode in {"band", "both"} else float("nan"),
                "Mean Dominant Frequency (Hz)": acc[6] / count,
            })

        return FrequencyConditionResult(
            dataset_names=[dataset.name for dataset in datasets],
            signal_variables=signal_variables,
            condition_x=condition_x,
            condition_y=condition_y,
            settings=self.settings,
            effective_frequency_high_hz=float(effective_high),
            window_table=pd.DataFrame(window_rows),
            condition_frequency_table=pd.DataFrame(cf_rows),
            condition_2d_table=pd.DataFrame(c2_rows),
        )
