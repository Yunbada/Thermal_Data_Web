from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy.engine import Engine

from core.dataset import Dataset
from database.connection import ensure_schema, get_engine, is_database_configured, test_connection
from database.repositories import DatasetRepository, ExperimentRepository
from database.seed_data import seed_database
from services.dataset_service import load_core_dataset

MENU_ITEMS = [
    "Dashboard",
    "Experiment Manager",
    "Dataset Manager",
    "Data Viewer",
    "Statistics",
    "FFT / Moving FFT",
    "Advanced Analysis",
    "Result Manager",
    "About",
]


def inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 1.4rem;
            padding-bottom: 2rem;
            max-width: 1450px;
        }
        [data-testid="stSidebar"] {
            background-color: #FFFFFF;
            border-right: 1px solid #E2E8F0;
        }
        .tk2-header-bar {
            background: linear-gradient(90deg, #0F2942 0%, #1B4F72 65%, #2874A6 100%);
            color: #FFFFFF;
            padding: 1rem 1.4rem;
            border-radius: 10px;
            margin-bottom: 1rem;
            box-shadow: 0 2px 8px rgba(15, 41, 66, 0.12);
        }
        .tk2-header-title {
            font-size: 1.45rem;
            font-weight: 700;
            margin: 0;
            letter-spacing: -0.01em;
        }
        .tk2-header-sub {
            font-size: 0.88rem;
            color: #D6EAF8;
            margin-top: 0.25rem;
        }
        .tk2-context-pill {
            display: inline-block;
            background: rgba(255, 255, 255, 0.15);
            border: 1px solid rgba(255, 255, 255, 0.28);
            border-radius: 999px;
            padding: 0.18rem 0.65rem;
            font-size: 0.78rem;
            margin-right: 0.4rem;
            margin-top: 0.35rem;
        }
        .tk2-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 8px;
            padding: 1rem 1.1rem;
            margin-bottom: 0.8rem;
        }
        div.stButton > button[kind="primary"] {
            background-color: #1B4F72;
            border-color: #1B4F72;
        }
        div.stButton > button[kind="primary"]:hover {
            background-color: #154360;
            border-color: #154360;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(page_title: str, subtitle: str, engine: Engine | None = None) -> None:
    exp_badge = "선택된 실험: 없음"
    ds_badge = "선택된 Dataset: 없음"

    selected_exp_id = st.session_state.get("selected_experiment_id")
    selected_ds_ids = st.session_state.get("selected_dataset_ids", [])

    if engine is not None and selected_exp_id:
        try:
            exp = ExperimentRepository(engine).get(int(selected_exp_id))
            if exp:
                p_txt = f"{exp['heating_power_kw']} kW" if exp.get("heating_power_kw") is not None else "출력 NULL"
                pr_txt = f"{exp['system_pressure_kpa_abs']} kPa" if exp.get("system_pressure_kpa_abs") is not None else "압력 NULL"
                exp_badge = f"실험 #{exp['experiment_id']}: {exp['experiment_name']} ({p_txt}, {pr_txt})"
        except Exception:
            pass

    if selected_ds_ids:
        ds_badge = f"활성 Dataset: {len(selected_ds_ids)}건 (ID: {', '.join(str(x) for x in selected_ds_ids[:4])}{'...' if len(selected_ds_ids) > 4 else ''})"

    st.markdown(
        f"""
        <div class="tk2-header-bar">
            <div class="tk2-header-title">{page_title}</div>
            <div class="tk2-header-sub">{subtitle}</div>
            <div>
                <span class="tk2-context-pill">{exp_badge}</span>
                <span class="tk2-context-pill">{ds_badge}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_db_setup_guide(error_message: str | None = None) -> None:
    if error_message:
        st.error(error_message)
    st.warning("TiDB Cloud 데이터베이스 연결이 설정되지 않았거나 연결할 수 없습니다.")
    st.markdown(
        """
        ### TiDB Cloud 연결 설정 안내
        본 시스템은 로컬 세션이나 로컬 파일 대신 **실제 TiDB Cloud (MySQL 호환) 데이터베이스**를 사용합니다.
        아래 항목을 `.streamlit/secrets.toml` 파일 또는 Streamlit Community Cloud의 **App Settings → Secrets**에 입력하세요.

        ```toml
        [database]
        DB_HOST = "gateway01.<region>.prod.aws.tidbcloud.com"
        DB_PORT = 4000
        DB_USER = "<prefix>.root"
        DB_PASSWORD = "<your_password>"
        DB_NAME = "tk2_thermallab"
        DB_SSL_VERIFY = true
        ```

        - 또는 동일한 이름의 환경변수(`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`)로도 설정할 수 있습니다.
        - 연결 후 좌측 사이드바의 **DB 연결 테스트 / 스키마 초기화** 버튼을 눌러 5개 테이블을 생성할 수 있습니다.
        """
    )


def get_active_engine_or_stop() -> Engine | None:
    if not is_database_configured():
        return None
    try:
        return get_engine()
    except Exception as exc:
        st.error(f"데이터베이스 엔진 초기화 오류: {exc}")
        return None


def load_cached_core_dataset(engine: Engine, dataset_id: int, style_index: int = 0) -> tuple[Dataset, dict[str, Any]]:
    cache: dict[int, tuple[Dataset, dict[str, Any]]] = st.session_state.setdefault("_dataset_cache", {})
    if dataset_id not in cache:
        cache[dataset_id] = load_core_dataset(engine, dataset_id, style_index=style_index)
    ds, meta = cache[dataset_id]
    ds.metadata["plot_style_index"] = style_index
    return ds, meta


def invalidate_dataset_cache(dataset_id: int | None = None) -> None:
    cache: dict[int, Any] = st.session_state.get("_dataset_cache", {})
    if dataset_id is None:
        cache.clear()
    else:
        cache.pop(int(dataset_id), None)


def select_dataset_widget(
    engine: Engine,
    *,
    key_prefix: str,
    multi: bool = False,
    label: str = "분석할 Dataset 선택",
) -> list[tuple[int, str]]:
    ds_df = DatasetRepository(engine).list_datasets()
    if ds_df.empty:
        st.info("등록된 Dataset이 없습니다. Dataset Manager에서 파일을 업로드하거나 샘플 데이터를 초기화하세요.")
        return []

    options: list[tuple[int, str]] = []
    for _, row in ds_df.iterrows():
        did = int(row["dataset_id"])
        display = f"[{did}] {row['dataset_name']} ({row['experiment_name']}, {int(row['row_count'])}행)"
        options.append((did, display))

    option_ids = [o[0] for o in options]
    label_map = dict(options)

    if multi:
        default_ids = [
            did for did in st.session_state.get("selected_dataset_ids", []) if did in option_ids
        ]
        if not default_ids and option_ids:
            default_ids = [option_ids[0]]
        chosen = st.multiselect(
            label,
            options=option_ids,
            default=default_ids,
            format_func=lambda did: label_map[did],
            key=f"{key_prefix}_ds_multi",
        )
        st.session_state["selected_dataset_ids"] = chosen
        return [(did, label_map[did]) for did in chosen]

    current_default = option_ids[0]
    prev_ids = st.session_state.get("selected_dataset_ids", [])
    if prev_ids and prev_ids[0] in option_ids:
        current_default = prev_ids[0]
    idx = option_ids.index(current_default)
    chosen_id = st.selectbox(
        label,
        options=option_ids,
        index=idx,
        format_func=lambda did: label_map[did],
        key=f"{key_prefix}_ds_single",
    )
    st.session_state["selected_dataset_ids"] = [chosen_id]
    return [(chosen_id, label_map[chosen_id])]


def render_sidebar_db_tools(engine: Engine | None) -> None:
    st.sidebar.markdown("---")
    st.sidebar.markdown("### 데이터베이스 상태")
    if engine is None:
        st.sidebar.error("TiDB 미연결 (설정 필요)")
        return

    if st.sidebar.button("DB 연결 테스트", use_container_width=True):
        ok, msg, info = test_connection()
        if ok:
            st.sidebar.success(f"연결 성공: {info.get('database')} ({len(info.get('tables', []))} 테이블)")
        else:
            st.sidebar.error(msg)

    if st.sidebar.button("테이블 스키마 생성", use_container_width=True):
        try:
            executed = ensure_schema(engine)
            st.sidebar.success(f"스키마 확인 완료 ({len(executed)}개 구문)")
        except Exception as exc:
            st.sidebar.error(f"스키마 생성 오류: {exc}")

    if st.sidebar.button("Synthetic Demo 데이터 적재", use_container_width=True):
        try:
            with st.spinner("TiDB Cloud에 합성 데모 데이터 10건 및 분석 결과를 적재 중입니다..."):
                ensure_schema(engine)
                res = seed_database(engine)
            invalidate_dataset_cache()
            if res["experiments_created"] == 0:
                st.sidebar.info("이미 Synthetic Demo 데이터가 존재합니다.")
            else:
                st.sidebar.success(
                    f"적재 완료: 실험 {res['experiments_created']}건, Dataset {res['datasets_created']}건, 측정값 {res['measurements_created']:,}건"
                )
                st.rerun()
        except Exception as exc:
            st.sidebar.error(f"샘플 적재 오류: {exc}")
