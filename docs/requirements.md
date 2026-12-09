# TK2 ThermalLab Web - 요구사항 명세서 (Phase 0 분석 기반)

## 1. 프로젝트 개요
- **프로젝트명**: TK2 ThermalLab
- **국문명**: 웹 기반 열수력 실험 데이터 관리 및 분석 시스템
- **영문명**: Web-based Thermal-Hydraulic Experimental Data Management and Analysis System
- **기반 프로그램**: `TK2_Analysis_v0_9_15` (데스크톱 PySide6/pyqtgraph 응용프로그램)

## 2. 기존 프로그램(`TK2_Analysis_v0_9_15`) 분석 결과

### 2.1 재사용 가능한 Core / Legacy 모듈 (GUI 비의존성 확인 완료)
`core/*.py` 및 `legacy/excel_converter.py` 전체를 검사한 결과, `PySide6` 및 `pyqtgraph`에 대한 직접 의존성이 **전혀 없음**을 확인하였다. 기존 단위 테스트 36건도 모두 통과하였다.

| 모듈 | 주요 역할 | 웹 전환 전략 |
|---|---|---|
| `core/dataset.py` | `Dataset` 데이터 모델 (`TIME_COLUMN="시간"`, `numeric_array`, `filtered`, `time_range`) | 그대로 재사용 + DB 측정 데이터로부터 `Dataset` 객체를 복원하는 어댑터 추가 |
| `core/dataset_manager.py` | 복수 `Dataset` 및 색상/선 스타일 관리 | 웹 세션 및 DB 선택 목록과 연동 |
| `core/excel_loader.py` | 변환 XLSX(1행 변수명, 2행 단위, 선택적 3행 `Avg`, 4행~ 데이터) 및 원본 XLS 로드 | 업로드 바이트/임시파일 기반 어댑터로 감싸 웹 업로드 처리 |
| `legacy/excel_converter.py` | LabVIEW 탭 구분 `.xls` 파싱(UTF-8/CP949), 게이지→절대압력 보정(+98 / +81.5 kPa), IAPWS97 기반 `T_sat`, `T_sub`, `Outlet T_sat`, `Outlet T_sub`, `TK2 DP_inout` 및 열수력 상태 변수 계산 | 계산 로직 수정 없이 직접 호출 |
| `core/statistics_engine.py` | `StatisticsAnalyzer` (N, Mean, Std(ddof=1), RMS, Min, Max, Peak-to-Peak) | 직접 호출 후 결과 Table 및 DB 저장 |
| `core/fft_engine.py` | `FFTAnalyzer`, `FFTSettings`, `MovingFFTResult` (등간격 보간, 중복 시간 평균, detrend, window, `2*abs(X)/sum(w)`, parabolic peak refinement) | 직접 호출 + Plotly 스펙트럼/Moving FFT 시각화 |
| `core/batch_fft.py` | `BatchFFTAnalyzer` (다중 Dataset/변수 일괄 FFT) | 직접 호출 |
| `core/phase_engine.py` | `PhaseAnalyzer` (정확 주파수 복소 투영, `[-T/2, T/2)` wrapped delay, cross-correlation, Welch coherence) | 직접 호출 |
| `core/spatial_phase.py` | `SpatialPhaseAnalyzer` (센서 물리 순서 기반 phase unwrapping, cycle order) | 직접 호출 |
| `core/band_tracking.py` | `BandTrackingAnalyzer` (이동창 대역 RMS, robust P2P, band power ratio, 위상/일관성) | 직접 호출 |
| `core/frequency_condition.py` | `FrequencyConditionAnalyzer` (운전조건 구간별 이동창 스펙트럼 통계 및 2D 히트맵) | 직접 호출 |
| `core/modulation_analysis.py` | `ModulationAnalyzer` (Butterworth 대역통과 + Hilbert 포락선 + 장주기 변조 FFT) | 직접 호출 |
| `core/viewer_render.py` | `prepare_display_data` (peak-preserving `minmax_downsample`), `zscore_for_display` | Plotly 그래프 표시용 다운샘플링/Z-score 정규화에 직접 재사용 |
| `core/axis_utils.py`, `core/plot_style.py` | Dual-Y 평균 정렬(`centered_range`), Dataset 색상/선 스타일 | Plotly 축 범위 및 trace 스타일링에 활용 |
| `core/result_store.py`, `core/project_store.py` | `AnalysisRecord`, JSON 직렬화 및 Excel 내보내기 규칙 | TiDB `analysis_results` 저장/복원 및 Excel export 어댑터로 확장 |

### 2.2 웹 전환 시 변경이 필요한 부분
1. **`gui/` (15개 PySide6 파일)**: Streamlit 웹 UI(`pages/`)와 Plotly 인터랙티브 차트로 전면 대체.
2. **파일 입력/저장**: 로컬 `QFileDialog` 대신 `st.file_uploader` 및 `st.download_button` 사용 (Windows 전용 경로 및 사용자 홈 경로 의존성 제거).
3. **영속성 계층**: 인메모리 `DatasetManager` / `ResultStore`를 TiDB Cloud 5개 테이블(`experiments`, `datasets`, `channels`, `measurements`, `analysis_results`)과 연동하여 브라우저 새로고침/서버 재시작 이후에도 데이터와 분석 이력이 유지되도록 구현.
4. **중복 타임스탬프 처리 원칙**: 기존 분석 엔진(`fft_engine`, `phase_engine` 등)은 원본 `Dataset.data` 행을 보존하고 분석 시점에만 동일 시간 평균을 취하며, `StatisticsAnalyzer`는 전체 유효 행을 그대로 사용한다. 따라서 DB `measurements` 테이블도 `(channel_id, time_s)`에 UNIQUE 제약을 두지 않고 `sample_index`를 함께 저장하여 원본 행 무결성을 보존한다.

## 3. 핵심 비기능·보안·제출 요구사항
- TiDB Cloud(MySQL 호환, TLS 필수) 실DB 연동, 파라미터 바인딩으로 SQL Injection 방지
- Secrets/환경변수 분리 (`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `DB_SSL_CA` 등)
- 공개 과제용 데이터는 합성(Synthetic/Demo) 데이터만 사용하며 실제 미공개 연구자료와 명확히 구분
- 원본 `TK2_Analysis_v0_9_15` 폴더 보존
