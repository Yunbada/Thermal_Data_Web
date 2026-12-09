# TK2 ThermalLab 데이터베이스 ERD

## 1. 엔티티-관계 다이어그램 (Mermaid)

```mermaid
erDiagram
    EXPERIMENTS ||--o{ DATASETS : "has (1:N)"
    DATASETS ||--o{ CHANNELS : "contains (1:N)"
    CHANNELS ||--o{ MEASUREMENTS : "records (1:N)"
    DATASETS ||--o{ ANALYSIS_RESULTS : "produces (1:N)"

    EXPERIMENTS {
        BIGINT experiment_id PK
        VARCHAR experiment_name
        DATE experiment_date
        VARCHAR facility_name
        DOUBLE heating_power_kw
        DOUBLE system_pressure_kpa_abs
        DOUBLE mass_flux
        DOUBLE inlet_subcooling_c
        VARCHAR preheater_status
        TEXT description
        DATETIME created_at
        DATETIME updated_at
    }

    DATASETS {
        BIGINT dataset_id PK
        BIGINT experiment_id FK
        VARCHAR dataset_name
        VARCHAR original_filename
        VARCHAR source_kind
        CHAR file_hash
        INT row_count
        DOUBLE time_start_s
        DOUBLE time_end_s
        TEXT description
        DATETIME uploaded_at
    }

    CHANNELS {
        BIGINT channel_id PK
        BIGINT dataset_id FK
        VARCHAR channel_name
        VARCHAR unit
        VARCHAR channel_type
        VARCHAR sensor_position
        TINYINT is_derived
        INT column_order
        TEXT description
    }

    MEASUREMENTS {
        BIGINT measurement_id PK
        BIGINT channel_id FK
        INT sample_index
        DOUBLE time_s
        DOUBLE measured_value
    }

    ANALYSIS_RESULTS {
        BIGINT result_id PK
        BIGINT dataset_id FK
        VARCHAR analysis_type
        VARCHAR analysis_title
        DOUBLE start_time_s
        DOUBLE end_time_s
        LONGTEXT settings_json
        LONGTEXT result_json
        VARCHAR engine_version
        TEXT notes
        DATETIME created_at
        DATETIME updated_at
    }
```

## 2. 관계 요약 (1:N)

1. **`experiments` (1) : `datasets` (N)**
   - 하나의 실험(`experiments`)에는 여러 개의 데이터셋(`datasets`)이 속할 수 있다.
   - 외래키: `datasets.experiment_id` -> `experiments.experiment_id` (`ON DELETE RESTRICT ON UPDATE CASCADE`)
2. **`datasets` (1) : `channels` (N)**
   - 하나의 데이터셋(`datasets`)에는 여러 개의 측정/파생 채널(`channels`)이 포함된다.
   - 외래키: `channels.dataset_id` -> `datasets.dataset_id` (`ON DELETE CASCADE ON UPDATE CASCADE`)
   - 복합 유니크 제약: `(dataset_id, channel_name)` — 동일 데이터셋 내 채널명 중복 방지.
3. **`channels` (1) : `measurements` (N)**
   - 하나의 채널(`channels`)에는 시간에 따른 다수의 측정값(`measurements`)이 저장된다.
   - 외래키: `measurements.channel_id` -> `channels.channel_id` (`ON DELETE CASCADE ON UPDATE CASCADE`)
   - 중복 타임스탬프 보존을 위해 `(channel_id, time_s)`에 `UNIQUE` 제약을 두지 않고 `sample_index`와 함께 저장한다.
4. **`datasets` (1) : `analysis_results` (N)**
   - 하나의 데이터셋(`datasets`)에 대해 통계, FFT, Moving FFT, 고급 분석 등 여러 분석 결과(`analysis_results`)를 생성·저장할 수 있다.
   - 외래키: `analysis_results.dataset_id` -> `datasets.dataset_id` (`ON DELETE RESTRICT ON UPDATE CASCADE`)
