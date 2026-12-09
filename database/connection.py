from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import ssl
from typing import Any

import certifi
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL


class DatabaseConfigError(RuntimeError):
    """Raised when TiDB Cloud / MySQL connection configuration is missing or invalid."""


@dataclass(frozen=True)
class DatabaseConfig:
    host: str
    port: int
    user: str
    password: str
    database: str
    ssl_ca: str = ""
    ssl_verify: bool = True
    ssl_disabled: bool = False


_ENGINE_CACHE: dict[tuple[Any, ...], Engine] = {}


def _read_streamlit_secrets() -> dict[str, Any]:
    try:
        import streamlit as st

        secrets = st.secrets
        if "database" in secrets:
            return dict(secrets["database"])
        return {k: secrets[k] for k in secrets.keys()}
    except Exception:
        return {}


def _get_setting(key: str, secrets: dict[str, Any], default: str = "") -> str:
    env_val = os.environ.get(key)
    if env_val is not None and str(env_val).strip() != "":
        return str(env_val).strip()
    if key in secrets and secrets[key] is not None:
        return str(secrets[key]).strip()
    lower = key.lower()
    if lower in secrets and secrets[lower] is not None:
        return str(secrets[lower]).strip()
    return default


def _parse_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if value is None or str(value).strip() == "":
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def get_database_config() -> DatabaseConfig:
    secrets = _read_streamlit_secrets()
    host = _get_setting("DB_HOST", secrets)
    port_raw = _get_setting("DB_PORT", secrets, "4000")
    user = _get_setting("DB_USER", secrets)
    password = _get_setting("DB_PASSWORD", secrets)
    database = _get_setting("DB_NAME", secrets, "tk2_thermallab")
    ssl_ca = _get_setting("DB_SSL_CA", secrets, "")
    ssl_verify = _parse_bool(_get_setting("DB_SSL_VERIFY", secrets, "true"), default=True)
    ssl_disabled = _parse_bool(_get_setting("DB_SSL_DISABLED", secrets, "false"), default=False)

    missing = [
        name
        for name, val in (
            ("DB_HOST", host),
            ("DB_USER", user),
            ("DB_PASSWORD", password),
            ("DB_NAME", database),
        )
        if not val
    ]
    if missing:
        raise DatabaseConfigError(
            "TiDB Cloud 연결 정보가 설정되지 않았습니다. 누락 항목: "
            + ", ".join(missing)
            + ". `.streamlit/secrets.toml` 또는 환경변수를 확인하세요."
        )

    try:
        port = int(port_raw)
    except ValueError as exc:
        raise DatabaseConfigError(f"DB_PORT 값이 올바르지 않습니다: {port_raw}") from exc

    return DatabaseConfig(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        ssl_ca=ssl_ca,
        ssl_verify=ssl_verify,
        ssl_disabled=ssl_disabled,
    )


def is_database_configured() -> bool:
    try:
        get_database_config()
        return True
    except DatabaseConfigError:
        return False


def _build_ssl_connect_args(config: DatabaseConfig) -> dict[str, Any]:
    if config.ssl_disabled:
        return {}
    if config.ssl_ca:
        ca_path = Path(config.ssl_ca).expanduser()
        if not ca_path.exists():
            raise DatabaseConfigError(f"지정한 DB_SSL_CA 파일을 찾을 수 없습니다: {ca_path}")
        cafile = str(ca_path)
    else:
        cafile = certifi.where()

    if config.ssl_verify:
        ctx = ssl.create_default_context(cafile=cafile)
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
    else:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    return {"ssl": ctx}


def get_engine(config: DatabaseConfig | None = None) -> Engine:
    cfg = config or get_database_config()
    cache_key = (
        cfg.host,
        cfg.port,
        cfg.user,
        cfg.password,
        cfg.database,
        cfg.ssl_ca,
        cfg.ssl_verify,
        cfg.ssl_disabled,
    )
    if cache_key in _ENGINE_CACHE:
        return _ENGINE_CACHE[cache_key]

    url = URL.create(
        drivername="mysql+pymysql",
        username=cfg.user,
        password=cfg.password,
        host=cfg.host,
        port=cfg.port,
        database=cfg.database,
        query={"charset": "utf8mb4"},
    )
    connect_args = _build_ssl_connect_args(cfg)
    engine = create_engine(
        url,
        connect_args=connect_args,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=5,
        future=True,
    )
    _ENGINE_CACHE[cache_key] = engine
    return engine


def clear_engine_cache() -> None:
    for engine in _ENGINE_CACHE.values():
        try:
            engine.dispose()
        except Exception:
            pass
    _ENGINE_CACHE.clear()


def test_connection(config: DatabaseConfig | None = None) -> tuple[bool, str, dict[str, Any]]:
    try:
        cfg = config or get_database_config()
        engine = get_engine(cfg)
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT VERSION() AS version, DATABASE() AS db_name, NOW() AS server_time")
            ).mappings().first()
            tables = conn.execute(text("SHOW TABLES")).scalars().all()
        info = {
            "host": cfg.host,
            "port": cfg.port,
            "database": row["db_name"] if row else cfg.database,
            "version": row["version"] if row else "unknown",
            "server_time": str(row["server_time"]) if row else "",
            "tables": list(tables),
        }
        return True, "TiDB Cloud 연결에 성공했습니다.", info
    except Exception as exc:
        return False, f"데이터베이스 연결 실패: {exc}", {}


def ensure_schema(engine: Engine | None = None, schema_path: Path | None = None) -> list[str]:
    target_engine = engine or get_engine()
    sql_path = schema_path or (Path(__file__).resolve().parent / "schema.sql")
    raw_sql = sql_path.read_text(encoding="utf-8")

    statements: list[str] = []
    buffer: list[str] = []
    for line in raw_sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buffer.append(line)
        if stripped.endswith(";"):
            stmt = "\n".join(buffer).strip().rstrip(";")
            if stmt:
                statements.append(stmt)
            buffer.clear()
    if buffer:
        stmt = "\n".join(buffer).strip().rstrip(";")
        if stmt:
            statements.append(stmt)

    executed: list[str] = []
    with target_engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))
            executed.append(stmt.splitlines()[0])
    return executed
