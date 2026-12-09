from __future__ import annotations

from io import BytesIO
import qrcode
import streamlit as st
from sqlalchemy.engine import Engine

from pages.ui_shared import render_page_header


def render(engine: Engine | None) -> None:
    render_page_header(
        "About TK2 ThermalLab",
        "웹 기반 열수력 실험 데이터 관리 및 분석 시스템 아키텍처, ERD, 기술 스택 및 QR 코드 도구를 안내합니다.",
        engine,
    )

    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown(
            """
            ### 1. 프로젝트 개발 목적
            **TK2 ThermalLab**은 기존 데스크톱 응용프로그램 `TK2_Analysis_v0_9_15`의 검증된 열수력 변환 및 신호·주파수 분석 엔진을 그대로 유지하면서,
            **Streamlit** 웹 인터페이스와 **TiDB Cloud** 클라우드 관계형 데이터베이스를 결합하여 실험 데이터와 분석 결과를 체계적으로 관리·재현할 수 있는 연구용 플랫폼입니다.

            ### 2. 기존 `TK2_Analysis_v0_9_15`와의 관계
            - **원본 보존**: 기존 PySide6 데스크톱 프로그램 및 코드는 수정·삭제하지 않고 원형 유지
            - **알고리즘 동일성**: `core/` (FFT, Moving FFT, Batch FFT, Statistics, Phase/Delay, Spatial Phase, Band Tracking, Frequency–Condition, Modulation/Envelope) 및 `legacy/excel_converter.py` (게이지→절대압력 보정 +98/+81.5 kPa, IAPWS97 포화온도/과냉각도/무차원수 계산) 수치 알고리즘을 직접 호출
            - **웹 전환**: PySide6/pyqtgraph 의존성을 제거하고 Plotly 인터랙티브 그래프 및 클라우드 DB 영속 계층으로 대체

            ### 3. 시스템 아키텍처
            ```
            [Browser / Streamlit UI (pages/)]
                        │
                        ▼
            [Service Adapters (services/)]
              ├── conversion_service  ──▶ legacy/excel_converter.py + core/excel_loader.py
              ├── dataset_service     ──▶ core/dataset.py
              ├── analysis_service    ──▶ core/*_engine.py (IAPWS97 / SciPy / NumPy)
              └── export_service      ──▶ OpenPyXL / CSV / Plotly PNG
                        │
                        ▼
            [Database Repository Layer (database/)]
              └── PyMySQL + SQLAlchemy (TLS) ──▶ TiDB Cloud (5 Tables, 3NF)
            ```
            """
        )

    with c2:
        st.markdown(
            """
            ### 4. 프로그램 버전 & 기술 스택
            - **웹 플랫폼 버전**: `TK2 ThermalLab Web v1.0.0`
            - **코어 분석 엔진 버전**: `TK2 Analysis v0.9.15`
            - **웹 프레임워크**: Streamlit + Plotly
            - **데이터베이스**: TiDB Cloud (MySQL 8.0 호환, TLS)
            - **DB 드라이버**: PyMySQL, SQLAlchemy
            - **수치·물성치**: NumPy, Pandas, SciPy, IAPWS97, OpenPyXL

            ### 5. 지원하는 분석 기능
            - **기본**: 시계열 Viewer (Dual Y-axis, Z-score 비교, 피크 보존 다운샘플링), Statistics, FFT / Moving FFT
            - **고급**: Batch FFT, Phase / Delay, Spatial Phase, Band Tracking, Frequency–Condition Map, Modulation / Envelope
            """
        )

        st.markdown("### 6. 접속 URL QR코드 생성기")
        default_url = "https://tk2-thermallab.streamlit.app"
        target_url = st.text_input("공개 웹사이트 또는 GitHub URL 입력", value=default_url, key="about_qr_url")
        if target_url.strip():
            qr = qrcode.QRCode(version=2, box_size=8, border=2)
            qr.add_data(target_url.strip())
            qr.make(fit=True)
            img = qr.make_image(fill_color="#0F2942", back_color="white")
            buf = BytesIO()
            img.save(buf, format="PNG")
            st.image(buf.getvalue(), caption=f"QR Code: {target_url.strip()}", width=210)
            st.download_button(
                "QR코드 PNG 다운로드",
                data=buf.getvalue(),
                file_name="tk2_thermallab_qr.png",
                mime="image/png",
            )

    st.markdown("---")
    st.markdown("### 7. 데이터베이스 ERD 요약 (5개 테이블 · 제3정규형 · 1:N 관계)")
    st.markdown(
        """
        - **`experiments`** (1) ──▶ **`datasets`** (N) : 실험 운전 조건(설정값)과 데이터 파일 분리 (`ON DELETE RESTRICT`)
        - **`datasets`** (1) ──▶ **`channels`** (N) : 데이터셋 내 측정/파생 채널 메타데이터 및 단위 관리 (`UNIQUE(dataset_id, channel_name)`)
        - **`channels`** (1) ──▶ **`measurements`** (N) : 시간별 측정값 저장 (`sample_index`로 중복 타임스탬프 원본 보존, `(channel_id, time_s)` 인덱스)
        - **`datasets`** (1) ──▶ **`analysis_results`** (N) : 실행 설정 JSON, 결과 테이블 스냅샷, 엔진 버전 및 메모 관리 (`ON DELETE RESTRICT`)

        ### 8. 향후 개발 계획
        - 연구자 인증(Auth) 및 실험실 내부/공개 데모 워크스페이스 분리
        - 다중 Dataset 통합 고급 분석 결과의 관계형 스냅샷 확장
        - 영상/이미지 관측 데이터(고속카메라 유동양식)와 센서 시계열 동기화
        """
    )
