# TK2 ThermalLab Web - 테스트 및 검증 보고서

## 1. 검증 환경
- **OS**: Windows (PowerShell 5.1)
- **Python**: `3.15.0` (64-bit)
- **주요 패키지**: `streamlit 1.68.0`, `plotly 7.2.0`, `pandas 3.0.6`, `numpy 2.5.3`, `scipy 1.18.1`, `iapws 1.5.5`, `openpyxl 3.1.5`, `sqlalchemy 2.1.10`, `PyMySQL 1.2.3`, `qrcode 8.2`, `pytest 9.2.0`

---

## 2. 수행된 테스트 및 결과 요약

| 구분 | 대상 | 실행 방법 | 결과 | 비고 |
|---|---|---|---|---|
| 기존 프로그램 보존 검증 | `TK2_Analysis_v0_9_15/tests/` | `pytest tests -v` | **36 passed** | 원본 코드 수정 없이 전체 통과 |
| 웹 프로젝트 문법 컴파일 | `TK2_ThermalLab_Web/` 전체 | `python -m compileall -q .` | **통과 (오류 0건)** | - |
| 데이터베이스 계층 테스트 | `tests/test_database.py` (4건) | `pytest tests/test_database.py -v` | **4 passed** | SQLite FK-ON 메모리 엔진으로 DDL·CRUD·유효성·중복 타임스탬프·NULL 보존·롤백·참조 무결성·시딩(>=10건) 검증 |
| 수치 알고리즘 회귀·파일 파서·모듈 임포트 | `tests/test_regression_equivalence.py` (3건) | `pytest tests/test_regression_equivalence.py -v` | **3 passed** | 원본 `TK2_Analysis_v0_9_15`와 `Statistics`, `FFT`, `Moving FFT`, `Phase / Delay` `atol=1e-12` 일치, 기지 주파수(3.07 Hz)·AM 변조 주기(30 s) 복원, `.xlsx`/`.csv`/원본 `.xls` 파싱 및 전체 페이지 임포트 통과 |
| Streamlit 웹 서버 기동 | `app.py` (`127.0.0.1:8599`) | 로컬 Uvicorn/Streamlit 기동 후 HTTP 프로브 | **HEALTH=200 ok, ROOT=200** | 기동 및 정상 응답 확인 후 종료 |

---

## 3. 발견된 오류 및 해결 기록

### 3.1 Pandas 3.0 `StringDtype` 호환성 오류 (LabVIEW 원본 `.xls` 변환 시)
- **증상**: `pandas 3.0.6` 환경에서 `legacy/excel_converter.py`의 `ThermalColumnAppender`, `DifferentialPressureColumnAppender`, `ThermalHydraulicStateColumnAppender` 실행 시 `TypeError: Invalid value for dtype 'str'. Value should be a string or missing value (or array of those).` 발생.
- **원인**: `pandas 3.0`부터 `df[col] = ""` 또는 `df.insert(..., "")`가 기존 `object` dtype 대신 `StringDtype`을 생성하므로, 이후 데이터 행에 `float` 계산 Series를 대입할 때 타입 오류 발생.
- **조치**: 원본 `TK2_Analysis_v0_9_15`는 보존하고, 웹 프로젝트 사본인 `TK2_ThermalLab_Web/legacy/excel_converter.py`의 해당 3개 클래스에서 빈 문자열 초기화 시 `pd.Series("", index=result.index, dtype="object")`를 명시하도록 수정.
- **재검증**: `Synthetic_Demo_LabVIEW_Raw.xls` 파싱 재실행 결과 `raw_xls 401 rows x 35 cols`로 IAPWS97 열수력 계산까지 정상 완료됨을 확인.

---

## 4. 미실행 항목 (외부 계정·인증 필요)
아래 항목은 사용자의 실제 TiDB Cloud 접속 정보, GitHub 저장소 및 Streamlit Community Cloud 계정이 필요하므로 로컬 자동 검증 범위에서 제외되었습니다.

1. **실제 TiDB Cloud 원격 서버 연결 테스트**: `.streamlit/secrets.toml`에 `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` 입력 후 사이드바의 **DB 연결 테스트 → 테이블 스키마 생성 → Synthetic Demo 데이터 적재** 실행 필요.
2. **GitHub 업로드 및 Streamlit Community Cloud 공개 배포 확인**: 사용자 확인 후 저장소 푸시 및 클라우드 공개 URL 접속·QR코드 생성 확인 필요.
