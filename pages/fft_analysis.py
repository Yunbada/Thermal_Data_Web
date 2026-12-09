from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy.engine import Engine

from core.dataset import TIME_COLUMN
from core.fft_engine import FFTAnalyzer, FFTSettings
from core.plot_style import distinct_dataset_color
from pages.ui_shared import (
    load_cached_core_dataset,
    render_db_setup_guide,
    render_page_header,
    select_dataset_widget,
)
from services.analysis_service import run_fft, run_moving_fft, save_analysis_to_db
from services.export_service import analysis_record_to_excel_bytes, plotly_fig_to_png_bytes


def render(engine: Engine | None) -> None:
    render_page_header(
        "FFT / Moving FFT",
        "기존 FFTAnalyzer 엔진을 사용하여 주파수/주기 스펙트럼, 지배 주파수 및 이동창(Moving FFT)을 분석합니다.",
        engine,
    )
    if engine is None:
        render_db_setup_guide()
        return

    selected = select_dataset_widget(engine, key_prefix="fft", multi=False, label="분석할 Dataset 선택")
    if not selected:
        return
    did, _ = selected[0]
    ds, _ = load_cached_core_dataset(engine, did)

    var_options = [c for c in ds.available_columns() if c != TIME_COLUMN]
    if not var_options:
        st.warning("분석 가능한 변수가 없습니다.")
        return

    t_min, t_max = ds.time_range()
    pushed = st.session_state.get("viewer_pushed_range")

    with st.expander("FFT · Moving FFT 분석 설정", expanded=True):
        c1, c2 = st.columns([2, 1])
        default_vars = [c for c in ["TK2 Inlet P"] if c in var_options] or var_options[:1]
        selected_vars = c1.multiselect("분석 변수 선택", options=var_options, default=default_vars, key="fft_vars")

        range_choices = ["전체 범위", "사용자 범위 지정"]
        if pushed:
            range_choices.append(f"Viewer 범위 ({pushed[0]:.3f} ~ {pushed[1]:.3f} s)")
        r_mode = c2.radio("시간 범위", options=range_choices, key="fft_range_mode")

        start_s: float | None = None
        end_s: float | None = None
        if r_mode == "사용자 범위 지정":
            rc1, rc2 = st.columns(2)
            start_s = rc1.number_input("Start (sec)", value=float(t_min), key="fft_start")
            end_s = rc2.number_input("End (sec)", value=float(t_max), key="fft_end")
        elif pushed and r_mode.startswith("Viewer"):
            start_s, end_s = float(pushed[0]), float(pushed[1])

        s1, s2, s3, s4 = st.columns(4)
        axis_mode = s1.radio("스펙트럼 X축", options=["Frequency (Hz)", "Period (sec)"], key="fft_axis_mode")
        if axis_mode == "Frequency (Hz)":
            min_freq = s2.number_input("Min frequency (Hz)", min_value=1e-5, value=0.01, format="%.4f", key="fft_min_f")
            max_freq = s3.number_input("Max frequency (Hz)", min_value=1e-4, value=5.0, format="%.4f", key="fft_max_f")
            min_period = 1.0 / max_freq if max_freq > 0 else 0.2
            max_period = 1.0 / min_freq if min_freq > 0 else 200.0
        else:
            min_period = s2.number_input("Min period (sec)", min_value=1e-4, value=0.2, format="%.4f", key="fft_min_p")
            max_period = s3.number_input("Max period (sec)", min_value=1e-3, value=200.0, format="%.4f", key="fft_max_p")
        top_peaks = int(s4.number_input("표시할 Peak 수", min_value=1, max_value=20, value=5, step=1, key="fft_top_peaks"))

        a1, a2, a3, a4, a5 = st.columns(5)
        detrend_type = a1.selectbox("Detrend", options=["linear", "constant"], key="fft_detrend")
        window_name = a2.selectbox("Window", options=["hann", "hamming", "blackman", "boxcar"], key="fft_window")
        std_fft = a3.checkbox("FFT 전 Z-score 표준화", value=False, key="fft_zscore")
        prominence_pct = a4.number_input("Prominence (%)", min_value=0.0, max_value=100.0, value=3.0, step=0.5, key="fft_prom")
        peak_dist = int(a5.number_input("Peak distance (bins)", min_value=1, value=2, step=1, key="fft_dist"))

        m1, m2, m3 = st.columns(3)
        mov_win = m1.number_input("Moving FFT Window (sec)", min_value=0.5, value=min(20.0, max(2.0, (t_max - t_min) / 2.0)), key="fft_mov_win")
        mov_step = m2.number_input("Moving FFT Step (sec)", min_value=0.1, value=2.0, key="fft_mov_step")
        show_peak_markers = m3.checkbox("스펙트럼에 주요 Peak 표시", value=True, key="fft_show_peaks")

    b_fft, b_mov = st.columns(2)
    run_fft_clicked = b_fft.button("FFT 스펙트럼 실행", type="primary", disabled=not selected_vars, use_container_width=True)
    run_mov_clicked = b_mov.button("Moving FFT 실행", disabled=not selected_vars, use_container_width=True)

    try:
        settings = FFTSettings(
            min_period_sec=float(min_period),
            max_period_sec=float(max_period),
            detrend_type=detrend_type,
            window_name=window_name,
            standardize_before_fft=std_fft,
            peak_prominence_ratio=float(prominence_pct) / 100.0,
            minimum_peak_distance_bins=peak_dist,
            top_peak_count=top_peaks,
        )
        settings.validate()
    except ValueError as exc:
        st.error(f"설정 오류: {exc}")
        return

    if run_fft_clicked:
        try:
            with st.spinner("FFT 스펙트럼 계산 중..."):
                fft_results = run_fft(ds, selected_vars, settings, start=start_s, end=end_s)
            st.session_state["fft_last"] = {
                "dataset_id": did,
                "dataset_name": ds.name,
                "vars": selected_vars,
                "settings": settings,
                "start": start_s if start_s is not None else t_min,
                "end": end_s if end_s is not None else t_max,
                "results": fft_results,
            }
        except Exception as exc:
            st.error(f"FFT 실행 오류: {exc}")

    if run_mov_clicked:
        try:
            with st.spinner("Moving FFT 계산 중..."):
                mov_results = run_moving_fft(
                    ds,
                    selected_vars,
                    settings,
                    window_length_sec=float(mov_win),
                    step_sec=float(mov_step),
                    start=start_s,
                    end=end_s,
                )
            st.session_state["moving_fft_last"] = {
                "dataset_id": did,
                "dataset_name": ds.name,
                "vars": selected_vars,
                "settings": settings,
                "window_sec": float(mov_win),
                "step_sec": float(mov_step),
                "start": start_s if start_s is not None else t_min,
                "end": end_s if end_s is not None else t_max,
                "results": mov_results,
            }
        except Exception as exc:
            st.error(f"Moving FFT 실행 오류: {exc}")

    # ------------------------------------------------------------------
    # 일반 FFT 결과 표시
    # ------------------------------------------------------------------
    fft_state = st.session_state.get("fft_last")
    if fft_state and fft_state["dataset_id"] == did:
        st.markdown("### FFT 스펙트럼 분석 결과")
        fft_results = fft_state["results"]
        primary_var = fft_state["vars"][0]
        primary_res = fft_results[primary_var]

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("지배 주파수 (Dominant)", f"{primary_res.dominant_frequency:.4f} Hz" if primary_res.dominant_frequency else "-")
        k2.metric("지배 주기 (Period)", f"{primary_res.dominant_period:.3f} s" if primary_res.dominant_period else "-")
        k3.metric("샘플링 간격 dt / fs", f"{primary_res.sample_interval:.4f} s / {primary_res.sample_frequency:.2f} Hz")
        k4.metric("주파수 해상도 Δf", f"{primary_res.frequency_resolution:.5f} Hz")

        fig = go.Figure()
        for idx, (var_name, res) in enumerate(fft_results.items()):
            mask = res.band_mask
            color = distinct_dataset_color(idx)
            if axis_mode == "Frequency (Hz)":
                x_vals = res.frequency[mask]
                x_label = "Frequency (Hz)"
                peak_col = "Refined Frequency (Hz)"
            else:
                freqs = res.frequency[mask]
                x_vals = 1.0 / freqs
                x_label = "Period (s)"
                peak_col = "Refined Period (s)"
            y_vals = res.amplitude[mask]
            fig.add_trace(go.Scatter(x=x_vals, y=y_vals, mode="lines", name=var_name, line={"color": color, "width": 2}))
            if show_peak_markers and not res.peak_table.empty:
                fig.add_trace(
                    go.Scatter(
                        x=res.peak_table[peak_col],
                        y=res.peak_table["Amplitude"],
                        mode="markers+text",
                        text=[f"#{int(r)} ({x:.3g})" for r, x in zip(res.peak_table["순위"], res.peak_table[peak_col])],
                        textposition="top center",
                        marker={"color": color, "size": 9, "symbol": "diamond"},
                        name=f"{var_name} Peaks",
                    )
                )

        y_unit = "dimensionless (Z-score)" if fft_state["settings"].standardize_before_fft else (primary_res.unit or "Amplitude")
        fig.update_layout(
            title=f"FFT Spectrum - {fft_state['dataset_name']}",
            xaxis_title=x_label,
            yaxis_title=f"FFT Amplitude ({y_unit})",
            template="plotly_white",
            height=460,
        )
        st.plotly_chart(
            fig,
            use_container_width=True,
            config={"toImageButtonOptions": {"format": "png", "filename": "tk2_fft_spectrum", "scale": 2}},
        )

        peak_tables = []
        for var_name, res in fft_results.items():
            t = res.peak_table.copy()
            t.insert(0, "Variable", var_name)
            t["Unit"] = "dimensionless" if res.standardized_before_fft else res.unit
            peak_tables.append(t)
        combined_peaks = pd.concat(peak_tables, ignore_index=True) if peak_tables else pd.DataFrame()
        st.markdown("**검출된 주요 Peak 목록**")
        st.dataframe(combined_peaks, use_container_width=True, hide_index=True)

        extra_tables: dict[str, pd.DataFrame] = {"Peaks": combined_peaks}
        if len(fft_state["vars"]) >= 2:
            phase_tbl = FFTAnalyzer.calculate_phase_table(fft_state["vars"], fft_results)
            if not phase_tbl.empty:
                st.markdown("**지배 주파수 기준 상대 위상 / 지연 비교**")
                st.dataframe(phase_tbl, use_container_width=True, hide_index=True)
                extra_tables["PhaseSummary"] = phase_tbl

        sc1, sc2 = st.columns([2, 1])
        fft_title = sc1.text_input("FFT 저장 제목", value=f"FFT | {fft_state['dataset_name']} | {', '.join(fft_state['vars'][:2])}", key="fft_save_title")
        fft_notes = sc2.text_input("메모", key="fft_save_notes")
        d1, d2, d3 = st.columns(3)
        with d1:
            if st.button("FFT 결과 TiDB 저장", type="primary", key="fft_db_save"):
                rid = save_analysis_to_db(
                    engine,
                    dataset_id=did,
                    analysis_type="FFT",
                    analysis_title=fft_title,
                    start_time_s=fft_state["start"],
                    end_time_s=fft_state["end"],
                    settings={**fft_state["settings"].__dict__, "variables": fft_state["vars"]},
                    summary={
                        "variables": fft_state["vars"],
                        "dominant_frequency_hz": primary_res.dominant_frequency,
                        "dominant_period_s": primary_res.dominant_period,
                        "sample_interval_s": primary_res.sample_interval,
                        "frequency_resolution_hz": primary_res.frequency_resolution,
                    },
                    tables=extra_tables,
                    notes=fft_notes,
                )
                st.success(f"FFT 결과가 TiDB에 저장되었습니다 (result_id={rid}).")
        with d2:
            st.download_button(
                "FFT Excel 다운로드",
                data=analysis_record_to_excel_bytes(
                    analysis_type="FFT",
                    title=fft_title,
                    dataset_name=fft_state["dataset_name"],
                    range_text=f"{fft_state['start']:.3f}~{fft_state['end']:.3f} s",
                    settings={**fft_state["settings"].__dict__, "variables": fft_state["vars"]},
                    tables=extra_tables,
                    notes=fft_notes,
                ),
                file_name="tk2_fft_result.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        with d3:
            png_bytes, png_msg = plotly_fig_to_png_bytes(fig)
            if png_bytes:
                st.download_button("FFT PNG 다운로드", data=png_bytes, file_name="tk2_fft.png", mime="image/png")
            else:
                st.caption(png_msg or "")

    # ------------------------------------------------------------------
    # Moving FFT 결과 표시
    # ------------------------------------------------------------------
    mov_state = st.session_state.get("moving_fft_last")
    if mov_state and mov_state["dataset_id"] == did:
        st.markdown("---")
        st.markdown("### Moving FFT 시간 변화 결과")
        mov_results = mov_state["results"]
        mov_frames = []
        for var_name, mres in mov_results.items():
            t = mres.table.copy()
            t.insert(0, "Variable", var_name)
            mov_frames.append(t)
        mov_df = pd.concat(mov_frames, ignore_index=True) if mov_frames else pd.DataFrame()
        ok_df = mov_df[mov_df["Status"] == "OK"].copy()

        if not ok_df.empty:
            y_col = "Frequency (Hz)" if axis_mode == "Frequency (Hz)" else "Period (s)"
            rank1 = ok_df[ok_df["Peak #"] == 1]
            fig_m = go.Figure()
            for idx, (var_name, grp) in enumerate(rank1.groupby("Variable")):
                fig_m.add_trace(
                    go.Scatter(
                        x=grp["Center (s)"],
                        y=grp[y_col],
                        mode="markers+lines",
                        name=f"{var_name} (Peak #1)",
                        marker={
                            "size": 9,
                            "color": grp["Amplitude"],
                            "colorscale": "Viridis",
                            "showscale": idx == 0,
                            "colorbar": {"title": "Amplitude"} if idx == 0 else None,
                        },
                        line={"color": distinct_dataset_color(idx), "width": 1.5},
                    )
                )
            fig_m.update_layout(
                title=f"Moving FFT ({mov_state['window_sec']}s window / {mov_state['step_sec']}s step)",
                xaxis_title="Window Center Time (s)",
                yaxis_title=y_col,
                template="plotly_white",
                height=420,
            )
            st.plotly_chart(
                fig_m,
                use_container_width=True,
                config={"toImageButtonOptions": {"format": "png", "filename": "tk2_moving_fft", "scale": 2}},
            )

        st.dataframe(mov_df, use_container_width=True, hide_index=True)

        mc1, mc2 = st.columns([2, 1])
        mov_title = mc1.text_input("Moving FFT 저장 제목", value=f"Moving FFT | {mov_state['dataset_name']}", key="mov_save_title")
        mov_notes = mc2.text_input("메모", key="mov_save_notes")
        md1, md2 = st.columns(2)
        with md1:
            if st.button("Moving FFT 결과 TiDB 저장", key="mov_db_save"):
                rid = save_analysis_to_db(
                    engine,
                    dataset_id=did,
                    analysis_type="Moving FFT",
                    analysis_title=mov_title,
                    start_time_s=mov_state["start"],
                    end_time_s=mov_state["end"],
                    settings={
                        **mov_state["settings"].__dict__,
                        "variables": mov_state["vars"],
                        "window_length_sec": mov_state["window_sec"],
                        "step_sec": mov_state["step_sec"],
                    },
                    summary={"windows": int(mov_df["Window"].nunique()) if not mov_df.empty else 0},
                    tables={"MovingFFT": mov_df},
                    notes=mov_notes,
                )
                st.success(f"Moving FFT 결과가 저장되었습니다 (result_id={rid}).")
        with md2:
            st.download_button(
                "Moving FFT Excel 다운로드",
                data=analysis_record_to_excel_bytes(
                    analysis_type="Moving FFT",
                    title=mov_title,
                    dataset_name=mov_state["dataset_name"],
                    range_text=f"{mov_state['start']:.3f}~{mov_state['end']:.3f} s",
                    settings={"window_length_sec": mov_state["window_sec"], "step_sec": mov_state["step_sec"]},
                    tables={"MovingFFT": mov_df},
                    notes=mov_notes,
                ),
                file_name="tk2_moving_fft_result.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
