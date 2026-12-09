from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy.engine import Engine

from core.dataset import TIME_COLUMN
from core.statistics_engine import StatisticsAnalyzer
from pages.ui_shared import (
    load_cached_core_dataset,
    render_db_setup_guide,
    render_page_header,
    select_dataset_widget,
)
from services.analysis_service import run_statistics, save_analysis_to_db
from services.export_service import (
    analysis_record_to_excel_bytes,
    dataframe_to_csv_bytes,
    plotly_fig_to_png_bytes,
)


def render(engine: Engine | None) -> None:
    render_page_header(
        "Statistics",
        "선택한 Dataset과 시간 범위의 N, Mean, Std, RMS, Min, Max, Peak-to-Peak을 계산하고 DB에 저장합니다.",
        engine,
    )
    if engine is None:
        render_db_setup_guide()
        return

    selected = select_dataset_widget(engine, key_prefix="stats", multi=True, label="분석할 Dataset 선택")
    if not selected:
        return

    datasets = []
    ds_id_by_name: dict[str, int] = {}
    with st.spinner("Dataset을 불러오는 중입니다..."):
        for idx, (did, _) in enumerate(selected):
            ds, _ = load_cached_core_dataset(engine, did, style_index=idx)
            datasets.append(ds)
            ds_id_by_name[ds.name] = did

    common_cols = set(datasets[0].available_columns())
    for ds in datasets[1:]:
        common_cols &= set(ds.available_columns())
    ordered_common = [c for c in datasets[0].available_columns() if c in common_cols and c != TIME_COLUMN]

    if not ordered_common:
        st.warning("선택한 Dataset 간 공통 측정 변수가 없습니다.")
        return

    c1, c2 = st.columns([2, 1])
    default_vars = [c for c in ["TK2 Inlet P", "TK2 Water T 1", "Mass Flux"] if c in ordered_common]
    if not default_vars:
        default_vars = ordered_common[:1]
    selected_vars = c1.multiselect("분석 변수 선택 (공통 변수)", options=ordered_common, default=default_vars, key="stats_vars")

    pushed = st.session_state.get("viewer_pushed_range")
    range_modes = ["각 Dataset 전체 범위", "공통 Start / End 지정"]
    if pushed:
        range_modes.append(f"Data Viewer 전달 범위 ({pushed[0]:.3f} ~ {pushed[1]:.3f} s)")
    range_mode = c2.radio("분석 시간 범위", options=range_modes, key="stats_range_mode")

    full_each = range_mode == "각 Dataset 전체 범위"
    start_s: float | None = None
    end_s: float | None = None
    if range_mode == "공통 Start / End 지정":
        t_min, t_max = datasets[0].time_range()
        rc1, rc2 = st.columns(2)
        start_s = rc1.number_input("Start (sec)", value=float(t_min), key="stats_start")
        end_s = rc2.number_input("End (sec)", value=float(t_max), key="stats_end")
    elif pushed and range_mode.startswith("Data Viewer"):
        start_s, end_s = float(pushed[0]), float(pushed[1])

    if st.button("Statistics 실행", type="primary", disabled=not selected_vars):
        if not full_each and start_s is not None and end_s is not None and start_s >= end_s:
            st.error("Start는 End보다 작아야 합니다.")
        else:
            with st.spinner("StatisticsEngine 계산 중..."):
                result_df = run_statistics(
                    datasets,
                    selected_vars,
                    start=start_s,
                    end=end_s,
                    full_range_each=full_each,
                )
            st.session_state["stats_last_result"] = {
                "table": result_df,
                "vars": selected_vars,
                "full_each": full_each,
                "start": start_s,
                "end": end_s,
                "ds_id_by_name": ds_id_by_name,
            }

    state = st.session_state.get("stats_last_result")
    if not state or state["table"].empty:
        st.info("변수를 선택한 뒤 'Statistics 실행'을 누르세요.")
        return

    res_df: pd.DataFrame = state["table"]
    st.subheader("통계 분석 결과 테이블")
    st.dataframe(res_df, use_container_width=True, hide_index=True)

    # 시각화
    p1, p2, p3 = st.columns(3)
    avail_vars = res_df["Variable"].unique().tolist()
    plot_var = p1.selectbox("그래프 변수", options=avail_vars, key="stats_plot_var")
    metric = p2.selectbox("지표 (Metric)", options=list(StatisticsAnalyzer.METRICS), key="stats_plot_metric")
    viz_type = p3.selectbox("표시 방식", options=["Bar", "Mean ± Std", "Min–Max range"], key="stats_plot_viz")

    sub = res_df[res_df["Variable"] == plot_var]
    unit = str(sub.iloc[0]["Unit"]) if not sub.empty else ""
    fig = go.Figure()
    if viz_type == "Mean ± Std":
        fig.add_trace(
            go.Scatter(
                x=sub["Dataset"],
                y=sub["Mean"],
                error_y={"type": "data", "array": sub["Std"], "visible": True},
                mode="markers+lines",
                marker={"size": 10, "color": "#1B4F72"},
                name="Mean ± Std",
            )
        )
        y_label = f"Mean ± Std ({unit})" if unit else "Mean ± Std"
    elif viz_type == "Min–Max range":
        fig.add_trace(go.Bar(x=sub["Dataset"], y=sub["Max"] - sub["Min"], base=sub["Min"], marker_color="#5499C7", name="Min–Max"))
        fig.add_trace(go.Scatter(x=sub["Dataset"], y=sub["Mean"], mode="markers", marker={"color": "#0F2942", "size": 10}, name="Mean"))
        y_label = f"{plot_var} ({unit})" if unit else plot_var
    else:
        fig.add_trace(go.Bar(x=sub["Dataset"], y=sub[metric], marker_color="#1B4F72", name=metric))
        y_label = f"{metric} ({unit})" if unit else metric

    fig.update_layout(
        title=f"{plot_var} - {viz_type if viz_type != 'Bar' else metric}",
        xaxis_title="Dataset",
        yaxis_title=y_label,
        template="plotly_white",
        height=400,
    )
    st.plotly_chart(
        fig,
        use_container_width=True,
        config={"toImageButtonOptions": {"format": "png", "filename": "tk2_statistics", "scale": 2}},
    )

    # 저장 및 다운로드
    st.markdown("#### 데이터베이스 저장 및 내보내기")
    sc1, sc2 = st.columns([2, 1])
    title_in = sc1.text_input("저장할 분석 제목", value=f"Statistics ({', '.join(state['vars'][:3])})", key="stats_save_title")
    notes_in = sc2.text_input("메모 (선택)", key="stats_save_notes")

    b1, b2, b3, b4 = st.columns(4)
    with b1:
        if st.button("TiDB에 결과 저장", type="primary", key="stats_db_save"):
            saved_ids = []
            for ds_name, group in res_df.groupby("Dataset"):
                did = state["ds_id_by_name"].get(str(ds_name))
                if not did:
                    continue
                rid = save_analysis_to_db(
                    engine,
                    dataset_id=int(did),
                    analysis_type="Statistics",
                    analysis_title=f"{title_in} | {ds_name}",
                    start_time_s=float(group["Start (sec)"].min()),
                    end_time_s=float(group["End (sec)"].max()),
                    settings={
                        "variables": state["vars"],
                        "full_range_each": state["full_each"],
                        "start": state["start"],
                        "end": state["end"],
                    },
                    summary={"rows": int(len(group)), "variables": state["vars"]},
                    tables={"Statistics": group.reset_index(drop=True)},
                    notes=notes_in,
                )
                saved_ids.append(rid)
            st.success(f"TiDB에 저장 완료 (result_id: {', '.join(map(str, saved_ids))})")

    with b2:
        xlsx_bytes = analysis_record_to_excel_bytes(
            analysis_type="Statistics",
            title=title_in,
            dataset_name=", ".join(res_df["Dataset"].unique().tolist()),
            range_text="Full" if state["full_each"] else f"{state['start']}~{state['end']} s",
            settings={"variables": state["vars"], "full_range_each": state["full_each"]},
            tables={"Statistics": res_df},
            notes=notes_in,
        )
        st.download_button(
            "Excel (.xlsx) 다운로드",
            data=xlsx_bytes,
            file_name="tk2_statistics_result.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    with b3:
        st.download_button(
            "CSV 다운로드",
            data=dataframe_to_csv_bytes(res_df),
            file_name="tk2_statistics_result.csv",
            mime="text/csv",
        )
    with b4:
        png_bytes, png_msg = plotly_fig_to_png_bytes(fig)
        if png_bytes:
            st.download_button("PNG 다운로드", data=png_bytes, file_name="tk2_statistics.png", mime="image/png")
        else:
            st.caption(png_msg or "")
