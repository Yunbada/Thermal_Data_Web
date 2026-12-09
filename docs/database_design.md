# TK2 ThermalLab 데이터베이스 설계서 및 테이블 정의서

## 1. 설계 개요
- **DBMS**: TiDB Cloud (MySQL 8.0 호환 분산 관계형 데이터베이스, TLS 연결)
- **설계 목표**:
  1. 실험 운전 조건(설정값)과 실제 센서 시계열 측정값의 명확한 분리
  2. 제3정규형(3NF)을 만족하는 정규화 구조
  3. 참조 무결성(`PK`/`FK`) 및 대량 시계열 조회 성능 보장
  4. 기존 `TK2_Analysis_v0_9_15`의 원본 데이터 보존 규칙(중복 시간행 유지, 결측값 `NULL` 처리) 준수

---

## 2. 정규화(1NF → 2NF → 3NF) 검토 근거

### 제1정규형 (1NF)
- 모든 컬럼은 원자값(Atomic Value)만 저장하며 반복 그룹(예: 한 행에 `T1, T2, ..., T52`를 가변 컬럼으로 나열)을 `channels`와 `measurements` 테이블로 분리하여 제거하였다.
- `analysis_results`의 `settings_json`, `result_json`은 분석 종류(Statistics, FFT, Moving FFT, Phase 등)마다 스키마가 상이한 비정형 분석 결과 페이로드이므로 직렬화 JSON으로 저장하되, 검색/필터링에 필요한 속성(`analysis_type`, `analysis_title`, `start_time_s`, `end_time_s`, `dataset_id`)은 원자 컬럼으로 분리하였다.

### 제2정규형 (2NF)
- 모든 5개 테이블이 단일 대리키(`experiment_id`, `dataset_id`, `channel_id`, `measurement_id`, `result_id`)를 기본키(PK)로 사용하므로 부분 함수적 종속(Partial Functional Dependency)이 발생하지 않는다.
- 복합키 후보였던 `(dataset_id, channel_name)` 및 `(channel_id, sample_index)`의 경우, 단위(`unit`)·센서위치(`sensor_position`) 등 채널 메타데이터는 `channels`에만 두고, 시간별 수치(`time_s`, `measured_value`)는 `measurements`에만 두어 중복을 제거하였다.

### 제3정규형 (3NF)
- 모든 비주요 속성(Non-key Attribute)은 오직 각 테이블의 PK에만 직접 종속되며, 이행적 함수 종속(Transitive Dependency)을 제거하였다.
  - **실험 조건 vs 데이터셋 분리**: `heating_power_kw`, `system_pressure_kpa_abs`, `mass_flux`, `inlet_subcooling_c` 등 실험 운전 조건은 `experiments`에만 저장하고 `datasets`에는 두지 않는다.
  - **단위/채널 속성 vs 시계열 분리**: `unit`, `channel_type`, `sensor_position`, `is_derived`는 `channels`에만 저장하고 `measurements`에 반복 저장하지 않는다.
  - **파생 집계값 비저장 원칙**: 측정값의 평균(`Mean`), 표준편차(`Std`), RMS 등 계산으로 도출 가능한 값은 기본 테이블에 중복 저장하지 않고 `StatisticsAnalyzer` 또는 SQL 집계(`COUNT`, `MIN`, `MAX`)로 동적 계산한다(분석 이력 스냅샷인 `analysis_results` 제외).
  - **설정값 vs 실측값 구분**: `experiments`의 `heating_power_kw` 등은 실험 목표 운전 조건(Setpoint)이며, 실제 센서 측정값은 `measurements`에 저장된다. 미지(Unknown) 설정값은 `0`으로 대체하지 않고 `NULL`로 저장한다.

---

## 3. 테이블 정의서

### 3.1 `experiments` (실험 마스터)
| 컬럼명 | 데이터 타입 | Null | Key | 기본값 | 설명 |
|---|---|---|---|---|---|
| `experiment_id` | `BIGINT` | NO | PK | `AUTO_INCREMENT` | 실험 고유 ID |
| `experiment_name` | `VARCHAR(200)` | NO | IDX | - | 실험명 |
| `experiment_date` | `DATE` | NO | IDX | - | 실험 날짜 |
| `facility_name` | `VARCHAR(120)` | NO | - | `'TK2'` | 실험시설명 |
| `heating_power_kw` | `DOUBLE` | YES | - | `NULL` | 설정 열출력 (kW) |
| `system_pressure_kpa_abs` | `DOUBLE` | YES | - | `NULL` | 설정 시스템 절대압력 (kPa) |
| `mass_flux` | `DOUBLE` | YES | - | `NULL` | 설정 질량유속 (kg/(m²·s)) |
| `inlet_subcooling_c` | `DOUBLE` | YES | - | `NULL` | 설정 입구 과냉각도 (°C) |
| `preheater_status` | `VARCHAR(60)` | YES | - | `NULL` | 예열기 작동 상태 |
| `description` | `TEXT` | YES | - | `NULL` | 실험 목적 및 설명 |
| `created_at` | `DATETIME` | NO | - | `CURRENT_TIMESTAMP` | 등록 일시 |
| `updated_at` | `DATETIME` | NO | - | `CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP` | 수정 일시 |

### 3.2 `datasets` (실험 데이터셋)
| 컬럼명 | 데이터 타입 | Null | Key | 기본값 | 설명 |
|---|---|---|---|---|---|
| `dataset_id` | `BIGINT` | NO | PK | `AUTO_INCREMENT` | Dataset 고유 ID |
| `experiment_id` | `BIGINT` | NO | FK, UQ | - | 실험 ID (`experiments.experiment_id`) |
| `dataset_name` | `VARCHAR(200)` | NO | UQ | - | Dataset 이름 (동일 실험 내 중복 불가) |
| `original_filename` | `VARCHAR(255)` | NO | - | - | 원본 파일명 |
| `source_kind` | `VARCHAR(30)` | NO | - | `'xlsx'` | 데이터 출처 (`raw_xls`, `xlsx`, `csv`, `synthetic`) |
| `file_hash` | `CHAR(64)` | NO | IDX | - | SHA-256 파일 중복 확인 해시 |
| `row_count` | `INT` | NO | - | `0` | 데이터 행 수 |
| `time_start_s` | `DOUBLE` | YES | - | `NULL` | 시작 시간 (s) |
| `time_end_s` | `DOUBLE` | YES | - | `NULL` | 종료 시간 (s) |
| `description` | `TEXT` | YES | - | `NULL` | Dataset 설명 |
| `uploaded_at` | `DATETIME` | NO | - | `CURRENT_TIMESTAMP` | 등록 일시 |

### 3.3 `channels` (측정 및 파생 채널)
| 컬럼명 | 데이터 타입 | Null | Key | 기본값 | 설명 |
|---|---|---|---|---|---|
| `channel_id` | `BIGINT` | NO | PK | `AUTO_INCREMENT` | 채널 고유 ID |
| `dataset_id` | `BIGINT` | NO | FK, UQ | - | Dataset ID (`datasets.dataset_id`) |
| `channel_name` | `VARCHAR(120)` | NO | UQ | - | 측정 변수명 (`uq_channels_dataset_name`) |
| `unit` | `VARCHAR(40)` | NO | - | `''` | 물리 단위 (`°C`, `kPa`, `kg/s` 등) |
| `channel_type` | `VARCHAR(40)` | NO | - | `'other'` | 변수 종류 (`time`, `pressure`, `temperature`, `dp`, `flow`, `power`, `thermal_hydraulic`, `other`) |
| `sensor_position` | `VARCHAR(80)` | YES | - | `NULL` | 센서 물리 위치 (`Inlet`, `Outlet`, `Water T1` 등) |
| `is_derived` | `TINYINT(1)` | NO | - | `0` | 계산 파생 변수 여부 (0: 원시 센서, 1: 파생 계산) |
| `column_order` | `INT` | NO | - | `0` | 원본 컬럼 순서 |
| `description` | `TEXT` | YES | - | `NULL` | 변수 설명 |

### 3.4 `measurements` (시계열 측정값)
| 컬럼명 | 데이터 타입 | Null | Key | 기본값 | 설명 |
|---|---|---|---|---|---|
| `measurement_id` | `BIGINT` | NO | PK | `AUTO_INCREMENT` | 측정값 고유 ID |
| `channel_id` | `BIGINT` | NO | FK, IDX | - | 채널 ID (`channels.channel_id`) |
| `sample_index` | `INT` | NO | IDX | - | 원본 행 순번 (0부터 시작, 중복 타임스탬프 보존) |
| `time_s` | `DOUBLE` | NO | IDX | - | 측정 시간 (s) |
| `measured_value` | `DOUBLE` | YES | - | `NULL` | 측정값 (결측 시 NULL) |

- 복합 인덱스: `idx_measurements_channel_time (channel_id, time_s)`, `idx_measurements_channel_sample (channel_id, sample_index)`
- **중복 시간 처리 정책**: 기존 `TK2_Analysis_v0_9_15`는 로드 시점에는 중복 시간 행을 제거하지 않고 유지하며, FFT/Phase/Band Tracking 등 주파수 분석 시점에만 동일 시간 평균(`.groupby("time").mean()`)을 적용하고 Statistics에서는 전체 행을 사용한다. 이를 100% 재현하기 위해 `(channel_id, time_s)`에 `UNIQUE` 제약을 두지 않고 `sample_index`를 함께 저장한다.

### 3.5 `analysis_results` (분석 결과 및 설정 이력)
| 컬럼명 | 데이터 타입 | Null | Key | 기본값 | 설명 |
|---|---|---|---|---|---|
| `result_id` | `BIGINT` | NO | PK | `AUTO_INCREMENT` | 분석 결과 고유 ID |
| `dataset_id` | `BIGINT` | NO | FK, IDX | - | Dataset ID (`datasets.dataset_id`) |
| `analysis_type` | `VARCHAR(60)` | NO | IDX | - | 분석 종류 (`Statistics`, `FFT`, `Moving FFT` 등) |
| `analysis_title` | `VARCHAR(255)` | NO | - | - | 분석 제목 |
| `start_time_s` | `DOUBLE` | YES | - | `NULL` | 분석 시작 시간 (s) |
| `end_time_s` | `DOUBLE` | YES | - | `NULL` | 분석 종료 시간 (s) |
| `settings_json` | `LONGTEXT` | NO | - | - | 분석 설정 JSON |
| `result_json` | `LONGTEXT` | NO | - | - | 분석 결과 요약 및 테이블 JSON |
| `engine_version` | `VARCHAR(40)` | NO | - | `'TK2_0.9.15'` | 분석 엔진 버전 |
| `notes` | `TEXT` | YES | - | `NULL` | 사용자 분석 메모 |
| `created_at` | `DATETIME` | NO | IDX | `CURRENT_TIMESTAMP` | 분석 실행 일시 |
| `updated_at` | `DATETIME` | NO | - | `CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP` | 수정 일시 |
