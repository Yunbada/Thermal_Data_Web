from __future__ import annotations

from io import BytesIO
from typing import Any

import pandas as pd

from core.result_store import _excel_safe, _safe_sheet_name


def dataframe_to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8-sig")


def dataframe_to_excel_bytes(df: pd.DataFrame, sheet_name: str = "Data") -> bytes:
    buf = BytesIO()
    used: set[str] = set()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name=_safe_sheet_name(sheet_name, used), index=False)
    return buf.getvalue()


def analysis_record_to_excel_bytes(
    *,
    analysis_type: str,
    title: str,
    dataset_name: str,
    range_text: str,
    settings: dict[str, Any],
    tables: dict[str, pd.DataFrame],
    notes: str = "",
    created_text: str = "",
) -> bytes:
    buf = BytesIO()
    used: set[str] = set()
    summary_rows = [
        ("Analysis Type", analysis_type),
        ("Title", title),
        ("Dataset", dataset_name),
        ("Range", range_text),
        ("Created", created_text),
        ("Notes", notes),
    ]
    summary_df = pd.DataFrame([(k, _excel_safe(v)) for k, v in summary_rows], columns=["Field", "Value"])
    settings_df = pd.DataFrame(
        [(str(k), _excel_safe(v)) for k, v in settings.items()],
        columns=["Setting", "Value"],
    )

    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        summary_df.to_excel(writer, sheet_name=_safe_sheet_name("Summary", used), index=False)
        settings_df.to_excel(writer, sheet_name=_safe_sheet_name("Settings", used), index=False)
        for name, frame in tables.items():
            if frame is None:
                continue
            frame.to_excel(writer, sheet_name=_safe_sheet_name(str(name), used), index=False)

    return buf.getvalue()


def plotly_fig_to_png_bytes(fig: Any) -> tuple[bytes | None, str | None]:
    try:
        png_bytes = fig.to_image(format="png", scale=2)
        return png_bytes, None
    except Exception as exc:
        return None, (
            f"서버 측 PNG 렌더링을 사용할 수 없습니다({exc}). "
            "그래프 우측 상단의 카메라 아이콘(Download plot as a png)을 사용하면 즉시 PNG로 저장됩니다."
        )
