from __future__ import annotations

import pandas as pd
import streamlit as st
from sqlalchemy.engine import Engine

from database.repositories import (
    DatasetRepository,
    ExperimentRepository,
    ReferentialIntegrityError,
    ValidationError,
)
from pages.ui_shared import (
    invalidate_dataset_cache,
    load_cached_core_dataset,
    render_db_setup_guide,
    render_page_header,
)
from services.conversion_service import (
    build_converted_xlsx_bytes,
    infer_channel_metadata,
    parse_uploaded_file,
)


def render(engine: Engine | None) -> None:
    render_page_header(
        "Dataset Manager",
        "LabVIEW 원본 XLS, 변환 XLSX, CSV 파일을 검증·변환하여 TiDB Cloud에 저장하고 관리합니다.",
        engine,
    )
    if engine is None:
        render_db_setup_guide()
        return

    exp_repo = ExperimentRepository(engine)
    ds_repo = DatasetRepository(engine)

    tab_upload, tab_manage = st.tabs(["파일 업로드 및 TiDB 등록", "등록된 Dataset 조회 · 수정 · 삭제 · 다운로드"])

    # ------------------------------------------------------------------
    # 1. 업로드 및 변환/등록
    # ------------------------------------------------------------------
    with tab_upload:
        exp_df = exp_repo.search()
        if exp_df.empty:
            st.warning("먼저 Experiment Manager에서 실험을 등록하거나 사이드바에서 Synthetic Demo 데이터를 적재하세요.")
        else:
            exp_options = {
                int(r["experiment_id"]): f"[{int(r['experiment_id'])}] {r['experiment_name']} ({r['experiment_date']})"
                for _, r in exp_df.iterrows()
            }
            exp_ids = list(exp_options.keys())
            default_idx = 0
            if st.session_state.get("selected_experiment_id") in exp_ids:
                default_idx = exp_ids.index(st.session_state["selected_experiment_id"])

            chosen_eid = st.selectbox(
                "소속 실험 선택 *",
                options=exp_ids,
                index=default_idx,
                format_func=lambda x: exp_options[x],
                key="upload_target_exp",
            )

            uploaded = st.file_uploader(
                "실험 데이터 파일 업로드 (.xls LabVIEW 원본 / .xlsx 변환 파일 / .csv)",
                type=["xls", "xlsx", "csv"],
                help="LabVIEW 원본 .xls는 기존 legacy/excel_converter.py 파이프라인(게이지->절대압력 +98/+81.5 kPa, IAPWS97 포화·과냉각·열수력 변수 계산)을 거쳐 변환됩니다.",
            )

            if uploaded is not None:
                raw_bytes = uploaded.getvalue()
                try:
                    with st.spinner(f"'{uploaded.name}' 파싱 및 열수력 변수 검증 중..."):
                        dataset, quality = parse_uploaded_file(raw_bytes, uploaded.name)
                except Exception as exc:
                    st.error(f"파일 파싱 오류: {exc}")
                    return

                dup_hits = ds_repo.find_by_hash(quality["file_hash"])
                if dup_hits:
                    st.warning(
                        f"⚠️ 동일한 파일 해시(SHA-256)를 가진 Dataset이 이미 등록되어 있습니다: "
                        + ", ".join(f"[{d['dataset_id']}] {d['dataset_name']}" for d in dup_hits)
                    )

                m1, m2, m3, m4 = st.columns(4)
                m1.metric("데이터 행 수", f"{quality['row_count']:,}")
                m2.metric("채널 수", f"{quality['column_count']}")
                m3.metric("시간 범위 (s)", f"{quality['time_start_s']:.3f} ~ {quality['time_end_s']:.3f}")
                m4.metric("결측 셀 수", f"{quality['total_missing_cells']:,}")

                if quality["duplicate_timestamp_count"] > 0:
                    st.info(
                        f"중복 타임스탬프 행 {quality['duplicate_timestamp_count']}건이 감지되었습니다. "
                        "기존 프로그램 정책에 따라 원본 행을 임의로 덮어쓰거나 제거하지 않고 보존합니다."
                    )
                if quality["non_monotonic_time"]:
                    st.warning("시간 열이 단조 증가하지 않는 구간이 있습니다. FFT/위상 분석 시 시간순 정렬·보간이 적용됩니다.")
                if quality["constant_columns"]:
                    st.caption(f"상수(변동 없음) 채널: {', '.join(quality['constant_columns'])}")
                if quality["has_average_row"]:
                    st.caption("기존 Excel의 3행 `Avg` 요약 행은 시계열 측정값(`measurements`)에서 제외되었습니다.")

                channels_meta = infer_channel_metadata(dataset.available_columns(), dataset.units)
                c_preview, c_channels = st.columns([3, 2])
                with c_preview:
                    st.markdown("**데이터 미리보기 (상위 20행)**")
                    st.dataframe(dataset.data.head(20), use_container_width=True)
                with c_channels:
                    st.markdown("**채널 및 단위 확인**")
                    ch_preview = pd.DataFrame(channels_meta)[
                        ["column_order", "channel_name", "unit", "channel_type", "is_derived"]
                    ]
                    st.dataframe(ch_preview, use_container_width=True, hide_index=True)

                if dataset.source_kind == "raw_xls":
                    xlsx_bytes = build_converted_xlsx_bytes(dataset)
                    st.download_button(
                        "변환된 XLSX 미리 다운로드",
                        data=xlsx_bytes,
                        file_name=f"{dataset.name}_converted.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )

                with st.form("register_dataset_form"):
                    ds_name = st.text_input("Dataset 이름 *", value=dataset.name)
                    ds_desc = st.text_area("Dataset 설명", placeholder="운전 상태, 특이사항 등")
                    save_btn = st.form_submit_button("TiDB Cloud에 Dataset 저장", type="primary")

                if save_btn:
                    try:
                        with st.spinner("TiDB Cloud에 채널 및 시계열 데이터를 일괄 저장 중입니다 (트랜잭션)..."):
                            did = ds_repo.create_with_channels_and_measurements(
                                experiment_id=chosen_eid,
                                dataset_name=ds_name,
                                original_filename=uploaded.name,
                                source_kind=dataset.source_kind,
                                file_hash=quality["file_hash"],
                                description=ds_desc,
                                channels_meta=channels_meta,
                                frame=dataset.data,
                            )
                        st.session_state["selected_experiment_id"] = chosen_eid
                        st.session_state["selected_dataset_ids"] = [did]
                        st.success(f"Dataset이 성공적으로 저장되었습니다 (dataset_id={did}).")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"유효성 오류: {exc}")
                    except Exception as exc:
                        st.error(f"저장 실패 (트랜잭션 롤백됨): {exc}")

    # ------------------------------------------------------------------
    # 2. 등록된 Dataset 조회 / 수정 / 삭제 / 다운로드
    # ------------------------------------------------------------------
    with tab_manage:
        f1, f2 = st.columns([2, 1])
        kw = f1.text_input("Dataset / 파일 / 실험명 검색", key="ds_search_kw")
        sk = f2.selectbox("출처 구분", options=["ALL", "raw_xls", "xlsx", "csv", "synthetic"], key="ds_search_kind")

        ds_df = ds_repo.list_datasets(keyword=kw, source_kind=sk)
        if ds_df.empty:
            st.info("조건에 해당하는 Dataset이 없습니다.")
            return

        st.dataframe(
            ds_df[
                [
                    "dataset_id",
                    "dataset_name",
                    "experiment_name",
                    "original_filename",
                    "source_kind",
                    "row_count",
                    "channel_count",
                    "analysis_count",
                    "time_start_s",
                    "time_end_s",
                    "uploaded_at",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )

        ds_map = {
            int(r["dataset_id"]): f"[{int(r['dataset_id'])}] {r['dataset_name']} ({r['experiment_name']})"
            for _, r in ds_df.iterrows()
        }
        target_did = st.selectbox(
            "상세 관리할 Dataset 선택",
            options=list(ds_map.keys()),
            format_func=lambda x: ds_map[x],
            key="ds_manage_select",
        )
        meta = ds_repo.get(target_did)
        if not meta:
            return

        col_act1, col_act2 = st.columns(2)
        with col_act1:
            if st.button("이 Dataset을 활성 분석 대상으로 선택", type="primary"):
                st.session_state["selected_dataset_ids"] = [target_did]
                st.session_state["selected_experiment_id"] = int(meta["experiment_id"])
                st.success("활성 Dataset 및 실험 컨텍스트가 설정되었습니다.")
                st.rerun()

        with col_act2:
            if st.button("DB에서 전체 시계열 다시 불러오기 & 변환 Excel 준비"):
                with st.spinner("TiDB에서 시계열 데이터를 조회 중입니다..."):
                    invalidate_dataset_cache(target_did)
                    loaded_ds, _ = load_cached_core_dataset(engine, target_did)
                    st.session_state["_prepared_download_ds"] = (target_did, build_converted_xlsx_bytes(loaded_ds), f"{loaded_ds.name}.xlsx")
                    st.session_state["_loaded_preview_df"] = loaded_ds.data.head(30)

        if st.session_state.get("_prepared_download_ds") and st.session_state["_prepared_download_ds"][0] == target_did:
            _, xbytes, xname = st.session_state["_prepared_download_ds"]
            st.download_button(
                "변환 형식 Excel (.xlsx) 다운로드",
                data=xbytes,
                file_name=xname,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            st.markdown("**DB 재조회 데이터 미리보기 (상위 30행)**")
            st.dataframe(st.session_state["_loaded_preview_df"], use_container_width=True)

        st.markdown("#### 채널 메타데이터")
        ch_df = pd.DataFrame(ds_repo.load_channels(target_did))
        if not ch_df.empty:
            st.dataframe(
                ch_df[["channel_id", "column_order", "channel_name", "unit", "channel_type", "sensor_position", "is_derived"]],
                use_container_width=True,
                hide_index=True,
            )

        with st.form("edit_dataset_form"):
            ed_ds_name = st.text_input("Dataset 이름 *", value=str(meta["dataset_name"]))
            ed_ds_desc = st.text_area("Dataset 설명", value="" if meta["description"] is None else str(meta["description"]))
            upd_btn = st.form_submit_button("Dataset 정보 수정")

        if upd_btn:
            try:
                ds_repo.update(target_did, dataset_name=ed_ds_name, description=ed_ds_desc)
                invalidate_dataset_cache(target_did)
                st.success("Dataset 정보가 수정되었습니다.")
                st.rerun()
            except ValidationError as exc:
                st.error(f"유효성 오류: {exc}")

        st.markdown("#### Dataset 삭제")
        deps = ds_repo.dependency_counts(target_did)
        if deps["analysis_results"] > 0:
            st.warning(
                f"⚠️ 이 Dataset에 연결된 분석 결과 {deps['analysis_results']}건이 있습니다. "
                f"(채널 {deps['channels']}건, 측정값 {deps['measurements']:,}건)"
            )
            cascade_res = st.checkbox("연관된 분석 결과도 함께 삭제합니다.", key=f"ds_del_cas_{target_did}")
        else:
            st.info(f"연관 채널 {deps['channels']}건, 측정값 {deps['measurements']:,}건 (분석 결과 없음)")
            cascade_res = False

        confirm_ds_del = st.checkbox("이 Dataset을 영구 삭제합니다.", key=f"ds_del_chk_{target_did}")
        if st.button("Dataset 삭제 실행", key=f"ds_del_btn_{target_did}"):
            if not confirm_ds_del:
                st.error("삭제 확인 체크박스를 선택하세요.")
            else:
                try:
                    ds_repo.delete(target_did, cascade_results=cascade_res)
                    invalidate_dataset_cache(target_did)
                    if target_did in st.session_state.get("selected_dataset_ids", []):
                        st.session_state["selected_dataset_ids"] = [
                            x for x in st.session_state["selected_dataset_ids"] if x != target_did
                        ]
                    st.success("Dataset이 삭제되었습니다.")
                    st.rerun()
                except ReferentialIntegrityError as exc:
                    st.error(f"참조 무결성 보호: {exc}")
                except Exception as exc:
                    st.error(f"삭제 오류: {exc}")
