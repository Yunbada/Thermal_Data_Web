from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd

from .result_store import AnalysisRecord, ResultStore

PROJECT_FORMAT = "TK2_ANALYSIS_PROJECT"
PROJECT_VERSION = 1
PROJECT_SUFFIX = ".tk2proj"


def _json_safe(value: Any) -> Any:
    """Convert common numpy/pandas values into JSON-safe Python values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and not np.isfinite(value):
            return None
        return value
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        value = float(value)
        return value if np.isfinite(value) else None
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)


def _frame_to_payload(frame: pd.DataFrame | None) -> str | None:
    if frame is None:
        return None
    return frame.to_json(
        orient="split",
        date_format="iso",
        double_precision=15,
        force_ascii=False,
    )


def _frame_from_payload(payload: str | None) -> pd.DataFrame:
    if not payload:
        return pd.DataFrame()
    return pd.read_json(StringIO(payload), orient="split")


def record_to_dict(record: AnalysisRecord) -> dict[str, Any]:
    return {
        "analysis_type": record.analysis_type,
        "title": record.title,
        "datasets": list(record.datasets),
        "variables": list(record.variables),
        "range_text": record.range_text,
        "settings": _json_safe(record.settings),
        "tables": {
            str(name): _frame_to_payload(frame)
            for name, frame in record.tables.items()
            if frame is not None
        },
        "note": record.note,
        "record_id": record.record_id,
        "created_at": record.created_at.isoformat(),
    }


def record_from_dict(payload: dict[str, Any]) -> AnalysisRecord:
    created_raw = payload.get("created_at")
    try:
        created_at = datetime.fromisoformat(str(created_raw)) if created_raw else datetime.now()
    except ValueError:
        created_at = datetime.now()
    return AnalysisRecord(
        analysis_type=str(payload.get("analysis_type", "Unknown")),
        title=str(payload.get("title", "")),
        datasets=[str(v) for v in payload.get("datasets", [])],
        variables=[str(v) for v in payload.get("variables", [])],
        range_text=str(payload.get("range_text", "")),
        settings=dict(payload.get("settings", {})),
        tables={
            str(name): _frame_from_payload(frame_payload)
            for name, frame_payload in dict(payload.get("tables", {})).items()
        },
        note=str(payload.get("note", "")),
        record_id=str(payload.get("record_id", "")) or uuid4().hex[:10],
        created_at=created_at,
    )


def result_store_to_list(store: ResultStore) -> list[dict[str, Any]]:
    return [record_to_dict(record) for record in store.records]


def result_store_from_list(payload: list[dict[str, Any]]) -> ResultStore:
    store = ResultStore()
    for item in payload:
        store.add(record_from_dict(dict(item)))
    return store


def _relative_path(path: Path, base: Path) -> str | None:
    try:
        return os.path.relpath(str(path.resolve()), str(base.resolve()))
    except Exception:
        return None


def dataset_descriptor(dataset, checked: bool, project_path: str | Path) -> dict[str, Any]:
    project_path = Path(project_path).expanduser().resolve()
    source = Path(dataset.source_path).expanduser()
    return {
        "name": dataset.name,
        "source_kind": dataset.source_kind,
        "source_path": str(source.resolve()),
        "relative_path": _relative_path(source, project_path.parent),
        "checked": bool(checked),
        "metadata": _json_safe(dataset.metadata),
    }


def resolve_dataset_path(descriptor: dict[str, Any], project_path: str | Path) -> Path:
    project_path = Path(project_path).expanduser().resolve()
    absolute = Path(str(descriptor.get("source_path", ""))).expanduser()
    if absolute.exists():
        return absolute.resolve()
    relative = descriptor.get("relative_path")
    if relative:
        candidate = (project_path.parent / str(relative)).expanduser()
        if candidate.exists():
            return candidate.resolve()
    return absolute


@dataclass
class ProjectDocument:
    datasets: list[dict[str, Any]]
    ui: dict[str, Any]
    results: list[dict[str, Any]]
    manager_style: dict[str, Any]
    app_version: str = "0.9"
    saved_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": PROJECT_FORMAT,
            "project_version": PROJECT_VERSION,
            "app_version": self.app_version,
            "saved_at": self.saved_at or datetime.now().isoformat(timespec="seconds"),
            "datasets": _json_safe(self.datasets),
            "manager_style": _json_safe(self.manager_style),
            "ui": _json_safe(self.ui),
            "results": _json_safe(self.results),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ProjectDocument":
        if payload.get("format") != PROJECT_FORMAT:
            raise ValueError("TK2 Analysis 프로젝트 파일이 아닙니다.")
        version = int(payload.get("project_version", 0))
        if version > PROJECT_VERSION:
            raise ValueError(
                f"이 프로젝트는 더 새로운 형식(v{version})입니다. "
                f"현재 프로그램은 v{PROJECT_VERSION}까지 지원합니다."
            )
        return cls(
            datasets=[dict(v) for v in payload.get("datasets", [])],
            ui=dict(payload.get("ui", {})),
            results=[dict(v) for v in payload.get("results", [])],
            manager_style=dict(payload.get("manager_style", {})),
            app_version=str(payload.get("app_version", "")),
            saved_at=str(payload.get("saved_at", "")),
        )


def save_project_document(document: ProjectDocument, output_path: str | Path) -> Path:
    output_path = Path(output_path).expanduser()
    if output_path.suffix.lower() != PROJECT_SUFFIX:
        output_path = output_path.with_suffix(PROJECT_SUFFIX)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8") as handle:
        json.dump(document.to_dict(), handle, ensure_ascii=False, indent=2)
    temp_path.replace(output_path)
    return output_path.resolve()


def load_project_document(input_path: str | Path) -> ProjectDocument:
    input_path = Path(input_path).expanduser()
    with input_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("프로젝트 파일 구조가 올바르지 않습니다.")
    return ProjectDocument.from_dict(payload)
