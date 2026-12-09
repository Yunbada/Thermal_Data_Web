from __future__ import annotations

import json
from typing import Any

import pandas as pd
from sqlalchemy.engine import Engine

from core.band_tracking import BandTrackingAnalyzer, BandTrackingResult, BandTrackingSettings
from core.batch_fft import BatchFFTAnalyzer, BatchFFTResult
from core.dataset import Dataset
from core.fft_engine import FFTAnalyzer, FFTResult, FFTSettings, MovingFFTResult
from core.frequency_condition import (
    FrequencyConditionAnalyzer,
    FrequencyConditionResult,
    FrequencyConditionSettings,
)
from core.modulation_analysis import ModulationAnalyzer, ModulationResult, ModulationSettings
from core.phase_engine import PhaseAnalysisResult, PhaseAnalyzer, PhaseSettings
from core.project_store import _frame_from_payload, _frame_to_payload, _json_safe
from core.spatial_phase import SpatialPhaseAnalyzer, SpatialPhaseResult
from core.statistics_engine import StatisticsAnalyzer
from database.repositories import AnalysisResultRepository

ENGINE_VERSION = "TK2_0.9.15"


def run_statistics(
    datasets: list[Dataset],
    variables: list[str],
    *,
    start: float | None = None,
    end: float | None = None,
    full_range_each: bool = True,
) -> pd.DataFrame:
    analyzer = StatisticsAnalyzer()
    return analyzer.analyze_many(
        datasets,
        variables,
        start=start,
        end=end,
        full_range_each=full_range_each,
    )


def run_fft(
    dataset: Dataset,
    variables: list[str],
    settings: FFTSettings,
    *,
    start: float | None = None,
    end: float | None = None,
) -> dict[str, FFTResult]:
    analyzer = FFTAnalyzer(settings)
    results: dict[str, FFTResult] = {}
    for var in variables:
        results[var] = analyzer.analyze(dataset, var, start=start, end=end)
    return results


def run_moving_fft(
    dataset: Dataset,
    variables: list[str],
    settings: FFTSettings,
    *,
    window_length_sec: float,
    step_sec: float,
    start: float | None = None,
    end: float | None = None,
) -> dict[str, MovingFFTResult]:
    analyzer = FFTAnalyzer(settings)
    results: dict[str, MovingFFTResult] = {}
    for var in variables:
        results[var] = analyzer.analyze_moving(
            dataset,
            var,
            window_length_sec=window_length_sec,
            step_sec=step_sec,
            start=start,
            end=end,
        )
    return results


def run_batch_fft(
    datasets: list[Dataset],
    variables: list[str],
    settings: FFTSettings,
    *,
    use_full_range: bool = True,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> BatchFFTResult:
    return BatchFFTAnalyzer(settings).analyze(
        datasets,
        variables,
        use_full_range=use_full_range,
        start_sec=start_sec,
        end_sec=end_sec,
    )


def run_phase(
    dataset: Dataset,
    reference_column: str,
    compare_columns: list[str],
    settings: PhaseSettings,
    *,
    start: float | None = None,
    end: float | None = None,
) -> PhaseAnalysisResult:
    return PhaseAnalyzer(settings).analyze(
        dataset,
        reference_column,
        compare_columns,
        start=start,
        end=end,
    )


def run_spatial_phase(
    dataset: Dataset,
    reference_column: str,
    spatial_columns: list[str],
    settings: PhaseSettings,
    *,
    coherence_threshold: float = 0.70,
    start: float | None = None,
    end: float | None = None,
) -> SpatialPhaseResult:
    return SpatialPhaseAnalyzer(settings, coherence_threshold=coherence_threshold).analyze(
        dataset,
        reference_column,
        spatial_columns,
        start=start,
        end=end,
    )


def run_band_tracking(
    dataset: Dataset,
    variables: list[str],
    settings: BandTrackingSettings,
    *,
    reference_column: str | None = None,
    start: float | None = None,
    end: float | None = None,
) -> BandTrackingResult:
    return BandTrackingAnalyzer(settings).analyze(
        dataset,
        variables,
        reference_column=reference_column,
        start=start,
        end=end,
    )


def run_frequency_condition(
    datasets: list[Dataset],
    signal_variables: list[str],
    *,
    condition_x: str,
    condition_y: str,
    settings: FrequencyConditionSettings,
    start: float | None = None,
    end: float | None = None,
) -> FrequencyConditionResult:
    return FrequencyConditionAnalyzer(settings).analyze(
        datasets,
        signal_variables,
        condition_x=condition_x,
        condition_y=condition_y,
        start=start,
        end=end,
    )


def run_modulation(
    dataset: Dataset,
    variables: list[str],
    settings: ModulationSettings,
    *,
    reference_column: str | None = None,
    start: float | None = None,
    end: float | None = None,
) -> ModulationResult:
    return ModulationAnalyzer(settings).analyze(
        dataset,
        variables,
        reference_column=reference_column,
        start=start,
        end=end,
    )


def serialize_tables(tables: dict[str, pd.DataFrame], *, max_rows_per_table: int = 1500) -> tuple[dict[str, str], list[str]]:
    payloads: dict[str, str] = {}
    truncated_tables: list[str] = []
    for name, frame in tables.items():
        if frame is None:
            continue
        if len(frame) > max_rows_per_table:
            truncated_tables.append(f"{name} ({len(frame)} -> {max_rows_per_table} rows)")
            frame_to_save = frame.head(max_rows_per_table)
        else:
            frame_to_save = frame
        encoded = _frame_to_payload(frame_to_save)
        if encoded is not None:
            payloads[str(name)] = encoded
    return payloads, truncated_tables


def save_analysis_to_db(
    engine: Engine,
    *,
    dataset_id: int,
    analysis_type: str,
    analysis_title: str,
    start_time_s: float | None,
    end_time_s: float | None,
    settings: dict[str, Any],
    summary: dict[str, Any],
    tables: dict[str, pd.DataFrame],
    notes: str | None = None,
) -> int:
    serialized_tables, truncated_tables = serialize_tables(tables)
    result_payload = {
        "summary": _json_safe(summary),
        "tables": serialized_tables,
        "truncated_tables": truncated_tables,
    }
    repo = AnalysisResultRepository(engine)
    return repo.create(
        dataset_id=dataset_id,
        analysis_type=analysis_type,
        analysis_title=analysis_title,
        start_time_s=start_time_s,
        end_time_s=end_time_s,
        settings_payload=_json_safe(settings),
        result_payload=result_payload,
        engine_version=ENGINE_VERSION,
        notes=notes,
    )


def deserialize_result_record(record: dict[str, Any]) -> dict[str, Any]:
    settings = json.loads(record.get("settings_json") or "{}")
    result_obj = json.loads(record.get("result_json") or "{}")
    tables: dict[str, pd.DataFrame] = {}
    for name, payload in dict(result_obj.get("tables", {})).items():
        tables[name] = _frame_from_payload(payload)
    return {
        "settings": settings,
        "summary": dict(result_obj.get("summary", {})),
        "tables": tables,
        "truncated_tables": list(result_obj.get("truncated_tables", [])),
    }
