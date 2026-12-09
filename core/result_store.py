from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd


def _excel_safe(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        return "; ".join(f"{k}={v}" for k, v in value.items())
    return str(value)


def _safe_sheet_name(name: str, used: set[str]) -> str:
    cleaned = "".join("_" if ch in r'[]:*?/\\' else ch for ch in str(name)).strip() or "Sheet"
    cleaned = cleaned[:31]
    candidate = cleaned
    suffix = 2
    while candidate.casefold() in used:
        suffix_text = f"_{suffix}"
        candidate = f"{cleaned[:31-len(suffix_text)]}{suffix_text}"
        suffix += 1
    used.add(candidate.casefold())
    return candidate


@dataclass
class AnalysisRecord:
    analysis_type: str
    title: str
    datasets: list[str]
    variables: list[str]
    range_text: str
    settings: dict[str, Any]
    tables: dict[str, pd.DataFrame]
    note: str = ""
    record_id: str = field(default_factory=lambda: uuid4().hex[:10])
    created_at: datetime = field(default_factory=datetime.now)

    @property
    def created_text(self) -> str:
        return self.created_at.strftime("%Y-%m-%d %H:%M:%S")

    def summary_dict(self) -> dict[str, Any]:
        return {
            "Record ID": self.record_id,
            "Created": self.created_text,
            "Analysis type": self.analysis_type,
            "Title": self.title,
            "Datasets": ", ".join(self.datasets),
            "Variables": ", ".join(self.variables),
            "Range": self.range_text,
            "Note": self.note,
        }

    def settings_frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            [(str(key), _excel_safe(value)) for key, value in self.settings.items()],
            columns=["Setting", "Value"],
        )

    def summary_frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            [(key, _excel_safe(value)) for key, value in self.summary_dict().items()],
            columns=["Field", "Value"],
        )


class ResultStore:
    """In-memory analysis history for the current TK2 Analysis session."""

    def __init__(self) -> None:
        self.records: list[AnalysisRecord] = []

    def __len__(self) -> int:
        return len(self.records)

    def add(self, record: AnalysisRecord) -> int:
        self.records.append(record)
        return len(self.records) - 1

    def get(self, index: int) -> AnalysisRecord:
        return self.records[index]

    def remove_at(self, index: int) -> None:
        del self.records[index]

    def clear(self) -> None:
        self.records.clear()

    def summary_table(self) -> pd.DataFrame:
        rows = []
        for record in self.records:
            rows.append(
                {
                    "Record ID": record.record_id,
                    "Created": record.created_text,
                    "Analysis type": record.analysis_type,
                    "Title": record.title,
                    "Datasets": ", ".join(record.datasets),
                    "Variables": ", ".join(record.variables),
                    "Range": record.range_text,
                    "Note": record.note,
                }
            )
        return pd.DataFrame(rows)

    def export_record(self, index: int, output_path: str | Path) -> Path:
        record = self.get(index)
        output_path = Path(output_path).expanduser()
        if output_path.suffix.lower() != ".xlsx":
            output_path = output_path.with_suffix(".xlsx")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        used: set[str] = set()
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            record.summary_frame().to_excel(
                writer, sheet_name=_safe_sheet_name("Summary", used), index=False
            )
            record.settings_frame().to_excel(
                writer, sheet_name=_safe_sheet_name("Settings", used), index=False
            )
            for name, frame in record.tables.items():
                if frame is None:
                    continue
                frame.to_excel(
                    writer,
                    sheet_name=_safe_sheet_name(str(name), used),
                    index=False,
                )
        return output_path

    def export_all(self, output_path: str | Path) -> Path:
        output_path = Path(output_path).expanduser()
        if output_path.suffix.lower() != ".xlsx":
            output_path = output_path.with_suffix(".xlsx")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        used: set[str] = set()
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            self.summary_table().to_excel(
                writer, sheet_name=_safe_sheet_name("Index", used), index=False
            )
            for number, record in enumerate(self.records, start=1):
                prefix = f"R{number:02d}"
                record.summary_frame().to_excel(
                    writer,
                    sheet_name=_safe_sheet_name(f"{prefix}_Summary", used),
                    index=False,
                )
                record.settings_frame().to_excel(
                    writer,
                    sheet_name=_safe_sheet_name(f"{prefix}_Settings", used),
                    index=False,
                )
                for name, frame in record.tables.items():
                    if frame is None:
                        continue
                    frame.to_excel(
                        writer,
                        sheet_name=_safe_sheet_name(f"{prefix}_{name}", used),
                        index=False,
                    )
        return output_path
