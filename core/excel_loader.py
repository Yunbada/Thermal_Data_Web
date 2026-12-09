from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd

from .dataset import Dataset


def _unique_headers(values: list[object]) -> list[str]:
    used: dict[str, int] = {}
    headers: list[str] = []
    for index, value in enumerate(values):
        name = f"Unnamed: {index}" if pd.isna(value) or not str(value).strip() else str(value).strip()
        used[name] = used.get(name, 0) + 1
        headers.append(name if used[name] == 1 else f"{name} [{used[name]}]")
    return headers


def dataset_from_excel(path: str | Path) -> Dataset:
    path = Path(path).expanduser().resolve()
    raw = pd.read_excel(path, header=None, engine="openpyxl" if path.suffix.lower() != ".xls" else None)
    if raw.shape[0] < 3:
        raise ValueError(f"{path.name}: 항목명/단위/데이터 구조를 찾을 수 없습니다.")

    headers = _unique_headers(raw.iloc[0].tolist())
    units: dict[str, str] = {}
    for header, value in zip(headers, raw.iloc[1].tolist()):
        unit = "" if pd.isna(value) else str(value).strip()
        if header == "시간" and unit == "단위":
            unit = "s"
        units[header] = unit

    first_avg = raw.iloc[2, 0] if raw.shape[1] else None
    has_average = not pd.isna(first_avg) and str(first_avg).strip().casefold() == "avg"
    averages: dict[str, float] = {}
    if has_average:
        for header, value in zip(headers, raw.iloc[2].tolist()):
            numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
            if pd.notna(numeric):
                averages[header] = float(numeric)
    data_start = 3 if has_average else 2
    data = raw.iloc[data_start:].copy()
    data.columns = headers
    data = data.dropna(how="all").reset_index(drop=True)

    return Dataset(
        name=path.stem,
        source_path=path,
        data=data,
        units=units,
        averages=averages,
        source_kind="xlsx",
        metadata={"has_average_row": has_average},
    )


def _load_legacy_converter(module_path: Path):
    spec = importlib.util.spec_from_file_location("tk2_legacy_converter", module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"변환 모듈을 불러올 수 없습니다: {module_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def dataset_from_raw_xls(path: str | Path, legacy_converter_path: str | Path) -> Dataset:
    """Run the user's existing conversion pipeline in memory, then parse it into Dataset."""
    path = Path(path).expanduser().resolve()
    module = _load_legacy_converter(Path(legacy_converter_path).resolve())
    config = module.ConverterConfig()
    converter = module.ExcelBatchConverter(config)
    converted = converter.conversion_pipeline.create_converted_dataframe_from_xls_file(path)

    if len(converted) < 2:
        raise ValueError(f"{path.name}: 변환 결과가 비어 있습니다.")

    units = {str(col): "" if pd.isna(converted.iloc[0][col]) else str(converted.iloc[0][col]).strip() for col in converted.columns}
    if "시간" in units and units["시간"] in {"", "단위"}:
        units["시간"] = "s"

    averages: dict[str, float] = {}
    avg_row = converted.iloc[1]
    if str(avg_row.iloc[0]).strip().casefold() == "avg":
        for col in converted.columns:
            numeric = pd.to_numeric(pd.Series([avg_row[col]]), errors="coerce").iloc[0]
            if pd.notna(numeric):
                averages[str(col)] = float(numeric)

    data = converted.iloc[2:].copy().reset_index(drop=True)
    return Dataset(
        name=path.stem,
        source_path=path,
        data=data,
        units=units,
        averages=averages,
        source_kind="raw_xls",
        converted_frame=converted,
        metadata={"legacy_converter": str(legacy_converter_path)},
    )


def save_converted_dataset(dataset: Dataset, output_path: str | Path) -> Path:
    if dataset.converted_frame is None:
        raise ValueError("이 Dataset은 원본 XLS에서 변환된 데이터가 아니므로 변환 결과를 저장할 수 없습니다.")
    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    dataset.converted_frame.to_excel(output, index=False, engine="openpyxl")
    return output
