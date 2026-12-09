from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import pandas as pd

from .dataset import Dataset, TIME_COLUMN


@dataclass(frozen=True)
class StatisticsRequest:
    columns: list[str]
    start: float | None = None
    end: float | None = None


class StatisticsAnalyzer:
    """Compute descriptive statistics without modifying the source Dataset."""

    METRICS = (
        "Mean",
        "Std",
        "RMS",
        "Min",
        "Max",
        "Peak-to-Peak",
    )

    @staticmethod
    def _finite_values(series: pd.Series) -> np.ndarray:
        values = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
        return values[np.isfinite(values)]

    def analyze_dataset(
        self,
        dataset: Dataset,
        request: StatisticsRequest,
    ) -> pd.DataFrame:
        frame = dataset.filtered(request.start, request.end)

        if TIME_COLUMN in frame.columns:
            time_values = self._finite_values(frame[TIME_COLUMN])
        else:
            time_values = np.array([], dtype=float)

        if time_values.size:
            actual_start = float(np.min(time_values))
            actual_end = float(np.max(time_values))
            duration = max(0.0, actual_end - actual_start)
        else:
            actual_start = float("nan")
            actual_end = float("nan")
            duration = float("nan")

        rows: list[dict[str, object]] = []
        for column in request.columns:
            if column not in frame.columns or column == TIME_COLUMN:
                continue
            values = self._finite_values(frame[column])
            if values.size == 0:
                continue

            mean = float(np.mean(values))
            std = float(np.std(values, ddof=1)) if values.size > 1 else 0.0
            rms = float(math.sqrt(float(np.mean(np.square(values)))))
            minimum = float(np.min(values))
            maximum = float(np.max(values))

            rows.append(
                {
                    "Dataset": dataset.name,
                    "Variable": column,
                    "Unit": dataset.unit(column),
                    "N": int(values.size),
                    "Start (sec)": actual_start,
                    "End (sec)": actual_end,
                    "Duration (sec)": duration,
                    "Mean": mean,
                    "Std": std,
                    "RMS": rms,
                    "Min": minimum,
                    "Max": maximum,
                    "Peak-to-Peak": maximum - minimum,
                }
            )

        return pd.DataFrame(rows)

    def analyze_many(
        self,
        datasets: list[Dataset],
        columns: list[str],
        *,
        start: float | None = None,
        end: float | None = None,
        full_range_each: bool = True,
    ) -> pd.DataFrame:
        tables: list[pd.DataFrame] = []
        for dataset in datasets:
            request = StatisticsRequest(
                columns=columns,
                start=None if full_range_each else start,
                end=None if full_range_each else end,
            )
            table = self.analyze_dataset(dataset, request)
            if not table.empty:
                tables.append(table)

        if not tables:
            return pd.DataFrame(
                columns=[
                    "Dataset", "Variable", "Unit", "N",
                    "Start (sec)", "End (sec)", "Duration (sec)",
                    "Mean", "Std", "RMS", "Min", "Max", "Peak-to-Peak",
                ]
            )
        return pd.concat(tables, ignore_index=True)
