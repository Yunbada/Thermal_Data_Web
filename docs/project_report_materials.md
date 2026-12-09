# TK2 ThermalLab Web - 최종 프로젝트 구현 보고서 정리 자료

이 문서는 최종 프로젝트 구현 보고서 작성 시 바로 활용할 수 있도록 프로젝트 개요, 데이터베이스 설계 근거, AI 활용 개발 과정, 트러블슈팅 및 제출 산출물 목록을 정리한 자료입니다.

---

## 1. 배포 및 제출 핵심 정보
- **프로젝트명**: TK2 ThermalLab (웹 기반 열수력 실험 데이터 관리 및 분석 시스템)
- **공개 웹사이트 URL**: https://thermaldataweb-xngbzpd24ursrkgwz5btuz.streamlit.app/
- **GitHub 저장소 URL**: https://github.com/Yunbada/Thermal_Data_Web
- **웹사이트 접속 QR코드**: `assets/tk2_thermallab_qr.png`

---

## 2. 데이터베이스 설계 요약 (TiDB Cloud / 5 Tables / 3NF)
- **엔티티 구성**: `experiments`, `datasets`, `channels`, `measurements`, `analysis_results`
- **1:N 관계 및 외래키(FK) 정책**:
  - `experiments` (1) : `datasets` (N) — `fk_datasets_experiment` (`ON DELETE RESTRICT ON UPDATE CASCADE`)
  - `datasets` (1) : `channels` (N) — `fk_channels_dataset` (`ON DELETE CASCADE ON UPDATE CASCADE`) + `UNIQUE(dataset_id, channel_name)`
  - `channels` (1) : `measurements` (N) — `fk_measurements_channel` (`ON DELETE CASCADE ON UPDATE CASCADE`) + `(channel_id, time_s)` 인덱스
  - `datasets` (1) : `analysis_results` (N) — `fk_analysis_results_dataset` (`ON DELETE RESTRICT ON UPDATE CASCADE`)
- **제3정규형(3NF) 적용 근거**:
  1. 실험 운전 조건(설정 열출력·압력·질량유속·입구 과냉각도)은 `experiments`에만 저장하고 `datasets`에 중복 저장하지 않음(이행적 종속 제거).
  2. 채널 단위·센서 위치·파생 여부는 `channels`에만 저장하고 시계열 수치(`measurements`)와 분리.
  3. 평균/표준편차/RMS 등 계산 가능한 통계값은 기본 데이터 테이블에 중복 저장하지 않고 동적 계산하거나 분석 이력 스냅샷(`analysis_results`)으로 분리.
  4. 미상 운전 조건 설정값은 `0`으로 대체하지 않고 `NULL`로 저장하여 실제 `0`과 구분.
  5. 기존 프로그램의 중복 타임스탬프 보존 규칙을 따르기 위해 `measurements`에 `sample_index`를 두어 원본 행을 덮어쓰지 않고 보존.

---

## 3. AI 활용 개발 과정 및 오류 해결 사례
- **AI 개발 도구**: Antigravity 2.0 (Phase 0 분석 → Phase 1 DB 설계·시딩 → Phase 2 CRUD 웹 → Phase 3 기본 분석 → Phase 4 검증·배포 → Phase 5 고급 분석 순차 진행)
- **알고리즘 보존 전략**: 원본 `TK2_Analysis_v0_9_15/core/` 및 `legacy/excel_converter.py`의 GUI 비의존성을 검증한 후, 수치 계산 함수를 수정하지 않고 `services/` 어댑터를 통해 직접 호출하고 `atol=1e-12` 회귀 테스트로 동일성을 검증함.
- **발생한 오류 및 해결 과정**:
  1. **Pandas 3.0 `StringDtype` 호환성 오류**: `pandas 3.0.6`에서 `legacy/excel_converter.py`의 빈 문자열 초기화(`""`)가 `StringDtype`을 만들어 이후 float 계산 결과 대입 시 `TypeError` 발생 → 사본(`TK2_ThermalLab_Web/legacy/excel_converter.py`)에서 `pd.Series("", index=..., dtype="object")`를 명시하여 해결.
  2. **Windows 탐색기 확장자 숨김으로 인한 `secrets.toml.txt` 문제**: `.streamlit/secrets.toml` 대신 `.txt`가 붙어 Streamlit이 설정을 읽지 못하는 문제를 확인하고 `secrets.toml`로 수정하여 TiDB Cloud TLS 연결 성공.
  3. **로컬/클라우드 Python PATH 및 패키지 버전 차이**: Windows Store `python` 별칭 충돌을 피해 Python 인터프리터 직접 지정으로 실행 검증 완료, 클라우드 환경 호환을 위해 `requirements.txt`에 범위 버전 명시.

---

## 4. 웹사이트 화면 캡처 권장 목록 (보고서 첨부용)
1. **Dashboard**: 전체 KPI 카드(실험 10건, Dataset 10건, 채널 180개, 측정값, 분석 결과) 및 열출력/압력-질량유속 분포 그래프
2. **Experiment Manager**: 다중 조건 검색 결과 테이블 및 신규 등록/참조 무결성 삭제 확인 창
3. **Dataset Manager**: LabVIEW `.xls`/`.xlsx`/`.csv` 업로드 미리보기 및 채널 메타데이터
4. **Data Viewer**: 다중 Dataset 오버레이, Dual Y-axis 또는 Z-score 비교 그래프
5. **FFT / Moving FFT**: 지배 주파수(예: 3.07 Hz) 스펙트럼 Peak 마커 및 Moving FFT 그래프
6. **Result Manager**: DB 저장 분석 목록, 설정 상세, 저장 설정 기반 재분석 화면
7. **About**: 시스템 구성도 및 접속 URL QR코드

---

## 5. 향후 개선 사항
- 연구자 로그인 및 역할 기반 접근 제어(RBAC)를 통한 공개 데모 데이터와 내부 연구 데이터 분리
- 다중 Dataset 통합 고급 분석(Frequency–Condition Map 등)의 관계형 결과 테이블 확장
- 고속카메라 영상/이미지 유동양식 라벨과 센서 시계열 구간의 타임스탬프 동기화 저장
