from __future__ import annotations

from datetime import date
import pandas as pd
import streamlit as st
from sqlalchemy.engine import Engine

from core.fft_engine import FFTSettings
from core.band_tracking import BandTrackingSettings
from core.modulation_analysis import ModulationSettings
from core.phase_engine import PhaseSettings
from database.repositories import (
    AnalysisResultRepository,
    DatasetRepository,
    ExperimentRepository,
    ValidationError,
)
from pages.ui_shared import (
    load_cached_core_dataset,
    render_db_setup_guide,
    render_page_header,
)
from services.analysis_service import (
    deserialize_result_record,
    run_band_tracking,
    run_fft,
    run_modulation,
    run_moving_fft,
    run_phase,
    run_spatial_phase,
    run_statistics,
)
from services.export_service import analysis_record_to_excel_bytes


def _reanalyze_from_record(engine: Engine, record: dict, parsed: dict) -> dict[str, pd.DataFrame]:
    atype = str(record["analysis_type"])
    did = int(record["dataset_id"])
    settings = parsed.get("settings", {})
    start_s = record.get("start_time_s")
    end_s = record.get("end_time_s")
    ds, _ = load_cached_core_dataset(engine, did)

    if atype == "Statistics":
        cols = settings.get("columns") or settings.get("variables") or []
        full_each = bool(settings.get("full_range_each", False))
        tbl = run_statistics(
            [ds],
            cols,
            start=None if full_each else start_s,
            end=None if full_each else end_s,
            full_range_each=full_each,
        )
        return {"Statistics (Re-run)": tbl}

    if atype == "FFT":
        cols = settings.get("variables") or ([settings["column"]] if "column" in settings else [])
        fft_set = FFTSettings(
            min_period_sec=float(settings.get("min_period_sec", 0.2)),
            max_period_sec=float(settings.get("max_period_sec", 200.0)),
            detrend_type=str(settings.get("detrend_type", "linear")),
            window_name=str(settings.get("window_name", "hann")),
            standardize_before_fft=bool(settings.get("standardize_before_fft", False)),
            peak_prominence_ratio=float(settings.get("peak_prominence_ratio", 0.03)),
            minimum_peak_distance_bins=int(settings.get("minimum_peak_distance_bins", 2)),
            top_peak_count=int(settings.get("top_peak_count", 5)),
        )
        res_map = run_fft(ds, cols, fft_set, start=start_s, end=end_s)
        frames = []
        for v, r in res_map.items():
            t = r.peak_table.copy()
            t.insert(0, "Variable", v)
            frames.append(t)
        return {"Peaks (Re-run)": pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()}

    if atype == "Moving FFT":
        cols = settings.get("variables") or ([settings["column"]] if "column" in settings else [])
        fft_set = FFTSettings(
            min_period_sec=float(settings.get("min_period_sec", 0.2)),
            max_period_sec=float(settings.get("max_period_sec", 200.0)),
            detrend_type=str(settings.get("detrend_type", "linear")),
            window_name=str(settings.get("window_name", "hann")),
            standardize_before_fft=bool(settings.get("standardize_before_fft", False)),
            peak_prominence_ratio=float(settings.get("peak_prominence_ratio", 0.03)),
            minimum_peak_distance_bins=int(settings.get("minimum_peak_distance_bins", 2)),
            top_peak_count=int(settings.get("top_peak_count", 5)),
        )
        mres = run_moving_fft(
            ds,
            cols,
            fft_set,
            window_length_sec=float(settings.get("window_length_sec", 20.0)),
            step_sec=float(settings.get("step_sec", 2.0)),
            start=start_s,
            end=end_s,
        )
        frames = []
        for v, r in mres.items():
            t = r.table.copy()
            t.insert(0, "Variable", v)
            frames.append(t)
        return {"MovingFFT (Re-run)": pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()}

    if atype == "Phase / Delay":
        p_set = PhaseSettings(
            frequency_source=str(settings.get("frequency_source", "dominant")),
            reference_peak_rank=int(settings.get("reference_peak_rank", 1)),
            manual_frequency_hz=float(settings.get("manual_frequency_hz", 0.03)),
            detrend_type=str(settings.get("detrend_type", "linear")),
            window_name=str(settings.get("window_name", "hann")),
        )
        pres = run_phase(
            ds,
            str(settings["reference_column"]),
            list(settings["compare_columns"]),
            p_set,
            start=start_s,
            end=end_s,
        )
        return {"Phase (Re-run)": pres.table}

    if atype == "Spatial Phase":
        p_set = PhaseSettings(
            frequency_source=str(settings.get("frequency_source", "dominant")),
            reference_peak_rank=int(settings.get("reference_peak_rank", 1)),
            manual_frequency_hz=float(settings.get("manual_frequency_hz", 0.03)),
            detrend_type=str(settings.get("detrend_type", "linear")),
            window_name=str(settings.get("window_name", "hann")),
        )
        sres = run_spatial_phase(
            ds,
            str(settings["reference_column"]),
            list(settings["spatial_columns"]),
            p_set,
            coherence_threshold=float(settings.get("coherence_threshold", 0.7)),
            start=start_s,
            end=end_s,
        )
        return {"SpatialPhase (Re-run)": sres.spatial_table}

    if atype == "Band Tracking":
        b_set = BandTrackingSettings(
            band_low_hz=float(settings.get("band_low_hz", 2.8)),
            band_high_hz=float(settings.get("band_high_hz", 3.3)),
            window_length_sec=float(settings.get("window_length_sec", 20.0)),
            step_sec=float(settings.get("step_sec", 2.0)),
            detrend_type=str(settings.get("detrend_type", "linear")),
            window_name=str(settings.get("window_name", "hann")),
            frequency_source=str(settings.get("frequency_source", "reference_peak")),
            manual_frequency_hz=float(settings.get("manual_frequency_hz", 3.07)),
        )
        bres = run_band_tracking(
            ds,
            list(settings["variables"]),
            b_set,
            reference_column=settings.get("reference_column"),
            start=start_s,
            end=end_s,
        )
        return {"BandTracking (Re-run)": bres.table}

    if atype == "Modulation / Envelope":
        m_set = ModulationSettings(
            carrier_low_hz=float(settings.get("carrier_low_hz", 2.3)),
            carrier_high_hz=float(settings.get("carrier_high_hz", 2.7)),
            long_period_min_sec=float(settings.get("long_period_min_sec", 10.0)),
            long_period_max_sec=float(settings.get("long_period_max_sec", 200.0)),
            detrend_type=str(settings.get("detrend_type", "linear")),
            window_name=str(settings.get("window_name", "hann")),
        )
        mres = run_modulation(
            ds,
            list(settings["variables"]),
            m_set,
            reference_column=settings.get("reference_column"),
            start=start_s,
            end=end_s,
        )
        return {"ModulationSummary (Re-run)": mres.summary_table}

    raise ValueError(f"'{atype}' 유형은 단일 Dataset 자동 재분석을 지원하지 않습니다.")


def render(engine: Engine | None) -> None:
    render_page_header(
        "Result Manager",
        "TiDB Cloud에 저장된 분석 결과와 설정을 검색·조회·수정·삭제하고, 저장된 설정으로 재분석합니다.",
        engine,
    )
    if engine is None:
        render_db_setup_guide()
        return

    exp_repo = ExperimentRepository(engine)
    ds_repo = DatasetRepository(engine)
    res_repo = AnalysisResultRepository(engine)

    # ------------------------------------------------------------------
    # 검색 필터
    # ------------------------------------------------------------------
    with st.expander("분석 결과 검색 필터", expanded=True):
        exps = exp_repo.search()
        dss = ds_repo.list_datasets()

        c1, c2, c3, c4 = st.columns(4)
        exp_opts = {0: "전체 실험"}
        if not exps.empty:
            for _, r in exps.iterrows():
                exp_opts[int(r["experiment_id"])] = f"[{int(r['experiment_id'])}] {r['experiment_name']}"
        sel_exp = c1.selectbox("실험별 검색", options=list(exp_opts.keys()), format_func=lambda x: exp_opts[x], key="rm_exp")

        ds_opts = {0: "전체 Dataset"}
        if not dss.empty:
            for _, r in dss.iterrows():
                ds_opts[int(r["dataset_id"])] = f"[{int(r['dataset_id'])}] {r['dataset_name']}"
        sel_ds = c2.selectbox("Dataset별 검색", options=list(ds_opts.keys()), format_func=lambda x: ds_opts[x], key="rm_ds")

        sel_type = c3.selectbox(
            "분석 종류",
            options=[
                "ALL",
                "Statistics",
                "FFT",
                "Moving FFT",
                "Batch FFT",
                "Phase / Delay",
                "Spatial Phase",
                "Band Tracking",
                "Frequency-Condition",
                "Modulation / Envelope",
            ],
            key="rm_type",
        )
        kw = c4.text_input("제목 / 메모 키워드", key="rm_kw")

        d1, d2, d3 = st.columns([1, 1, 1])
        use_date = d1.checkbox("날짜 범위 필터", value=False, key="rm_use_date")
        d_from = d2.date_input("시작일", value=date(2026, 1, 1), disabled=not use_date, key="rm_d_from")
        d_to = d3.date_input("종료일", value=date.today(), disabled=not use_date, key="rm_d_to")

    try:
        df = res_repo.search(
            experiment_id=sel_exp if sel_exp != 0 else None,
            dataset_id=sel_ds if sel_ds != 0 else None,
            analysis_type=sel_type,
            date_from=d_from if use_date else None,
            date_to=d_to if use_date else None,
            keyword=kw,
        )
    except ValidationError as exc:
        st.error(str(exc))
        df = pd.DataFrame()

    st.subheader(f"저장된 분석 결과 목록 ({len(df)}건)")
    if df.empty:
        st.info("검색 조건에 해당하는 분석 결과가 없습니다.")
        return

    st.dataframe(
        df[
            [
                "result_id",
                "analysis_type",
                "analysis_title",
                "dataset_name",
                "experiment_name",
                "start_time_s",
                "end_time_s",
                "engine_version",
                "created_at",
                "notes",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

    rec_map = {
        int(r["result_id"]): f"[{int(r['result_id'])}] {r['analysis_type']} | {r['analysis_title']} ({r['dataset_name']})"
        for _, r in df.iterrows()
    }
    target_rid = st.selectbox(
        "상세 조회 및 관리할 분석 결과 선택",
        options=list(rec_map.keys()),
        format_func=lambda x: rec_map[x],
        key="rm_select_rid",
    )

    record = res_repo.get(target_rid)
    if not record:
        return
    parsed = deserialize_result_record(record)

    st.markdown("---")
    st.markdown(f"### 상세 보기: {record['analysis_title']}")
    st.caption(
        f"종류: **{record['analysis_type']}** | 실험: {record['experiment_name']} | "
        f"Dataset: {record['dataset_name']} | 시간 범위: {record['start_time_s']} ~ {record['end_time_s']} s | "
        f"엔진: {record['engine_version']} | 실행일시: {record['created_at']}"
    )

    tab_tables, tab_settings, tab_edit, tab_rerun = st.tabs(
        ["결과 테이블 & Excel", "분석 설정 & 요약", "제목 · 메모 수정 및 삭제", "저장 설정 기반 재분석"]
    )

    with tab_tables:
        if parsed["truncated_tables"]:
            st.info(
                "대용량 테이블 크기 제한으로 일부 행만 요약 저장되었습니다: "
                + ", ".join(parsed["truncated_tables"])
                + " (전체 행은 '저장 설정 기반 재분석' 탭에서 즉시 재생성 가능합니다.)"
            )
        tables = parsed["tables"]
        if not tables:
            st.info("저장된 세부 테이블이 없습니다. 요약 정보 또는 재분석을 확인하세요.")
        else:
            t_name = st.selectbox("결과 테이블 선택", options=list(tables.keys()), key="rm_tbl_choice")
            st.dataframe(tables[t_name], use_container_width=True, hide_index=True)

        xlsx_bytes = analysis_record_to_excel_bytes(
            analysis_type=str(record["analysis_type"]),
            title=str(record["analysis_title"]),
            dataset_name=str(record["dataset_name"]),
            range_text=f"{record['start_time_s']} ~ {record['end_time_s']} s",
            settings=parsed["settings"],
            tables=tables,
            notes=str(record.get("notes") or ""),
            created_text=str(record["created_at"]),
        )
        st.download_button(
            "분석 결과 Excel (.xlsx) 다운로드",
            data=xlsx_bytes,
            file_name=f"tk2_result_{target_rid}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    with tab_settings:
        st.markdown("**분석 설정 (settings_json)**")
        settings_items = [(str(k), str(v)) for k, v in parsed["settings"].items()]
        st.dataframe(pd.DataFrame(settings_items, columns=["Setting", "Value"]), use_container_width=True, hide_index=True)
        st.markdown("**결과 요약 (summary)**")
        st.json(parsed["summary"])

    with tab_edit:
        with st.form("rm_update_form"):
            new_title = st.text_input("분석 제목 *", value=str(record["analysis_title"]))
            new_notes = st.text_area("분석 메모", value=str(record.get("notes") or ""), height=80)
            save_meta = st.form_submit_button("제목 및 메모 수정 저장", type="primary")
        if save_meta:
            try:
                res_repo.update_metadata(target_rid, analysis_title=new_title, notes=new_notes)
                st.success("분석 제목 및 메모가 수정되었습니다.")
                st.rerun()
            except ValidationError as exc:
                st.error(f"유효성 오류: {exc}")

        st.markdown("#### 분석 결과 삭제")
        del_chk = st.checkbox("이 분석 결과를 영구 삭제합니다.", key=f"rm_del_chk_{target_rid}")
        if st.button("분석 결과 삭제", key=f"rm_del_btn_{target_rid}"):
            if not del_chk:
                st.error("삭제 확인 체크박스를 선택하세요.")
            else:
                res_repo.delete(target_rid)
                st.success("분석 결과가 삭제되었습니다.")
                st.rerun()

    with tab_rerun:
        st.caption("DB에 저장된 설정과 원본 시계열 데이터를 이용해 기존 분석 엔진을 다시 실행합니다.")
        if st.button("저장된 설정으로 재분석 실행", type="primary", key=f"rm_rerun_{target_rid}"):
            try:
                with st.spinner("기존 분석 엔진 재실행 중..."):
                    rerun_tables = _reanalyze_from_record(engine, record, parsed)
                st.session_state[f"rm_rerun_res_{target_rid}"] = rerun_tables
                st.success("재분석이 완료되었습니다.")
            except Exception as exc:
                st.error(f"재분석 오류: {exc}")

        rerun_res = st.session_state.get(f"rm_rerun_res_{target_rid}")
        if rerun_res:
            for name, tbl in rerun_res.items():
                st.markdown(f"**{name}**")
                st.dataframe(tbl, use_container_width=True, hide_index=True)
