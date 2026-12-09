# TK2 ThermalLab Web

**웹 기반 열수력 실험 데이터 관리 및 분석 시스템**  
*(Web-based Thermal-Hydraulic Experimental Data Management and Analysis System)*

`TK2_Analysis_v0_9_15` 데스크톱 프로그램의 검증된 수치 계산·신호 분석·열수력 물성치 변환 엔진을 유지하면서, **Streamlit + Plotly** 기반 웹 인터페이스와 **TiDB Cloud** 클라우드 관계형 데이터베이스를 결합한 연구용 플랫폼입니다.

- **공개 웹사이트 URL**: https://thermaldataweb-xngbzpd24ursrkgwz5btuz.streamlit.app/
- **GitHub 저장소 URL**: https://github.com/Yunbada/Thermal_Data_Web
- **접속 QR코드**: [tk2_thermallab_qr.png](assets/tk2_thermallab_qr.png)

---

## 주요 기능

1. **Dashboard**: TiDB Cloud 실시간 SQL 집계를 통한 실험·Dataset·채널·측정값·분석 결과 현황 및 운전조건 분포 시각화
2. **Experiment Manager**: 실험 조건(열출력, 시스템 절대압력, 질량유속, 입구 과냉각도, 예열기 상태) 키워드/날짜/다중 범위 검색, 등록/수정(유효성 검사, 미상값 `NULL` 처리), 참조 무결성 확인 삭제
3. **Dataset Manager**: LabVIEW 원본 `.xls`(탭 구분 텍스트 + 게이지→절대압력 보정 + IAPWS97 열수력 계산), 변환 `.xlsx`, `.csv` 업로드/미리보기, 변환 Excel 다운로드, TiDB 트랜잭션 일괄 저장
4. **Data Viewer**: 다중 Dataset 시계열 비교, Dual Y-axis(평균 중앙 정렬), Raw vs Z-score 비교(표시 전용), 피크 보존 다운샘플링, 원본 해상도 Excel/CSV/PNG 내보내기
5. **Statistics**: `StatisticsAnalyzer` 기반 기술통계량 계산, 시각화, DB 저장 및 Excel/CSV 내보내기
6. **FFT / Moving FFT**: `FFTAnalyzer` 기반 주파수/주기 스펙트럼, 지배 주파수/주기 검출, Moving FFT 시간 추적, DB 저장 및 내보내기
7. **Advanced Analysis**: Batch FFT, Phase / Delay, Spatial Phase, Band Tracking, Frequency–Condition Map, Modulation / Envelope
8. **Result Manager**: DB 저장 분석 결과 검색, 설정/요약/테이블 상세보기, 제목/메모 수정, 삭제, 저장된 설정 기반 재분석 및 Excel 다운로드
9. **About**: 시스템 아키텍처, ERD, 기술 스택 및 공개 URL QR코드 생성기

---

## 프로젝트 구조

```text
TK2_ThermalLab_Web/
├── app.py                     # Streamlit 메인 엔트리포인트 및 사이드바 네비게이션
├── requirements.txt           # 클라우드 배포용 라이브러리 버전 명세
├── .streamlit/
│   ├── config.toml            # 밝은 연구용 테마 및 업로드 설정
│   └── secrets.toml.example   # TiDB Cloud 접속 정보 예시
├── core/                      # TK2_Analysis_v0_9_15 핵심 분석 엔진 (수치 알고리즘 원형 보존)
├── legacy/
│   └── excel_converter.py     # LabVIEW 원본 XLS 변환 및 IAPWS97 열수력 상태 계산기
├── database/
│   ├── schema.sql             # TiDB / MySQL 8.0 호환 5개 테이블 DDL (3NF, PK/FK)
│   ├── seed.sql               # 과제/데모용 합성(Synthetic) 샘플 SQL
│   ├── seed_data.py           # 합성 샘플 데이터 및 검증용 FFT/통계 시딩 모듈
│   ├── connection.py          # PyMySQL + SQLAlchemy TLS 연결 관리
│   └── repositories.py        # CRUD, 트랜잭션, 참조 무결성 검증 리포지토리
├── services/                  # 웹 UI와 Core/DB를 연결하는 어댑터 계층
├── pages/                     # 9개 Streamlit 메뉴 페이지
├── sample_data/               # 테스트용 합성 .xlsx, .csv, LabVIEW 원본 .xls 파일
├── tests/                     # DB 무결성, 회귀 동일성, 파서 및 웹 모듈 테스트
└── docs/                      # 요구사항, 설계서, ERD, CRUD SQL, 테스트 및 배포 가이드
```

---

## 로컬 실행 가이드

### 1. 패키지 설치
```bash
cd TK2_ThermalLab_Web
pip install -r requirements.txt
```

### 2. TiDB Cloud 연결 설정
`.streamlit/secrets.toml.example`을 복사하여 `.streamlit/secrets.toml`을 생성하고 TiDB Cloud 접속 정보를 입력합니다. (주의: `.streamlit/secrets.toml`은 `.gitignore`에 포함되어 있으며 절대 GitHub에 업로드하지 마세요.)

```toml
[database]
DB_HOST = "gateway01.<region>.prod.aws.tidbcloud.com"
DB_PORT = 4000
DB_USER = "<prefix>.root"
DB_PASSWORD = "<your_password>"
DB_NAME = "tk2_thermallab"
DB_SSL_VERIFY = true
```

### 3. 앱 실행 및 DB 초기화
```bash
streamlit run app.py
```
앱 실행 후 좌측 사이드바에서:
1. **DB 연결 테스트** 클릭
2. **테이블 스키마 생성** 클릭 (`database/schema.sql` 자동 실행)
3. **Synthetic Demo 데이터 적재** 클릭 (10건 이상의 합성 실험/Dataset/채널/측정값/분석 결과 적재)

---

## 테스트 실행

```bash
cd TK2_ThermalLab_Web
pytest tests -v
```
- `tests/test_database.py`: 실험/Dataset/분석 결과 CRUD, 유효성 검사, 중복 타임스탬프·NULL 보존, 트랜잭션 롤백, 참조 무결성, 샘플 시딩(>=10건) 검증
- `tests/test_regression_equivalence.py`: 원본 `TK2_Analysis_v0_9_15` 엔진과 웹 어댑터 결과 수치 일치(atol=1e-12) 및 `.xlsx`/`.csv`/원본 `.xls` 파싱 검증

---

## 문서 목록
- [요구사항 명세서](docs/requirements.md)
- [데이터베이스 설계서 및 테이블 정의서](docs/database_design.md)
- [데이터베이스 ERD](docs/erd.md)
- [주요 CRUD 및 검색 SQL](docs/crud_queries.sql)
- [단계별 개발 계획](docs/implementation_plan.md)
- [테스트 및 검증 보고서](docs/test_report.md)
- [TiDB Cloud & Streamlit Community Cloud 배포 가이드](docs/deployment_guide.md)
