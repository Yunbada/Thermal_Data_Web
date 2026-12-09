from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
from sqlalchemy.engine import Engine

from core.axis_utils import centered_range
from core.dataset import TIME_COLUMN
from core.plot_style import distinct_dataset_color
from core.viewer_render import prepare_display_data, zscore_for_display
from pages.ui_shared import (
    load_cached_core_dataset,
    render_db_setup_guide,
    render_page_header,
    select_dataset_widget,
)
from services.export_service import (
    dataframe_to_csv_bytes,
    dataframe_to_excel_bytes,
    plotly_fig_to_png_bytes,
)

PLOTLY_DASHES = ["solid", "dash", "dot", "dashdot", "longdash", "longdashdot"]


def render(engine: Engine | None) -> None:
    render_page_header(
        "Data Viewer",
        "다중 Dataset 시계열 비교, Dual Y-axis, Z-score 표시 및 고해상도 데이터 내보내기를 수행합니다.",
        engine,
    )
    if engine is None:
        render_db_setup_guide()
        return

    selected = select_dataset_widget(engine, key_prefix="viewer", multi=True, label="비교할 Dataset 선택 (1개 이상)")
    if not selected:
        return

    datasets = []
    with st.spinner("TiDB에서 시계열 데이터를 불러오는 중입니다..."):
        for idx, (did, _) in enumerate(selected):
            ds, _ = load_cached_core_dataset(engine, did, style_index=idx)
            datasets.append((did, ds))

    all_cols_ordered: list[str] = []
    seen: set[str] = set()
    for _, ds in datasets:
        for col in ds.available_columns():
            if col not in seen:
                seen.add(col)
                all_cols_ordered.append(col)

    if not all_cols_ordered:
        st.warning("표시할 채널이 없습니다.")
        return

    # ------------------------------------------------------------------
    # 컨트롤 패널
    # ------------------------------------------------------------------
    with st.expander("축 · 표시 모드 · 색상 및 범례 설정", expanded=True):
        c1, c2, c3 = st.columns([1, 2, 1])
        x_default = all_cols_ordered.index(TIME_COLUMN) if TIME_COLUMN in all_cols_ordered else 0
        x_col = c1.selectbox("X축 변수", options=all_cols_ordered, index=x_default, key="viewer_x_col")

        y_candidates = [c for c in all_cols_ordered if c != x_col]
        default_ys = [c for c in ["TK2 Inlet P", "TK2 Water T 1"] if c in y_candidates]
        if not default_ys and y_candidates:
            default_ys = [y_candidates[0]]

        def _fmt_var(col_name: str) -> str:
            unit = datasets[0][1].unit(col_name)
            return f"{col_name} [{unit}]" if unit else col_name

        y_cols = c2.multiselect(
            "Y축 변수 선택 (복수 선택 가능)",
            options=y_candidates,
            default=default_ys,
            format_func=_fmt_var,
            key="viewer_y_cols",
        )

        display_mode = c3.radio(
            "표시 모드",
            options=["Raw values", "Z-score 비교"],
            key="viewer_display_mode",
            help="Z-score 비교는 각 Dataset × 변수 파형을 시각화 목적으로만 표준화하며 원본 데이터는 변경하지 않습니다.",
        )

        # 시간/X 범위 설정
        x_mins, x_maxs = [], []
        for _, ds in datasets:
            if x_col in ds.data.columns:
                arr = ds.numeric_array(x_col)
                fin = arr[np.isfinite(arr)]
                if fin.size:
                    x_mins.append(float(np.min(fin)))
                    x_maxs.append(float(np.max(fin)))
        global_xmin = min(x_mins) if x_mins else 0.0
        global_xmax = max(x_maxs) if x_maxs else 1.0

        r1, r2, r3, r4 = st.columns([1, 1, 1, 1])
        use_range_clip = r1.checkbox("X 범위 지정", value=False, key="viewer_use_x_clip")
        x_start = r2.number_input("X 시작", value=float(global_xmin), disabled=not use_range_clip, key="viewer_x_start")
        x_end = r3.number_input("X 종료", value=float(global_xmax), disabled=not use_range_clip, key="viewer_x_end")
        zscore_scope = r4.radio(
            "Z-score 기준",
            options=["현재 X 범위", "전체 데이터"],
            disabled=(display_mode == "Raw values"),
            horizontal=True,
            key="viewer_z_scope",
        )

        o1, o2, o3, o4 = st.columns([1, 1, 1, 1])
        dual_y = o1.checkbox(
            "Dual Y-axis 사용",
            value=False,
            disabled=(display_mode == "Z-score 비교"),
            key="viewer_dual_y",
        )
        align_means = o2.checkbox(
            "좌/우 평균 중앙 정렬",
            value=True,
            disabled=(not dual_y or display_mode == "Z-score 비교"),
            key="viewer_align_means",
        )
        downsample_on = o3.checkbox(
            "표시용 피크 보존 다운샘플링",
            value=True,
            help="대용량 시계열 그래프 렌더링 속도를 위해 그래프 표시만 minmax 다운샘플링합니다. 실제 분석(FFT/통계)은 원본 해상도를 사용합니다.",
            key="viewer_downsample",
        )
        legend_pos = o4.selectbox(
            "범례 위치",
            options=["우측 상단", "상단 가로", "숨김"],
            key="viewer_legend_pos",
        )

        right_axis_vars: set[str] = set()
        if dual_y and display_mode == "Raw values" and len(y_cols) >= 2:
            right_axis_vars = set(
                st.multiselect(
                    "오른쪽 Y축(Secondary Y)에 배치할 변수",
                    options=y_cols,
                    default=[y_cols[-1]],
                    format_func=_fmt_var,
                    key="viewer_right_vars",
                )
            )

        color_overrides: dict[int, str] = {}
        with st.expander("Dataset 색상 미세 조정", expanded=False):
            cols_ui = st.columns(min(4, max(1, len(datasets))))
            for idx, (did, ds) in enumerate(datasets):
                default_hex = distinct_dataset_color(idx)
                color_overrides[did] = cols_ui[idx % len(cols_ui)].color_picker(
                    f"{ds.name}", value=default_hex, key=f"viewer_color_{did}"
                )

    if not y_cols:
        st.info("표시할 Y축 변수를 하나 이상 선택하세요.")
        return

    if use_range_clip and x_start >= x_end:
        st.error("X 시작값은 종료값보다 작아야 합니다.")
        return

    x_range = (float(x_start), float(x_end)) if use_range_clip else None

    if x_col == TIME_COLUMN:
        if st.button("현재 선택 X 범위를 분석 범위(Statistics/FFT)로 전달"):
            st.session_state["viewer_pushed_range"] = (
                float(x_start if use_range_clip else global_xmin),
                float(x_end if use_range_clip else global_xmax),
            )
            st.success(
                f"분석 범위가 {st.session_state['viewer_pushed_range'][0]:.3f} ~ "
                f"{st.session_state['viewer_pushed_range'][1]:.3f} s 로 저장되었습니다."
            )

    # ------------------------------------------------------------------
    # 그래프 생성
    # ------------------------------------------------------------------
    use_dual = dual_y and display_mode == "Raw values" and bool(right_axis_vars)
    fig = make_subplots(specs=[[{"secondary_y": True}]]) if use_dual else go.Figure()

    skipped_constant: list[str] = []
    left_stats: list[tuple[float, float, float]] = []
    right_stats: list[tuple[float, float, float]] = []
    left_units: list[str] = []
    right_units: list[str] = []
    export_frames: list[pd.DataFrame] = []

    for ds_idx, (did, ds) in enumerate(datasets):
        if x_col not in ds.data.columns:
            continue
        x_raw = ds.numeric_array(x_col)
        color = color_overrides.get(did, distinct_dataset_color(ds_idx))

        ds_export_cols: dict[str, np.ndarray] = {x_col: x_raw}
        for var_idx, y_col in enumerate(y_cols):
            if y_col not in ds.data.columns:
                continue
            y_raw = ds.numeric_array(y_col)
            ds_export_cols[y_col] = y_raw

            unit = ds.unit(y_col)
            is_right = use_dual and (y_col in right_axis_vars)

            if display_mode == "Z-score 비교":
                ref_rng = x_range if (zscore_scope == "현재 X 범위" and x_range is not None) else None
                try:
                    y_plot_full, mean_v, std_v, count_n = zscore_for_display(
                        x_raw, y_raw, reference_range=ref_rng
                    )
                    label_suffix = f"(Z, μ={mean_v:.3g}, σ={std_v:.3g})"
                except ValueError:
                    skipped_constant.append(f"{ds.name} / {y_col}")
                    continue
            else:
                y_plot_full = y_raw
                label_suffix = f"[{unit}]" if unit else ""

            if downsample_on:
                x_disp, y_disp = prepare_display_data(x_raw, y_plot_full, x_range=x_range)
            else:
                if x_range is not None:
                    mask = np.isfinite(x_raw) & (x_raw >= x_range[0]) & (x_raw <= x_range[1])
                    x_disp, y_disp = x_raw[mask], y_plot_full[mask]
                else:
                    x_disp, y_disp = x_raw, y_plot_full

            fin = y_disp[np.isfinite(y_disp)]
            if fin.size:
                stat_tuple = (float(np.min(fin)), float(np.max(fin)), float(np.mean(fin)))
                if is_right:
                    right_stats.append(stat_tuple)
                    if unit:
                        right_units.append(unit)
                else:
                    left_stats.append(stat_tuple)
                    if unit:
                        left_units.append(unit)

            trace = go.Scatter(
                x=x_disp,
                y=y_disp,
                mode="lines",
                name=f"{ds.name} · {y_col} {label_suffix}".strip(),
                line={"color": color, "dash": PLOTLY_DASHES[var_idx % len(PLOTLY_DASHES)], "width": 1.8},
            )
            if use_dual:
                fig.add_trace(trace, secondary_y=is_right)
            else:
                fig.add_trace(trace)

        exp_df = pd.DataFrame(ds_export_cols)
        if x_range is not None:
            exp_df = exp_df[(exp_df[x_col] >= x_range[0]) & (exp_df[x_col] <= x_range[1])]
        exp_df.insert(0, "Dataset", ds.name)
        export_frames.append(exp_df)

    if skipped_constant:
        st.warning(
            f"상수 또는 유효 변동이 없는 신호 {len(skipped_constant)}개는 Z-score 비교에서 제외되었습니다: "
            + ", ".join(skipped_constant)
        )

    x_unit = datasets[0][1].unit(x_col)
    x_title = f"{x_col} ({x_unit})" if x_unit else x_col
    fig.update_xaxes(title_text=x_title)

    if display_mode == "Z-score 비교":
        fig.update_yaxes(title_text="Standardized value (Z-score, σ)")
    elif use_dual:
        left_title = ", ".join(dict.fromkeys(left_units)) or "Left Y"
        right_title = ", ".join(dict.fromkeys(right_units)) or "Right Y"
        fig.update_yaxes(title_text=left_title, secondary_y=False)
        fig.update_yaxes(title_text=right_title, secondary_y=True)
        if align_means and left_stats and right_stats:
            l_lo = min(s[0] for s in left_stats)
            l_hi = max(s[1] for s in left_stats)
            l_mean = float(np.mean([s[2] for s in left_stats]))
            r_lo = min(s[0] for s in right_stats)
            r_hi = max(s[1] for s in right_stats)
            r_mean = float(np.mean([s[2] for s in right_stats]))
            fig.update_yaxes(range=list(centered_range(l_lo, l_hi, l_mean)), secondary_y=False)
            fig.update_yaxes(range=list(centered_range(r_lo, r_hi, r_mean)), secondary_y=True)
    else:
        y_title = ", ".join(dict.fromkeys(left_units)) or "Value"
        fig.update_yaxes(title_text=y_title)

    legend_cfg: dict[str, object] = {"showlegend": legend_pos != "숨김"}
    if legend_pos == "상단 가로":
        legend_cfg["legend"] = {"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0}

    fig.update_layout(
        template="plotly_white",
        height=560,
        margin={"l": 60, "r": 50, "t": 45, "b": 55},
        hovermode="x unified",
        **legend_cfg,
    )

    st.plotly_chart(
        fig,
        use_container_width=True,
        config={"toImageButtonOptions": {"format": "png", "filename": "tk2_viewer_plot", "scale": 2}},
    )

    # ------------------------------------------------------------------
    # 내보내기 (원본 해상도 Excel/CSV + PNG)
    # ------------------------------------------------------------------
    combined_export = pd.concat(export_frames, ignore_index=True) if export_frames else pd.DataFrame()
    dl1, dl2, dl3 = st.columns(3)
    with dl1:
        st.download_button(
            "선택 데이터 Excel 다운로드 (원본 해상도)",
            data=dataframe_to_excel_bytes(combined_export, sheet_name="ViewerData"),
            file_name="tk2_viewer_data.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            disabled=combined_export.empty,
        )
    with dl2:
        st.download_button(
            "선택 데이터 CSV 다운로드 (원본 해상도)",
            data=dataframe_to_csv_bytes(combined_export),
            file_name="tk2_viewer_data.csv",
            mime="text/csv",
            disabled=combined_export.empty,
        )
    with dl3:
        png_bytes, png_msg = plotly_fig_to_png_bytes(fig)
        if png_bytes:
            st.download_button(
                "그래프 PNG 다운로드",
                data=png_bytes,
                file_name="tk2_viewer_plot.png",
                mime="image/png",
            )
        else:
            st.caption(png_msg or "")
