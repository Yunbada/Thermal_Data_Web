from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .dataset import Dataset
from .fft_engine import FFTAnalyzer, FFTResult, FFTSettings


@dataclass
class BatchFFTItem:
    dataset_name: str
    variable: str
    start_sec: float
    end_sec: float
    result: FFTResult


@dataclass
class BatchFFTResult:
    items: list[BatchFFTItem] = field(default_factory=list)
    table: pd.DataFrame = field(default_factory=pd.DataFrame)
    errors: pd.DataFrame = field(default_factory=pd.DataFrame)

    def item_map(self) -> dict[tuple[str, str], BatchFFTItem]:
        return {(item.dataset_name, item.variable): item for item in self.items}


class BatchFFTAnalyzer:
    """Apply the validated ordinary FFT engine to many datasets/variables.

    The FFT calculation itself is not duplicated here.  Each item is analyzed
    by :class:`FFTAnalyzer` using the exact same :class:`FFTSettings` as the
    single-dataset FFT page.
    """

    def __init__(self, settings: FFTSettings):
        self.settings = settings
        self.analyzer = FFTAnalyzer(settings)

    def analyze(
        self,
        datasets: list[Dataset],
        variables: list[str],
        *,
        use_full_range: bool = True,
        start_sec: float | None = None,
        end_sec: float | None = None,
    ) -> BatchFFTResult:
        if not datasets:
            raise ValueError("분석할 Dataset을 하나 이상 선택하세요.")
        if not variables:
            raise ValueError("분석할 변수를 하나 이상 선택하세요.")
        if not use_full_range:
            if start_sec is None or end_sec is None:
                raise ValueError("공통 시간 범위를 사용할 때 Start와 End를 모두 입력하세요.")
            if float(start_sec) >= float(end_sec):
                raise ValueError("Start는 End보다 작아야 합니다.")

        rows: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        items: list[BatchFFTItem] = []

        for dataset in datasets:
            available_start, available_end = dataset.time_range()
            if use_full_range:
                actual_start, actual_end = available_start, available_end
            else:
                actual_start = max(float(start_sec), available_start)
                actual_end = min(float(end_sec), available_end)
                if actual_start >= actual_end:
                    for variable in variables:
                        message = (
                            f"요청 범위 {float(start_sec):g}~{float(end_sec):g} sec가 "
                            f"Dataset 범위 {available_start:g}~{available_end:g} sec와 겹치지 않습니다."
                        )
                        errors.append(
                            {
                                "Dataset": dataset.name,
                                "Variable": variable,
                                "Error": message,
                            }
                        )
                        rows.append(
                            {
                                "Dataset": dataset.name,
                                "Variable": variable,
                                "Peak #": np.nan,
                                "Frequency (Hz)": np.nan,
                                "Period (sec)": np.nan,
                                "Amplitude": np.nan,
                                "Peak-to-Peak": np.nan,
                                "Prominence": np.nan,
                                "Unit": dataset.unit(variable),
                                "Start (sec)": np.nan,
                                "End (sec)": np.nan,
                                "Duration (sec)": np.nan,
                                "Sample interval (sec)": np.nan,
                                "Frequency resolution (Hz)": np.nan,
                                "Status": "ERROR",
                            }
                        )
                    continue

            for variable in variables:
                if variable not in dataset.data.columns:
                    message = f"'{variable}' 열이 없습니다."
                    errors.append(
                        {"Dataset": dataset.name, "Variable": variable, "Error": message}
                    )
                    rows.append(
                        {
                            "Dataset": dataset.name,
                            "Variable": variable,
                            "Peak #": np.nan,
                            "Frequency (Hz)": np.nan,
                            "Period (sec)": np.nan,
                            "Amplitude": np.nan,
                            "Peak-to-Peak": np.nan,
                            "Prominence": np.nan,
                            "Unit": "",
                            "Start (sec)": actual_start,
                            "End (sec)": actual_end,
                            "Duration (sec)": np.nan,
                            "Sample interval (sec)": np.nan,
                            "Frequency resolution (Hz)": np.nan,
                            "Status": "ERROR",
                        }
                    )
                    continue

                try:
                    result = self.analyzer.analyze(
                        dataset,
                        variable,
                        actual_start,
                        actual_end,
                    )
                    items.append(
                        BatchFFTItem(
                            dataset_name=dataset.name,
                            variable=variable,
                            start_sec=float(actual_start),
                            end_sec=float(actual_end),
                            result=result,
                        )
                    )

                    if result.peak_table.empty:
                        rows.append(
                            {
                                "Dataset": dataset.name,
                                "Variable": variable,
                                "Peak #": np.nan,
                                "Frequency (Hz)": np.nan,
                                "Period (sec)": np.nan,
                                "Amplitude": np.nan,
                                "Peak-to-Peak": np.nan,
                                "Prominence": np.nan,
                                "Unit": result.unit,
                                "Start (sec)": actual_start,
                                "End (sec)": actual_end,
                                "Duration (sec)": result.duration,
                                "Sample interval (sec)": result.sample_interval,
                                "Frequency resolution (Hz)": result.frequency_resolution,
                                "Status": "NO PEAK",
                            }
                        )
                    else:
                        for _, peak in result.peak_table.iterrows():
                            rows.append(
                                {
                                    "Dataset": dataset.name,
                                    "Variable": variable,
                                    "Peak #": int(peak["순위"]),
                                    "Frequency (Hz)": float(peak["Refined Frequency (Hz)"]),
                                    "Period (sec)": float(peak["Refined Period (s)"]),
                                    "Amplitude": float(peak["Amplitude"]),
                                    "Peak-to-Peak": float(peak["Peak-to-Peak"]),
                                    "Prominence": float(peak["Prominence"]),
                                    "Unit": "dimensionless" if result.standardized_before_fft else result.unit,
                                    "Start (sec)": actual_start,
                                    "End (sec)": actual_end,
                                    "Duration (sec)": result.duration,
                                    "Sample interval (sec)": result.sample_interval,
                                    "Frequency resolution (Hz)": result.frequency_resolution,
                                    "Status": "OK",
                                }
                            )
                except Exception as exc:
                    errors.append(
                        {
                            "Dataset": dataset.name,
                            "Variable": variable,
                            "Error": str(exc),
                        }
                    )
                    rows.append(
                        {
                            "Dataset": dataset.name,
                            "Variable": variable,
                            "Peak #": np.nan,
                            "Frequency (Hz)": np.nan,
                            "Period (sec)": np.nan,
                            "Amplitude": np.nan,
                            "Peak-to-Peak": np.nan,
                            "Prominence": np.nan,
                            "Unit": dataset.unit(variable),
                            "Start (sec)": actual_start,
                            "End (sec)": actual_end,
                            "Duration (sec)": np.nan,
                            "Sample interval (sec)": np.nan,
                            "Frequency resolution (Hz)": np.nan,
                            "Status": f"ERROR: {exc}",
                        }
                    )

        return BatchFFTResult(
            items=items,
            table=pd.DataFrame(rows),
            errors=pd.DataFrame(errors),
        )

    def settings_table(self, extra: dict[str, Any] | None = None) -> pd.DataFrame:
        rows = [
            ("Min period (sec)", self.settings.min_period_sec),
            ("Max period (sec)", self.settings.max_period_sec),
            ("Detrend", self.settings.detrend_type),
            ("Window", self.settings.window_name),
            ("Z-score before FFT", self.settings.standardize_before_fft),
            ("Prominence ratio", self.settings.peak_prominence_ratio),
            ("Peak distance (bins)", self.settings.minimum_peak_distance_bins),
            ("Peaks to show", self.settings.top_peak_count),
        ]
        if extra:
            rows.extend((str(key), value) for key, value in extra.items())
        return pd.DataFrame(rows, columns=["Setting", "Value"])

    def save_excel(
        self,
        batch_result: BatchFFTResult,
        output_path: str | Path,
        *,
        extra_settings: dict[str, Any] | None = None,
    ) -> Path:
        output_path = Path(output_path).expanduser()
        if output_path.suffix.lower() != ".xlsx":
            output_path = output_path.with_suffix(".xlsx")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            self.settings_table(extra_settings).to_excel(
                writer, sheet_name="Settings", index=False
            )
            batch_result.table.to_excel(writer, sheet_name="Peaks", index=False)
            if not batch_result.errors.empty:
                batch_result.errors.to_excel(writer, sheet_name="Errors", index=False)

        return output_path
