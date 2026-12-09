from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

TIME_COLUMN = "시간"


@dataclass
class Dataset:
    """One converted TK2 experiment dataset shared by every analysis module."""

    name: str
    source_path: Path
    data: pd.DataFrame
    units: dict[str, str]
    averages: dict[str, float]
    source_kind: str = "xlsx"
    converted_frame: pd.DataFrame | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    _numeric_cache: dict[str, np.ndarray] = field(default_factory=dict, init=False, repr=False)

    @property
    def columns(self) -> list[str]:
        return [str(c) for c in self.data.columns]

    def available_columns(self, include_hidden: bool = False) -> list[str]:
        cols = []
        for col in self.columns:
            if not include_hidden and col.startswith("Unnamed:"):
                continue
            cols.append(col)
        return cols

    def unit(self, column: str) -> str:
        return self.units.get(column, "")

    def numeric_array(self, column: str) -> np.ndarray:
        """Return a cached float array for repeated plotting/analysis access."""
        if column not in self.data.columns:
            raise KeyError(f"Dataset '{self.name}'에 '{column}' 열이 없습니다.")
        if column not in self._numeric_cache:
            self._numeric_cache[column] = pd.to_numeric(
                self.data[column], errors="coerce"
            ).to_numpy(dtype=float, copy=True)
        return self._numeric_cache[column]

    def numeric_series(self, column: str) -> pd.Series:
        # Preserve the public Series API while avoiding repeated object->float
        # conversion for LabVIEW-derived Excel columns.
        return pd.Series(self.numeric_array(column), index=self.data.index, name=column)

    def time_range(self) -> tuple[float, float]:
        if TIME_COLUMN not in self.data.columns:
            raise ValueError(f"시간 열 '{TIME_COLUMN}'이 없습니다.")
        t = self.numeric_series(TIME_COLUMN).dropna()
        if t.empty:
            raise ValueError("유효한 시간 데이터가 없습니다.")
        return float(t.min()), float(t.max())

    def filtered(self, start: float | None = None, end: float | None = None) -> pd.DataFrame:
        if start is None and end is None:
            return self.data.copy()
        if TIME_COLUMN not in self.data.columns:
            raise ValueError(f"시간 열 '{TIME_COLUMN}'이 없습니다.")
        t = self.numeric_series(TIME_COLUMN)
        mask = pd.Series(True, index=self.data.index)
        if start is not None:
            mask &= t >= float(start)
        if end is not None:
            mask &= t <= float(end)
        return self.data.loc[mask].copy()

    def statistics(self, columns: list[str], start: float | None = None, end: float | None = None) -> pd.DataFrame:
        frame = self.filtered(start, end)
        rows: list[dict[str, float | str | int]] = []
        for column in columns:
            if column not in frame.columns:
                continue
            values = pd.to_numeric(frame[column], errors="coerce").dropna()
            if values.empty:
                continue
            rows.append(
                {
                    "Variable": column,
                    "Unit": self.unit(column),
                    "N": int(values.size),
                    "Mean": float(values.mean()),
                    "Std": float(values.std(ddof=1)) if values.size > 1 else 0.0,
                    "Min": float(values.min()),
                    "Max": float(values.max()),
                    "Peak-to-Peak": float(values.max() - values.min()),
                }
            )
        return pd.DataFrame(rows)
