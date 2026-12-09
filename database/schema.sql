-- TK2 ThermalLab Web - TiDB Cloud / MySQL 8.0 호환 데이터베이스 스키마
-- 5 Tables, 3NF, PK/FK Referential Integrity, 1:N Relationships

CREATE TABLE IF NOT EXISTS experiments (
    experiment_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    experiment_name VARCHAR(200) NOT NULL,
    experiment_date DATE NOT NULL,
    facility_name VARCHAR(120) NOT NULL DEFAULT 'TK2',
    heating_power_kw DOUBLE NULL,
    system_pressure_kpa_abs DOUBLE NULL,
    mass_flux DOUBLE NULL,
    inlet_subcooling_c DOUBLE NULL,
    preheater_status VARCHAR(60) NULL,
    description TEXT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_experiments_date (experiment_date),
    INDEX idx_experiments_name (experiment_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS datasets (
    dataset_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    experiment_id BIGINT NOT NULL,
    dataset_name VARCHAR(200) NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    source_kind VARCHAR(30) NOT NULL DEFAULT 'xlsx',
    file_hash CHAR(64) NOT NULL,
    row_count INT NOT NULL DEFAULT 0,
    time_start_s DOUBLE NULL,
    time_end_s DOUBLE NULL,
    description TEXT NULL,
    uploaded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_datasets_experiment
        FOREIGN KEY (experiment_id)
        REFERENCES experiments(experiment_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    UNIQUE KEY uq_datasets_exp_name (experiment_id, dataset_name),
    INDEX idx_datasets_experiment (experiment_id),
    INDEX idx_datasets_file_hash (file_hash)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS channels (
    channel_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    dataset_id BIGINT NOT NULL,
    channel_name VARCHAR(120) NOT NULL,
    unit VARCHAR(40) NOT NULL DEFAULT '',
    channel_type VARCHAR(40) NOT NULL DEFAULT 'other',
    sensor_position VARCHAR(80) NULL,
    is_derived TINYINT(1) NOT NULL DEFAULT 0,
    column_order INT NOT NULL DEFAULT 0,
    description TEXT NULL,
    CONSTRAINT fk_channels_dataset
        FOREIGN KEY (dataset_id)
        REFERENCES datasets(dataset_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE,
    UNIQUE KEY uq_channels_dataset_name (dataset_id, channel_name),
    INDEX idx_channels_dataset (dataset_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS measurements (
    measurement_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    channel_id BIGINT NOT NULL,
    sample_index INT NOT NULL,
    time_s DOUBLE NOT NULL,
    measured_value DOUBLE NULL,
    CONSTRAINT fk_measurements_channel
        FOREIGN KEY (channel_id)
        REFERENCES channels(channel_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE,
    INDEX idx_measurements_channel_time (channel_id, time_s),
    INDEX idx_measurements_channel_sample (channel_id, sample_index)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS analysis_results (
    result_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    dataset_id BIGINT NOT NULL,
    analysis_type VARCHAR(60) NOT NULL,
    analysis_title VARCHAR(255) NOT NULL,
    start_time_s DOUBLE NULL,
    end_time_s DOUBLE NULL,
    settings_json LONGTEXT NOT NULL,
    result_json LONGTEXT NOT NULL,
    engine_version VARCHAR(40) NOT NULL DEFAULT 'TK2_0.9.15',
    notes TEXT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_analysis_results_dataset
        FOREIGN KEY (dataset_id)
        REFERENCES datasets(dataset_id)
        ON DELETE RESTRICT
        ON UPDATE CASCADE,
    INDEX idx_analysis_dataset_type (dataset_id, analysis_type),
    INDEX idx_analysis_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
