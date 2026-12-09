-- TK2 ThermalLab Web - Synthetic Demo Seed SQL (TiDB Cloud / MySQL 8.0 호환)
-- 주의: 실제 연구실 데이터가 아닌 과제 검증 및 데모용 합성(Synthetic) 데이터입니다.
-- 전체 고해상도 시계열 데이터 및 실시간 FFT/통계 시딩은 앱 내 [샘플 데이터 초기화] 또는 database/seed_data.py를 실행하세요.

INSERT INTO experiments (
    experiment_id, experiment_name, experiment_date, facility_name,
    heating_power_kw, system_pressure_kpa_abs, mass_flux, inlet_subcooling_c,
    preheater_status, description
) VALUES
(1, '[Synthetic Demo] TK2_01_10kW_400kPa_Sub15', '2026-08-01', 'TK2 (Synthetic)', 10.0, 400.0, 320.0, 15.0, 'ON (65°C)', 'Synthetic Demo: 저열출력 안정 운전 모의 데이터 (0.50 Hz)'),
(2, '[Synthetic Demo] TK2_02_12kW_350kPa_Sub12', '2026-08-03', 'TK2 (Synthetic)', 12.0, 350.0, 280.0, 12.0, 'ON (87°C)', 'Synthetic Demo: 12 kW 밀도파 진동 및 AM 변조 모의 데이터 (3.07 Hz)'),
(3, '[Synthetic Demo] TK2_03_14kW_300kPa_Sub10', '2026-08-05', 'TK2 (Synthetic)', 14.0, 300.0, 250.0, 10.0, 'ON (90°C)', 'Synthetic Demo: 과냉비등 구간 모의 데이터 (1.25 Hz)'),
(4, '[Synthetic Demo] TK2_04_16kW_250kPa_Sub8',  '2026-08-07', 'TK2 (Synthetic)', 16.0, 250.0, 220.0, 8.0,  'ON (95°C)', 'Synthetic Demo: 고열출력 저과냉 조건 모의 데이터 (0.80 Hz)'),
(5, '[Synthetic Demo] TK2_05_08kW_450kPa_Sub20', '2026-08-09', 'TK2 (Synthetic)', 8.0,  450.0, 360.0, 20.0, 'OFF',       'Synthetic Demo: 단상 강제대류 기준선 모의 데이터 (0.25 Hz)'),
(6, '[Synthetic Demo] TK2_06_15kW_320kPa_Sub14', '2026-08-12', 'TK2 (Synthetic)', 15.0, 320.0, 265.0, 14.0, 'ON (82°C)', 'Synthetic Demo: 중간 압력 조건 반복성 검증 모의 데이터 (1.50 Hz)'),
(7, '[Synthetic Demo] TK2_07_18kW_280kPa_Sub6',  '2026-08-15', 'TK2 (Synthetic)', 18.0, 280.0, 210.0, 6.0,  'ON (102°C)','Synthetic Demo: 고열유속 대역 추적 모의 데이터 (2.10 Hz)'),
(8, '[Synthetic Demo] TK2_08_11kW_380kPa_Sub18', '2026-08-18', 'TK2 (Synthetic)', 11.0, 380.0, 300.0, 18.0, 'ON (75°C)', 'Synthetic Demo: 과냉각도 영향 비교용 모의 데이터 (0.60 Hz)'),
(9, '[Synthetic Demo] TK2_09_13kW_340kPa_UnknownSub', '2026-08-21', 'TK2 (Synthetic)', 13.0, 340.0, 275.0, NULL, 'STANDBY', 'Synthetic Demo: 설정 과냉각도 미상(NULL 처리) 모의 데이터 (1.00 Hz)'),
(10,'[Synthetic Demo] TK2_10_17kW_260kPa_Sub9',  '2026-08-25', 'TK2 (Synthetic)', 17.0, 260.0, 230.0, 9.0,  'ON (98°C)', 'Synthetic Demo: 공간 위상차 검증용 모의 데이터 (1.80 Hz)');

INSERT INTO datasets (
    dataset_id, experiment_id, dataset_name, original_filename,
    source_kind, file_hash, row_count, time_start_s, time_end_s, description
) VALUES
(1,  1,  'Synthetic_Dataset_01_10kW', 'Synthetic_Dataset_01_10kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_01_10kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 01'),
(2,  2,  'Synthetic_Dataset_02_12kW', 'Synthetic_Dataset_02_12kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_02_12kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 02'),
(3,  3,  'Synthetic_Dataset_03_14kW', 'Synthetic_Dataset_03_14kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_03_14kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 03'),
(4,  4,  'Synthetic_Dataset_04_16kW', 'Synthetic_Dataset_04_16kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_04_16kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 04'),
(5,  5,  'Synthetic_Dataset_05_08kW', 'Synthetic_Dataset_05_08kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_05_08kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 05'),
(6,  6,  'Synthetic_Dataset_06_15kW', 'Synthetic_Dataset_06_15kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_06_15kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 06'),
(7,  7,  'Synthetic_Dataset_07_18kW', 'Synthetic_Dataset_07_18kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_07_18kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 07'),
(8,  8,  'Synthetic_Dataset_08_11kW', 'Synthetic_Dataset_08_11kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_08_11kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 08'),
(9,  9,  'Synthetic_Dataset_09_13kW', 'Synthetic_Dataset_09_13kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_09_13kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 09'),
(10, 10, 'Synthetic_Dataset_10_17kW', 'Synthetic_Dataset_10_17kW.xlsx', 'synthetic', SHA2('Synthetic_Dataset_10_17kW', 256), 12, 0.0, 1.1, 'Synthetic Demo dataset 10');

INSERT INTO channels (
    channel_id, dataset_id, channel_name, unit, channel_type, sensor_position, is_derived, column_order, description
) VALUES
(1,  1, '시간',          's',           'time',                  'Acquisition Clock', 0, 0,  '측정 시간'),
(2,  1, 'TK2 Inlet P',   'kPa',         'pressure',              'TK2 Inlet',         0, 1,  '입구 절대압력'),
(3,  1, 'TK2 Outlet P',  'kPa',         'pressure',              'TK2 Outlet',        0, 2,  '출구 절대압력'),
(4,  1, '가압기 P',       'kPa(g)',      'pressure',              'Pressurizer',       0, 3,  '가압기 게이지 압력'),
(5,  1, 'TK2 DP_inout',  'kPa',         'differential_pressure', 'Test Section',      1, 4,  '입출구 차압'),
(6,  1, 'TK2 Water T 1', '°C',          'temperature',           'Water T1',          0, 5,  '유체 온도 1'),
(7,  1, 'TK2 Water T 2', '°C',          'temperature',           'Water T2',          0, 6,  '유체 온도 2'),
(8,  1, 'TK2 Water T 3', '°C',          'temperature',           'Water T3',          0, 7,  '유체 온도 3'),
(9,  1, 'TK2 Water T 4', '°C',          'temperature',           'Water T4',          0, 8,  '유체 온도 4'),
(10, 1, 'TK2 Water T 5', '°C',          'temperature',           'Water T5',          0, 9,  '유체 온도 5'),
(11, 1, 'TK2 Heater T 1','°C',          'temperature',           'Heater T1',         0, 10, '히터 표면 온도 1'),
(12, 1, 'Mass Flux',     'kg/(m²·s)',   'flow',                  'Main Loop',         1, 11, '질량유속'),
(13, 1, 'T_sat',         '°C',          'temperature',           'TK2 Inlet',         1, 12, '입구 포화온도'),
(14, 1, 'T_sub',         '°C',          'temperature',           'TK2 Inlet',         1, 13, '입구 과냉각도'),
(15, 1, 'Outlet T_sat',  '°C',          'temperature',           'TK2 Outlet',        1, 14, '출구 포화온도'),
(16, 1, 'Outlet T_sub',  '°C',          'temperature',           'TK2 Outlet',        1, 15, '출구 과냉각도');

INSERT INTO measurements (channel_id, sample_index, time_s, measured_value) VALUES
(2, 0, 0.0, 400.00), (2, 1, 0.1, 401.39), (2, 2, 0.2, 402.64), (2, 3, 0.3, 403.64),
(2, 4, 0.4, 404.28), (2, 5, 0.5, 404.50), (2, 6, 0.6, 404.28), (2, 7, 0.7, 403.64),
(2, 8, 0.8, 402.64), (2, 9, 0.9, 401.39), (2, 10, 1.0, 400.00), (2, 11, 1.1, 398.61),
(6, 0, 0.0, 128.70), (6, 1, 0.1, 128.98), (6, 2, 0.2, 129.23), (6, 3, 0.3, 129.43),
(6, 4, 0.4, 129.56), (6, 5, 0.5, 129.60), (6, 6, 0.6, 129.56), (6, 7, 0.7, 129.43),
(6, 8, 0.8, 129.23), (6, 9, 0.9, 128.98), (6, 10, 1.0, 128.70), (6, 11, 1.1, 128.42);

INSERT INTO analysis_results (
    result_id, dataset_id, analysis_type, analysis_title,
    start_time_s, end_time_s, settings_json, result_json, engine_version, notes
) VALUES
(1,  1,  'Statistics', '[Synthetic] Dataset 01 기초 통계', 0.0, 120.0, '{"columns":["TK2 Inlet P"]}', '{"summary":{"rows":1},"tables":{}}', 'TK2_0.9.15', 'Synthetic Demo'),
(2,  2,  'Statistics', '[Synthetic] Dataset 02 기초 통계', 0.0, 120.0, '{"columns":["TK2 Inlet P"]}', '{"summary":{"rows":1},"tables":{}}', 'TK2_0.9.15', 'Synthetic Demo'),
(3,  3,  'Statistics', '[Synthetic] Dataset 03 기초 통계', 0.0, 40.0,  '{"columns":["TK2 Inlet P"]}', '{"summary":{"rows":1},"tables":{}}', 'TK2_0.9.15', 'Synthetic Demo'),
(4,  4,  'Statistics', '[Synthetic] Dataset 04 기초 통계', 0.0, 40.0,  '{"columns":["TK2 Inlet P"]}', '{"summary":{"rows":1},"tables":{}}', 'TK2_0.9.15', 'Synthetic Demo'),
(5,  5,  'Statistics', '[Synthetic] Dataset 05 기초 통계', 0.0, 40.0,  '{"columns":["TK2 Inlet P"]}', '{"summary":{"rows":1},"tables":{}}', 'TK2_0.9.15', 'Synthetic Demo'),
(6,  6,  'Statistics', '[Synthetic] Dataset 06 기초 통계', 0.0, 40.0,  '{"columns":["TK2 Inlet P"]}', '{"summary":{"rows":1},"tables":{}}', 'TK2_0.9.15', 'Synthetic Demo'),
(7,  7,  'Statistics', '[Synthetic] Dataset 07 기초 통계', 0.0, 40.0,  '{"columns":["TK2 Inlet P"]}', '{"summary":{"rows":1},"tables":{}}', 'TK2_0.9.15', 'Synthetic Demo'),
(8,  8,  'Statistics', '[Synthetic] Dataset 08 기초 통계', 0.0, 40.0,  '{"columns":["TK2 Inlet P"]}', '{"summary":{"rows":1},"tables":{}}', 'TK2_0.9.15', 'Synthetic Demo'),
(9,  1,  'FFT',        '[Synthetic] Dataset 01 Inlet P FFT', 0.0, 120.0, '{"column":"TK2 Inlet P","window_name":"hann"}', '{"summary":{"dominant_frequency_hz":0.50},"tables":{}}', 'TK2_0.9.15', 'Synthetic known-frequency 0.50 Hz'),
(10, 2,  'FFT',        '[Synthetic] Dataset 02 Inlet P FFT', 0.0, 120.0, '{"column":"TK2 Inlet P","window_name":"hann"}', '{"summary":{"dominant_frequency_hz":3.07},"tables":{}}', 'TK2_0.9.15', 'Synthetic known-frequency 3.07 Hz');
