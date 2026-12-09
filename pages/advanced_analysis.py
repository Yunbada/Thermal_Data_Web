from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy.engine import Engine

from core.band_tracking import BandTrackingSettings
from core.dataset import TIME_COLUMN
from core.fft_engine import FFTSettings
from core.frequency_condition import FrequencyConditionSettings
from core.modulation_analysis import ModulationSettings
from core.phase_engine import PhaseSettings
from core.plot_style import distinct_dataset_color
from pages.ui_shared import (
    load_cached_core_dataset,
    render_db_setup_guide,
    render_page_header,
    select_dataset_widget,
)
from services.analysis_service import (
    run_band_tracking,
    run_batch_fft,
    run_frequency_condition,
    run_modulation,
    run_phase,
    run_spatial_phase,
    save_analysis_to_db,
)
from services.export_service import analysis_record_to_excel_bytes


def _common_numeric_columns(datasets) -> list[str]:
    common = set(datasets[0].available_columns())
    for ds in datasets[1:]:
        common &= set(ds.available_columns())
    return [c for c in datasets[0].available_columns() if c in common and c != TIME_COLUMN]


def _render_batch_fft(engine: Engine) -> None:
    st.subheader("Batch FFT (다중 Dataset · 공통 변수 일괄 FFT)")
    selected = select_dataset_widget(engine, key_prefix="adv_bfft", multi=True, label="Dataset 선택 (1개 이상)")
    if not selected:
        return
    datasets = []
    ds_id_by_name = {}
    for idx, (did, _) in enumerate(selected):
        ds, _ = load_cached_core_dataset(engine, did, style_index=idx)
        datasets.append(ds)
        ds_id_by_name[ds.name] = did

    common_cols = _common_numeric_columns(datasets)
    if not common_cols:
        st.warning("공통 변수가 없습니다.")
        return

    c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
    sel_vars = c1.multiselect("공통 변수", options=common_cols, default=common_cols[:1], key="bfft_vars")
    min_p = c2.number_input("Min period (s)", min_value=1e-3, value=0.2, key="bfft_minp")
    max_p = c3.number_input("Max period (s)", min_value=1e-2, value=100.0, key="bfft_maxp")
    win = c4.selectbox("Window", options=["hann", "hamming", "blackman", "boxcar"], key="bfft_win")

    use_full = st.checkbox("각 Dataset 전체 범위 사용", value=True, key="bfft_full")
    s_t, e_t = None, None
    if not use_full:
        r1, r2 = st.columns(2)
        s_t = r1.number_input("공통 Start (s)", value=0.0, key="bfft_s")
        e_t = r2.number_input("공통 End (s)", value=40.0, key="bfft_e")

    if st.button("Batch FFT 실행", type="primary", disabled=not sel_vars, key="bfft_run"):
        try:
            settings = FFTSettings(min_period_sec=float(min_p), max_period_sec=float(max_p), window_name=win)
            res = run_batch_fft(datasets, sel_vars, settings, use_full_range=use_full, start_sec=s_t, end_sec=e_t)
            st.session_state["adv_bfft_res"] = (res, ds_id_by_name, settings)
        except Exception as exc:
            st.error(f"Batch FFT 오류: {exc}")

    saved = st.session_state.get("adv_bfft_res")
    if saved:
        res, id_map, settings = saved
        ok_df = res.table[res.table["Status"] == "OK"]
        if not ok_df.empty:
            rank1 = ok_df[ok_df["Peak #"] == 1]
            fig = px.bar(
                rank1,
                x="Dataset",
                y="Frequency (Hz)",
                color="Variable",
                barmode="group",
                hover_data=["Period (sec)", "Amplitude"],
                title="Batch FFT 지배 주파수 (#1 Peak) 비교",
            )
            fig.update_layout(template="plotly_white", height=380)
            st.plotly_chart(fig, use_container_width=True)
        st.dataframe(res.table, use_container_width=True, hide_index=True)

        b1, b2 = st.columns(2)
        with b1:
            if st.button("Batch FFT 결과 TiDB 저장 (Dataset별)", key="bfft_save"):
                ids = []
                for ds_name, grp in res.table.groupby("Dataset"):
                    did = id_map.get(str(ds_name))
                    if did:
                        rid = save_analysis_to_db(
                            engine,
                            dataset_id=int(did),
                            analysis_type="Batch FFT",
                            analysis_title=f"Batch FFT | {ds_name}",
                            start_time_s=float(grp["Start (sec)"].min()) if grp["Start (sec)"].notna().any() else None,
                            end_time_s=float(grp["End (sec)"].max()) if grp["End (sec)"].notna().any() else None,
                            settings=settings.__dict__,
                            summary={"rows": len(grp)},
                            tables={"Peaks": grp.reset_index(drop=True)},
                        )
                        ids.append(rid)
                st.success(f"저장 완료 (result_id: {', '.join(map(str, ids))})")
        with b2:
            st.download_button(
                "Batch FFT Excel 다운로드",
                data=analysis_record_to_excel_bytes(
                    analysis_type="Batch FFT",
                    title="Batch FFT",
                    dataset_name=", ".join(id_map.keys()),
                    range_text="Full" if use_full else f"{s_t}~{e_t} s",
                    settings=settings.__dict__,
                    tables={"Peaks": res.table},
                ),
                file_name="tk2_batch_fft.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )


def _render_phase(engine: Engine) -> None:
    st.subheader("Phase / Delay (기준 신호 대비 상대 위상 및 시간 지연)")
    selected = select_dataset_widget(engine, key_prefix="adv_phase", multi=False, label="Dataset 선택")
    if not selected:
        return
    did, _ = selected[0]
    ds, _ = load_cached_core_dataset(engine, did)
    cols = [c for c in ds.available_columns() if c != TIME_COLUMN]
    if len(cols) < 2:
        st.warning("위상 비교를 위해 최소 2개의 채널이 필요합니다.")
        return

    c1, c2, c3 = st.columns([1, 2, 1])
    ref_col = c1.selectbox("Reference 신호", options=cols, index=0, key="ph_ref")
    comp_candidates = [c for c in cols if c != ref_col]
    comp_cols = c2.multiselect("비교 신호 (Compare)", options=comp_candidates, default=comp_candidates[:3], key="ph_comp")
    freq_src = c3.selectbox("주파수 기준", options=["dominant", "peak_rank", "manual"], key="ph_src")

    p1, p2, p3, p4 = st.columns(4)
    manual_f = p1.number_input("Manual frequency (Hz)", min_value=1e-4, value=1.0, disabled=(freq_src != "manual"), key="ph_manf")
    peak_rank = int(p2.number_input("Reference Peak #", min_value=1, value=1, disabled=(freq_src != "peak_rank"), key="ph_rank"))
    detrend_t = p3.selectbox("Detrend", options=["linear", "constant"], key="ph_detrend")
    win_n = p4.selectbox("Window", options=["hann", "hamming", "blackman", "boxcar"], key="ph_win")

    if st.button("Phase / Delay 실행", type="primary", disabled=not comp_cols, key="ph_run"):
        try:
            settings = PhaseSettings(
                frequency_source=freq_src,
                reference_peak_rank=peak_rank,
                manual_frequency_hz=float(manual_f),
                detrend_type=detrend_t,
                window_name=win_n,
            )
            res = run_phase(ds, ref_col, comp_cols, settings)
            st.session_state["adv_phase_res"] = (did, res, settings)
        except Exception as exc:
            st.error(f"Phase 분석 오류: {exc}")

    saved = st.session_state.get("adv_phase_res")
    if saved and saved[0] == did:
        _, res, settings = saved
        st.info(f"{res.frequency_source_text} | Period: {res.target_period_sec:.4f} s | dt: {res.sample_interval:.4f} s")

        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                x=res.table["Compared"],
                y=res.table["Relative Phase (deg)"],
                marker_color="#1B4F72",
                text=[f"{v:.1f}°" for v in res.table["Relative Phase (deg)"]],
                textposition="auto",
            )
        )
        fig.update_yaxes(range=[-195, 195], title_text="Relative Phase (deg)")
        fig.update_layout(title="상대 위상 (Relative Phase, -180° ~ +180°)", template="plotly_white", height=360)
        st.plotly_chart(fig, use_container_width=True)

        st.dataframe(res.table, use_container_width=True, hide_index=True)
        if st.button("Phase 결과 TiDB 저장", key="ph_save"):
            rid = save_analysis_to_db(
                engine,
                dataset_id=did,
                analysis_type="Phase / Delay",
                analysis_title=f"Phase | {ds.name} | Ref={ref_col}",
                start_time_s=res.start,
                end_time_s=res.end,
                settings={
                    **settings.__dict__,
                    "reference_column": ref_col,
                    "compare_columns": comp_cols,
                },
                summary={"target_frequency_hz": res.target_frequency_hz},
                tables={"Phase": res.table},
            )
            st.success(f"Phase 결과 저장 완료 (result_id={rid})")


def _render_spatial_phase(engine: Engine) -> None:
    st.subheader("Spatial Phase (물리 센서 순서 기반 공간 위상 프로파일)")
    selected = select_dataset_widget(engine, key_prefix="adv_sph", multi=False, label="Dataset 선택")
    if not selected:
        return
    did, _ = selected[0]
    ds, _ = load_cached_core_dataset(engine, did)
    cols = [c for c in ds.available_columns() if c != TIME_COLUMN]
    default_spatial = [c for c in ["TK2 Water T 1", "TK2 Water T 2", "TK2 Water T 3", "TK2 Water T 4", "TK2 Water T 5"] if c in cols]
    if len(default_spatial) < 2:
        default_spatial = cols[:4]

    c1, c2, c3 = st.columns([2, 1, 1])
    spatial_cols = c1.multiselect("물리 센서 순서대로 변수 선택 (2개 이상)", options=cols, default=default_spatial, key="sph_cols")
    ref_col = c2.selectbox("Reference 신호", options=spatial_cols or cols, index=0, key="sph_ref")
    coh_thr = c3.slider("Coherence 신뢰 임계값", 0.0, 1.0, 0.70, 0.05, key="sph_coh")

    if st.button("Spatial Phase 실행", type="primary", disabled=len(spatial_cols) < 2, key="sph_run"):
        try:
            settings = PhaseSettings(frequency_source="dominant")
            res = run_spatial_phase(ds, ref_col, spatial_cols, settings, coherence_threshold=float(coh_thr))
            st.session_state["adv_sph_res"] = (did, res, settings)
        except Exception as exc:
            st.error(f"Spatial Phase 오류: {exc}")

    saved = st.session_state.get("adv_sph_res")
    if saved and saved[0] == did:
        _, res, settings = saved
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=res.spatial_table["Signal"],
                y=res.spatial_table["Relative Phase Unwrapped (deg)"],
                mode="lines+markers",
                name="Unwrapped Phase (deg)",
                line={"color": "#1B4F72", "width": 2.5},
                marker={"size": 10},
            )
        )
        fig.update_layout(
            title=f"Spatial Unwrapped Phase ({res.target_frequency_hz:.4f} Hz)",
            xaxis_title="Sensor Order",
            yaxis_title="Unwrapped Phase (deg)",
            template="plotly_white",
            height=360,
        )
        st.plotly_chart(fig, use_container_width=True)
        st.dataframe(res.spatial_table, use_container_width=True, hide_index=True)

        if st.button("Spatial Phase 결과 TiDB 저장", key="sph_save"):
            rid = save_analysis_to_db(
                engine,
                dataset_id=did,
                analysis_type="Spatial Phase",
                analysis_title=f"Spatial Phase | {ds.name}",
                start_time_s=res.start,
                end_time_s=res.end,
                settings={
                    **settings.__dict__,
                    "reference_column": ref_col,
                    "spatial_columns": spatial_cols,
                    "coherence_threshold": float(coh_thr),
                },
                summary={"target_frequency_hz": res.target_frequency_hz},
                tables={"SpatialPhase": res.spatial_table, "CycleOrder": res.cycle_order_table},
            )
            st.success(f"Spatial Phase 저장 완료 (result_id={rid})")


def _render_band_tracking(engine: Engine) -> None:
    st.subheader("Band Tracking (이동창 고정 주파수 대역 추적 · 진단 전용)")
    selected = select_dataset_widget(engine, key_prefix="adv_bt", multi=False, label="Dataset 선택")
    if not selected:
        return
    did, _ = selected[0]
    ds, _ = load_cached_core_dataset(engine, did)
    cols = [c for c in ds.available_columns() if c != TIME_COLUMN]
    t_min, t_max = ds.time_range()

    c1, c2 = st.columns([2, 1])
    sel_vars = c1.multiselect("추적 변수", options=cols, default=cols[:2], key="bt_vars")
    ref_opt = ["(없음)"] + cols
    ref_choice = c2.selectbox("Reference 신호 (선택)", options=ref_opt, index=1 if cols else 0, key="bt_ref")
    ref_col = None if ref_choice == "(없음)" else ref_choice

    p1, p2, p3, p4 = st.columns(4)
    b_low = p1.number_input("Band Low (Hz)", min_value=0.01, value=2.0, key="bt_low")
    b_high = p2.number_input("Band High (Hz)", min_value=0.02, value=3.5, key="bt_high")
    win_s = p3.number_input("Window (sec)", min_value=1.0, value=min(20.0, max(2.0, (t_max - t_min) / 2.0)), key="bt_win")
    step_s = p4.number_input("Step (sec)", min_value=0.2, value=2.0, key="bt_step")

    if st.button("Band Tracking 실행", type="primary", disabled=not sel_vars, key="bt_run"):
        try:
            settings = BandTrackingSettings(
                band_low_hz=float(b_low),
                band_high_hz=float(b_high),
                window_length_sec=float(win_s),
                step_sec=float(step_s),
            )
            res = run_band_tracking(ds, sel_vars, settings, reference_column=ref_col)
            st.session_state["adv_bt_res"] = (did, res, settings)
        except Exception as exc:
            st.error(f"Band Tracking 오류: {exc}")

    saved = st.session_state.get("adv_bt_res")
    if saved and saved[0] == did:
        _, res, settings = saved
        ok_df = res.table[res.table["Status"] == "OK"]
        metric_col = st.selectbox(
            "시각화 지표",
            options=["Band RMS", "Band FFT Amplitude", "Band Peak Frequency (Hz)", "Band Power Ratio", "Coherence", "Relative Phase (deg)"],
            key="bt_metric",
        )
        if not ok_df.empty:
            fig = go.Figure()
            for idx, (vname, grp) in enumerate(ok_df.groupby("Variable")):
                fig.add_trace(
                    go.Scatter(
                        x=grp["Center (s)"],
                        y=grp[metric_col],
                        mode="lines+markers",
                        name=str(vname),
                        line={"color": distinct_dataset_color(idx)},
                    )
                )
            fig.update_layout(title=f"Band Tracking - {metric_col}", xaxis_title="Center (s)", yaxis_title=metric_col, template="plotly_white", height=380)
            st.plotly_chart(fig, use_container_width=True)
        st.dataframe(res.table, use_container_width=True, hide_index=True)

        if st.button("Band Tracking 결과 TiDB 저장", key="bt_save"):
            rid = save_analysis_to_db(
                engine,
                dataset_id=did,
                analysis_type="Band Tracking",
                analysis_title=f"Band Tracking ({b_low}~{b_high} Hz) | {ds.name}",
                start_time_s=res.start,
                end_time_s=res.end,
                settings={**settings.__dict__, "variables": sel_vars, "reference_column": ref_col},
                summary={"rows": len(res.table)},
                tables={"BandTracking": res.table},
            )
            st.success(f"Band Tracking 저장 완료 (result_id={rid})")


def _render_frequency_condition(engine: Engine) -> None:
    st.subheader("Frequency–Condition Map (운전조건 구간별 스펙트럼 매핑)")
    selected = select_dataset_widget(engine, key_prefix="adv_fc", multi=True, label="Dataset 선택 (1개 이상)")
    if not selected:
        return
    datasets = []
    ds_ids = []
    for idx, (did, _) in enumerate(selected):
        ds, _ = load_cached_core_dataset(engine, did, style_index=idx)
        datasets.append(ds)
        ds_ids.append(did)

    common_cols = _common_numeric_columns(datasets)
    if len(common_cols) < 2:
        st.warning("Condition X/Y 및 Signal 선택을 위해 최소 2개의 공통 변수가 필요합니다.")
        return

    c1, c2, c3 = st.columns([2, 1, 1])
    sig_vars = c1.multiselect("Signal 변수", options=common_cols, default=common_cols[:1], key="fc_sig")
    cond_x = c2.selectbox("Condition X", options=common_cols, index=common_cols.index("T_sub") if "T_sub" in common_cols else 0, key="fc_x")
    cond_y = c3.selectbox("Condition Y", options=common_cols, index=common_cols.index("TK2 Inlet P") if "TK2 Inlet P" in common_cols else 0, key="fc_y")

    p1, p2, p3, p4 = st.columns(4)
    f_low = p1.number_input("Freq Low (Hz)", min_value=0.01, value=0.2, key="fc_flow")
    f_high = p2.number_input("Freq High (Hz)", min_value=0.1, value=4.8, key="fc_fhigh")
    win_s = p3.number_input("Window (s)", min_value=2.0, value=15.0, key="fc_win")
    step_s = p4.number_input("Step (s)", min_value=0.5, value=2.0, key="fc_step")

    b1, b2, b3 = st.columns(3)
    x_bin = b1.number_input("Condition X bin width", min_value=0.01, value=2.0, key="fc_xb")
    y_bin = b2.number_input("Condition Y bin width", min_value=0.01, value=5.0, key="fc_yb")
    sel_f = b3.number_input("2-D Target Frequency (Hz)", min_value=0.01, value=3.07, key="fc_self")

    if st.button("Frequency–Condition 실행", type="primary", disabled=not sig_vars, key="fc_run"):
        try:
            settings = FrequencyConditionSettings(
                frequency_low_hz=float(f_low),
                frequency_high_hz=float(f_high),
                window_length_sec=float(win_s),
                step_sec=float(step_s),
                condition_x_bin_width=float(x_bin),
                condition_y_bin_width=float(y_bin),
                selected_frequency_hz=float(sel_f),
            )
            res = run_frequency_condition(datasets, sig_vars, condition_x=cond_x, condition_y=cond_y, settings=settings)
            st.session_state["adv_fc_res"] = (ds_ids[0], res, settings)
        except Exception as exc:
            st.error(f"Frequency–Condition 오류: {exc}")

    saved = st.session_state.get("adv_fc_res")
    if saved:
        primary_did, res, settings = saved
        cf_df = res.condition_frequency_table
        if not cf_df.empty:
            sig_pick = st.selectbox("표시 Signal", options=res.signal_variables, key="fc_disp_sig")
            sub = cf_df[cf_df["Signal"] == sig_pick]
            piv = sub.pivot(index="Frequency (Hz)", columns="Condition X Bin Center", values="Mean FFT Amplitude")
            fig = px.imshow(
                piv,
                aspect="auto",
                origin="lower",
                color_continuous_scale="Viridis",
                title=f"Condition X ({res.condition_x}) × Frequency Heatmap - {sig_pick}",
            )
            fig.update_layout(template="plotly_white", height=420)
            st.plotly_chart(fig, use_container_width=True)

        t1, t2, t3 = st.tabs(["Condition-Frequency", "Condition 2D", "Window Metrics"])
        t1.dataframe(res.condition_frequency_table, use_container_width=True, hide_index=True)
        t2.dataframe(res.condition_2d_table, use_container_width=True, hide_index=True)
        t3.dataframe(res.window_table.head(500), use_container_width=True, hide_index=True)

        if st.button("Frequency–Condition 결과 TiDB 저장", key="fc_save"):
            rid = save_analysis_to_db(
                engine,
                dataset_id=primary_did,
                analysis_type="Frequency-Condition",
                analysis_title=f"Freq-Cond ({res.condition_x}×{res.condition_y})",
                start_time_s=None,
                end_time_s=None,
                settings={**settings.__dict__, "datasets": res.dataset_names, "signal_variables": res.signal_variables},
                summary={"windows": len(res.window_table), "cf_rows": len(res.condition_frequency_table)},
                tables={
                    "ConditionFrequency": res.condition_frequency_table,
                    "Condition2D": res.condition_2d_table,
                },
            )
            st.success(f"Frequency–Condition 저장 완료 (result_id={rid})")


def _render_modulation(engine: Engine) -> None:
    st.subheader("Modulation / Envelope (반송파 포락선 및 장주기 변조 진단)")
    st.caption("진단 전용 분석입니다. 포락선 변조와 저주파 성분의 동시 연관성을 확인하며 물리적 인과관계를 자동 확정하지 않습니다.")
    selected = select_dataset_widget(engine, key_prefix="adv_mod", multi=False, label="Dataset 선택")
    if not selected:
        return
    did, _ = selected[0]
    ds, _ = load_cached_core_dataset(engine, did)
    cols = [c for c in ds.available_columns() if c != TIME_COLUMN]

    c1, c2 = st.columns([2, 1])
    sel_vars = c1.multiselect("Carrier 변수", options=cols, default=cols[:1], key="mod_vars")
    ref_choice = c2.selectbox("장주기 Reference (선택)", options=["(없음)"] + cols, key="mod_ref")
    ref_col = None if ref_choice == "(없음)" else ref_choice

    p1, p2, p3, p4 = st.columns(4)
    c_low = p1.number_input("Carrier Low (Hz)", min_value=0.05, value=2.3, key="mod_clow")
    c_high = p2.number_input("Carrier High (Hz)", min_value=0.1, value=2.7, key="mod_chigh")
    lp_min = p3.number_input("Long-period Min (s)", min_value=1.0, value=10.0, key="mod_lpmin")
    lp_max = p4.number_input("Long-period Max (s)", min_value=2.0, value=200.0, key="mod_lpmax")

    if st.button("Modulation / Envelope 실행", type="primary", disabled=not sel_vars, key="mod_run"):
        try:
            settings = ModulationSettings(
                carrier_low_hz=float(c_low),
                carrier_high_hz=float(c_high),
                long_period_min_sec=float(lp_min),
                long_period_max_sec=float(lp_max),
            )
            res = run_modulation(ds, sel_vars, settings, reference_column=ref_col)
            st.session_state["adv_mod_res"] = (did, res, settings)
        except Exception as exc:
            st.error(f"Modulation 분석 오류: {exc}")

    saved = st.session_state.get("adv_mod_res")
    if saved and saved[0] == did:
        _, res, settings = saved
        st.dataframe(res.summary_table, use_container_width=True, hide_index=True)

        disp_var = st.selectbox("그래프 표시 변수", options=list(res.series.keys()), key="mod_disp_var")
        s_obj = res.series[disp_var]
        view_opt = st.radio("그래프 보기", options=["Carrier Band + Envelope", "Envelope FFT vs Period"], horizontal=True, key="mod_view")
        fig = go.Figure()
        if view_opt == "Carrier Band + Envelope":
            fig.add_trace(go.Scatter(x=s_obj.time, y=s_obj.carrier_signal, mode="lines", name="Carrier Band", line={"color": "#85C1E9", "width": 1}))
            fig.add_trace(go.Scatter(x=s_obj.time, y=s_obj.envelope, mode="lines", name="Hilbert Envelope", line={"color": "#1B4F72", "width": 2.2}))
            fig.update_layout(xaxis_title="Time (s)", yaxis_title=s_obj.unit or "Value", template="plotly_white", height=380)
        else:
            fig.add_trace(go.Scatter(x=s_obj.envelope_period, y=s_obj.envelope_fft_amplitude, mode="lines+markers", name="Envelope FFT", line={"color": "#1B4F72"}))
            fig.update_layout(xaxis_title="Modulation Period (s)", yaxis_title="Envelope FFT Amplitude", template="plotly_white", height=380)
        st.plotly_chart(fig, use_container_width=True)

        if st.button("Modulation 결과 TiDB 저장", key="mod_save"):
            rid = save_analysis_to_db(
                engine,
                dataset_id=did,
                analysis_type="Modulation / Envelope",
                analysis_title=f"Modulation ({c_low}~{c_high} Hz) | {ds.name}",
                start_time_s=res.start,
                end_time_s=res.end,
                settings={**settings.__dict__, "variables": sel_vars, "reference_column": ref_col},
                summary={"variables": sel_vars},
                tables={"Summary": res.summary_table, "EnvelopeSpectrum": res.spectrum_table},
            )
            st.success(f"Modulation 결과 저장 완료 (result_id={rid})")


def render(engine: Engine | None) -> None:
    render_page_header(
        "Advanced Analysis",
        "Batch FFT, Phase / Delay, Spatial Phase, Band Tracking, Frequency–Condition 및 Modulation 분석을 수행합니다.",
        engine,
    )
    if engine is None:
        render_db_setup_guide()
        return

    tabs = st.tabs(
        [
            "Batch FFT",
            "Phase / Delay",
            "Spatial Phase",
            "Band Tracking",
            "Frequency–Condition",
            "Modulation / Envelope",
        ]
    )
    with tabs[0]:
        _render_batch_fft(engine)
    with tabs[1]:
        _render_phase(engine)
    with tabs[2]:
        _render_spatial_phase(engine)
    with tabs[3]:
        _render_band_tracking(engine)
    with tabs[4]:
        _render_frequency_condition(engine)
    with tabs[5]:
        _render_modulation(engine)
