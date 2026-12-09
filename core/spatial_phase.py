from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd

from .dataset import Dataset
from .phase_engine import PhaseAnalyzer, PhaseAnalysisResult, PhaseSettings


@dataclass
class SpatialPhaseResult:
    dataset_name: str
    reference_column: str
    spatial_columns: list[str]
    phase_result: PhaseAnalysisResult
    spatial_table: pd.DataFrame
    cycle_order_table: pd.DataFrame
    coherence_threshold: float

    @property
    def target_frequency_hz(self) -> float:
        return float(self.phase_result.target_frequency_hz)

    @property
    def target_period_sec(self) -> float:
        return float(self.phase_result.target_period_sec)

    @property
    def start(self) -> float:
        return float(self.phase_result.start)

    @property
    def end(self) -> float:
        return float(self.phase_result.end)

    @property
    def sample_interval(self) -> float:
        return float(self.phase_result.sample_interval)

    @property
    def frequency_source_text(self) -> str:
        return str(self.phase_result.frequency_source_text)


class SpatialPhaseAnalyzer:
    """Arrange phase/delay results in user-defined physical sensor order.

    The underlying phase/coherence/delay calculation is exactly the existing
    :class:`PhaseAnalyzer`.  This class only adds spatial ordering, phase
    unwrapping, reliability labels, and a reference-centred one-cycle sequence.

    Unwrapping uses the selected spatial order and chooses the nearest +/-360°
    equivalent between adjacent sensors.  Therefore the unwrapped curve is a
    visualization aid, not a new phase measurement.
    """

    def __init__(
        self,
        phase_settings: PhaseSettings | None = None,
        *,
        coherence_threshold: float = 0.70,
    ) -> None:
        self.phase_settings = phase_settings or PhaseSettings()
        self.phase_settings.validate()
        threshold = float(coherence_threshold)
        if not math.isfinite(threshold) or not (0.0 <= threshold <= 1.0):
            raise ValueError("Coherence threshold는 0~1 범위여야 합니다.")
        self.coherence_threshold = threshold

    @staticmethod
    def _unwrap_degrees(wrapped_deg: np.ndarray, reference_index: int) -> np.ndarray:
        if wrapped_deg.size == 0:
            return wrapped_deg.astype(float)
        radians = np.deg2rad(np.asarray(wrapped_deg, dtype=float))
        unwrapped = np.rad2deg(np.unwrap(radians, discont=np.pi))
        # Relative phase of the reference is physically 0° modulo 360°.  np.unwrap
        # can represent it as +/-360° depending on the preceding spatial points;
        # shift the whole branch so the reference is anchored to 0°.
        reference_value = float(unwrapped[int(reference_index)])
        branch_shift = 360.0 * round(reference_value / 360.0)
        return np.asarray(unwrapped - branch_shift, dtype=float)

    def analyze(
        self,
        dataset: Dataset,
        reference_column: str,
        spatial_columns: list[str],
        *,
        start: float | None = None,
        end: float | None = None,
    ) -> SpatialPhaseResult:
        reference_column = str(reference_column).strip()
        ordered = [str(c).strip() for c in spatial_columns if str(c).strip()]
        ordered = list(dict.fromkeys(ordered))
        if len(ordered) < 2:
            raise ValueError("공간 순서에 신호를 2개 이상 선택하세요.")
        if reference_column not in ordered:
            raise ValueError("Reference 신호는 공간 순서에 포함되어 있어야 합니다.")

        compare = [c for c in ordered if c != reference_column]
        phase_result = PhaseAnalyzer(self.phase_settings).analyze(
            dataset,
            reference_column,
            compare,
            start=start,
            end=end,
        )

        by_signal = phase_result.table.set_index("Compared", drop=False)
        missing = [c for c in ordered if c not in by_signal.index]
        if missing:
            raise ValueError(f"Phase 결과에서 공간 신호를 찾지 못했습니다: {', '.join(missing)}")

        wrapped = np.asarray(
            [float(by_signal.loc[c, "Relative Phase (deg)"]) for c in ordered],
            dtype=float,
        )
        ref_index = ordered.index(reference_column)
        unwrapped = self._unwrap_degrees(wrapped, ref_index)
        phase_steps = np.full(len(ordered), np.nan, dtype=float)
        if len(ordered) > 1:
            phase_steps[1:] = np.diff(unwrapped)

        period = float(phase_result.target_period_sec)
        rows: list[dict[str, object]] = []
        for position, (column, wrapped_phase, unwrapped_phase, phase_step) in enumerate(
            zip(ordered, wrapped, unwrapped, phase_steps), start=1
        ):
            row = by_signal.loc[column]
            coherence = float(row["Coherence"])
            reliable = column == reference_column or (
                math.isfinite(coherence) and coherence >= self.coherence_threshold
            )
            phase_delay = float(row["FFT Phase Delay (sec)"])
            # Position of the same signal peak after the reference peak, on a
            # 0..T cycle.  The reference itself remains 0 rather than T.
            cycle_position = 0.0 if column == reference_column else float(phase_delay % period)
            rows.append(
                {
                    "Spatial Order": position,
                    "Signal": column,
                    "Reference": reference_column,
                    "Frequency (Hz)": float(phase_result.target_frequency_hz),
                    "Period (sec)": period,
                    "Relative Phase Wrapped (deg)": float(wrapped_phase),
                    "Relative Phase Unwrapped (deg)": float(unwrapped_phase),
                    "Phase Step from Previous (deg)": float(phase_step) if math.isfinite(phase_step) else np.nan,
                    "FFT Phase Delay (sec)": phase_delay,
                    "Cycle Position after Reference (sec)": cycle_position,
                    "Cross-corr Delay (sec)": float(row["Cross-corr Delay (sec)"]),
                    "Cross-corr r": float(row["Cross-corr r"]),
                    "Coherence": coherence,
                    "Coherence Bin (Hz)": float(row["Coherence Bin (Hz)"]),
                    "|Delay difference| (sec)": float(row["|Delay difference| (sec)"]),
                    "Reliability": "Reference" if column == reference_column else ("Reliable" if reliable else "Low coherence"),
                }
            )

        spatial_table = pd.DataFrame(rows)

        # Reference-centred sequence over the nearest +/-T/2 interval.  Negative
        # phase delay = signal leads the reference, positive = signal lags.
        cycle = spatial_table.copy()
        cycle = cycle.sort_values(
            ["FFT Phase Delay (sec)", "Spatial Order"], kind="mergesort"
        ).reset_index(drop=True)
        cycle.insert(0, "Cycle Order", np.arange(1, len(cycle) + 1, dtype=int))
        cycle_order_table = cycle[
            [
                "Cycle Order",
                "Signal",
                "FFT Phase Delay (sec)",
                "Relative Phase Wrapped (deg)",
                "Relative Phase Unwrapped (deg)",
                "Coherence",
                "Reliability",
                "Spatial Order",
            ]
        ].copy()

        return SpatialPhaseResult(
            dataset_name=dataset.name,
            reference_column=reference_column,
            spatial_columns=ordered,
            phase_result=phase_result,
            spatial_table=spatial_table,
            cycle_order_table=cycle_order_table,
            coherence_threshold=self.coherence_threshold,
        )
