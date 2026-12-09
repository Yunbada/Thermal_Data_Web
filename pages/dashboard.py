from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy.engine import Engine

from database.repositories import DashboardRepository
from pages.ui_shared import render_db_setup_guide, render_page_header


def render(engine: Engine | None) -> None:
    render_page_header(
        "Dashboard",
        "TiDB Cloud에 저장된 TK2 열수력 실험 데이터 및 분석 현황을 실시간 SQL 집계로 표시합니다.",
        engine,
    )
    if engine is None:
        render_db_setup_guide()
        return

    repo = DashboardRepository(engine)
    counts = repo.get_summary_counts()

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("등록된 실험", f"{counts['experiment_count']:,}건")
    k2.metric("등록된 Dataset", f"{counts['dataset_count']:,}건")
    k3.metric("측정 채널", f"{counts['channel_count']:,}개")
    k4.metric("전체 측정 데이터", f"{counts['measurement_count']:,}건")
    k5.metric("저장된 분석 결과", f"{counts['analysis_count']:,}건")

    if counts["experiment_count"] == 0:
        st.info("데이터가 아직 없습니다. 좌측 사이드바의 'Synthetic Demo 데이터 적재' 또는 Experiment/Dataset Manager를 이용하세요.")
        return

    recent_exp = repo.get_recent_experiments(limit=8)
    recent_ana = repo.get_recent_analyses(limit=8)
    dist_df = repo.get_experiment_distributions()

    if not recent_exp.empty and recent_exp["experiment_name"].astype(str).str.contains("Synthetic", case=False).any():
        st.info("현재 데이터베이스에는 과제 검증 및 데모용 **[Synthetic Demo]** 합성 데이터가 포함되어 있습니다. 실제 연구실 미공개 데이터와 구분됩니다.")

    c_left, c_right = st.columns(2)
    with c_left:
        st.subheader("최근 등록된 실험")
        if recent_exp.empty:
            st.caption("등록된 실험이 없습니다.")
        else:
            st.dataframe(recent_exp, use_container_width=True, hide_index=True)

    with c_right:
        st.subheader("최근 실행한 분석")
        if recent_ana.empty:
            st.caption("저장된 분석 결과가 없습니다.")
        else:
            st.dataframe(recent_ana, use_container_width=True, hide_index=True)

    if not dist_df.empty:
        st.markdown("---")
        g1, g2 = st.columns(2)
        with g1:
            power_df = dist_df.dropna(subset=["heating_power_kw"]).copy()
            if not power_df.empty:
                fig_p = px.bar(
                    power_df,
                    x="experiment_name",
                    y="heating_power_kw",
                    color="dataset_count",
                    title="실험별 설정 열출력 분포 (Heating Power)",
                    labels={
                        "experiment_name": "실험명",
                        "heating_power_kw": "열출력 (kW)",
                        "dataset_count": "Dataset 수",
                    },
                    color_continuous_scale="Blues",
                )
                fig_p.update_layout(template="plotly_white", height=380, xaxis_tickangle=-25)
                st.plotly_chart(fig_p, use_container_width=True)
            else:
                st.caption("열출력 설정값이 있는 실험이 없습니다.")

        with g2:
            pm_df = dist_df.dropna(subset=["system_pressure_kpa_abs", "mass_flux"]).copy()
            if not pm_df.empty:
                pm_df["power_label"] = pm_df["heating_power_kw"].fillna(0.0)
                fig_pm = px.scatter(
                    pm_df,
                    x="system_pressure_kpa_abs",
                    y="mass_flux",
                    size=pm_df["dataset_count"].clip(lower=1) * 12,
                    color="heating_power_kw",
                    hover_name="experiment_name",
                    hover_data=["inlet_subcooling_c", "dataset_count", "analysis_count"],
                    title="실험별 압력 및 질량유속 운전 조건 분포",
                    labels={
                        "system_pressure_kpa_abs": "시스템 절대압력 (kPa)",
                        "mass_flux": "질량유속 (kg/(m²·s))",
                        "heating_power_kw": "열출력 (kW)",
                    },
                    color_continuous_scale="Viridis",
                )
                fig_pm.update_layout(template="plotly_white", height=380)
                st.plotly_chart(fig_pm, use_container_width=True)
            else:
                st.caption("압력 및 질량유속 설정값이 있는 실험이 없습니다.")

        st.subheader("실험 조건별 데이터 및 분석 현황")
        st.dataframe(
            dist_df[
                [
                    "experiment_id",
                    "experiment_name",
                    "experiment_date",
                    "heating_power_kw",
                    "system_pressure_kpa_abs",
                    "mass_flux",
                    "inlet_subcooling_c",
                    "preheater_status",
                    "dataset_count",
                    "analysis_count",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )
