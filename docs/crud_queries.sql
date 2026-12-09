-- TK2 ThermalLab Web - 주요 CRUD 및 검색 SQL 모음 (TiDB Cloud / MySQL 8.0 호환)
-- 실제 애플리케이션에서는 SQLAlchemy 파라미터 바인딩(:param)을 사용하여 SQL Injection을 방지합니다.

-- =====================================================================
-- 1. 실험 (experiments) CRUD 및 다중 조건 검색
-- =====================================================================

-- [INSERT] 신규 실험 등록 (미상 값은 0 대신 NULL 저장)
INSERT INTO experiments (
    experiment_name, experiment_date, facility_name,
    heating_power_kw, system_pressure_kpa_abs, mass_flux,
    inlet_subcooling_c, preheater_status, description
) VALUES (
    'TK2_Demo_12kW_350kPa', '2026-08-03', 'TK2',
    12.0, 350.0, 280.0,
    NULL, 'ON (87°C)', '과냉각도 미상 조건 등록 예시'
);

-- [SELECT] 키워드 + 날짜 + 열출력/압력/질량유속/과냉각도 범위 검색 및 하위 건수 집계
SELECT
    e.*,
    COUNT(DISTINCT d.dataset_id) AS dataset_count,
    COUNT(DISTINCT ar.result_id) AS analysis_count
FROM experiments e
LEFT JOIN datasets d ON d.experiment_id = e.experiment_id
LEFT JOIN analysis_results ar ON ar.dataset_id = d.dataset_id
WHERE (e.experiment_name LIKE '%12kW%' OR COALESCE(e.description, '') LIKE '%12kW%')
  AND e.experiment_date BETWEEN '2026-08-01' AND '2026-08-31'
  AND e.heating_power_kw BETWEEN 10.0 AND 15.0
  AND e.system_pressure_kpa_abs BETWEEN 300.0 AND 400.0
GROUP BY e.experiment_id
ORDER BY e.experiment_date DESC, e.experiment_id DESC;

-- [UPDATE] 실험 정보 수정
UPDATE experiments
SET heating_power_kw = 12.5,
    inlet_subcooling_c = 11.5,
    updated_at = CURRENT_TIMESTAMP
WHERE experiment_id = 1;

-- [DELETE] 삭제 전 참조 무결성(하위 Dataset/분석 결과) 확인 후 삭제
SELECT
    (SELECT COUNT(*) FROM datasets WHERE experiment_id = 1) AS dataset_count,
    (SELECT COUNT(*) FROM analysis_results ar
     JOIN datasets d ON d.dataset_id = ar.dataset_id
     WHERE d.experiment_id = 1) AS analysis_count;

DELETE FROM experiments WHERE experiment_id = 1;

-- =====================================================================
-- 2. Dataset, Channels, Measurements 조회 및 시간 범위 검색
-- =====================================================================

-- [SELECT] 동일 파일 해시 중복 확인
SELECT d.dataset_id, d.dataset_name, e.experiment_name
FROM datasets d
JOIN experiments e ON e.experiment_id = d.experiment_id
WHERE d.file_hash = 'example_sha256_hash';

-- [SELECT] 특정 Dataset의 특정 채널 및 시간 범위 측정값 조회 (인덱스 활용)
SELECT c.channel_name, c.unit, m.sample_index, m.time_s, m.measured_value
FROM measurements m
JOIN channels c ON c.channel_id = m.channel_id
WHERE c.dataset_id = 1
  AND c.channel_name IN ('시간', 'TK2 Inlet P', 'TK2 Water T 1')
  AND m.time_s BETWEEN 10.0 AND 60.0
ORDER BY m.sample_index ASC, c.column_order ASC;

-- [UPDATE] Dataset 이름 및 설명 수정
UPDATE datasets
SET dataset_name = 'Updated_Dataset_Name',
    description = '설명 수정'
WHERE dataset_id = 1;

-- =====================================================================
-- 3. 분석 결과 (analysis_results) 검색, 수정, 삭제
-- =====================================================================

-- [SELECT] 실험·Dataset·분석 종류·날짜별 검색
SELECT
    ar.result_id, ar.analysis_type, ar.analysis_title,
    d.dataset_name, e.experiment_name,
    ar.start_time_s, ar.end_time_s, ar.engine_version, ar.created_at
FROM analysis_results ar
JOIN datasets d ON d.dataset_id = ar.dataset_id
JOIN experiments e ON e.experiment_id = d.experiment_id
WHERE ar.analysis_type = 'FFT'
  AND DATE(ar.created_at) >= '2026-08-01'
ORDER BY ar.created_at DESC;

-- [UPDATE] 분석 제목 및 메모 수정
UPDATE analysis_results
SET analysis_title = 'TK2 Inlet P 3.07 Hz 확인',
    notes = 'Hann window, linear detrend 기준',
    updated_at = CURRENT_TIMESTAMP
WHERE result_id = 1;

-- [DELETE] 분석 결과 삭제
DELETE FROM analysis_results WHERE result_id = 1;

-- =====================================================================
-- 4. 대시보드 통계 집계 SQL
-- =====================================================================
SELECT
    (SELECT COUNT(*) FROM experiments) AS experiment_count,
    (SELECT COUNT(*) FROM datasets) AS dataset_count,
    (SELECT COUNT(*) FROM channels) AS channel_count,
    (SELECT COUNT(*) FROM measurements) AS measurement_count,
    (SELECT COUNT(*) FROM analysis_results) AS analysis_count;
