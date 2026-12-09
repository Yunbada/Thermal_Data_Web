from __future__ import annotations

from datetime import date, datetime
import json
import math
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError


class ValidationError(ValueError):
    """Raised when user input violates domain validation rules."""


class ReferentialIntegrityError(RuntimeError):
    """Raised when deleting a parent record that still has child references."""


def _clean_optional_float(value: Any, *, field_name: str, min_value: float | None = None, max_value: float | None = None) -> float | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"'{field_name}' 값은 숫자여야 합니다.") from exc
    if not math.isfinite(num):
        raise ValidationError(f"'{field_name}' 값은 유한한 숫자여야 합니다.")
    if min_value is not None and num < min_value:
        raise ValidationError(f"'{field_name}' 값은 {min_value} 이상이어야 합니다.")
    if max_value is not None and num > max_value:
        raise ValidationError(f"'{field_name}' 값은 {max_value} 이하여야 합니다.")
    return num


def _clean_required_str(value: Any, *, field_name: str, max_len: int = 200) -> str:
    text_val = "" if value is None else str(value).strip()
    if not text_val:
        raise ValidationError(f"'{field_name}'은(는) 필수 입력 항목입니다.")
    if len(text_val) > max_len:
        raise ValidationError(f"'{field_name}'은(는) {max_len}자 이내여야 합니다.")
    return text_val


def _clean_optional_str(value: Any, *, max_len: int | None = None) -> str | None:
    if value is None:
        return None
    text_val = str(value).strip()
    if not text_val:
        return None
    if max_len is not None and len(text_val) > max_len:
        raise ValidationError(f"입력 길이는 {max_len}자 이내여야 합니다.")
    return text_val


def _clean_date(value: Any, *, field_name: str = "실험 날짜") -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValidationError(f"'{field_name}' 형식이 올바르지 않습니다 (YYYY-MM-DD).") from exc
    raise ValidationError(f"'{field_name}' 값을 확인할 수 없습니다.")


def _validate_range_pair(low: float | None, high: float | None, field_name: str) -> None:
    if low is not None and high is not None and low > high:
        raise ValidationError(f"'{field_name}' 검색 범위의 최소값은 최대값보다 클 수 없습니다.")


class ExperimentRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def validate_payload(
        *,
        experiment_name: Any,
        experiment_date: Any,
        facility_name: Any = "TK2",
        heating_power_kw: Any = None,
        system_pressure_kpa_abs: Any = None,
        mass_flux: Any = None,
        inlet_subcooling_c: Any = None,
        preheater_status: Any = None,
        description: Any = None,
    ) -> dict[str, Any]:
        return {
            "experiment_name": _clean_required_str(experiment_name, field_name="실험명", max_len=200),
            "experiment_date": _clean_date(experiment_date, field_name="실험 날짜"),
            "facility_name": _clean_required_str(facility_name or "TK2", field_name="실험시설명", max_len=120),
            "heating_power_kw": _clean_optional_float(heating_power_kw, field_name="설정 열출력 (kW)", min_value=0.0, max_value=10000.0),
            "system_pressure_kpa_abs": _clean_optional_float(system_pressure_kpa_abs, field_name="설정 시스템 절대압력 (kPa)", min_value=0.0, max_value=50000.0),
            "mass_flux": _clean_optional_float(mass_flux, field_name="설정 질량유속", min_value=0.0, max_value=100000.0),
            "inlet_subcooling_c": _clean_optional_float(inlet_subcooling_c, field_name="설정 입구 과냉각도 (°C)", min_value=-200.0, max_value=500.0),
            "preheater_status": _clean_optional_str(preheater_status, max_len=60),
            "description": _clean_optional_str(description),
        }

    def create(self, **kwargs: Any) -> int:
        payload = self.validate_payload(**kwargs)
        stmt = text(
            """
            INSERT INTO experiments (
                experiment_name, experiment_date, facility_name,
                heating_power_kw, system_pressure_kpa_abs, mass_flux,
                inlet_subcooling_c, preheater_status, description
            ) VALUES (
                :experiment_name, :experiment_date, :facility_name,
                :heating_power_kw, :system_pressure_kpa_abs, :mass_flux,
                :inlet_subcooling_c, :preheater_status, :description
            )
            """
        )
        with self.engine.begin() as conn:
            res = conn.execute(stmt, payload)
            return int(res.lastrowid)

    def get(self, experiment_id: int) -> dict[str, Any] | None:
        stmt = text("SELECT * FROM experiments WHERE experiment_id = :experiment_id")
        with self.engine.connect() as conn:
            row = conn.execute(stmt, {"experiment_id": int(experiment_id)}).mappings().first()
        return dict(row) if row else None

    def update(self, experiment_id: int, **kwargs: Any) -> bool:
        payload = self.validate_payload(**kwargs)
        payload["experiment_id"] = int(experiment_id)
        stmt = text(
            """
            UPDATE experiments
            SET experiment_name = :experiment_name,
                experiment_date = :experiment_date,
                facility_name = :facility_name,
                heating_power_kw = :heating_power_kw,
                system_pressure_kpa_abs = :system_pressure_kpa_abs,
                mass_flux = :mass_flux,
                inlet_subcooling_c = :inlet_subcooling_c,
                preheater_status = :preheater_status,
                description = :description,
                updated_at = CURRENT_TIMESTAMP
            WHERE experiment_id = :experiment_id
            """
        )
        with self.engine.begin() as conn:
            res = conn.execute(stmt, payload)
            return res.rowcount > 0

    def search(
        self,
        *,
        keyword: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        power_min: float | None = None,
        power_max: float | None = None,
        pressure_min: float | None = None,
        pressure_max: float | None = None,
        mass_flux_min: float | None = None,
        mass_flux_max: float | None = None,
        subcooling_min: float | None = None,
        subcooling_max: float | None = None,
    ) -> pd.DataFrame:
        if date_from is not None and date_to is not None and date_from > date_to:
            raise ValidationError("날짜 검색 범위의 시작일은 종료일보다 늦을 수 없습니다.")
        _validate_range_pair(power_min, power_max, "열출력")
        _validate_range_pair(pressure_min, pressure_max, "시스템 압력")
        _validate_range_pair(mass_flux_min, mass_flux_max, "질량유속")
        _validate_range_pair(subcooling_min, subcooling_max, "입구 과냉각도")

        clauses: list[str] = []
        params: dict[str, Any] = {}
        if keyword and keyword.strip():
            clauses.append("(e.experiment_name LIKE :kw OR COALESCE(e.description, '') LIKE :kw OR e.facility_name LIKE :kw)")
            params["kw"] = f"%{keyword.strip()}%"
        if date_from is not None:
            clauses.append("e.experiment_date >= :date_from")
            params["date_from"] = date_from
        if date_to is not None:
            clauses.append("e.experiment_date <= :date_to")
            params["date_to"] = date_to

        range_filters = [
            ("heating_power_kw", power_min, power_max, "p"),
            ("system_pressure_kpa_abs", pressure_min, pressure_max, "pr"),
            ("mass_flux", mass_flux_min, mass_flux_max, "mf"),
            ("inlet_subcooling_c", subcooling_min, subcooling_max, "sc"),
        ]
        for col, low, high, prefix in range_filters:
            if low is not None:
                clauses.append(f"e.{col} >= :{prefix}_min")
                params[f"{prefix}_min"] = float(low)
            if high is not None:
                clauses.append(f"e.{col} <= :{prefix}_max")
                params[f"{prefix}_max"] = float(high)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = text(
            f"""
            SELECT
                e.*,
                COUNT(DISTINCT d.dataset_id) AS dataset_count,
                COUNT(DISTINCT ar.result_id) AS analysis_count
            FROM experiments e
            LEFT JOIN datasets d ON d.experiment_id = e.experiment_id
            LEFT JOIN analysis_results ar ON ar.dataset_id = d.dataset_id
            {where_sql}
            GROUP BY e.experiment_id
            ORDER BY e.experiment_date DESC, e.experiment_id DESC
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql, params).mappings().all()
        return pd.DataFrame([dict(r) for r in rows])

    def dependency_counts(self, experiment_id: int) -> dict[str, int]:
        sql = text(
            """
            SELECT
                (SELECT COUNT(*) FROM datasets WHERE experiment_id = :eid) AS dataset_count,
                (SELECT COUNT(*) FROM analysis_results ar
                 JOIN datasets d ON d.dataset_id = ar.dataset_id
                 WHERE d.experiment_id = :eid) AS analysis_count
            """
        )
        with self.engine.connect() as conn:
            row = conn.execute(sql, {"eid": int(experiment_id)}).mappings().first()
        return {
            "datasets": int(row["dataset_count"]) if row else 0,
            "analysis_results": int(row["analysis_count"]) if row else 0,
        }

    def delete(self, experiment_id: int, *, cascade: bool = False) -> bool:
        eid = int(experiment_id)
        deps = self.dependency_counts(eid)
        if not cascade and (deps["datasets"] > 0 or deps["analysis_results"] > 0):
            raise ReferentialIntegrityError(
                f"이 실험에 연결된 Dataset {deps['datasets']}건 및 분석 결과 {deps['analysis_results']}건이 있어 삭제할 수 없습니다."
            )

        with self.engine.begin() as conn:
            if cascade:
                conn.execute(
                    text(
                        """
                        DELETE FROM analysis_results
                        WHERE dataset_id IN (SELECT dataset_id FROM datasets WHERE experiment_id = :eid)
                        """
                    ),
                    {"eid": eid},
                )
                conn.execute(text("DELETE FROM datasets WHERE experiment_id = :eid"), {"eid": eid})
            try:
                res = conn.execute(text("DELETE FROM experiments WHERE experiment_id = :eid"), {"eid": eid})
            except IntegrityError as exc:
                raise ReferentialIntegrityError("외래키 참조 무결성 제약으로 인해 실험을 삭제할 수 없습니다.") from exc
            return res.rowcount > 0


class DatasetRepository:
    VALID_SOURCE_KINDS = {"raw_xls", "xlsx", "csv", "synthetic"}

    def __init__(self, engine: Engine):
        self.engine = engine

    def find_by_hash(self, file_hash: str) -> list[dict[str, Any]]:
        sql = text(
            """
            SELECT d.*, e.experiment_name
            FROM datasets d
            JOIN experiments e ON e.experiment_id = d.experiment_id
            WHERE d.file_hash = :file_hash
            ORDER BY d.uploaded_at DESC
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql, {"file_hash": file_hash}).mappings().all()
        return [dict(r) for r in rows]

    def get(self, dataset_id: int) -> dict[str, Any] | None:
        sql = text(
            """
            SELECT d.*, e.experiment_name, e.experiment_date, e.facility_name
            FROM datasets d
            JOIN experiments e ON e.experiment_id = d.experiment_id
            WHERE d.dataset_id = :dataset_id
            """
        )
        with self.engine.connect() as conn:
            row = conn.execute(sql, {"dataset_id": int(dataset_id)}).mappings().first()
        return dict(row) if row else None

    def list_datasets(
        self,
        *,
        experiment_id: int | None = None,
        keyword: str | None = None,
        source_kind: str | None = None,
    ) -> pd.DataFrame:
        clauses: list[str] = []
        params: dict[str, Any] = {}
        if experiment_id is not None:
            clauses.append("d.experiment_id = :experiment_id")
            params["experiment_id"] = int(experiment_id)
        if keyword and keyword.strip():
            clauses.append("(d.dataset_name LIKE :kw OR d.original_filename LIKE :kw OR e.experiment_name LIKE :kw)")
            params["kw"] = f"%{keyword.strip()}%"
        if source_kind and source_kind != "ALL":
            clauses.append("d.source_kind = :source_kind")
            params["source_kind"] = source_kind

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = text(
            f"""
            SELECT
                d.*,
                e.experiment_name,
                e.experiment_date,
                COUNT(DISTINCT c.channel_id) AS channel_count,
                COUNT(DISTINCT ar.result_id) AS analysis_count
            FROM datasets d
            JOIN experiments e ON e.experiment_id = d.experiment_id
            LEFT JOIN channels c ON c.dataset_id = d.dataset_id
            LEFT JOIN analysis_results ar ON ar.dataset_id = d.dataset_id
            {where_sql}
            GROUP BY d.dataset_id
            ORDER BY d.uploaded_at DESC, d.dataset_id DESC
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql, params).mappings().all()
        return pd.DataFrame([dict(r) for r in rows])

    def create_with_channels_and_measurements(
        self,
        *,
        experiment_id: int,
        dataset_name: str,
        original_filename: str,
        source_kind: str,
        file_hash: str,
        description: str | None,
        channels_meta: list[dict[str, Any]],
        frame: pd.DataFrame,
        time_column: str = "시간",
        batch_size: int = 2000,
    ) -> int:
        clean_name = _clean_required_str(dataset_name, field_name="Dataset 이름", max_len=200)
        clean_file = _clean_required_str(original_filename, field_name="원본 파일명", max_len=255)
        if source_kind not in self.VALID_SOURCE_KINDS:
            raise ValidationError(f"지원하지 않는 source_kind 입니다: {source_kind}")
        if time_column not in frame.columns:
            raise ValidationError(f"데이터에 '{time_column}' 열이 필요합니다.")
        if frame.empty:
            raise ValidationError("저장할 측정 데이터 행이 없습니다.")

        channel_names = [str(c["channel_name"]).strip() for c in channels_meta]
        if len(channel_names) != len(set(channel_names)):
            raise ValidationError("동일 Dataset 내에 중복된 채널명이 존재합니다.")

        time_series = pd.to_numeric(frame[time_column], errors="coerce")
        valid_time_mask = time_series.notna()
        if not valid_time_mask.any():
            raise ValidationError("유효한 시간 데이터가 없습니다.")

        clean_frame = frame.loc[valid_time_mask].reset_index(drop=True)
        times = pd.to_numeric(clean_frame[time_column], errors="coerce").to_numpy(dtype=float)
        row_count = int(len(clean_frame))
        time_start = float(np.nanmin(times))
        time_end = float(np.nanmax(times))

        insert_ds = text(
            """
            INSERT INTO datasets (
                experiment_id, dataset_name, original_filename, source_kind,
                file_hash, row_count, time_start_s, time_end_s, description
            ) VALUES (
                :experiment_id, :dataset_name, :original_filename, :source_kind,
                :file_hash, :row_count, :time_start_s, :time_end_s, :description
            )
            """
        )
        insert_ch = text(
            """
            INSERT INTO channels (
                dataset_id, channel_name, unit, channel_type,
                sensor_position, is_derived, column_order, description
            ) VALUES (
                :dataset_id, :channel_name, :unit, :channel_type,
                :sensor_position, :is_derived, :column_order, :description
            )
            """
        )
        insert_meas = text(
            """
            INSERT INTO measurements (channel_id, sample_index, time_s, measured_value)
            VALUES (:channel_id, :sample_index, :time_s, :measured_value)
            """
        )

        with self.engine.begin() as conn:
            exp_exists = conn.execute(
                text("SELECT 1 FROM experiments WHERE experiment_id = :eid"),
                {"eid": int(experiment_id)},
            ).first()
            if not exp_exists:
                raise ValidationError(f"선택한 실험 ID({experiment_id})가 존재하지 않습니다.")

            try:
                ds_res = conn.execute(
                    insert_ds,
                    {
                        "experiment_id": int(experiment_id),
                        "dataset_name": clean_name,
                        "original_filename": clean_file,
                        "source_kind": source_kind,
                        "file_hash": file_hash,
                        "row_count": row_count,
                        "time_start_s": time_start,
                        "time_end_s": time_end,
                        "description": _clean_optional_str(description),
                    },
                )
            except IntegrityError as exc:
                raise ValidationError(
                    f"동일 실험 내에 '{clean_name}' 이름의 Dataset이 이미 존재합니다."
                ) from exc
            dataset_id = int(ds_res.lastrowid)

            channel_ids: dict[str, int] = {}
            for order_idx, meta in enumerate(channels_meta):
                cname = str(meta["channel_name"]).strip()
                ch_res = conn.execute(
                    insert_ch,
                    {
                        "dataset_id": dataset_id,
                        "channel_name": cname,
                        "unit": str(meta.get("unit", "") or "").strip()[:40],
                        "channel_type": str(meta.get("channel_type", "other") or "other")[:40],
                        "sensor_position": _clean_optional_str(meta.get("sensor_position"), max_len=80),
                        "is_derived": 1 if meta.get("is_derived") else 0,
                        "column_order": int(meta.get("column_order", order_idx)),
                        "description": _clean_optional_str(meta.get("description")),
                    },
                )
                channel_ids[cname] = int(ch_res.lastrowid)

            batch: list[dict[str, Any]] = []
            for cname, channel_id in channel_ids.items():
                if cname not in clean_frame.columns:
                    continue
                vals = pd.to_numeric(clean_frame[cname], errors="coerce").to_numpy(dtype=float)
                for sample_idx in range(row_count):
                    t_val = float(times[sample_idx])
                    v_raw = vals[sample_idx]
                    v_val = float(v_raw) if np.isfinite(v_raw) else None
                    batch.append(
                        {
                            "channel_id": channel_id,
                            "sample_index": sample_idx,
                            "time_s": t_val,
                            "measured_value": v_val,
                        }
                    )
                    if len(batch) >= batch_size:
                        conn.execute(insert_meas, batch)
                        batch.clear()
            if batch:
                conn.execute(insert_meas, batch)
                batch.clear()

        return dataset_id

    def update(self, dataset_id: int, *, dataset_name: str, description: str | None) -> bool:
        clean_name = _clean_required_str(dataset_name, field_name="Dataset 이름", max_len=200)
        stmt = text(
            """
            UPDATE datasets
            SET dataset_name = :dataset_name,
                description = :description
            WHERE dataset_id = :dataset_id
            """
        )
        try:
            with self.engine.begin() as conn:
                res = conn.execute(
                    stmt,
                    {
                        "dataset_id": int(dataset_id),
                        "dataset_name": clean_name,
                        "description": _clean_optional_str(description),
                    },
                )
                return res.rowcount > 0
        except IntegrityError as exc:
            raise ValidationError(f"동일 실험 내에 '{clean_name}' 이름의 Dataset이 이미 존재합니다.") from exc

    def dependency_counts(self, dataset_id: int) -> dict[str, int]:
        sql = text(
            """
            SELECT
                (SELECT COUNT(*) FROM channels WHERE dataset_id = :did) AS channel_count,
                (SELECT COUNT(*) FROM measurements m
                 JOIN channels c ON c.channel_id = m.channel_id
                 WHERE c.dataset_id = :did) AS measurement_count,
                (SELECT COUNT(*) FROM analysis_results WHERE dataset_id = :did) AS analysis_count
            """
        )
        with self.engine.connect() as conn:
            row = conn.execute(sql, {"did": int(dataset_id)}).mappings().first()
        return {
            "channels": int(row["channel_count"]) if row else 0,
            "measurements": int(row["measurement_count"]) if row else 0,
            "analysis_results": int(row["analysis_count"]) if row else 0,
        }

    def delete(self, dataset_id: int, *, cascade_results: bool = False) -> bool:
        did = int(dataset_id)
        deps = self.dependency_counts(did)
        if not cascade_results and deps["analysis_results"] > 0:
            raise ReferentialIntegrityError(
                f"이 Dataset에 연결된 분석 결과 {deps['analysis_results']}건이 있어 삭제할 수 없습니다."
            )
        with self.engine.begin() as conn:
            if cascade_results:
                conn.execute(text("DELETE FROM analysis_results WHERE dataset_id = :did"), {"did": did})
            try:
                res = conn.execute(text("DELETE FROM datasets WHERE dataset_id = :did"), {"did": did})
            except IntegrityError as exc:
                raise ReferentialIntegrityError("외래키 참조 무결성 제약으로 인해 Dataset을 삭제할 수 없습니다.") from exc
            return res.rowcount > 0

    def load_channels(self, dataset_id: int) -> list[dict[str, Any]]:
        sql = text(
            """
            SELECT * FROM channels
            WHERE dataset_id = :dataset_id
            ORDER BY column_order ASC, channel_id ASC
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql, {"dataset_id": int(dataset_id)}).mappings().all()
        return [dict(r) for r in rows]

    def load_dataset_dataframe(
        self,
        dataset_id: int,
        *,
        channel_names: list[str] | None = None,
        start_time: float | None = None,
        end_time: float | None = None,
    ) -> tuple[pd.DataFrame, dict[str, str], list[dict[str, Any]]]:
        channels = self.load_channels(dataset_id)
        if not channels:
            return pd.DataFrame(), {}, []

        selected_channels = channels
        if channel_names is not None:
            wanted = set(channel_names)
            wanted.add("시간")
            selected_channels = [c for c in channels if c["channel_name"] in wanted]

        channel_ids = [int(c["channel_id"]) for c in selected_channels]
        if not channel_ids:
            return pd.DataFrame(), {}, []

        clauses = ["m.channel_id IN :channel_ids"]
        params: dict[str, Any] = {"channel_ids": channel_ids}
        if start_time is not None:
            clauses.append("m.time_s >= :start_time")
            params["start_time"] = float(start_time)
        if end_time is not None:
            clauses.append("m.time_s <= :end_time")
            params["end_time"] = float(end_time)

        sql = text(
            f"""
            SELECT c.channel_name, m.sample_index, m.time_s, m.measured_value
            FROM measurements m
            JOIN channels c ON c.channel_id = m.channel_id
            WHERE {' AND '.join(clauses)}
            ORDER BY m.sample_index ASC, c.column_order ASC
            """
        ).bindparams(bindparam("channel_ids", expanding=True))

        with self.engine.connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        if not rows:
            empty_cols = [c["channel_name"] for c in selected_channels]
            units = {c["channel_name"]: c["unit"] for c in selected_channels}
            return pd.DataFrame(columns=empty_cols), units, selected_channels

        long_df = pd.DataFrame(rows, columns=["channel_name", "sample_index", "time_s", "measured_value"])
        wide = long_df.pivot(index="sample_index", columns="channel_name", values="measured_value")
        ordered_cols = [c["channel_name"] for c in selected_channels if c["channel_name"] in wide.columns]
        wide = wide.reindex(columns=ordered_cols).sort_index().reset_index(drop=True)

        # 시간 열은 pivot 값 또는 time_s 기준 모두 동일하나 누락 시 time_s로 보강
        if "시간" not in wide.columns:
            time_by_idx = long_df.groupby("sample_index")["time_s"].first().sort_index().reset_index(drop=True)
            wide.insert(0, "시간", time_by_idx)

        units = {c["channel_name"]: c["unit"] for c in selected_channels}
        return wide, units, selected_channels


class AnalysisResultRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def create(
        self,
        *,
        dataset_id: int,
        analysis_type: str,
        analysis_title: str,
        start_time_s: float | None,
        end_time_s: float | None,
        settings_payload: dict[str, Any],
        result_payload: dict[str, Any],
        engine_version: str = "TK2_0.9.15",
        notes: str | None = None,
    ) -> int:
        clean_type = _clean_required_str(analysis_type, field_name="분석 종류", max_len=60)
        clean_title = _clean_required_str(analysis_title, field_name="분석 제목", max_len=255)
        stmt = text(
            """
            INSERT INTO analysis_results (
                dataset_id, analysis_type, analysis_title,
                start_time_s, end_time_s, settings_json, result_json,
                engine_version, notes
            ) VALUES (
                :dataset_id, :analysis_type, :analysis_title,
                :start_time_s, :end_time_s, :settings_json, :result_json,
                :engine_version, :notes
            )
            """
        )
        with self.engine.begin() as conn:
            res = conn.execute(
                stmt,
                {
                    "dataset_id": int(dataset_id),
                    "analysis_type": clean_type,
                    "analysis_title": clean_title,
                    "start_time_s": _clean_optional_float(start_time_s, field_name="분석 시작 시간"),
                    "end_time_s": _clean_optional_float(end_time_s, field_name="분석 종료 시간"),
                    "settings_json": json.dumps(settings_payload, ensure_ascii=False),
                    "result_json": json.dumps(result_payload, ensure_ascii=False),
                    "engine_version": _clean_required_str(engine_version, field_name="엔진 버전", max_len=40),
                    "notes": _clean_optional_str(notes),
                },
            )
            return int(res.lastrowid)

    def get(self, result_id: int) -> dict[str, Any] | None:
        sql = text(
            """
            SELECT
                ar.*,
                d.dataset_name,
                d.experiment_id,
                e.experiment_name
            FROM analysis_results ar
            JOIN datasets d ON d.dataset_id = ar.dataset_id
            JOIN experiments e ON e.experiment_id = d.experiment_id
            WHERE ar.result_id = :result_id
            """
        )
        with self.engine.connect() as conn:
            row = conn.execute(sql, {"result_id": int(result_id)}).mappings().first()
        return dict(row) if row else None

    def search(
        self,
        *,
        experiment_id: int | None = None,
        dataset_id: int | None = None,
        analysis_type: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        keyword: str | None = None,
    ) -> pd.DataFrame:
        if date_from is not None and date_to is not None and date_from > date_to:
            raise ValidationError("날짜 검색 범위의 시작일은 종료일보다 늦을 수 없습니다.")

        clauses: list[str] = []
        params: dict[str, Any] = {}
        if experiment_id is not None:
            clauses.append("d.experiment_id = :experiment_id")
            params["experiment_id"] = int(experiment_id)
        if dataset_id is not None:
            clauses.append("ar.dataset_id = :dataset_id")
            params["dataset_id"] = int(dataset_id)
        if analysis_type and analysis_type != "ALL":
            clauses.append("ar.analysis_type = :analysis_type")
            params["analysis_type"] = analysis_type
        if date_from is not None:
            clauses.append("DATE(ar.created_at) >= :date_from")
            params["date_from"] = date_from
        if date_to is not None:
            clauses.append("DATE(ar.created_at) <= :date_to")
            params["date_to"] = date_to
        if keyword and keyword.strip():
            clauses.append("(ar.analysis_title LIKE :kw OR COALESCE(ar.notes, '') LIKE :kw OR d.dataset_name LIKE :kw)")
            params["kw"] = f"%{keyword.strip()}%"

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = text(
            f"""
            SELECT
                ar.result_id,
                ar.dataset_id,
                d.dataset_name,
                d.experiment_id,
                e.experiment_name,
                ar.analysis_type,
                ar.analysis_title,
                ar.start_time_s,
                ar.end_time_s,
                ar.engine_version,
                ar.notes,
                ar.created_at,
                ar.updated_at
            FROM analysis_results ar
            JOIN datasets d ON d.dataset_id = ar.dataset_id
            JOIN experiments e ON e.experiment_id = d.experiment_id
            {where_sql}
            ORDER BY ar.created_at DESC, ar.result_id DESC
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql, params).mappings().all()
        return pd.DataFrame([dict(r) for r in rows])

    def update_metadata(self, result_id: int, *, analysis_title: str, notes: str | None) -> bool:
        clean_title = _clean_required_str(analysis_title, field_name="분석 제목", max_len=255)
        stmt = text(
            """
            UPDATE analysis_results
            SET analysis_title = :analysis_title,
                notes = :notes,
                updated_at = CURRENT_TIMESTAMP
            WHERE result_id = :result_id
            """
        )
        with self.engine.begin() as conn:
            res = conn.execute(
                stmt,
                {
                    "result_id": int(result_id),
                    "analysis_title": clean_title,
                    "notes": _clean_optional_str(notes),
                },
            )
            return res.rowcount > 0

    def delete(self, result_id: int) -> bool:
        with self.engine.begin() as conn:
            res = conn.execute(
                text("DELETE FROM analysis_results WHERE result_id = :result_id"),
                {"result_id": int(result_id)},
            )
            return res.rowcount > 0


class DashboardRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def get_summary_counts(self) -> dict[str, int]:
        sql = text(
            """
            SELECT
                (SELECT COUNT(*) FROM experiments) AS experiment_count,
                (SELECT COUNT(*) FROM datasets) AS dataset_count,
                (SELECT COUNT(*) FROM channels) AS channel_count,
                (SELECT COUNT(*) FROM measurements) AS measurement_count,
                (SELECT COUNT(*) FROM analysis_results) AS analysis_count
            """
        )
        with self.engine.connect() as conn:
            row = conn.execute(sql).mappings().first()
        return {k: int(row[k]) for k in row.keys()} if row else {
            "experiment_count": 0,
            "dataset_count": 0,
            "channel_count": 0,
            "measurement_count": 0,
            "analysis_count": 0,
        }

    def get_recent_experiments(self, limit: int = 5) -> pd.DataFrame:
        sql = text(
            """
            SELECT
                e.experiment_id, e.experiment_name, e.experiment_date,
                e.heating_power_kw, e.system_pressure_kpa_abs, e.mass_flux, e.inlet_subcooling_c,
                COUNT(DISTINCT d.dataset_id) AS dataset_count
            FROM experiments e
            LEFT JOIN datasets d ON d.experiment_id = e.experiment_id
            GROUP BY e.experiment_id
            ORDER BY e.created_at DESC, e.experiment_id DESC
            LIMIT :limit
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql, {"limit": int(limit)}).mappings().all()
        return pd.DataFrame([dict(r) for r in rows])

    def get_recent_analyses(self, limit: int = 5) -> pd.DataFrame:
        sql = text(
            """
            SELECT
                ar.result_id, ar.analysis_type, ar.analysis_title,
                d.dataset_name, e.experiment_name, ar.created_at
            FROM analysis_results ar
            JOIN datasets d ON d.dataset_id = ar.dataset_id
            JOIN experiments e ON e.experiment_id = d.experiment_id
            ORDER BY ar.created_at DESC, ar.result_id DESC
            LIMIT :limit
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql, {"limit": int(limit)}).mappings().all()
        return pd.DataFrame([dict(r) for r in rows])

    def get_experiment_distributions(self) -> pd.DataFrame:
        sql = text(
            """
            SELECT
                e.experiment_id,
                e.experiment_name,
                e.experiment_date,
                e.heating_power_kw,
                e.system_pressure_kpa_abs,
                e.mass_flux,
                e.inlet_subcooling_c,
                e.preheater_status,
                COUNT(DISTINCT d.dataset_id) AS dataset_count,
                COUNT(DISTINCT ar.result_id) AS analysis_count
            FROM experiments e
            LEFT JOIN datasets d ON d.experiment_id = e.experiment_id
            LEFT JOIN analysis_results ar ON ar.dataset_id = d.dataset_id
            GROUP BY e.experiment_id
            ORDER BY e.experiment_date ASC, e.experiment_id ASC
            """
        )
        with self.engine.connect() as conn:
            rows = conn.execute(sql).mappings().all()
        return pd.DataFrame([dict(r) for r in rows])
