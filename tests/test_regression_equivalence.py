from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, event, text

WEB_ROOT = Path(__file__).resolve().parents[1]
ORIG_ROOT = WEB_ROOT.parent / "TK2_Analysis_v0_9_15"

if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from core.band_tracking import BandTrackingSettings
from core.dataset import Dataset, TIME_COLUMN
from core.fft_engine import FFTSettings
from core.frequency_condition import FrequencyConditionSettings
from core.modulation_analysis import ModulationSettings
from core.phase_engine import PhaseSettings
from database.repositories import DatasetRepository, ExperimentRepository
from database.seed_data import SYNTHETIC_EXPERIMENTS, SYNTHETIC_UNITS, build_synthetic_dataframe
from services.analysis_service import (
    run_band_tracking,
    run_batch_fft,
    run_fft,
    run_frequency_condition,
    run_modulation,
    run_moving_fft,
    run_phase,
    run_spatial_phase,
    run_statistics,
)
from services.conversion_service import infer_channel_metadata, parse_uploaded_file
from services.dataset_service import load_core_dataset
from services.export_service import analysis_record_to_excel_bytes, dataframe_to_csv_bytes
from tests.test_database import _sqlite_schema_statements


def _load_orig_package():
    saved_path = list(sys.path)
    saved_core = {k: v for k, v in sys.modules.items() if k == "core" or k.startswith("core.")}
    for k in saved_core:
        sys.modules.pop(k, None)
    sys.path.insert(0, str(ORIG_ROOT))
    try:
        import core.dataset as orig_dataset
        import core.statistics_engine as orig_stats
        import core.fft_engine as orig_fft
        import core.phase_engine as orig_phase
        return orig_dataset, orig_stats, orig_fft, orig_phase
    finally:
        for k in list(sys.modules.keys()):
            if k == "core" or k.startswith("core."):
                sys.modules.pop(k, None)
        sys.modules.update(saved_core)
        sys.path[:] = saved_path


@pytest.fixture()
def sqlite_engine_with_data():
    engine = create_engine("sqlite:///:memory:", future=True)

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    for stmt in _sqlite_schema_statements(WEB_ROOT / "database" / "schema.sql"):
        with engine.begin() as conn:
            conn.execute(text(stmt))

    exp_repo = ExperimentRepository(engine)
    ds_repo = DatasetRepository(engine)
    spec = SYNTHETIC_EXPERIMENTS[1]  # 120s, 3.07 Hz + 2.50 Hz modulated @ 30s
    df = build_synthetic_dataframe(spec, seed_offset=1)

    eid = exp_repo.create(
        experiment_name=spec["experiment_name"],
        experiment_date=spec["experiment_date"],
        heating_power_kw=spec["heating_power_kw"],
        system_pressure_kpa_abs=spec["system_pressure_kpa_abs"],
        mass_flux=spec["mass_flux"],
        inlet_subcooling_c=spec["inlet_subcooling_c"],
    )
    did = ds_repo.create_with_channels_and_measurements(
        experiment_id=eid,
        dataset_name="RegTest_DS",
        original_filename="reg.xlsx",
        source_kind="synthetic",
        file_hash="r" * 64,
        description="Regression equivalence dataset",
        channels_meta=infer_channel_metadata(list(df.columns), SYNTHETIC_UNITS),
        frame=df,
    )
    return engine, did, df


def test_db_roundtrip_matches_original_engines_exactly(sqlite_engine_with_data):
    engine, did, raw_df = sqlite_engine_with_data
    web_ds, _ = load_core_dataset(engine, did)
    orig_ds_mod, orig_stats_mod, orig_fft_mod, orig_phase_mod = _load_orig_package()
    orig_ds = orig_ds_mod.Dataset(
        name="RegTest_DS",
        source_path=Path("reg.xlsx"),
        data=raw_df.copy(),
        units=SYNTHETIC_UNITS,
        averages={},
        source_kind="synthetic",
    )

    # 1. Statistics equivalence
    orig_stats = orig_stats_mod.StatisticsAnalyzer().analyze_many(
        [orig_ds], ["TK2 Inlet P", "TK2 Water T 1", "Mass Flux"], start=10.0, end=100.0, full_range_each=False
    )
    web_stats = run_statistics(
        [web_ds], ["TK2 Inlet P", "TK2 Water T 1", "Mass Flux"], start=10.0, end=100.0, full_range_each=False
    )
    pd.testing.assert_frame_equal(orig_stats, web_stats, check_exact=False, atol=1e-12)

    # 2. FFT & Moving FFT equivalence + known frequency recovery (3.07 Hz)
    orig_settings = orig_fft_mod.FFTSettings(min_period_sec=0.2, max_period_sec=100.0, top_peak_count=5)
    web_settings = FFTSettings(min_period_sec=0.2, max_period_sec=100.0, top_peak_count=5)

    orig_fft = orig_fft_mod.FFTAnalyzer(orig_settings).analyze(orig_ds, "TK2 Inlet P")
    web_fft = run_fft(web_ds, ["TK2 Inlet P"], web_settings)["TK2 Inlet P"]

    assert np.allclose(orig_fft.frequency, web_fft.frequency, atol=1e-12)
    assert np.allclose(orig_fft.amplitude, web_fft.amplitude, atol=1e-12)
    assert abs(web_fft.dominant_frequency - 3.07) < 0.02
    pd.testing.assert_frame_equal(orig_fft.peak_table, web_fft.peak_table, check_exact=False, atol=1e-12)

    orig_mov = orig_fft_mod.FFTAnalyzer(orig_settings).analyze_moving(orig_ds, "TK2 Inlet P", 20.0, 10.0)
    web_mov = run_moving_fft(web_ds, ["TK2 Inlet P"], web_settings, window_length_sec=20.0, step_sec=10.0)["TK2 Inlet P"]
    pd.testing.assert_frame_equal(orig_mov.table, web_mov.table, check_exact=False, atol=1e-12)

    # 3. Phase / Spatial Phase / Band Tracking / Frequency-Condition / Modulation / Batch FFT
    orig_phase = orig_phase_mod.PhaseAnalyzer(orig_phase_mod.PhaseSettings()).analyze(
        orig_ds, "TK2 Water T 1", ["TK2 Water T 2", "TK2 Water T 5"]
    )
    web_phase = run_phase(web_ds, "TK2 Water T 1", ["TK2 Water T 2", "TK2 Water T 5"], PhaseSettings())
    pd.testing.assert_frame_equal(orig_phase.table, web_phase.table, check_exact=False, atol=1e-12)

    web_spatial = run_spatial_phase(
        web_ds,
        "TK2 Water T 1",
        ["TK2 Water T 1", "TK2 Water T 2", "TK2 Water T 3", "TK2 Water T 4", "TK2 Water T 5"],
        PhaseSettings(),
    )
    assert len(web_spatial.spatial_table) == 5

    web_bt = run_band_tracking(web_ds, ["TK2 Inlet P"], BandTrackingSettings(band_low_hz=2.8, band_high_hz=3.3), reference_column="TK2 Inlet P")
    assert not web_bt.table.empty

    web_fc = run_frequency_condition(
        [web_ds],
        ["TK2 Inlet P"],
        condition_x="T_sub",
        condition_y="TK2 Inlet P",
        settings=FrequencyConditionSettings(),
    )
    assert not web_fc.condition_frequency_table.empty

    web_mod = run_modulation(
        web_ds,
        ["TK2 Heater T 1"],
        ModulationSettings(carrier_low_hz=2.3, carrier_high_hz=2.7, long_period_min_sec=10.0, long_period_max_sec=80.0),
    )
    assert abs(float(web_mod.summary_table.iloc[0]["Modulation Period (s)"]) - 30.0) < 3.0

    web_batch = run_batch_fft([web_ds], ["TK2 Inlet P"], web_settings)
    assert not web_batch.table.empty


def test_sample_files_parsing_and_exports():
    sample_dir = WEB_ROOT / "sample_data"
    for fname in ["Synthetic_Demo_TK2_10kW.xlsx", "Synthetic_Demo_TK2_12kW.csv", "Synthetic_Demo_LabVIEW_Raw.xls"]:
        path = sample_dir / fname
        ds, quality = parse_uploaded_file(path.read_bytes(), fname)
        assert quality["row_count"] > 100
        assert TIME_COLUMN in ds.data.columns

    csv_bytes = dataframe_to_csv_bytes(ds.data.head(10))
    assert len(csv_bytes) > 0
    xlsx_bytes = analysis_record_to_excel_bytes(
        analysis_type="FFT",
        title="Test",
        dataset_name=ds.name,
        range_text="0~40 s",
        settings={"window": "hann"},
        tables={"Sample": ds.data.head(10)},
    )
    assert len(xlsx_bytes) > 0


def test_all_web_modules_import_cleanly():
    import app  # noqa: F401
    from pages import (  # noqa: F401
        about,
        advanced_analysis,
        dashboard,
        data_viewer,
        dataset_manager,
        experiment_manager,
        fft_analysis,
        result_manager,
        statistics,
    )
