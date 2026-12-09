from __future__ import annotations

from datetime import date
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
    render_db_setup_guide,
    render_page_header,
)


def _opt_float_input(label: str, default_val: float | None, key: str, help_text: str = "") -> float | None:
    text_default = "" if default_val is None or pd.isna(default_val) else str(default_val)
    raw = st.text_input(label, value=text_default, key=key, help=help_text, placeholder="미입력 시 NULL")
    if not raw.strip():
        return None
    try:
        return float(raw.strip())
    except ValueError:
        st.warning(f"'{label}'에 유효한 숫자를 입력하세요 (현재 입력: {raw}).")
        return None


def render(engine: Engine | None) -> None:
    render_page_header(
        "Experiment Manager",
        "열수력 실험 조건(설정값)을 검색, 등록, 수정 및 참조 무결성을 확인하여 삭제합니다.",
        engine,
    )
    if engine is None:
        render_db_setup_guide()
        return

    exp_repo = ExperimentRepository(engine)
    ds_repo = DatasetRepository(engine)

    # ------------------------------------------------------------------
    # 1. 검색 및 필터 영역
    # ------------------------------------------------------------------
    with st.expander("조건 검색 및 키워드 필터", expanded=True):
        c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
        keyword = c1.text_input("실험명 / 설명 키워드 검색", key="exp_kw", placeholder="예: 12kW, Synthetic, 과냉")
        use_date = c2.checkbox("날짜 범위 필터", value=False, key="exp_use_date")
        date_from = c3.date_input("시작일", value=date(2026, 1, 1), disabled=not use_date, key="exp_d_from")
        date_to = c4.date_input("종료일", value=date.today(), disabled=not use_date, key="exp_d_to")

        r1, r2, r3, r4 = st.columns(4)
        with r1:
            p_min = _opt_float_input("열출력 최소 (kW)", None, "exp_p_min")
            p_max = _opt_float_input("열출력 최대 (kW)", None, "exp_p_max")
        with r2:
            pr_min = _opt_float_input("시스템 압력 최소 (kPa)", None, "exp_pr_min")
            pr_max = _opt_float_input("시스템 압력 최대 (kPa)", None, "exp_pr_max")
        with r3:
            mf_min = _opt_float_input("질량유속 최소", None, "exp_mf_min")
            mf_max = _opt_float_input("질량유속 최대", None, "exp_mf_max")
        with r4:
            sc_min = _opt_float_input("입구 과냉각도 최소 (°C)", None, "exp_sc_min")
            sc_max = _opt_float_input("입구 과냉각도 최대 (°C)", None, "exp_sc_max")

    try:
        df = exp_repo.search(
            keyword=keyword,
            date_from=date_from if use_date else None,
            date_to=date_to if use_date else None,
            power_min=p_min,
            power_max=p_max,
            pressure_min=pr_min,
            pressure_max=pr_max,
            mass_flux_min=mf_min,
            mass_flux_max=mf_max,
            subcooling_min=sc_min,
            subcooling_max=sc_max,
        )
    except ValidationError as exc:
        st.error(str(exc))
        df = pd.DataFrame()

    st.subheader(f"등록된 실험 목록 ({len(df)}건)")
    if df.empty:
        st.info("검색 조건에 해당하는 실험이 없습니다.")
    else:
        display_cols = [
            "experiment_id",
            "experiment_name",
            "experiment_date",
            "facility_name",
            "heating_power_kw",
            "system_pressure_kpa_abs",
            "mass_flux",
            "inlet_subcooling_c",
            "preheater_status",
            "dataset_count",
            "analysis_count",
        ]
        st.dataframe(df[display_cols], use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # 2. 실험 상세 / 선택 / 수정 / 삭제 / 신규 등록 탭
    # ------------------------------------------------------------------
    tab_create, tab_manage, tab_datasets = st.tabs(["신규 실험 등록", "실험 선택 · 수정 · 삭제", "실험별 Dataset 조회"])

    with tab_create:
        st.caption("운전 조건 설정값 중 알 수 없는 값은 비워두면 데이터베이스에 NULL로 저장됩니다 (0으로 대체하지 않음).")
        with st.form("create_experiment_form", clear_on_submit=True):
            fc1, fc2, fc3 = st.columns([2, 1, 1])
            new_name = fc1.text_input("실험명 *", placeholder="예: TK2_260805_12kW_Preheater87")
            new_date = fc2.date_input("실험 날짜 *", value=date.today())
            new_facility = fc3.text_input("실험시설명", value="TK2")

            fc4, fc5, fc6, fc7 = st.columns(4)
            new_power = fc4.text_input("설정 열출력 (kW)", placeholder="NULL")
            new_press = fc5.text_input("설정 시스템 절대압력 (kPa)", placeholder="NULL")
            new_mf = fc6.text_input("설정 질량유속 (kg/(m²·s))", placeholder="NULL")
            new_sub = fc7.text_input("설정 입구 과냉각도 (°C)", placeholder="NULL")

            new_preheater = st.text_input("예열기 작동 상태", placeholder="예: ON (87°C) 또는 OFF")
            new_desc = st.text_area("실험 목적 및 설명", height=80)
            submitted = st.form_submit_button("신규 실험 등록", type="primary")

        if submitted:
            try:
                eid = exp_repo.create(
                    experiment_name=new_name,
                    experiment_date=new_date,
                    facility_name=new_facility,
                    heating_power_kw=new_power,
                    system_pressure_kpa_abs=new_press,
                    mass_flux=new_mf,
                    inlet_subcooling_c=new_sub,
                    preheater_status=new_preheater,
                    description=new_desc,
                )
                st.session_state["selected_experiment_id"] = eid
                st.success(f"신규 실험이 등록되었습니다 (experiment_id={eid}).")
                st.rerun()
            except ValidationError as exc:
                st.error(f"입력값 유효성 오류: {exc}")
            except Exception as exc:
                st.error(f"등록 중 오류가 발생했습니다: {exc}")

    with tab_manage:
        if df.empty:
            st.info("수정 또는 삭제할 실험이 없습니다.")
        else:
            exp_options = {
                int(r["experiment_id"]): f"[{int(r['experiment_id'])}] {r['experiment_name']} ({r['experiment_date']})"
                for _, r in df.iterrows()
            }
            exp_ids = list(exp_options.keys())
            default_idx = 0
            if st.session_state.get("selected_experiment_id") in exp_ids:
                default_idx = exp_ids.index(st.session_state["selected_experiment_id"])
            target_eid = st.selectbox(
                "대상 실험 선택",
                options=exp_ids,
                index=default_idx,
                format_func=lambda x: exp_options[x],
                key="manage_exp_select",
            )
            if st.button("현재 작업 실험으로 지정"):
                st.session_state["selected_experiment_id"] = target_eid
                st.success("상단 헤더의 활성 실험이 업데이트되었습니다.")
                st.rerun()

            current = exp_repo.get(target_eid)
            if current:
                with st.form("edit_experiment_form"):
                    ec1, ec2, ec3 = st.columns([2, 1, 1])
                    ed_name = ec1.text_input("실험명 *", value=str(current["experiment_name"]))
                    ed_date = ec2.date_input("실험 날짜 *", value=pd.to_datetime(current["experiment_date"]).date())
                    ed_facility = ec3.text_input("실험시설명", value=str(current["facility_name"]))

                    ec4, ec5, ec6, ec7 = st.columns(4)
                    ed_power = ec4.text_input("설정 열출력 (kW)", value="" if current["heating_power_kw"] is None else str(current["heating_power_kw"]))
                    ed_press = ec5.text_input("설정 시스템 절대압력 (kPa)", value="" if current["system_pressure_kpa_abs"] is None else str(current["system_pressure_kpa_abs"]))
                    ed_mf = ec6.text_input("설정 질량유속", value="" if current["mass_flux"] is None else str(current["mass_flux"]))
                    ed_sub = ec7.text_input("설정 입구 과냉각도 (°C)", value="" if current["inlet_subcooling_c"] is None else str(current["inlet_subcooling_c"]))

                    ed_preheater = st.text_input("예열기 작동 상태", value="" if current["preheater_status"] is None else str(current["preheater_status"]))
                    ed_desc = st.text_area("실험 목적 및 설명", value="" if current["description"] is None else str(current["description"]), height=80)
                    save_clicked = st.form_submit_button("실험 정보 수정 저장", type="primary")

                if save_clicked:
                    try:
                        exp_repo.update(
                            target_eid,
                            experiment_name=ed_name,
                            experiment_date=ed_date,
                            facility_name=ed_facility,
                            heating_power_kw=ed_power,
                            system_pressure_kpa_abs=ed_press,
                            mass_flux=ed_mf,
                            inlet_subcooling_c=ed_sub,
                            preheater_status=ed_preheater,
                            description=ed_desc,
                        )
                        st.success("실험 정보가 수정되었습니다.")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(f"입력값 유효성 오류: {exc}")
                    except Exception as exc:
                        st.error(f"수정 오류: {exc}")

                st.markdown("#### 실험 삭제 (참조 무결성 확인)")
                deps = exp_repo.dependency_counts(target_eid)
                if deps["datasets"] > 0 or deps["analysis_results"] > 0:
                    st.warning(
                        f"⚠️ 이 실험에 연결된 **Dataset {deps['datasets']}건** 및 **분석 결과 {deps['analysis_results']}건**이 존재합니다. "
                        "외래키 참조 무결성 정책에 따라 일반 삭제는 차단됩니다."
                    )
                    cascade_ok = st.checkbox(
                        "연관된 Dataset, 채널, 측정값 및 분석 결과를 모두 함께 삭제함을 이해하고 확인합니다.",
                        key=f"exp_del_cascade_{target_eid}",
                    )
                else:
                    st.info("연결된 하위 Dataset이 없습니다.")
                    cascade_ok = False

                confirm_text = st.checkbox("이 실험을 영구 삭제합니다.", key=f"exp_del_confirm_{target_eid}")
                if st.button("실험 삭제 실행", type="secondary", key=f"exp_del_btn_{target_eid}"):
                    if not confirm_text:
                        st.error("삭제 전 확인 체크박스를 선택하세요.")
                    else:
                        try:
                            exp_repo.delete(target_eid, cascade=cascade_ok)
                            invalidate_dataset_cache()
                            if st.session_state.get("selected_experiment_id") == target_eid:
                                st.session_state.pop("selected_experiment_id", None)
                            st.success("실험이 삭제되었습니다.")
                            st.rerun()
                        except ReferentialIntegrityError as exc:
                            st.error(f"참조 무결성 보호: {exc}")
                        except Exception as exc:
                            st.error(f"삭제 오류: {exc}")

    with tab_datasets:
        if df.empty:
            st.info("조회할 실험이 없습니다.")
        else:
            exp_map = {
                int(r["experiment_id"]): f"[{int(r['experiment_id'])}] {r['experiment_name']}"
                for _, r in df.iterrows()
            }
            sel_eid = st.selectbox(
                "실험 선택",
                options=list(exp_map.keys()),
                format_func=lambda x: exp_map[x],
                key="exp_ds_lookup",
            )
            child_ds = ds_repo.list_datasets(experiment_id=sel_eid)
            if child_ds.empty:
                st.info("해당 실험에 등록된 Dataset이 없습니다.")
            else:
                st.dataframe(
                    child_ds[
                        [
                            "dataset_id",
                            "dataset_name",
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
