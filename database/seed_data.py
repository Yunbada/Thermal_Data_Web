from __future__ import annotations

from datetime import date
import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from core.dataset import Dataset, TIME_COLUMN
from core.fft_engine import FFTAnalyzer, FFTSettings
from core.statistics_engine import StatisticsAnalyzer, StatisticsRequest
from database.repositories import (
    AnalysisResultRepository,
    DatasetRepository,
    ExperimentRepository,
)
from services.analysis_service import ENGINE_VERSION, serialize_tables
from services.conversion_service import build_converted_xlsx_bytes, infer_channel_metadata

SYNTHETIC_EXPERIMENTS: list[dict[str, Any]] = [
    {
        "experiment_name": "[Synthetic Demo] TK2_01_10kW_400kPa_Sub15",
        "experiment_date": date(2026, 8, 1),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 10.0,
        "system_pressure_kpa_abs": 400.0,
        "mass_flux": 320.0,
        "inlet_subcooling_c": 15.0,
        "preheater_status": "ON (65°C)",
        "description": "Synthetic Demo: 저열출력 안정 운전 모의 데이터 (known 0.50 Hz, 2.50 Hz 성분)",
        "freq_hz": 0.50,
        "carrier_hz": 2.50,
        "duration_s": 120.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_02_12kW_350kPa_Sub12",
        "experiment_date": date(2026, 8, 3),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 12.0,
        "system_pressure_kpa_abs": 350.0,
        "mass_flux": 280.0,
        "inlet_subcooling_c": 12.0,
        "preheater_status": "ON (87°C)",
        "description": "Synthetic Demo: 12 kW 조건 밀도파 진동 및 AM 변조 모의 데이터 (3.07 Hz + 2.50 Hz/30s AM)",
        "freq_hz": 3.07,
        "carrier_hz": 2.50,
        "duration_s": 120.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_03_14kW_300kPa_Sub10",
        "experiment_date": date(2026, 8, 5),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 14.0,
        "system_pressure_kpa_abs": 300.0,
        "mass_flux": 250.0,
        "inlet_subcooling_c": 10.0,
        "preheater_status": "ON (90°C)",
        "description": "Synthetic Demo: 과냉비등 구간 압력/온도 진동 모의 데이터 (known 1.25 Hz)",
        "freq_hz": 1.25,
        "carrier_hz": 2.60,
        "duration_s": 40.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_04_16kW_250kPa_Sub8",
        "experiment_date": date(2026, 8, 7),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 16.0,
        "system_pressure_kpa_abs": 250.0,
        "mass_flux": 220.0,
        "inlet_subcooling_c": 8.0,
        "preheater_status": "ON (95°C)",
        "description": "Synthetic Demo: 고열출력 저과냉 조건 모의 데이터 (known 0.80 Hz)",
        "freq_hz": 0.80,
        "carrier_hz": 2.95,
        "duration_s": 40.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_05_08kW_450kPa_Sub20",
        "experiment_date": date(2026, 8, 9),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 8.0,
        "system_pressure_kpa_abs": 450.0,
        "mass_flux": 360.0,
        "inlet_subcooling_c": 20.0,
        "preheater_status": "OFF",
        "description": "Synthetic Demo: 단상 강제대류 기준선 모의 데이터 (known 0.25 Hz)",
        "freq_hz": 0.25,
        "carrier_hz": 2.40,
        "duration_s": 40.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_06_15kW_320kPa_Sub14",
        "experiment_date": date(2026, 8, 12),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 15.0,
        "system_pressure_kpa_abs": 320.0,
        "mass_flux": 265.0,
        "inlet_subcooling_c": 14.0,
        "preheater_status": "ON (82°C)",
        "description": "Synthetic Demo: 중간 압력 조건 반복성 검증 모의 데이터 (known 1.50 Hz)",
        "freq_hz": 1.50,
        "carrier_hz": 3.05,
        "duration_s": 40.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_07_18kW_280kPa_Sub6",
        "experiment_date": date(2026, 8, 15),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 18.0,
        "system_pressure_kpa_abs": 280.0,
        "mass_flux": 210.0,
        "inlet_subcooling_c": 6.0,
        "preheater_status": "ON (102°C)",
        "description": "Synthetic Demo: 고열유속 대역 추적 모의 데이터 (known 2.10 Hz)",
        "freq_hz": 2.10,
        "carrier_hz": 3.10,
        "duration_s": 40.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_08_11kW_380kPa_Sub18",
        "experiment_date": date(2026, 8, 18),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 11.0,
        "system_pressure_kpa_abs": 380.0,
        "mass_flux": 300.0,
        "inlet_subcooling_c": 18.0,
        "preheater_status": "ON (75°C)",
        "description": "Synthetic Demo: 과냉각도 영향 비교용 모의 데이터 (known 0.60 Hz)",
        "freq_hz": 0.60,
        "carrier_hz": 2.50,
        "duration_s": 40.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_09_13kW_340kPa_UnknownSub",
        "experiment_date": date(2026, 8, 21),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 13.0,
        "system_pressure_kpa_abs": 340.0,
        "mass_flux": 275.0,
        "inlet_subcooling_c": None,
        "preheater_status": "STANDBY",
        "description": "Synthetic Demo: 설정 과냉각도 미상(NULL 처리) 모의 데이터 (known 1.00 Hz)",
        "freq_hz": 1.00,
        "carrier_hz": 2.85,
        "duration_s": 40.0,
    },
    {
        "experiment_name": "[Synthetic Demo] TK2_10_17kW_260kPa_Sub9",
        "experiment_date": date(2026, 8, 25),
        "facility_name": "TK2 (Synthetic)",
        "heating_power_kw": 17.0,
        "system_pressure_kpa_abs": 260.0,
        "mass_flux": 230.0,
        "inlet_subcooling_c": 9.0,
        "preheater_status": "ON (98°C)",
        "description": "Synthetic Demo: 공간 위상차 검증용 모의 데이터 (known 1.80 Hz)",
        "freq_hz": 1.80,
        "carrier_hz": 3.00,
        "duration_s": 40.0,
    },
]

SYNTHETIC_UNITS: dict[str, str] = {
    "시간": "s",
    "TK2 Inlet P": "kPa",
    "TK2 Outlet P": "kPa",
    "가압기 P": "kPa(g)",
    "TK2 DP_inout": "kPa",
    "TK2 Water T 1": "°C",
    "TK2 Water T 2": "°C",
    "TK2 Water T 3": "°C",
    "TK2 Water T 4": "°C",
    "TK2 Water T 5": "°C",
    "TK2 Heater T 1": "°C",
    "TK2 Heater T 2": "°C",
    "Mass Flux": "kg/(m²·s)",
    "T_sat": "°C",
    "T_sub": "°C",
    "Outlet T_sat": "°C",
    "Outlet T_sub": "°C",
    "열출력": "kW",
}


def build_synthetic_dataframe(spec: dict[str, Any], seed_offset: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(20260801 + seed_offset)
    dt = 0.1
    duration = float(spec["duration_s"])
    t = np.round(np.arange(0.0, duration + 0.5 * dt, dt), 4)

    f_dom = float(spec["freq_hz"])
    f_car = float(spec["carrier_hz"])
    p_base = float(spec["system_pressure_kpa_abs"] or 320.0)
    power_kw = float(spec["heating_power_kw"] or 12.0)
    g_base = float(spec["mass_flux"] or 260.0)
    sub_c = float(spec["inlet_subcooling_c"] if spec["inlet_subcooling_c"] is not None else 11.0)

    # Approximate saturation temperature (Antoine) for synthetic realism
    p_mmhg = p_base * 7.50062
    t_sat_base = (1730.63 / (8.07131 - np.log10(p_mmhg))) - 233.426
    t_in_base = t_sat_base - sub_c

    envelope_mod = 1.0 + 0.45 * np.sin(2.0 * np.pi * (1.0 / 30.0) * t)
    p_in = p_base + 4.5 * np.sin(2.0 * np.pi * f_dom * t) + 1.2 * envelope_mod * np.sin(2.0 * np.pi * f_car * t) + rng.normal(0.0, 0.08, t.size)
    p_out = (p_base - 18.0) + 3.6 * np.sin(2.0 * np.pi * f_dom * (t - 0.12)) + 0.9 * np.sin(2.0 * np.pi * f_car * (t - 0.04)) + rng.normal(0.0, 0.08, t.size)
    dp_inout = p_in - p_out
    p_pressurizer = (p_base - 98.0) + 0.8 * np.sin(2.0 * np.pi * 0.05 * t)

    # Water T1~T5 with progressive axial phase lag
    wt1 = t_in_base + 0.9 * np.sin(2.0 * np.pi * f_dom * t) + rng.normal(0.0, 0.03, t.size)
    wt2 = t_in_base + 3.0 + 1.1 * np.sin(2.0 * np.pi * f_dom * (t - 0.05)) + rng.normal(0.0, 0.03, t.size)
    wt3 = t_in_base + 6.0 + 1.3 * np.sin(2.0 * np.pi * f_dom * (t - 0.10)) + rng.normal(0.0, 0.03, t.size)
    wt4 = t_in_base + 8.5 + 1.5 * np.sin(2.0 * np.pi * f_dom * (t - 0.15)) + rng.normal(0.0, 0.03, t.size)
    wt5 = t_in_base + 10.5 + 1.7 * np.sin(2.0 * np.pi * f_dom * (t - 0.20)) + rng.normal(0.0, 0.03, t.size)

    ht1 = wt2 + 28.0 + 2.2 * envelope_mod * np.sin(2.0 * np.pi * f_car * t) + 1.1 * np.sin(2.0 * np.pi * f_dom * t)
    ht2 = wt4 + 31.0 + 2.0 * envelope_mod * np.sin(2.0 * np.pi * f_car * (t - 0.03)) + 1.1 * np.sin(2.0 * np.pi * f_dom * (t - 0.08))

    mass_flux = g_base + 6.5 * np.sin(2.0 * np.pi * f_dom * (t + 0.05)) + rng.normal(0.0, 0.3, t.size)
    t_sat_in = (1730.63 / (8.07131 - np.log10(p_in * 7.50062))) - 233.426
    t_sub_in = t_sat_in - wt1
    t_sat_out = (1730.63 / (8.07131 - np.log10(p_out * 7.50062))) - 233.426
    t_sub_out = t_sat_out - wt5
    power = np.full_like(t, power_kw) + rng.normal(0.0, 0.02, t.size)

    return pd.DataFrame(
        {
            "시간": t,
            "TK2 Inlet P": np.round(p_in, 4),
            "TK2 Outlet P": np.round(p_out, 4),
            "가압기 P": np.round(p_pressurizer, 4),
            "TK2 DP_inout": np.round(dp_inout, 4),
            "TK2 Water T 1": np.round(wt1, 4),
            "TK2 Water T 2": np.round(wt2, 4),
            "TK2 Water T 3": np.round(wt3, 4),
            "TK2 Water T 4": np.round(wt4, 4),
            "TK2 Water T 5": np.round(wt5, 4),
            "TK2 Heater T 1": np.round(ht1, 4),
            "TK2 Heater T 2": np.round(ht2, 4),
            "Mass Flux": np.round(mass_flux, 4),
            "T_sat": np.round(t_sat_in, 4),
            "T_sub": np.round(t_sub_in, 4),
            "Outlet T_sat": np.round(t_sat_out, 4),
            "Outlet T_sub": np.round(t_sub_out, 4),
            "열출력": np.round(power, 4),
        }
    )


def seed_database(engine: Engine, *, clear_existing_synthetic: bool = False) -> dict[str, int]:
    exp_repo = ExperimentRepository(engine)
    ds_repo = DatasetRepository(engine)
    res_repo = AnalysisResultRepository(engine)

    if clear_existing_synthetic:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM analysis_results WHERE dataset_id IN (SELECT dataset_id FROM datasets WHERE source_kind = 'synthetic' OR dataset_name LIKE '[Synthetic Demo]%')"))
            conn.execute(text("DELETE FROM datasets WHERE source_kind = 'synthetic' OR dataset_name LIKE '[Synthetic Demo]%'"))
            conn.execute(text("DELETE FROM experiments WHERE experiment_name LIKE '[Synthetic Demo]%'"))

    existing = exp_repo.search(keyword="[Synthetic Demo]")
    if not existing.empty:
        return {
            "experiments_created": 0,
            "datasets_created": 0,
            "channels_created": 0,
            "measurements_created": 0,
            "analyses_created": 0,
        }

    exp_count = 0
    ds_count = 0
    ch_count = 0
    meas_count = 0
    ana_count = 0

    stats_analyzer = StatisticsAnalyzer()
    fft_analyzer = FFTAnalyzer(FFTSettings(min_period_sec=0.2, max_period_sec=100.0, top_peak_count=5))

    for idx, spec in enumerate(SYNTHETIC_EXPERIMENTS):
        eid = exp_repo.create(
            experiment_name=spec["experiment_name"],
            experiment_date=spec["experiment_date"],
            facility_name=spec["facility_name"],
            heating_power_kw=spec["heating_power_kw"],
            system_pressure_kpa_abs=spec["system_pressure_kpa_abs"],
            mass_flux=spec["mass_flux"],
            inlet_subcooling_c=spec["inlet_subcooling_c"],
            preheater_status=spec["preheater_status"],
            description=spec["description"],
        )
        exp_count += 1

        df = build_synthetic_dataframe(spec, seed_offset=idx)
        ds_name = f"Synthetic_Dataset_{idx + 1:02d}_{int(spec['heating_power_kw'])}kW"
        filename = f"{ds_name}.xlsx"
        file_hash = hashlib.sha256(f"{ds_name}:{len(df)}".encode("utf-8")).hexdigest()
        channels_meta = infer_channel_metadata(list(df.columns), SYNTHETIC_UNITS)

        did = ds_repo.create_with_channels_and_measurements(
            experiment_id=eid,
            dataset_name=ds_name,
            original_filename=filename,
            source_kind="synthetic",
            file_hash=file_hash,
            description=f"Synthetic Demo dataset (dominant={spec['freq_hz']} Hz, carrier={spec['carrier_hz']} Hz)",
            channels_meta=channels_meta,
            frame=df,
            time_column=TIME_COLUMN,
            batch_size=3000,
        )
        ds_count += 1
        ch_count += len(channels_meta)
        meas_count += len(channels_meta) * len(df)

        # Build core Dataset to compute genuine initial analysis records (total 12 records >= 10)
        core_ds = Dataset(
            name=ds_name,
            source_path=Path(filename),
            data=df,
            units=SYNTHETIC_UNITS,
            averages={},
            source_kind="synthetic",
        )
        t_start, t_end = core_ds.time_range()
        stat_table = stats_analyzer.analyze_dataset(
            core_ds,
            StatisticsRequest(columns=["TK2 Inlet P", "TK2 Water T 1", "TK2 Heater T 1", "Mass Flux"]),
        )
        tables_payload, _ = serialize_tables({"Statistics": stat_table})
        res_repo.create(
            dataset_id=did,
            analysis_type="Statistics",
            analysis_title=f"[Synthetic] {ds_name} 기초 통계",
            start_time_s=t_start,
            end_time_s=t_end,
            settings_payload={"columns": ["TK2 Inlet P", "TK2 Water T 1", "TK2 Heater T 1", "Mass Flux"], "range": "full"},
            result_payload={"summary": {"rows": len(stat_table)}, "tables": tables_payload},
            engine_version=ENGINE_VERSION,
            notes="Synthetic Demo seed analysis",
        )
        ana_count += 1

        if idx < 4:
            fft_res = fft_analyzer.analyze(core_ds, "TK2 Inlet P")
            fft_tables, _ = serialize_tables({"Peaks": fft_res.peak_table})
            res_repo.create(
                dataset_id=did,
                analysis_type="FFT",
                analysis_title=f"[Synthetic] {ds_name} TK2 Inlet P FFT",
                start_time_s=t_start,
                end_time_s=t_end,
                settings_payload={
                    "column": "TK2 Inlet P",
                    "min_period_sec": 0.2,
                    "max_period_sec": 100.0,
                    "detrend_type": "linear",
                    "window_name": "hann",
                },
                result_payload={
                    "summary": {
                        "dominant_frequency_hz": fft_res.dominant_frequency,
                        "dominant_period_s": fft_res.dominant_period,
                        "expected_frequency_hz": spec["freq_hz"],
                    },
                    "tables": fft_tables,
                },
                engine_version=ENGINE_VERSION,
                notes=f"Synthetic known-frequency verification ({spec['freq_hz']} Hz)",
            )
            ana_count += 1

    return {
        "experiments_created": exp_count,
        "datasets_created": ds_count,
        "channels_created": ch_count,
        "measurements_created": meas_count,
        "analyses_created": ana_count,
    }


def export_sample_files(sample_dir: Path) -> list[Path]:
    sample_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    # 1. Converted XLSX sample (known 1.25 Hz & 2.50 Hz)
    df1 = build_synthetic_dataframe(SYNTHETIC_EXPERIMENTS[0], seed_offset=0)
    ds1 = Dataset(
        name="Synthetic_Demo_TK2_10kW",
        source_path=Path("Synthetic_Demo_TK2_10kW.xlsx"),
        data=df1,
        units=SYNTHETIC_UNITS,
        averages={},
        source_kind="xlsx",
    )
    p1 = sample_dir / "Synthetic_Demo_TK2_10kW.xlsx"
    p1.write_bytes(build_converted_xlsx_bytes(ds1))
    created.append(p1)

    # 2. CSV sample (known 3.07 Hz & 2.50 Hz AM)
    df2 = build_synthetic_dataframe(SYNTHETIC_EXPERIMENTS[1], seed_offset=1)
    unit_row = pd.DataFrame([{col: SYNTHETIC_UNITS[col] for col in df2.columns}])
    csv_frame = pd.concat([unit_row, df2], ignore_index=True)
    p2 = sample_dir / "Synthetic_Demo_TK2_12kW.csv"
    csv_frame.to_csv(p2, index=False, encoding="utf-8-sig")
    created.append(p2)

    # 3. Raw LabVIEW tab-separated .xls sample (uses original sensor Tags!)
    t = np.round(np.arange(0.0, 40.05, 0.1), 4)
    p_in_gauge = (320.0 - 98.0) + 4.0 * np.sin(2.0 * np.pi * 1.0 * t)
    p_out_gauge = (302.0 - 81.5) + 3.2 * np.sin(2.0 * np.pi * 1.0 * (t - 0.1))
    raw_labview = pd.DataFrame(
        {
            "Time": t,
            "B-TC8-W-TK2_in": 115.0 + 0.5 * np.sin(2.0 * np.pi * 1.0 * t),
            "B-SP1-SA-TK1": 222.0 + 0.3 * np.sin(2.0 * np.pi * 0.05 * t),
            "B-SP3-SW-TK2_out": p_out_gauge,
            "B-SP2-W-TK2_in": p_in_gauge,
            "B-TC9-SW-TK2_out": 127.0 + 1.1 * np.sin(2.0 * np.pi * 1.0 * (t - 0.15)),
            "B-TC43-SW-TK2_5": 125.5 + 1.0 * np.sin(2.0 * np.pi * 1.0 * (t - 0.12)),
            "B-TC23-SOL-TK2_h4": 155.0 + 1.5 * np.sin(2.0 * np.pi * 1.0 * t),
            "B-TC20-SW-TK2_4": 123.5 + 0.9 * np.sin(2.0 * np.pi * 1.0 * (t - 0.09)),
            "B-TC19-SOL-TK2_h3": 153.0 + 1.4 * np.sin(2.0 * np.pi * 1.0 * t),
            "B-TC18-SW-TK2_3": 121.0 + 0.8 * np.sin(2.0 * np.pi * 1.0 * (t - 0.06)),
            "B-TC15-SOL-TK2_h2": 150.0 + 1.3 * np.sin(2.0 * np.pi * 1.0 * t),
            "B-TC14-SW-TK2_2": 118.5 + 0.7 * np.sin(2.0 * np.pi * 1.0 * (t - 0.03)),
            "B-TC11-SOL-TK2_h1": 147.0 + 1.2 * np.sin(2.0 * np.pi * 1.0 * t),
            "B-TC10-W-TK2_1": 116.0 + 0.6 * np.sin(2.0 * np.pi * 1.0 * t),
            "기존 유량계": 0.16 + 0.005 * np.sin(2.0 * np.pi * 1.0 * t),
            "파워미터": np.full_like(t, 12.0),
        }
    )
    p3 = sample_dir / "Synthetic_Demo_LabVIEW_Raw.xls"
    raw_labview.to_csv(p3, sep="\t", index=False, encoding="utf-8")
    created.append(p3)

    return created
