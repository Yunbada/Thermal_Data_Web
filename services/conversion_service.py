from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
from typing import Any

import numpy as np
import pandas as pd

from core.dataset import Dataset, TIME_COLUMN
from core.excel_loader import dataset_from_excel, dataset_from_raw_xls

ROOT_DIR = Path(__file__).resolve().parents[1]
LEGACY_CONVERTER_PATH = ROOT_DIR / "legacy" / "excel_converter.py"

DERIVED_CHANNELS = {
    "T_sat",
    "T_sub",
    "Outlet T_sat",
    "Outlet T_sub",
    "TK2 DP_inout",
    "TK2 Inlet P_abs",
    "TK2 Outlet P_abs",
    "TK2 Mean P",
    "Mass Flux",
    "Heat Flux",
    "Inlet Enthalpy",
    "Estimated Outlet Enthalpy",
    "Inlet Equilibrium Quality",
    "Outlet Equilibrium Quality",
    "Phase Change Number",
    "Subcooling Number",
    "Inlet Density",
    "Liquid Transit Time",
}


def compute_file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def infer_channel_metadata(columns: list[str], units: dict[str, str]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for idx, col in enumerate(columns):
        name = str(col).strip()
        unit = str(units.get(name, "") or "").strip()
        lower = name.casefold()

        if name == TIME_COLUMN or lower == "time":
            ctype = "time"
            position = "Acquisition Clock"
        elif "dp" in lower or "차압" in name:
            ctype = "differential_pressure"
            position = "Test Section"
        elif name.endswith(" P") or "_abs" in lower or "mean p" in lower or "압" in name:
            ctype = "pressure"
            if "inlet" in lower:
                position = "TK2 Inlet"
            elif "outlet" in lower:
                position = "TK2 Outlet"
            elif "가압기" in name or "pressurizer" in lower:
                position = "Pressurizer"
            else:
                position = "Loop"
        elif "t_sat" in lower or "t_sub" in lower or name.endswith(" T") or "water t" in lower or "heater t" in lower or "온도" in name:
            ctype = "temperature"
            if "water t" in lower:
                position = name.replace("TK2 ", "")
            elif "heater t" in lower:
                position = name.replace("TK2 ", "")
            elif "inlet" in lower:
                position = "TK2 Inlet"
            elif "outlet" in lower:
                position = "TK2 Outlet"
            elif "예열기" in name:
                position = "Preheater"
            else:
                position = "TK2"
        elif "유량" in name or "mass flux" in lower:
            ctype = "flow"
            position = "Main Loop"
        elif "열출력" in name or "heat flux" in lower or "power" in lower:
            ctype = "power"
            position = "Heater"
        elif name in DERIVED_CHANNELS:
            ctype = "thermal_hydraulic"
            position = "Calculated"
        else:
            ctype = "other"
            position = None

        result.append(
            {
                "channel_name": name,
                "unit": unit,
                "channel_type": ctype,
                "sensor_position": position,
                "is_derived": name in DERIVED_CHANNELS,
                "column_order": idx,
                "description": f"{name} ({unit})" if unit else name,
            }
        )
    return result


def _unique_headers(values: list[object]) -> list[str]:
    used: dict[str, int] = {}
    headers: list[str] = []
    for index, value in enumerate(values):
        name = f"Unnamed: {index}" if pd.isna(value) or not str(value).strip() else str(value).strip()
        used[name] = used.get(name, 0) + 1
        headers.append(name if used[name] == 1 else f"{name} [{used[name]}]")
    return headers


def _parse_csv_bytes(file_bytes: bytes, filename: str) -> Dataset:
    raw = None
    last_error: Exception | None = None
    for enc in ("utf-8-sig", "utf-8", "cp949"):
        try:
            raw = pd.read_csv(BytesIO(file_bytes), header=None, encoding=enc, low_memory=False)
            break
        except UnicodeDecodeError as exc:
            last_error = exc
    if raw is None:
        raise ValueError(f"{filename}: CSV 인코딩을 해석할 수 없습니다 ({last_error}).")
    if raw.shape[0] < 2 or raw.shape[1] < 2:
        raise ValueError(f"{filename}: 최소 2열, 2행 이상의 데이터가 필요합니다.")

    headers = _unique_headers(raw.iloc[0].tolist())
    # 첫 열이 Time 이면 TK2 표준 시간 열명으로 정규화
    if headers[0].casefold() == "time":
        headers[0] = TIME_COLUMN

    # 2행이 단위 행인지(숫자가 아닌 문자열 위주) 확인
    second_row = raw.iloc[1].tolist()
    second_numeric_count = sum(
        1 for v in second_row if pd.notna(pd.to_numeric(pd.Series([v]), errors="coerce").iloc[0])
    )
    has_unit_row = second_numeric_count < max(1, len(second_row) // 2)

    units: dict[str, str] = {}
    averages: dict[str, float] = {}
    has_average = False
    if has_unit_row:
        for header, val in zip(headers, second_row):
            unit = "" if pd.isna(val) else str(val).strip()
            if header == TIME_COLUMN and unit in {"단위", ""}:
                unit = "s"
            units[header] = unit
        data_start = 2
        if raw.shape[0] > 2 and pd.notna(raw.iloc[2, 0]) and str(raw.iloc[2, 0]).strip().casefold() == "avg":
            has_average = True
            for header, val in zip(headers, raw.iloc[2].tolist()):
                num = pd.to_numeric(pd.Series([val]), errors="coerce").iloc[0]
                if pd.notna(num):
                    averages[header] = float(num)
            data_start = 3
    else:
        for header in headers:
            units[header] = "s" if header == TIME_COLUMN else ""
        data_start = 1

    data = raw.iloc[data_start:].copy()
    data.columns = headers
    data = data.dropna(how="all").reset_index(drop=True)
    return Dataset(
        name=Path(filename).stem,
        source_path=Path(filename),
        data=data,
        units=units,
        averages=averages,
        source_kind="csv",
        metadata={"has_average_row": has_average},
    )


def summarize_dataset_quality(dataset: Dataset) -> dict[str, Any]:
    cols = dataset.available_columns()
    if TIME_COLUMN not in dataset.data.columns:
        raise ValueError(f"데이터에 '{TIME_COLUMN}' 열이 없습니다.")
    time_series = pd.to_numeric(dataset.data[TIME_COLUMN], errors="coerce")
    valid_times = time_series.dropna()
    if valid_times.empty:
        raise ValueError("유효한 숫자형 시간 데이터가 없습니다.")

    missing_by_col: dict[str, int] = {}
    constant_cols: list[str] = []
    for col in cols:
        arr = pd.to_numeric(dataset.data[col], errors="coerce")
        missing_count = int(arr.isna().sum())
        if missing_count > 0:
            missing_by_col[col] = missing_count
        finite = arr.dropna()
        if col != TIME_COLUMN and len(finite) >= 2 and float(finite.std(ddof=0)) == 0.0:
            constant_cols.append(col)

    dup_times = int(valid_times.duplicated().sum())
    non_monotonic = bool((np.diff(valid_times.to_numpy(dtype=float)) < 0).any()) if len(valid_times) > 1 else False

    return {
        "row_count": int(len(dataset.data)),
        "column_count": int(len(cols)),
        "time_start_s": float(valid_times.min()),
        "time_end_s": float(valid_times.max()),
        "duplicate_timestamp_count": dup_times,
        "non_monotonic_time": non_monotonic,
        "missing_by_column": missing_by_col,
        "total_missing_cells": int(sum(missing_by_col.values())),
        "constant_columns": constant_cols,
        "has_average_row": bool(dataset.metadata.get("has_average_row", False)),
    }


def parse_uploaded_file(file_bytes: bytes, filename: str) -> tuple[Dataset, dict[str, Any]]:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".xls", ".xlsx", ".csv"}:
        raise ValueError("지원하는 파일 형식은 .xls (LabVIEW 원본), .xlsx (변환 파일), .csv 입니다.")

    if suffix == ".csv":
        dataset = _parse_csv_bytes(file_bytes, filename)
    else:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = Path(tmp.name)
        try:
            if suffix == ".xls":
                dataset = dataset_from_raw_xls(tmp_path, LEGACY_CONVERTER_PATH)
                dataset.name = Path(filename).stem
                dataset.source_path = Path(filename)
            else:
                dataset = dataset_from_excel(tmp_path)
                dataset.name = Path(filename).stem
                dataset.source_path = Path(filename)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

    quality = summarize_dataset_quality(dataset)
    quality["file_hash"] = compute_file_hash(file_bytes)
    return dataset, quality


def build_converted_xlsx_bytes(dataset: Dataset) -> bytes:
    buf = BytesIO()
    if dataset.converted_frame is not None:
        dataset.converted_frame.to_excel(buf, index=False, engine="openpyxl")
        return buf.getvalue()

    cols = dataset.available_columns()
    unit_row = {col: dataset.unit(col) for col in cols}
    avg_row: dict[str, Any] = {}
    for col in cols:
        nums = pd.to_numeric(dataset.data[col], errors="coerce")
        avg_row[col] = round(float(nums.mean()), 9) if nums.notna().any() else ""
    if cols:
        avg_row[cols[0]] = "Avg"

    frame = pd.concat(
        [
            pd.DataFrame([unit_row], columns=cols),
            pd.DataFrame([avg_row], columns=cols),
            dataset.data[cols],
        ],
        ignore_index=True,
    )
    frame.to_excel(buf, index=False, engine="openpyxl")
    return buf.getvalue()
