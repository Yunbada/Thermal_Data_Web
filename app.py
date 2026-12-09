from __future__ import annotations

from pathlib import Path
import sys

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pages import (  # noqa: E402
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
from pages.ui_shared import (  # noqa: E402
    MENU_ITEMS,
    get_active_engine_or_stop,
    inject_custom_css,
    render_sidebar_db_tools,
)

st.set_page_config(
    page_title="TK2 ThermalLab | 열수력 실험 데이터 관리 및 분석 시스템",
    page_icon="🌡️",
    layout="wide",
    initial_sidebar_state="expanded",
)


def main() -> None:
    inject_custom_css()

    st.sidebar.markdown("## TK2 ThermalLab")
    st.sidebar.caption("웹 기반 열수력 실험 데이터 관리 및 분석 시스템")

    active_page = st.sidebar.radio(
        "메뉴 선택",
        options=MENU_ITEMS,
        key="nav_active_page",
    )

    engine = get_active_engine_or_stop()
    render_sidebar_db_tools(engine)

    page_dispatch = {
        "Dashboard": dashboard.render,
        "Experiment Manager": experiment_manager.render,
        "Dataset Manager": dataset_manager.render,
        "Data Viewer": data_viewer.render,
        "Statistics": statistics.render,
        "FFT / Moving FFT": fft_analysis.render,
        "Advanced Analysis": advanced_analysis.render,
        "Result Manager": result_manager.render,
        "About": about.render,
    }
    page_dispatch[active_page](engine)


if __name__ == "__main__":
    main()
