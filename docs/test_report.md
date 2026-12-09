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

### 3.2 TiDB Cloud `ONLY_FULL_GROUP_BY` 오류 (Error 1055)
- **증상**: `Experiment Manager` ~ `Result Manager` 진입 시 `DatasetRepository.list_datasets()`에서 `(1055, "Expression #12 of SELECT list is not in GROUP BY clause ... sql_mode=only_full_group_by")` 발생.
- **원인**: TiDB는 MySQL 8.0과 달리 조인된 테이블의 PK 기준 `GROUP BY d.dataset_id`에서 비집계 컬럼(`e.experiment_name`, `e.experiment_date`)의 함수적 종속성을 허용하지 않음.
- **조치**: [repositories.py](file:///c:/Users/dbseh/OneDrive/Desktop/학교/데이터베이스/SQL_JNU/과제2/TK2_ThermalLab_Web/database/repositories.py) 내 `list_datasets()`, `ExperimentRepository.search()`, `DashboardRepository` 집계 쿼리를 `GROUP BY` 대신 스칼라 서브쿼리로 재작성하고, `fft_analysis.py` 저장 시 `variables` 키 누락도 함께 보완함.
- **재검증**: 실 TiDB Cloud 연결 상태에서 `AppTest`로 9개 전체 페이지 진입 및 주요 분석 버튼 실행이 오류 없이 통과함을 확인.

---

## 4. 클라우드 배포 및 남은 확인 항목
1. **TiDB Cloud 원격 서버 연결 및 초기화**: 사용자 TiDB Cloud 클러스터에 스키마(`5 Tables`) 및 `Synthetic Demo` 데이터 적재 완료.
2. **GitHub 업로드 및 Streamlit Community Cloud 공개 배포**:
   - GitHub 저장소: `https://github.com/Yunbada/Thermal_Data_Web`
   - 공개 웹사이트 URL: `https://thermaldataweb-xngbzpd24ursrkgwz5btuz.streamlit.app/` (접속 동작 확인 완료)
   - 접속 QR코드 생성: `assets/tk2_thermallab_qr.png`

