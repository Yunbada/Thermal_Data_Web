from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd
from scipy import signal

from .dataset import Dataset, TIME_COLUMN
from .signal_utils import coherence_at_frequency, complex_projection, fft_window, median_positive_dt


@dataclass(frozen=True)
class ModulationSettings:
    """Settings for carrier-envelope / long-period modulation analysis.

    This module is deliberately diagnostic.  It tests whether the *strength* of
    a selected carrier band (for example around 2.5 Hz) has a long-period
    envelope and whether that envelope is related to a slow component in the
    same or another measured variable.  It does not label the relationship as
    causal.
    """

    carrier_low_hz: float = 2.3
    carrier_high_hz: float = 2.7
    long_period_min_sec: float = 10.0
    long_period_max_sec: float = 200.0
    detrend_type: str = "linear"
    window_name: str = "hann"
    filter_order: int = 4
    envelope_smoothing_sec: float = 1.0
    minimum_long_cycles: float = 3.0

    def validate(self) -> None:
        if self.carrier_low_hz <= 0 or self.carrier_high_hz <= 0:
            raise ValueError("Carrier band frequency는 0보다 커야 합니다.")
        if self.carrier_low_hz >= self.carrier_high_hz:
            raise ValueError("Carrier Low는 Carrier High보다 작아야 합니다.")
        if self.long_period_min_sec <= 0 or self.long_period_max_sec <= 0:
            raise ValueError("Long-period 범위는 0보다 커야 합니다.")
        if self.long_period_min_sec >= self.long_period_max_sec:
            raise ValueError("Long-period Min은 Max보다 작아야 합니다.")
        if self.detrend_type not in {"linear", "constant"}:
            raise ValueError("Detrend는 linear 또는 constant만 지원합니다.")
        if self.window_name not in {"hann", "hamming", "blackman", "boxcar"}:
            raise ValueError("지원하지 않는 FFT window입니다.")
        if int(self.filter_order) < 2 or int(self.filter_order) > 12:
            raise ValueError("Band-pass filter order는 2~12 범위여야 합니다.")
        if self.envelope_smoothing_sec < 0:
            raise ValueError("Envelope smoothing은 0 이상이어야 합니다.")
        if self.minimum_long_cycles <= 0:
            raise ValueError("Minimum long cycles는 0보다 커야 합니다.")


@dataclass
class ModulationSeries:
    variable: str
    unit: str
    time: np.ndarray
    original: np.ndarray
    detrended: np.ndarray
    carrier_signal: np.ndarray
    envelope: np.ndarray
    envelope_long_component: np.ndarray
    original_long_component: np.ndarray
    reference_long_component: np.ndarray | None
    envelope_frequency: np.ndarray
    envelope_period: np.ndarray
    envelope_fft_amplitude: np.ndarray
    original_fft_amplitude: np.ndarray


@dataclass
class ModulationResult:
    dataset_name: str
    variables: list[str]
    reference_column: str | None
    start: float
    end: float
    settings: ModulationSettings
    summary_table: pd.DataFrame
    time_table: pd.DataFrame
    spectrum_table: pd.DataFrame
    series: dict[str, ModulationSeries]


class ModulationAnalyzer:
    """Carrier-band envelope and long-period modulation diagnostics.

    Workflow
    --------
    1. Interpolate selected signals to one uniform time grid.
    2. Detrend and zero-phase band-pass filter the carrier band.
    3. Obtain the analytic-signal envelope with a Hilbert transform.
    4. FFT the envelope in the requested long-period range.
    5. Compare that modulation frequency with the original low-frequency
       component and, optionally, one reference variable via coherence/phase/
       cross-correlation.

    A matching envelope period, slow signal period, and high coherence can
    support an amplitude-modulation relationship, but this class intentionally
    does not convert that into a causality judgement.
    """

    def __init__(self, settings: ModulationSettings | None = None):
        self.settings = settings or ModulationSettings()
        self.settings.validate()

    @staticmethod
    def _median_dt(time_values: np.ndarray) -> float:
        return median_positive_dt(time_values)

    def _window(self, n: int) -> np.ndarray:
        return fft_window(self.settings.window_name, n, strict=False)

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
    def _complex_projection(values: np.ndarray, time: np.ndarray, frequency_hz: float, window: np.ndarray) -> complex:
        return complex_projection(values, time, frequency_hz, window)

    @staticmethod
    def _projection_amplitude(values: np.ndarray, time: np.ndarray, frequency_hz: float, window: np.ndarray) -> float:
        denom = float(np.sum(window))
        if denom <= 0:
            return float("nan")
        projection = ModulationAnalyzer._complex_projection(values, time, frequency_hz, window)
        return float(2.0 * abs(projection) / denom)

    @staticmethod
    def _moving_average_reflect(values: np.ndarray, samples: int) -> np.ndarray:
        values = np.asarray(values, dtype=float)
        samples = int(max(1, samples))
        if samples <= 1 or values.size < 3:
            return values.copy()
        if samples % 2 == 0:
            samples += 1
        samples = min(samples, max(1, values.size // 3 * 2 + 1))
        if samples <= 1:
            return values.copy()
        pad = samples // 2
        padded = np.pad(values, (pad, pad), mode="reflect")
        kernel = np.ones(samples, dtype=float) / float(samples)
        return np.convolve(padded, kernel, mode="valid")

    @staticmethod
    def _fft_band_reconstruct(values: np.ndarray, dt: float, low_hz: float, high_hz: float) -> np.ndarray:
        values = np.asarray(values, dtype=float)
        spectrum = np.fft.rfft(values)
        frequencies = np.fft.rfftfreq(values.size, d=dt)
        keep = (frequencies >= float(low_hz)) & (frequencies <= float(high_hz))
        filtered = np.zeros_like(spectrum)
        filtered[keep] = spectrum[keep]
        return np.fft.irfft(filtered, n=values.size)

    @staticmethod
    def _coherence_at_frequency(reference: np.ndarray, target: np.ndarray, fs: float, frequency_hz: float) -> tuple[float, float]:
        return coherence_at_frequency(
            reference, target, fs, frequency_hz, detrend="constant", clip=False
        )

    @staticmethod
    def _xcorr_limited(reference: np.ndarray, target: np.ndarray, dt: float, period: float) -> tuple[float, float]:
        reference = np.asarray(reference, dtype=float)
        target = np.asarray(target, dtype=float)
        if reference.size != target.size or reference.size < 16:
            return float("nan"), float("nan")
        ref_std = float(np.std(reference))
        tar_std = float(np.std(target))
        if ref_std <= 0 or tar_std <= 0:
            return float("nan"), float("nan")
        a = (reference - np.mean(reference)) / ref_std
        b = (target - np.mean(target)) / tar_std
        corr = signal.correlate(b, a, mode="full", method="fft")
        lags = signal.correlation_lags(len(b), len(a), mode="full")
        # Positive lag means target occurs later than reference.
        max_lag = max(1, int(round(0.5 * float(period) / float(dt))))
        mask = np.abs(lags) <= max_lag
        if not np.any(mask):
            return float("nan"), float("nan")
        local_corr = corr[mask]
        local_lags = lags[mask]
        idx = int(np.argmax(local_corr))
        lag_samples = float(local_lags[idx])
        # Sub-sample parabolic refinement on the correlation peak.
        if 0 < idx < len(local_corr) - 1:
            left, center, right = map(float, (local_corr[idx - 1], local_corr[idx], local_corr[idx + 1]))
            denom = left - 2.0 * center + right
            if math.isfinite(denom) and abs(denom) > 1e-30:
                lag_samples += float(np.clip(0.5 * (left - right) / denom, -0.5, 0.5))
        delay = lag_samples * float(dt)
        # Report a conventional Pearson r after shifting by the nearest sample.
        integer_lag = int(round(lag_samples))
        if integer_lag > 0:
            r1, r2 = a[:-integer_lag], b[integer_lag:]
        elif integer_lag < 0:
            r1, r2 = a[-integer_lag:], b[:integer_lag]
        else:
            r1, r2 = a, b
        r = float(np.corrcoef(r1, r2)[0, 1]) if len(r1) >= 3 else float("nan")
        return delay, r

    @staticmethod
    def _prepare_uniform(
        dataset: Dataset,
        columns: list[str],
        start: float | None,
        end: float | None,
    ) -> tuple[np.ndarray, float, dict[str, np.ndarray], float, float]:
        if TIME_COLUMN not in dataset.data.columns:
            raise KeyError(f"시간 열 '{TIME_COLUMN}'이 없습니다.")
        frame = pd.DataFrame({"time": pd.to_numeric(dataset.data[TIME_COLUMN], errors="coerce")})
        for column in columns:
            if column not in dataset.data.columns:
                raise KeyError(f"'{column}' 열이 없습니다.")
            frame[column] = pd.to_numeric(dataset.data[column], errors="coerce")
        frame = frame.dropna(subset=["time"]).sort_values("time", kind="mergesort")
        frame = frame.groupby("time", as_index=False, sort=True).mean(numeric_only=True)
        if start is not None:
            frame = frame[frame["time"] >= float(start)]
        if end is not None:
            frame = frame[frame["time"] <= float(end)]
        if len(frame) < 64:
            raise ValueError("선택 범위의 유효 시간 데이터가 64개 미만입니다.")
        raw_time = frame["time"].to_numpy(dtype=float)
        dt = ModulationAnalyzer._median_dt(raw_time)
        actual_start, actual_end = float(raw_time[0]), float(raw_time[-1])
        grid = np.arange(actual_start, actual_end + 0.5 * dt, dt, dtype=float)
        if grid.size < 64:
            raise ValueError("균일 보간 후 데이터가 64개 미만입니다.")
        values: dict[str, np.ndarray] = {}
        for column in columns:
            y = frame[column].to_numpy(dtype=float)
            mask = np.isfinite(raw_time) & np.isfinite(y)
            if int(np.count_nonzero(mask)) < 64:
                raise ValueError(f"'{column}'의 유효 데이터가 64개 미만입니다.")
            values[column] = np.interp(grid, raw_time[mask], y[mask]).astype(float, copy=False)
        return grid, dt, values, actual_start, actual_end

    def _fft_amplitude(self, values: np.ndarray, dt: float) -> tuple[np.ndarray, np.ndarray]:
        values = np.asarray(values, dtype=float)
        taper = self._window(values.size)
        spectrum = np.fft.rfft(values * taper)
        frequency = np.fft.rfftfreq(values.size, d=dt)
        denom = float(np.sum(taper))
        amplitude = 2.0 * np.abs(spectrum) / denom if denom > 0 else np.full_like(frequency, np.nan)
        if amplitude.size:
            amplitude[0] = 0.0
        return frequency, amplitude

    def analyze(
        self,
        dataset: Dataset,
        variables: list[str],
        reference_column: str | None = None,
        start: float | None = None,
        end: float | None = None,
    ) -> ModulationResult:
        self.settings.validate()
        variables = [str(v) for v in dict.fromkeys(variables)]
        if not variables:
            raise ValueError("분석할 변수를 하나 이상 선택하세요.")
        columns = list(variables)
        if reference_column and reference_column not in columns:
            columns.append(str(reference_column))

        time, dt, aligned, actual_start, actual_end = self._prepare_uniform(dataset, columns, start, end)
        fs = 1.0 / dt
        nyquist = fs / 2.0
        if self.settings.carrier_high_hz >= nyquist:
            raise ValueError(
                f"Carrier High {self.settings.carrier_high_hz:g} Hz가 Nyquist {nyquist:g} Hz 이상입니다."
            )
        duration = float(time[-1] - time[0])
        low_mod_hz = 1.0 / self.settings.long_period_max_sec
        high_mod_hz = 1.0 / self.settings.long_period_min_sec
        if high_mod_hz >= nyquist:
            raise ValueError("Long-period 범위가 현재 sampling frequency와 맞지 않습니다.")
        frequency_resolution = 1.0 / duration if duration > 0 else float("nan")

        sos = signal.butter(
            int(self.settings.filter_order),
            [self.settings.carrier_low_hz, self.settings.carrier_high_hz],
            btype="bandpass",
            fs=fs,
            output="sos",
        )
        taper = self._window(len(time))
        reference_detrended = None
        if reference_column:
            reference_detrended = signal.detrend(aligned[reference_column], type=self.settings.detrend_type)

        summary_rows: list[dict[str, object]] = []
        time_frames: list[pd.DataFrame] = []
        spectrum_frames: list[pd.DataFrame] = []
        series_map: dict[str, ModulationSeries] = {}

        for variable in variables:
            original = aligned[variable]
            detrended = signal.detrend(original, type=self.settings.detrend_type)
            try:
                carrier = signal.sosfiltfilt(sos, detrended)
            except ValueError as exc:
                raise ValueError(f"'{variable}' carrier band-pass 실패: {exc}") from exc
            envelope = np.abs(signal.hilbert(carrier))
            smoothing_samples = int(round(self.settings.envelope_smoothing_sec / dt)) if self.settings.envelope_smoothing_sec > 0 else 1
            envelope = self._moving_average_reflect(envelope, smoothing_samples)
            envelope_detrended = signal.detrend(envelope, type=self.settings.detrend_type)

            env_frequency, env_amplitude = self._fft_amplitude(envelope_detrended, dt)
            _, original_amplitude = self._fft_amplitude(detrended, dt)
            long_band = (env_frequency >= low_mod_hz) & (env_frequency <= high_mod_hz) & (env_frequency > 0)
            if not np.any(long_band):
                raise ValueError(
                    f"'{variable}'에서 Long-period {self.settings.long_period_min_sec:g}~"
                    f"{self.settings.long_period_max_sec:g}s 범위에 FFT bin이 없습니다. 더 긴 구간을 선택하세요."
                )
            long_indices = np.flatnonzero(long_band)
            peak_index = int(long_indices[int(np.argmax(env_amplitude[long_band]))])
            modulation_frequency, modulation_amplitude = self._refine_peak(env_frequency, env_amplitude, peak_index)
            # A band-edge interpolation can move slightly outside; clamp back to the actual FFT bin.
            if not (low_mod_hz <= modulation_frequency <= high_mod_hz):
                modulation_frequency = float(env_frequency[peak_index])
                modulation_amplitude = float(env_amplitude[peak_index])
            modulation_period = 1.0 / modulation_frequency if modulation_frequency > 0 else float("nan")
            cycles = duration / modulation_period if modulation_period > 0 else float("nan")
            mean_envelope = float(np.mean(envelope))
            modulation_depth = modulation_amplitude / mean_envelope if mean_envelope > 0 else float("nan")

            original_at_mod = self._projection_amplitude(detrended, time, modulation_frequency, taper)
            self_coh, self_coh_bin = self._coherence_at_frequency(envelope_detrended, detrended, fs, modulation_frequency)
            env_projection = self._complex_projection(envelope_detrended, time, modulation_frequency, taper)
            original_projection = self._complex_projection(detrended, time, modulation_frequency, taper)
            if abs(env_projection) > 0 and abs(original_projection) > 0:
                self_phase = float(np.angle(original_projection / env_projection, deg=True))
                self_phase = float((self_phase + 180.0) % 360.0 - 180.0)
                self_delay = -self_phase / 360.0 / modulation_frequency
            else:
                self_phase = float("nan"); self_delay = float("nan")

            envelope_long = self._fft_band_reconstruct(envelope_detrended, dt, low_mod_hz, high_mod_hz)
            original_long = self._fft_band_reconstruct(detrended, dt, low_mod_hz, high_mod_hz)

            reference_amplitude = float("nan")
            reference_coherence = float("nan")
            reference_coh_bin = float("nan")
            reference_phase = float("nan")
            reference_delay = float("nan")
            reference_xcorr_delay = float("nan")
            reference_xcorr_r = float("nan")
            reference_long = None
            if reference_detrended is not None:
                reference_amplitude = self._projection_amplitude(reference_detrended, time, modulation_frequency, taper)
                reference_coherence, reference_coh_bin = self._coherence_at_frequency(
                    reference_detrended, envelope_detrended, fs, modulation_frequency
                )
                ref_projection = self._complex_projection(reference_detrended, time, modulation_frequency, taper)
                if abs(ref_projection) > 0 and abs(env_projection) > 0:
                    # Compared signal = envelope. Negative phase => envelope lags reference.
                    reference_phase = float(np.angle(env_projection / ref_projection, deg=True))
                    reference_phase = float((reference_phase + 180.0) % 360.0 - 180.0)
                    reference_delay = -reference_phase / 360.0 / modulation_frequency
                reference_long = self._fft_band_reconstruct(reference_detrended, dt, low_mod_hz, high_mod_hz)
                reference_xcorr_delay, reference_xcorr_r = self._xcorr_limited(
                    reference_long, envelope_long, dt, modulation_period
                )

            # Carrier peak and AM sideband diagnostics.
            carrier_frequency, carrier_fft_amp = self._fft_amplitude(detrended, dt)
            carrier_band_mask = (
                (carrier_frequency >= self.settings.carrier_low_hz)
                & (carrier_frequency <= self.settings.carrier_high_hz)
            )
            carrier_indices = np.flatnonzero(carrier_band_mask)
            carrier_peak_index = int(carrier_indices[int(np.argmax(carrier_fft_amp[carrier_band_mask]))])
            carrier_peak_frequency, carrier_peak_amplitude = self._refine_peak(
                carrier_frequency, carrier_fft_amp, carrier_peak_index
            )
            if not (self.settings.carrier_low_hz <= carrier_peak_frequency <= self.settings.carrier_high_hz):
                carrier_peak_frequency = float(carrier_frequency[carrier_peak_index])
                carrier_peak_amplitude = float(carrier_fft_amp[carrier_peak_index])
            lower_sideband_hz = carrier_peak_frequency - modulation_frequency
            upper_sideband_hz = carrier_peak_frequency + modulation_frequency
            lower_sideband_amp = (
                self._projection_amplitude(detrended, time, lower_sideband_hz, taper)
                if lower_sideband_hz > 0 else float("nan")
            )
            upper_sideband_amp = (
                self._projection_amplitude(detrended, time, upper_sideband_hz, taper)
                if upper_sideband_hz < nyquist else float("nan")
            )
            sideband_mean = float(np.nanmean([lower_sideband_amp, upper_sideband_amp]))
            sideband_ratio = sideband_mean / carrier_peak_amplitude if carrier_peak_amplitude > 0 else float("nan")

            status = "OK"
            if math.isfinite(cycles) and cycles < self.settings.minimum_long_cycles:
                status = f"Few long cycles ({cycles:.2f} < {self.settings.minimum_long_cycles:g})"

            summary_rows.append(
                {
                    "Variable": variable,
                    "Unit": dataset.unit(variable),
                    "Duration (s)": duration,
                    "Sample dt (s)": dt,
                    "Frequency resolution (Hz)": frequency_resolution,
                    "Carrier Low (Hz)": self.settings.carrier_low_hz,
                    "Carrier High (Hz)": self.settings.carrier_high_hz,
                    "Carrier Peak Frequency (Hz)": carrier_peak_frequency,
                    "Carrier Peak FFT Amplitude": carrier_peak_amplitude,
                    "Carrier Band RMS": float(np.sqrt(np.mean(carrier ** 2))),
                    "Envelope Mean": mean_envelope,
                    "Envelope P2P": float(np.ptp(envelope)),
                    "Modulation Frequency (Hz)": modulation_frequency,
                    "Modulation Period (s)": modulation_period,
                    "Modulation FFT Amplitude": modulation_amplitude,
                    "Modulation Depth (amp/mean envelope)": modulation_depth,
                    "Long Cycles in Range": cycles,
                    "Original FFT Amplitude @ Modulation": original_at_mod,
                    "Envelope↔Original Coherence": self_coh,
                    "Envelope↔Original Coherence Bin (Hz)": self_coh_bin,
                    "Original Phase vs Envelope (deg)": self_phase,
                    "Original Delay vs Envelope (s)": self_delay,
                    "Reference": reference_column or "None",
                    "Reference FFT Amplitude @ Modulation": reference_amplitude,
                    "Envelope↔Reference Coherence": reference_coherence,
                    "Envelope↔Reference Coherence Bin (Hz)": reference_coh_bin,
                    "Envelope Phase vs Reference (deg)": reference_phase,
                    "Envelope Delay vs Reference (s)": reference_delay,
                    "Envelope Xcorr Delay vs Reference (s)": reference_xcorr_delay,
                    "Envelope Xcorr r vs Reference": reference_xcorr_r,
                    "Lower Sideband Frequency (Hz)": lower_sideband_hz,
                    "Lower Sideband Amplitude": lower_sideband_amp,
                    "Upper Sideband Frequency (Hz)": upper_sideband_hz,
                    "Upper Sideband Amplitude": upper_sideband_amp,
                    "Mean Sideband / Carrier": sideband_ratio,
                    "Status": status,
                    "Interpretation": "Amplitude-modulation association only; causality not determined",
                }
            )

            time_frame = pd.DataFrame(
                {
                    "Dataset": dataset.name,
                    "Variable": variable,
                    "Time (s)": time,
                    "Original": original,
                    "Detrended": detrended,
                    "Carrier Band Signal": carrier,
                    "Envelope": envelope,
                    "Envelope Long Component": envelope_long,
                    "Original Long Component": original_long,
                }
            )
            if reference_long is not None:
                time_frame["Reference Long Component"] = reference_long
            time_frames.append(time_frame)

            spectrum_period = np.full_like(env_frequency, np.nan, dtype=float)
            positive_frequency = env_frequency > 0
            spectrum_period[positive_frequency] = 1.0 / env_frequency[positive_frequency]
            spectrum_mask = positive_frequency & (spectrum_period >= self.settings.long_period_min_sec) & (spectrum_period <= self.settings.long_period_max_sec)
            sf = env_frequency[spectrum_mask]
            spectrum_frames.append(
                pd.DataFrame(
                    {
                        "Dataset": dataset.name,
                        "Variable": variable,
                        "Frequency (Hz)": sf,
                        "Period (s)": 1.0 / sf,
                        "Envelope FFT Amplitude": env_amplitude[spectrum_mask],
                        "Original FFT Amplitude": original_amplitude[spectrum_mask],
                    }
                )
            )

            series_map[variable] = ModulationSeries(
                variable=variable,
                unit=dataset.unit(variable),
                time=time.copy(),
                original=original.copy(),
                detrended=detrended.copy(),
                carrier_signal=carrier.copy(),
                envelope=envelope.copy(),
                envelope_long_component=envelope_long.copy(),
                original_long_component=original_long.copy(),
                reference_long_component=None if reference_long is None else reference_long.copy(),
                envelope_frequency=env_frequency[spectrum_mask].copy(),
                envelope_period=(1.0 / env_frequency[spectrum_mask]).copy(),
                envelope_fft_amplitude=env_amplitude[spectrum_mask].copy(),
                original_fft_amplitude=original_amplitude[spectrum_mask].copy(),
            )

        summary = pd.DataFrame(summary_rows)
        time_table = pd.concat(time_frames, ignore_index=True) if time_frames else pd.DataFrame()
        spectrum_table = pd.concat(spectrum_frames, ignore_index=True) if spectrum_frames else pd.DataFrame()
        return ModulationResult(
            dataset_name=dataset.name,
            variables=variables,
            reference_column=reference_column,
            start=actual_start,
            end=actual_end,
            settings=self.settings,
            summary_table=summary,
            time_table=time_table,
            spectrum_table=spectrum_table,
            series=series_map,
        )
