# TK2 ThermalLab Web - 단계별 개발 계획

## Phase 0. 기존 프로그램 분석 (완료)
- `TK2_Analysis_v0_9_15` 전체 `core/`, `legacy/`, `gui/`, `tests/` 구조 및 의존성 파악
- 기존 테스트 36건 실행 및 통과 확인
- `TK2_ThermalLab_Web` 독립 폴더 구축 및 `core/`, `legacy/excel_converter.py` 원형 복사

## Phase 1. 데이터베이스 구축
- 5개 테이블(`experiments`, `datasets`, `channels`, `measurements`, `analysis_results`) 3NF 설계
- `docs/erd.md`, `docs/database_design.md` 작성
- `database/schema.sql`, `database/connection.py`, `database/repositories.py`, `database/seed.sql` 구현
- 합성 샘플 데이터(각 주요 테이블 최소 10건 이상 + 기지 주파수 FFT 검증용 합성 신호) 생성기 및 DB CRUD/무결성 테스트 작성

## Phase 2. 웹 기반 데이터 관리
- `.streamlit/config.toml`, `.streamlit/secrets.toml.example`, `app.py` 메인 레이아웃 및 사이드바 네비게이션 구현
- `pages/dashboard.py`: 실제 SQL 집계 기반 KPI 및 실험 조건 분포 시각화
- `pages/experiment_manager.py`: 키워드/날짜/운전조건 다중 범위 검색, 등록/수정(유효성 검사), 삭제 전 참조 무결성 확인
- `pages/dataset_manager.py`: LabVIEW 원본 `.xls`, 변환 `.xlsx`, `.csv` 업로드/미리보기, 변환 Excel 다운로드, TiDB 저장/수정/삭제

## Phase 3. 기본 분석 엔진 연동
- `services/analysis_service.py`, `services/export_service.py` 어댑터 구현
- `pages/data_viewer.py`: 다중 Dataset/변수 오버레이, Dual Y-axis(평균 정렬), Raw vs Z-score 표시, 표시용 다운샘플링, CSV/Excel/PNG 내보내기
- `pages/statistics.py`: `StatisticsAnalyzer` 연동, DB 저장 및 Excel 다운로드
- `pages/fft_analysis.py`: `FFTAnalyzer` (FFT & Moving FFT) 연동, 주파수/주기 축 전환, Peak 표시, DB 저장 및 Excel 다운로드
- `pages/result_manager.py`: DB 저장 분석 결과 검색, 상세보기, 제목/메모 수정, 삭제, 기존 설정 기반 재분석, Excel 다운로드
- `pages/about.py`: 시스템 아키텍처, ERD, 버전 및 향후 계획 안내

## Phase 4. 검증 및 과제 제출 준비
- 기존 `TK2_Analysis_v0_9_15` 결과와 웹 어댑터 결과 수치 일치 회귀 테스트
- DB CRUD, 트랜잭션 롤백, 참조 무결성, 입력 유효성 검증 테스트
- `docs/test_report.md`, `docs/deployment_guide.md`, `README.md`, `requirements.txt`, `.gitignore` 최종 정리
- QR코드 생성 유틸리티/안내 및 Streamlit Community Cloud 배포 준비

## Phase 5. 고급 분석 기능 확장
- `pages/advanced_analysis.py`: Batch FFT, Phase / Delay, Spatial Phase, Band Tracking, Frequency–Condition Map, Modulation / Envelope 연동 및 결과 저장
