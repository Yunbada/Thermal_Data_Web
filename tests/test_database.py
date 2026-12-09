from __future__ import annotations

from datetime import date
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database.repositories import (
    AnalysisResultRepository,
    DashboardRepository,
    DatasetRepository,
    ExperimentRepository,
    ReferentialIntegrityError,
    ValidationError,
)
from database.seed_data import seed_database


def _sqlite_schema_statements(schema_path: Path) -> list[str]:
    raw = schema_path.read_text(encoding="utf-8")
    # Translate MySQL DDL to SQLite DDL strictly for offline unit-test verification
    sql = re.sub(r"BIGINT\s+AUTO_INCREMENT\s+PRIMARY\s+KEY", "INTEGER PRIMARY KEY AUTOINCREMENT", raw, flags=re.IGNORECASE)
    sql = re.sub(r"TINYINT\(1\)", "INTEGER", sql, flags=re.IGNORECASE)
    sql = re.sub(r"DOUBLE", "REAL", sql, flags=re.IGNORECASE)
    sql = re.sub(r"LONGTEXT", "TEXT", sql, flags=re.IGNORECASE)
    sql = re.sub(r"DATETIME\s+NOT\s+NULL\s+DEFAULT\s+CURRENT_TIMESTAMP\s+ON\s+UPDATE\s+CURRENT_TIMESTAMP", "DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\)\s*ENGINE=InnoDB[^;]*;", ");", sql, flags=re.IGNORECASE)

    # Extract inline INDEX/UNIQUE KEY out of CREATE TABLE blocks for SQLite compatibility
    out: list[str] = []
    for block in sql.split(";"):
        stmt = block.strip()
        if not stmt:
            continue
        lines = [ln for ln in stmt.splitlines() if not ln.strip().startswith("--")]
        cleaned_lines: list[str] = []
        table_name = ""
        m = re.search(r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(\w+)", "\n".join(lines), flags=re.IGNORECASE)
        if m:
            table_name = m.group(1)
        extra_indexes: list[str] = []
        for ln in lines:
            s = ln.strip()
            if re.match(r"^INDEX\s+(\w+)\s*\(([^)]+)\)", s, flags=re.IGNORECASE):
                im = re.match(r"^INDEX\s+(\w+)\s*\(([^)]+)\)", s, flags=re.IGNORECASE)
                extra_indexes.append(f"CREATE INDEX IF NOT EXISTS {im.group(1)} ON {table_name} ({im.group(2)})")
                continue
            if re.match(r"^UNIQUE\s+KEY\s+(\w+)\s*\(([^)]+)\)", s, flags=re.IGNORECASE):
                um = re.match(r"^UNIQUE\s+KEY\s+(\w+)\s*\(([^)]+)\)", s, flags=re.IGNORECASE)
                extra_indexes.append(f"CREATE UNIQUE INDEX IF NOT EXISTS {um.group(1)} ON {table_name} ({um.group(2)})")
                continue
            cleaned_lines.append(ln)
        joined = "\n".join(cleaned_lines)
        joined = re.sub(r",\s*\)", "\n)", joined)
        out.append(joined)
        out.extend(extra_indexes)
    return out


@pytest.fixture()
def test_engine():
    engine = create_engine("sqlite:///:memory:", future=True)

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    stmts = _sqlite_schema_statements(ROOT / "database" / "schema.sql")
    with engine.begin() as conn:
        for stmt in stmts:
            conn.execute(text(stmt))
    return engine


def test_experiment_crud_validation_and_search(test_engine):
    repo = ExperimentRepository(test_engine)

    with pytest.raises(ValidationError):
        repo.create(experiment_name="", experiment_date=date(2026, 8, 1))
    with pytest.raises(ValidationError):
        repo.create(experiment_name="bad", experiment_date=date(2026, 8, 1), heating_power_kw=-5.0)

    eid1 = repo.create(
        experiment_name="Test_Exp_12kW",
        experiment_date=date(2026, 8, 5),
        heating_power_kw=12.0,
        system_pressure_kpa_abs=350.0,
        mass_flux=280.0,
        inlet_subcooling_c=None,
        preheater_status="ON",
        description="Unknown subcooling stays NULL",
    )
    row = repo.get(eid1)
    assert row is not None
    assert row["inlet_subcooling_c"] is None

    assert repo.update(
        eid1,
        experiment_name="Test_Exp_12kW_Updated",
        experiment_date=date(2026, 8, 6),
        heating_power_kw=12.5,
        system_pressure_kpa_abs=355.0,
        mass_flux=285.0,
        inlet_subcooling_c=11.0,
        preheater_status="ON",
        description="Updated",
    )
    assert repo.get(eid1)["heating_power_kw"] == 12.5

    found = repo.search(keyword="12kW", power_min=10.0, power_max=15.0, subcooling_min=10.0, subcooling_max=12.0)
    assert len(found) == 1
    assert repo.delete(eid1)
    assert repo.get(eid1) is None


def test_dataset_preserves_duplicates_nulls_and_rolls_back(test_engine):
    exp_repo = ExperimentRepository(test_engine)
    ds_repo = DatasetRepository(test_engine)

    eid = exp_repo.create(experiment_name="Exp_Dup", experiment_date=date(2026, 8, 1))
    df = pd.DataFrame(
        {
            "시간": [0.0, 0.1, 0.1, 0.2],
            "TK2 Inlet P": [300.0, 301.0, 303.0, np.nan],
        }
    )
    channels = [
        {"channel_name": "시간", "unit": "s", "channel_type": "time", "is_derived": False, "column_order": 0},
        {"channel_name": "TK2 Inlet P", "unit": "kPa", "channel_type": "pressure", "is_derived": False, "column_order": 1},
    ]
    did = ds_repo.create_with_channels_and_measurements(
        experiment_id=eid,
        dataset_name="DupTime_Test",
        original_filename="dup.xlsx",
        source_kind="xlsx",
        file_hash="a" * 64,
        description="Duplicate timestamp & NULL preservation",
        channels_meta=channels,
        frame=df,
    )
    loaded, units, _ = ds_repo.load_dataset_dataframe(did)
    assert len(loaded) == 4
    assert loaded["TK2 Inlet P"].iloc[1] == 301.0
    assert loaded["TK2 Inlet P"].iloc[2] == 303.0
    assert pd.isna(loaded["TK2 Inlet P"].iloc[3])
    assert units["TK2 Inlet P"] == "kPa"

    # Rollback check when experiment_id does not exist
    with pytest.raises(ValidationError):
        ds_repo.create_with_channels_and_measurements(
            experiment_id=999999,
            dataset_name="BadFK",
            original_filename="bad.xlsx",
            source_kind="xlsx",
            file_hash="b" * 64,
            description=None,
            channels_meta=channels,
            frame=df,
        )


def test_referential_integrity_and_cascade_protection(test_engine):
    exp_repo = ExperimentRepository(test_engine)
    ds_repo = DatasetRepository(test_engine)
    res_repo = AnalysisResultRepository(test_engine)

    eid = exp_repo.create(experiment_name="Exp_FK", experiment_date=date(2026, 8, 1))
    df = pd.DataFrame({"시간": [0.0, 0.1], "TK2 Inlet P": [300.0, 301.0]})
    channels = [
        {"channel_name": "시간", "unit": "s", "channel_type": "time", "is_derived": False, "column_order": 0},
        {"channel_name": "TK2 Inlet P", "unit": "kPa", "channel_type": "pressure", "is_derived": False, "column_order": 1},
    ]
    did = ds_repo.create_with_channels_and_measurements(
        experiment_id=eid,
        dataset_name="DS_FK",
        original_filename="fk.xlsx",
        source_kind="xlsx",
        file_hash="c" * 64,
        description=None,
        channels_meta=channels,
        frame=df,
    )
    rid = res_repo.create(
        dataset_id=did,
        analysis_type="Statistics",
        analysis_title="Stat FK",
        start_time_s=0.0,
        end_time_s=0.1,
        settings_payload={"columns": ["TK2 Inlet P"]},
        result_payload={"summary": {"rows": 1}, "tables": {}},
    )

    with pytest.raises(ReferentialIntegrityError):
        ds_repo.delete(did, cascade_results=False)
    with pytest.raises(ReferentialIntegrityError):
        exp_repo.delete(eid, cascade=False)

    assert res_repo.update_metadata(rid, analysis_title="Updated Stat FK", notes="Memo saved")
    assert res_repo.get(rid)["notes"] == "Memo saved"

    assert exp_repo.delete(eid, cascade=True)
    assert ds_repo.get(did) is None
    assert res_repo.get(rid) is None


def test_seed_database_meets_minimum_10_records(test_engine):
    counts = seed_database(test_engine)
    assert counts["experiments_created"] >= 10
    assert counts["datasets_created"] >= 10
    assert counts["channels_created"] >= 10
    assert counts["measurements_created"] >= 10
    assert counts["analyses_created"] >= 10

    dash = DashboardRepository(test_engine).get_summary_counts()
    assert dash["experiment_count"] >= 10
    assert dash["dataset_count"] >= 10
    assert dash["channel_count"] >= 10
    assert dash["measurement_count"] >= 10
    assert dash["analysis_count"] >= 10
