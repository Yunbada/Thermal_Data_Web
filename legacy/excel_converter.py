from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
import math
import os

import pandas as pd

# =========================================================
# IAPWS 라이브러리 임포트
# - 설치되어 있으면 IAPWS97로 포화온도 계산
# - 설치되어 있지 않으면 Antoine 방정식으로 대체 계산
# =========================================================
try:
    from iapws import IAPWS97
    HAS_IAPWS = True
except ImportError:
    IAPWS97 = None
    HAS_IAPWS = False
    print("⚠️ 'iapws' 라이브러리가 설치되어 있지 않습니다. 기본 Antoine 방정식으로 대체 계산합니다.")


# =========================================================
# 1. 변환 설정값
# =========================================================
@dataclass
class ConverterConfig:
    """파일 경로 및 변환 옵션을 관리하는 설정 클래스"""

    # GUI에서는 QFileDialog로 선택한 파일을 직접 변환하므로 아래 기본 경로에 의존하지 않습니다.
    # standalone converter 실행 시에는 환경변수로 경로를 지정할 수 있습니다.
    #   TK2_INPUT_DIR  : 원본 .xls 폴더
    #   TK2_OUTPUT_DIR : 변환 .xlsx 기준 폴더
    # 환경변수가 없으면 현재 작업 폴더를 사용하여 macOS/Windows의 하드코딩 경로 의존성을 제거합니다.
    input_folder: Path = Path(os.environ.get("TK2_INPUT_DIR", str(Path.cwd()))).expanduser()

    # 변환O 폴더가 만들어질 기준 폴더
    output_base_folder: Path = Path(os.environ.get("TK2_OUTPUT_DIR", str(Path.cwd()))).expanduser()

    output_folder_name: str = "2026"
    input_pattern: str = "*.xls"
    sep: str = "\t"
    encodings: tuple[str, ...] = ("utf-8", "cp949")
    pressure_offset_kpa_out: float = 81.5
    pressure_offset_kpa_in: float = 98
    excel_engine: str = "openpyxl"
    average_decimal_places: int = 9

    # TK2 시험부 형상(Park et al. 시험설비 기준)
    # - 중앙 히터 외경: 10 mm
    # - 외부관 내경: 30 mm
    # - 가열 길이: 2,000 mm
    heater_outer_diameter_m: float = 0.010
    channel_outer_diameter_m: float = 0.030
    heated_length_m: float = 2.000

    # 파워미터 전기출력 중 유체에 전달되는 비율
    # 열손실 보정값을 모를 때는 1.0으로 두며, 이 경우 열유속과
    # 추정 출구 엔탈피는 전기입력 기준 값이다.
    heat_transfer_efficiency: float = 1.0

    @property
    def flow_area_m2(self) -> float:
        """환형 유로 단면적(m²)."""
        return (
            math.pi
            / 4.0
            * (self.channel_outer_diameter_m**2 - self.heater_outer_diameter_m**2)
        )

    @property
    def heated_area_m2(self) -> float:
        """중앙 히터의 가열 표면적(m²)."""
        return math.pi * self.heater_outer_diameter_m * self.heated_length_m

    @property
    def heated_flow_volume_m3(self) -> float:
        """가열구간 내부 유체 체적(m³)."""
        return self.flow_area_m2 * self.heated_length_m

    @property
    def output_folder(self) -> Path:
        return self.output_base_folder / self.output_folder_name


# =========================================================
# 2. 기본 컬럼 정보 관리
#    ※ 사용자가 수정한 기본 컬럼 목록은 건드리지 않음
# =========================================================
@dataclass(frozen=True)
class ColumnMeta:
    """원본 Tag, 출력 Description, 출력 Unit을 하나로 묶는 클래스"""

    tag: str
    description: str
    unit: str


class ColumnCatalog:
    """센서 Tag → Description / Unit 매핑을 관리하는 클래스"""

    def __init__(self, columns: Iterable[ColumnMeta]):
        self.columns = list(columns)

    @classmethod
    def default(cls) -> "ColumnCatalog":
        """기본 컬럼 목록"""
        return cls(
            [
                ColumnMeta("Time", "시간", "단위"),
                ColumnMeta("B-TC1-W-HX1_in", "Hx1 Inlet T", "°C"),
                ColumnMeta("B-TC2-W-HX1_out", "Hx1 Outlet T", "°C"),
                ColumnMeta("B-TC3-W-HX(Pre_in)", "예열기 출구 T", "°C"),
                ColumnMeta("B-TC4-W-HX(Pre_out)", "예열기 입구 T", "°C"),
                ColumnMeta("B-TC8-W-TK2_in", "TK2 Inlet T", "°C"),
                ColumnMeta("B-SP1-SA-TK1", "가압기 P", "kPa(g)"),
                ColumnMeta("B-TC26-SA-TK1", "가압기 Air T", "°C"),
                ColumnMeta("B-TC7-W-HX2_out", "Hx2 Outlet T", "°C"),
                ColumnMeta("B-TC6-W-SP1_out", "SP1 Outlet T", "°C"),
                ColumnMeta("B-TC5-S-HX2_in", "Hx2 Inlet T", "°C"),
                ColumnMeta("B-SP3-SW-TK2_out", "TK2 Outlet P", "kPa"),
                ColumnMeta("B-SP2-W-TK2_in", "TK2 Inlet P", "kPa"),
                ColumnMeta("B-DP1-W-TK2", "TK2 DP", "kPa(g)"),
                ColumnMeta("B-TC9-SW-TK2_out", "TK2 Outlet T", "°C"),
                ColumnMeta("B-TC43-SW-TK2_5", "TK2 Water T 5", "°C"),
                ColumnMeta("B-TC23-SOL-TK2_h4", "TK2 Heater T 4", "°C"),
                ColumnMeta("B-TC20-SW-TK2_4", "TK2 Water T 4", "°C"),
                ColumnMeta("B-TC19-SOL-TK2_h3", "TK2 Heater T 3", "°C"),
                ColumnMeta("B-TC18-SW-TK2_3", "TK2 Water T 3", "°C"),
                ColumnMeta("B-TC15-SOL-TK2_h2", "TK2 Heater T 2", "°C"),
                ColumnMeta("B-TC14-SW-TK2_2", "TK2 Water T 2", "°C"),
                ColumnMeta("B-TC11-SOL-TK2_h1", "TK2 Heater T 1", "°C"),
                ColumnMeta("B-TC10-W-TK2_1", "TK2 Water T 1", "°C"),
                ColumnMeta("T_sat(C)", "T_sat", "°C"),
                ColumnMeta("T_sub(C)", "T_sub", "°C"),
                ColumnMeta("Outlet T_sat(C)", "Outlet T_sat", "°C"),
                ColumnMeta("Outlet T_sub(C)", "Outlet T_sub", "°C"),
                ColumnMeta("TK2 DP_inout", "TK2 DP_inout", "kPa"),
                ColumnMeta("기존 유량계", "기존 유량계", "kg/s"),
                ColumnMeta("파워미터", "열출력", "kW"),

            ]
        )

    def description_map_by_tag(self) -> dict[str, str]:
        return {item.tag.strip(): item.description for item in self.columns}

    def unit_map_by_tag(self) -> dict[str, str]:
        return {item.tag.strip(): item.unit for item in self.columns}

    def unit_map_by_description(self) -> dict[str, str]:
        return {item.description.strip(): item.unit for item in self.columns}

    def to_dataframe(self) -> pd.DataFrame:
        return pd.DataFrame(
            [(item.tag, item.description, item.unit) for item in self.columns],
            columns=["Tag", "Description", "Unit"],
        )


# 기존 코드와의 호환성을 위해 cal() 함수는 유지
# 필요하면 외부에서 cal()만 호출해서 Tag-Description-Unit 표를 확인할 수 있음
def cal() -> pd.DataFrame:
    return ColumnCatalog.default().to_dataframe()


# =========================================================
# 3. 계산 컬럼 명칭 관리
# =========================================================
@dataclass(frozen=True)
class ThermalCalculationColumnNames:
    """입구 및 가열부 출구 과냉각도, TK2 DP_inout 계산에 사용하는 컬럼명."""

    # 변경된 이름 기준으로 계산한다.
    pressure_for_tsat_in: str = "TK2 Inlet P"
    temperature_for_tsub: str = "TK2 Water T 1"
    # 가열부 끝단 온도는 TK2 Water T 5를 사용한다.
    # TK2 Outlet T는 비가열부와 ㄱ자 굴곡 이후의 측정값이므로 여기에는 사용하지 않는다.
    pressure_for_tsat_out: str = "TK2 Outlet P"
    temperature_for_tsub_out: str = "TK2 Water T 5"
    pressure_for_dp_inout_in: str = "TK2 Inlet P"
    pressure_for_dp_inout_out: str = "TK2 Outlet P"

    # 계산 후 추가할 컬럼명
    t_sat: str = "T_sat"
    t_sub: str = "T_sub"
    outlet_t_sat: str = "Outlet T_sat"
    outlet_t_sub: str = "Outlet T_sub"
    dp_inout: str = "TK2 DP_inout"

    # 계산 컬럼 단위
    t_sat_unit: str = "°C"
    t_sub_unit: str = "°C"
    outlet_t_sat_unit: str = "°C"
    outlet_t_sub_unit: str = "°C"
    dp_inout_unit: str = "kPa"


@dataclass(frozen=True)
class ThermalHydraulicColumnNames:
    """열수력 상태 계산에 사용하는 입력 및 출력 컬럼명."""

    # 입력 컬럼
    # TK2 Inlet/Outlet P는 전처리 단계에서 이미 절대압력(kPa)으로 변환된다.
    inlet_pressure: str = "TK2 Inlet P"
    outlet_pressure: str = "TK2 Outlet P"
    inlet_temperature: str = "TK2 Water T 1"
    outlet_temperature: str = "TK2 Outlet T"
    mass_flow_rate: str = "기존 유량계"
    heater_power: str = "열출력"

    # 출력 컬럼
    inlet_pressure_abs: str = "TK2 Inlet P_abs"
    outlet_pressure_abs: str = "TK2 Outlet P_abs"
    mean_pressure: str = "TK2 Mean P"
    mass_flux: str = "Mass Flux"
    heat_flux: str = "Heat Flux"
    inlet_enthalpy: str = "Inlet Enthalpy"
    estimated_outlet_enthalpy: str = "Estimated Outlet Enthalpy"
    inlet_equilibrium_quality: str = "Inlet Equilibrium Quality"
    outlet_equilibrium_quality: str = "Outlet Equilibrium Quality"
    phase_change_number: str = "Phase Change Number"
    subcooling_number: str = "Subcooling Number"
    inlet_density: str = "Inlet Density"
    liquid_transit_time: str = "Liquid Transit Time"

    # 출력 단위
    inlet_pressure_abs_unit: str = "kPa(a)"
    outlet_pressure_abs_unit: str = "kPa(a)"
    mean_pressure_unit: str = "kPa"
    mass_flux_unit: str = "kg/(m²·s)"
    heat_flux_unit: str = "kW/m²"
    inlet_enthalpy_unit: str = "kJ/kg"
    estimated_outlet_enthalpy_unit: str = "kJ/kg"
    inlet_equilibrium_quality_unit: str = "-"
    outlet_equilibrium_quality_unit: str = "-"
    phase_change_number_unit: str = "-"
    subcooling_number_unit: str = "-"
    inlet_density_unit: str = "kg/m³"
    liquid_transit_time_unit: str = "s"

    def output_columns_with_units(self) -> list[tuple[str, str]]:
        return [
            (self.inlet_pressure_abs, self.inlet_pressure_abs_unit),
            (self.outlet_pressure_abs, self.outlet_pressure_abs_unit),
            (self.mean_pressure, self.mean_pressure_unit),
            (self.mass_flux, self.mass_flux_unit),
            (self.heat_flux, self.heat_flux_unit),
            (self.inlet_enthalpy, self.inlet_enthalpy_unit),
            (self.estimated_outlet_enthalpy, self.estimated_outlet_enthalpy_unit),
            (self.inlet_equilibrium_quality, self.inlet_equilibrium_quality_unit),
            (self.outlet_equilibrium_quality, self.outlet_equilibrium_quality_unit),
            (self.phase_change_number, self.phase_change_number_unit),
            (self.subcooling_number, self.subcooling_number_unit),
            (self.inlet_density, self.inlet_density_unit),
            (self.liquid_transit_time, self.liquid_transit_time_unit),
        ]


@dataclass(frozen=True)
class CalculatedThermalSeries:
    """계산된 입·출구 포화온도와 과냉각도를 행 번호와 함께 보관하는 클래스"""

    data_row_index: pd.Index
    t_sat_series: pd.Series
    t_sub_series: pd.Series
    outlet_t_sat_series: pd.Series
    outlet_t_sub_series: pd.Series


@dataclass(frozen=True)
class CalculatedDifferentialPressureSeries:
    """계산된 TK2 DP_inout 값을 행 번호와 함께 보관하는 클래스"""

    data_row_index: pd.Index
    dp_inout_series: pd.Series


@dataclass(frozen=True)
class CalculatedThermalHydraulicSeries:
    """계산된 열수력 상태값을 행 번호와 함께 보관하는 클래스."""

    data_row_index: pd.Index
    inlet_pressure_abs_series: pd.Series
    outlet_pressure_abs_series: pd.Series
    mean_pressure_series: pd.Series
    mass_flux_series: pd.Series
    heat_flux_series: pd.Series
    inlet_enthalpy_series: pd.Series
    estimated_outlet_enthalpy_series: pd.Series
    inlet_equilibrium_quality_series: pd.Series
    outlet_equilibrium_quality_series: pd.Series
    phase_change_number_series: pd.Series
    subcooling_number_series: pd.Series
    inlet_density_series: pd.Series
    liquid_transit_time_series: pd.Series


# =========================================================
# 4. 포화온도 계산
# =========================================================
class SaturationTemperatureCalculator:
    """절대압력(kPa) Series를 입력받아 포화온도(°C)를 계산하는 클래스"""

    def __init__(self, use_iapws: bool = HAS_IAPWS):
        self.use_iapws = use_iapws

    def calculate_one(self, pressure_abs_kpa: float) -> float:
        if pd.isna(pressure_abs_kpa) or pressure_abs_kpa <= 0:
            return float("nan")

        if self.use_iapws and IAPWS97 is not None:
            try:
                return IAPWS97(P=pressure_abs_kpa / 1000.0, x=0).T - 273.15
            except Exception:
                return float("nan")

        # Antoine equation fallback
        pressure_mmhg = pressure_abs_kpa * 7.50062
        A, B, C = 8.07131, 1730.63, 233.426
        return (B / (A - math.log10(pressure_mmhg))) - C

    def calculate_series(self, pressure_abs_series: pd.Series) -> pd.Series:
        return pressure_abs_series.apply(self.calculate_one)


# 기존 코드와의 호환성을 위해 get_tsat_series() 함수도 유지
def get_tsat_series(p_abs_series: pd.Series) -> pd.Series:
    return SaturationTemperatureCalculator().calculate_series(p_abs_series)


# =========================================================
# 5. xls 파일 불러오기
# =========================================================
class TabSeparatedXlsFileLoader:
    """탭으로 구분된 .xls 텍스트 파일을 DataFrame으로 불러오는 클래스"""

    def __init__(self, config: ConverterConfig):
        self.config = config

    def load_xls_file(self, file_path: Path) -> pd.DataFrame:
        last_error: Exception | None = None

        for encoding in self.config.encodings:
            try:
                return pd.read_csv(file_path, sep=self.config.sep, encoding=encoding)
            except UnicodeDecodeError as error:
                last_error = error

        raise UnicodeDecodeError(
            "unknown",
            b"",
            0,
            1,
            f"지원한 인코딩 {self.config.encodings}으로 파일을 읽지 못했습니다. 마지막 오류: {last_error}",
        )


# =========================================================
# 6. 컬럼 이름 변경하기
# =========================================================
class SensorColumnDescriptionRenamer:
    """원본 Tag 컬럼명을 Description 컬럼명으로 변경하는 클래스"""

    def __init__(self, catalog: ColumnCatalog):
        self.catalog = catalog

    def change_tag_columns_to_description_names(self, raw_df: pd.DataFrame) -> pd.DataFrame:
        description_map = self.catalog.description_map_by_tag()
        renamed_columns = [description_map.get(str(column).strip(), column) for column in raw_df.columns]

        renamed_df = raw_df.copy()
        renamed_df.columns = renamed_columns
        return renamed_df


class AbsolutePressureColumnConverter:
    """TK2 입·출구 게이지압력을 각 센서 기준 절대압력(kPa)으로 변환한다."""

    def __init__(self, config: ConverterConfig):
        self.config = config

    def convert_tk2_pressures_to_absolute(self, description_named_df: pd.DataFrame) -> pd.DataFrame:
        result = description_named_df.copy()

        pressure_columns_and_offsets = {
            "TK2 Inlet P": self.config.pressure_offset_kpa_in,
            "TK2 Outlet P": self.config.pressure_offset_kpa_out,
        }

        for column, offset_kpa in pressure_columns_and_offsets.items():
            if column not in result.columns:
                continue

            numeric_pressure = pd.to_numeric(result[column], errors="coerce")
            result[column] = numeric_pressure + offset_kpa

        return result


# =========================================================
# 7. 행 추가해서 단위 작성
# =========================================================
class UnitRowAppender:
    """Description 컬럼명 바로 아래에 단위 행을 추가하는 클래스"""

    unit_row_index: int = 0

    def __init__(self, catalog: ColumnCatalog):
        self.catalog = catalog

    def add_unit_row_under_description_header(self, renamed_df: pd.DataFrame) -> pd.DataFrame:
        unit_map = self.catalog.unit_map_by_description()
        unit_values = [unit_map.get(str(column).strip(), "") for column in renamed_df.columns]

        unit_row = pd.DataFrame([unit_values], columns=renamed_df.columns)
        return pd.concat([unit_row, renamed_df], ignore_index=True)


# =========================================================
# 8. 변경된 이름으로 T_sat, T_sub 계산하기
# =========================================================
class ThermalColumnCalculator:
    """Description 기준 컬럼명으로 입구 T_sat·T_sub와 출구 과냉각도를 계산한다."""

    def __init__(
        self,
        sat_calculator: SaturationTemperatureCalculator,
        column_names: ThermalCalculationColumnNames,
        unit_row_index: int = 0,
    ):
        self.sat_calculator = sat_calculator
        self.column_names = column_names
        self.unit_row_index = unit_row_index

    def calculate_tsat_and_tsub_using_description_names(
        self,
        unit_row_df: pd.DataFrame,
        file_name: str = "",
    ) -> CalculatedThermalSeries | None:
        pressure_column = self.column_names.pressure_for_tsat_in
        temperature_column = self.column_names.temperature_for_tsub
        outlet_pressure_column = self.column_names.pressure_for_tsat_out
        outlet_temperature_column = self.column_names.temperature_for_tsub_out

        required_columns = [
            pressure_column,
            temperature_column,
            outlet_pressure_column,
            outlet_temperature_column,
        ]
        missing_columns = [column for column in required_columns if column not in unit_row_df.columns]

        if missing_columns:
            print(
                f"  [알림] {file_name} 파일에 {missing_columns} 열이 없어 "
                "입·출구 T_sat 및 T_sub 계산은 건너뜁니다."
            )
            return None

        data_row_index = unit_row_df.index[unit_row_df.index != self.unit_row_index]

        pressure_abs_kpa = pd.to_numeric(
            unit_row_df.loc[data_row_index, pressure_column],
            errors="coerce",
        )
        reference_temperature_c = pd.to_numeric(
            unit_row_df.loc[data_row_index, temperature_column],
            errors="coerce",
        )
        outlet_pressure_abs_kpa = pd.to_numeric(
            unit_row_df.loc[data_row_index, outlet_pressure_column],
            errors="coerce",
        )
        outlet_temperature_c = pd.to_numeric(
            unit_row_df.loc[data_row_index, outlet_temperature_column],
            errors="coerce",
        )

        # TK2 Inlet/Outlet P는 앞 단계에서 이미 절대압력으로 변환되어 있다.
        t_sat_series = self.sat_calculator.calculate_series(pressure_abs_kpa)
        t_sub_series = t_sat_series - reference_temperature_c

        # 가열부 출구 과냉각도 = TK2 Outlet P 기준 포화온도 - 가열부 끝단 TK2 Water T 5
        outlet_t_sat_series = self.sat_calculator.calculate_series(outlet_pressure_abs_kpa)
        outlet_t_sub_series = outlet_t_sat_series - outlet_temperature_c

        return CalculatedThermalSeries(
            data_row_index=data_row_index,
            t_sat_series=t_sat_series,
            t_sub_series=t_sub_series,
            outlet_t_sat_series=outlet_t_sat_series,
            outlet_t_sub_series=outlet_t_sub_series,
        )


class DifferentialPressureCalculator:
    """TK2 Inlet P - TK2 Outlet P로 TK2 DP_inout을 계산하는 클래스"""

    def __init__(
        self,
        column_names: ThermalCalculationColumnNames,
        unit_row_index: int = 0,
    ):
        self.column_names = column_names
        self.unit_row_index = unit_row_index

    def calculate_dp_inout_using_description_names(
        self,
        unit_row_df: pd.DataFrame,
        file_name: str = "",
    ) -> CalculatedDifferentialPressureSeries | None:
        inlet_pressure_column = self.column_names.pressure_for_dp_inout_in
        outlet_pressure_column = self.column_names.pressure_for_dp_inout_out

        if (
            inlet_pressure_column not in unit_row_df.columns
            or outlet_pressure_column not in unit_row_df.columns
        ):
            print(
                f"  [알림] {file_name} 파일에 '{inlet_pressure_column}' 또는 "
                f"'{outlet_pressure_column}' 열이 없어 TK2 DP_inout 계산은 건너뜁니다."
            )
            return None

        data_row_index = unit_row_df.index[unit_row_df.index != self.unit_row_index]

        inlet_pressure_kpa = pd.to_numeric(
            unit_row_df.loc[data_row_index, inlet_pressure_column],
            errors="coerce",
        )
        outlet_pressure_kpa = pd.to_numeric(
            unit_row_df.loc[data_row_index, outlet_pressure_column],
            errors="coerce",
        )

        dp_inout_series = inlet_pressure_kpa - outlet_pressure_kpa

        return CalculatedDifferentialPressureSeries(
            data_row_index=data_row_index,
            dp_inout_series=dp_inout_series,
        )


class ThermalHydraulicStateCalculator:
    """
    TK2 시험부의 열수력 상태를 계산한다.

    항상 계산되는 항목:
    - 입·출구 절대압력
    - 입·출구 평균 절대압력
    - 질량유속
    - 전기입력 기준 열유속

    IAPWS97이 설치된 경우 추가 계산되는 항목:
    - T1 기준 입구 엔탈피와 밀도
    - 열손실 보정계수를 반영한 추정 출구 엔탈피
    - 입구압력 기준 입구 평형건도
    - 실제 TK2 Outlet T와 TK2 Outlet P 기준 출구 평형건도
    - 출구압력 기준 DWO 상변화수 및 과냉각도수
    - 가열구간 액체 통과시간
    """

    def __init__(
        self,
        config: ConverterConfig,
        column_names: ThermalHydraulicColumnNames,
        unit_row_index: int = 0,
    ):
        self.config = config
        self.column_names = column_names
        self.unit_row_index = unit_row_index

    @staticmethod
    def _empty_numeric_series(index: pd.Index) -> pd.Series:
        return pd.Series(float("nan"), index=index, dtype="float64")

    @staticmethod
    def _calculate_pt_properties_one(
        pressure_abs_kpa: float,
        temperature_c: float,
    ) -> tuple[float, float]:
        """IAPWS97의 P-T 상태에서 엔탈피(kJ/kg)와 밀도(kg/m³)를 반환한다."""
        if (
            not HAS_IAPWS
            or IAPWS97 is None
            or pd.isna(pressure_abs_kpa)
            or pd.isna(temperature_c)
            or pressure_abs_kpa <= 0
        ):
            return float("nan"), float("nan")

        try:
            state = IAPWS97(
                P=float(pressure_abs_kpa) / 1000.0,
                T=float(temperature_c) + 273.15,
            )
            return float(state.h), float(state.rho)
        except Exception:
            return float("nan"), float("nan")

    @staticmethod
    def _calculate_saturated_properties_one(
        pressure_abs_kpa: float,
    ) -> tuple[float, float, float, float]:
        """
        절대압력에서 다음 포화 물성을 반환한다.

        반환 순서
        - 포화액 엔탈피 h_f [kJ/kg]
        - 포화증기 엔탈피 h_g [kJ/kg]
        - 포화액 밀도 rho_f [kg/m³]
        - 포화증기 밀도 rho_g [kg/m³]
        """
        if (
            not HAS_IAPWS
            or IAPWS97 is None
            or pd.isna(pressure_abs_kpa)
            or pressure_abs_kpa <= 0
        ):
            return (
                float("nan"),
                float("nan"),
                float("nan"),
                float("nan"),
            )

        try:
            pressure_mpa = float(pressure_abs_kpa) / 1000.0

            saturated_liquid = IAPWS97(
                P=pressure_mpa,
                x=0,
            )
            saturated_vapor = IAPWS97(
                P=pressure_mpa,
                x=1,
            )

            return (
                float(saturated_liquid.h),
                float(saturated_vapor.h),
                float(saturated_liquid.rho),
                float(saturated_vapor.rho),
            )

        except Exception:
            return (
                float("nan"),
                float("nan"),
                float("nan"),
                float("nan"),
            )

    def calculate_using_description_names(
        self,
        unit_row_df: pd.DataFrame,
        file_name: str = "",
    ) -> CalculatedThermalHydraulicSeries | None:
        required_columns = [
            self.column_names.inlet_pressure,
            self.column_names.outlet_pressure,
            self.column_names.inlet_temperature,
            self.column_names.outlet_temperature,
            self.column_names.mass_flow_rate,
            self.column_names.heater_power,
        ]
        missing_columns = [column for column in required_columns if column not in unit_row_df.columns]

        if missing_columns:
            print(
                f"  [알림] {file_name} 파일에 열수력 계산 필수 열 {missing_columns}이 없어 "
                "열수력 상태 계산은 건너뜁니다."
            )
            return None

        data_row_index = unit_row_df.index[unit_row_df.index != self.unit_row_index]

        inlet_pressure_abs = pd.to_numeric(
            unit_row_df.loc[data_row_index, self.column_names.inlet_pressure],
            errors="coerce",
        )
        outlet_pressure_abs = pd.to_numeric(
            unit_row_df.loc[data_row_index, self.column_names.outlet_pressure],
            errors="coerce",
        )
        inlet_temperature = pd.to_numeric(
            unit_row_df.loc[data_row_index, self.column_names.inlet_temperature],
            errors="coerce",
        )
        outlet_temperature = pd.to_numeric(
            unit_row_df.loc[data_row_index, self.column_names.outlet_temperature],
            errors="coerce",
        )
        mass_flow_rate = pd.to_numeric(
            unit_row_df.loc[data_row_index, self.column_names.mass_flow_rate],
            errors="coerce",
        )
        heater_power = pd.to_numeric(
            unit_row_df.loc[data_row_index, self.column_names.heater_power],
            errors="coerce",
        )

        # 입·출구 압력은 이미 절대압력(kPa)이므로 보정값을 다시 더하지 않는다.
        mean_pressure = (inlet_pressure_abs + outlet_pressure_abs) / 2.0

        positive_mass_flow = mass_flow_rate.where(mass_flow_rate > 0)
        mass_flux = positive_mass_flow / self.config.flow_area_m2

        effective_heater_power = heater_power * self.config.heat_transfer_efficiency
        heat_flux = effective_heater_power / self.config.heated_area_m2

        inlet_enthalpy = self._empty_numeric_series(data_row_index)
        inlet_density = self._empty_numeric_series(data_row_index)
        estimated_outlet_enthalpy = self._empty_numeric_series(data_row_index)
        inlet_equilibrium_quality = self._empty_numeric_series(data_row_index)
        outlet_equilibrium_quality = self._empty_numeric_series(data_row_index)
        phase_change_number = self._empty_numeric_series(data_row_index)
        subcooling_number = self._empty_numeric_series(data_row_index)
        liquid_transit_time = self._empty_numeric_series(data_row_index)

        if HAS_IAPWS and IAPWS97 is not None:
            # -------------------------------------------------
            # 입구 P-T 상태의 엔탈피와 밀도
            # -------------------------------------------------
            pt_properties = [
                self._calculate_pt_properties_one(
                    pressure_abs_kpa,
                    temperature_c,
                )
                for pressure_abs_kpa, temperature_c in zip(
                    inlet_pressure_abs,
                    inlet_temperature,
                )
            ]

            inlet_enthalpy = pd.Series(
                [
                    properties[0]
                    for properties in pt_properties
                ],
                index=data_row_index,
                dtype="float64",
            )

            inlet_density = pd.Series(
                [
                    properties[1]
                    for properties in pt_properties
                ],
                index=data_row_index,
                dtype="float64",
            )

            # 실제 출구 P-T 상태의 엔탈피
            outlet_pt_properties = [
                self._calculate_pt_properties_one(
                    pressure_abs_kpa,
                    temperature_c,
                )
                for pressure_abs_kpa, temperature_c in zip(
                    outlet_pressure_abs,
                    outlet_temperature,
                )
            ]

            outlet_enthalpy = pd.Series(
                [properties[0] for properties in outlet_pt_properties],
                index=data_row_index,
                dtype="float64",
            )

            # kW / (kg/s) = kJ/kg
            estimated_outlet_enthalpy = (
                inlet_enthalpy
                + effective_heater_power / positive_mass_flow
            )

            # -------------------------------------------------
            # 입구압력 기준 포화 물성
            # 입구 평형건도 계산에 사용
            # -------------------------------------------------
            inlet_saturated_properties = [
                self._calculate_saturated_properties_one(
                    pressure_abs_kpa
                )
                for pressure_abs_kpa in inlet_pressure_abs
            ]

            inlet_saturated_liquid_enthalpy = pd.Series(
                [
                    properties[0]
                    for properties in inlet_saturated_properties
                ],
                index=data_row_index,
                dtype="float64",
            )

            inlet_saturated_vapor_enthalpy = pd.Series(
                [
                    properties[1]
                    for properties in inlet_saturated_properties
                ],
                index=data_row_index,
                dtype="float64",
            )

            inlet_latent_enthalpy = (
                inlet_saturated_vapor_enthalpy
                - inlet_saturated_liquid_enthalpy
            )

            valid_inlet_latent_enthalpy = (
                inlet_latent_enthalpy.where(
                    inlet_latent_enthalpy > 0
                )
            )

            # x_in,eq = (h_in - h_f,in) / h_fg,in
            inlet_equilibrium_quality = (
                inlet_enthalpy
                - inlet_saturated_liquid_enthalpy
            ) / valid_inlet_latent_enthalpy

            # -------------------------------------------------
            # 출구압력 기준 포화 물성
            # 출구 건도 및 DWO 무차원수 계산에 사용
            # -------------------------------------------------
            outlet_saturated_properties = [
                self._calculate_saturated_properties_one(
                    pressure_abs_kpa
                )
                for pressure_abs_kpa in outlet_pressure_abs
            ]

            outlet_saturated_liquid_enthalpy = pd.Series(
                [
                    properties[0]
                    for properties in outlet_saturated_properties
                ],
                index=data_row_index,
                dtype="float64",
            )

            outlet_saturated_vapor_enthalpy = pd.Series(
                [
                    properties[1]
                    for properties in outlet_saturated_properties
                ],
                index=data_row_index,
                dtype="float64",
            )

            outlet_saturated_liquid_density = pd.Series(
                [
                    properties[2]
                    for properties in outlet_saturated_properties
                ],
                index=data_row_index,
                dtype="float64",
            )

            outlet_saturated_vapor_density = pd.Series(
                [
                    properties[3]
                    for properties in outlet_saturated_properties
                ],
                index=data_row_index,
                dtype="float64",
            )

            outlet_latent_enthalpy = (
                outlet_saturated_vapor_enthalpy
                - outlet_saturated_liquid_enthalpy
            )

            valid_outlet_latent_enthalpy = (
                outlet_latent_enthalpy.where(
                    outlet_latent_enthalpy > 0
                )
            )

            valid_outlet_vapor_density = (
                outlet_saturated_vapor_density.where(
                    outlet_saturated_vapor_density > 0
                )
            )

            # 출구 평형건도
            # TK2 Outlet P와 TK2 Outlet T로 구한 실제 출구 엔탈피를 사용한다.
            # x_out,eq = (h_out(P_out, T_out) - h_f,out) / h_fg,out
            outlet_equilibrium_quality = (
                outlet_enthalpy
                - outlet_saturated_liquid_enthalpy
            ) / valid_outlet_latent_enthalpy

            density_ratio = (
                outlet_saturated_liquid_density
                - outlet_saturated_vapor_density
            ) / valid_outlet_vapor_density

            # -------------------------------------------------
            # DWO 상변화수
            #
            # Npch = Q / (A G h_fg)
            #        × (rho_f - rho_g) / rho_g
            #
            # A × G = 질량유량이므로 A와 G 대신 mass_flow 사용
            # 포화 물성 기준압력은 출구 절대압력
            # -------------------------------------------------
            phase_change_number = (
                effective_heater_power
                / (
                    positive_mass_flow
                    * valid_outlet_latent_enthalpy
                )
                * density_ratio
            )

            # -------------------------------------------------
            # DWO 과냉각도수
            #
            # Nsub = (h_f,sat - h_in) / h_fg
            #        × (rho_f - rho_g) / rho_g
            #
            # 포화 물성 기준압력은 출구 절대압력
            # -------------------------------------------------
            subcooling_number = (
                (
                    outlet_saturated_liquid_enthalpy
                    - inlet_enthalpy
                )
                / valid_outlet_latent_enthalpy
                * density_ratio
            )

            liquid_transit_time = (
                inlet_density
                * self.config.heated_flow_volume_m3
                / positive_mass_flow
            )

        else:
            print(
                f"  [알림] {file_name}: iapws 라이브러리가 없어 "
                "엔탈피, 밀도, 평형건도, 상변화수, 과냉각도수 및 "
                "통과시간은 빈 값으로 저장합니다. "
                "계산하려면 'pip install iapws'를 실행하세요."
            )

        return CalculatedThermalHydraulicSeries(
            data_row_index=data_row_index,
            inlet_pressure_abs_series=inlet_pressure_abs,
            outlet_pressure_abs_series=outlet_pressure_abs,
            mean_pressure_series=mean_pressure,
            mass_flux_series=mass_flux,
            heat_flux_series=heat_flux,
            inlet_enthalpy_series=inlet_enthalpy,
            estimated_outlet_enthalpy_series=estimated_outlet_enthalpy,
            inlet_equilibrium_quality_series=inlet_equilibrium_quality,
            outlet_equilibrium_quality_series=outlet_equilibrium_quality,
            phase_change_number_series=phase_change_number,
            subcooling_number_series=subcooling_number,
            inlet_density_series=inlet_density,
            liquid_transit_time_series=liquid_transit_time,
        )


# =========================================================
# 9. 계산한 T_sat, T_sub 및 단위 추가하기
# =========================================================
class ThermalColumnAppender:
    """입·출구 T_sat 및 T_sub 컬럼과 단위를 결과에 추가한다."""

    def __init__(
        self,
        column_names: ThermalCalculationColumnNames,
        unit_row_index: int = 0,
    ):
        self.column_names = column_names
        self.unit_row_index = unit_row_index

    def remove_existing_thermal_columns(self, unit_row_df: pd.DataFrame) -> pd.DataFrame:
        """기존 열이 있으면 새 계산값으로 대체하기 위해 제거한다."""
        result = unit_row_df.copy()

        columns_to_remove = [
            column
            for column in [
                self.column_names.t_sat,
                self.column_names.t_sub,
                self.column_names.outlet_t_sat,
                self.column_names.outlet_t_sub,
            ]
            if column in result.columns
        ]

        if columns_to_remove:
            result = result.drop(columns=columns_to_remove)

        return result

    def add_empty_thermal_columns_with_units(self, unit_row_df: pd.DataFrame) -> pd.DataFrame:
        result = self.remove_existing_thermal_columns(unit_row_df)

        result[self.column_names.t_sat] = pd.Series("", index=result.index, dtype="object")
        result[self.column_names.t_sub] = pd.Series("", index=result.index, dtype="object")
        result[self.column_names.outlet_t_sat] = pd.Series("", index=result.index, dtype="object")
        result[self.column_names.outlet_t_sub] = pd.Series("", index=result.index, dtype="object")

        result.loc[self.unit_row_index, self.column_names.t_sat] = self.column_names.t_sat_unit
        result.loc[self.unit_row_index, self.column_names.t_sub] = self.column_names.t_sub_unit
        result.loc[
            self.unit_row_index,
            self.column_names.outlet_t_sat,
        ] = self.column_names.outlet_t_sat_unit
        result.loc[
            self.unit_row_index,
            self.column_names.outlet_t_sub,
        ] = self.column_names.outlet_t_sub_unit

        return result

    def add_calculated_tsat_tsub_and_unit_columns(
        self,
        unit_row_df: pd.DataFrame,
        calculated_series: CalculatedThermalSeries | None,
    ) -> pd.DataFrame:
        result = self.add_empty_thermal_columns_with_units(unit_row_df)

        if calculated_series is None:
            return result

        result.loc[calculated_series.data_row_index, self.column_names.t_sat] = calculated_series.t_sat_series
        result.loc[calculated_series.data_row_index, self.column_names.t_sub] = calculated_series.t_sub_series
        result.loc[
            calculated_series.data_row_index,
            self.column_names.outlet_t_sat,
        ] = calculated_series.outlet_t_sat_series
        result.loc[
            calculated_series.data_row_index,
            self.column_names.outlet_t_sub,
        ] = calculated_series.outlet_t_sub_series

        return result


class DifferentialPressureColumnAppender:
    """Outlet T_sub 오른쪽에 TK2 DP_inout 컬럼과 단위를 추가하는 클래스"""

    def __init__(
        self,
        column_names: ThermalCalculationColumnNames,
        unit_row_index: int = 0,
    ):
        self.column_names = column_names
        self.unit_row_index = unit_row_index

    def add_calculated_dp_inout_and_unit_column(
        self,
        converted_df: pd.DataFrame,
        calculated_series: CalculatedDifferentialPressureSeries | None,
    ) -> pd.DataFrame:
        result = converted_df.copy()

        # 기존 TK2 DP_inout 열이 있으면 중복되지 않도록 제거한 뒤,
        # Outlet T_sub의 바로 오른쪽에 다시 추가한다.
        if self.column_names.dp_inout in result.columns:
            result = result.drop(columns=[self.column_names.dp_inout])

        if self.column_names.outlet_t_sub in result.columns:
            insert_anchor = self.column_names.outlet_t_sub
        else:
            insert_anchor = self.column_names.t_sub

        insert_position = result.columns.get_loc(insert_anchor) + 1
        result.insert(insert_position, self.column_names.dp_inout, pd.Series("", index=result.index, dtype="object"))
        result.loc[
            self.unit_row_index,
            self.column_names.dp_inout,
        ] = self.column_names.dp_inout_unit

        if calculated_series is None:
            return result

        result.loc[
            calculated_series.data_row_index,
            self.column_names.dp_inout,
        ] = calculated_series.dp_inout_series

        return result


class ThermalHydraulicStateColumnAppender:
    """TK2 DP_inout 오른쪽에 열수력 상태 계산 컬럼과 단위를 추가한다."""

    def __init__(
        self,
        column_names: ThermalHydraulicColumnNames,
        thermal_column_names: ThermalCalculationColumnNames,
        unit_row_index: int = 0,
    ):
        self.column_names = column_names
        self.thermal_column_names = thermal_column_names
        self.unit_row_index = unit_row_index

    def add_calculated_columns(
        self,
        converted_df: pd.DataFrame,
        calculated_series: CalculatedThermalHydraulicSeries | None,
    ) -> pd.DataFrame:
        result = converted_df.copy()

        output_columns = self.column_names.output_columns_with_units()
        legacy_columns = ["Equilibrium Quality_est", "Outlet Equilibrium Quality_est"]
        existing_columns = [
            column
            for column, _ in output_columns
            if column in result.columns
        ]
        existing_columns.extend(
            column
            for column in legacy_columns
            if column in result.columns
        )
        if existing_columns:
            result = result.drop(columns=existing_columns)

        if self.thermal_column_names.dp_inout in result.columns:
            insert_position = result.columns.get_loc(self.thermal_column_names.dp_inout) + 1
        elif self.thermal_column_names.t_sub in result.columns:
            insert_position = result.columns.get_loc(self.thermal_column_names.t_sub) + 1
        else:
            insert_position = len(result.columns)

        for offset, (column, unit) in enumerate(output_columns):
            result.insert(insert_position + offset, column, pd.Series("", index=result.index, dtype="object"))
            result.loc[self.unit_row_index, column] = unit

        if calculated_series is None:
            return result

        series_by_column = {
            self.column_names.inlet_pressure_abs: calculated_series.inlet_pressure_abs_series,
            self.column_names.outlet_pressure_abs: calculated_series.outlet_pressure_abs_series,
            self.column_names.mean_pressure: calculated_series.mean_pressure_series,
            self.column_names.mass_flux: calculated_series.mass_flux_series,
            self.column_names.heat_flux: calculated_series.heat_flux_series,
            self.column_names.inlet_enthalpy: calculated_series.inlet_enthalpy_series,
            self.column_names.estimated_outlet_enthalpy: (
                calculated_series.estimated_outlet_enthalpy_series
            ),
            self.column_names.inlet_equilibrium_quality: (
                calculated_series.inlet_equilibrium_quality_series
            ),
            self.column_names.outlet_equilibrium_quality: (
                calculated_series.outlet_equilibrium_quality_series
            ),
            self.column_names.phase_change_number: (
                calculated_series.phase_change_number_series
            ),
            self.column_names.subcooling_number: (
                calculated_series.subcooling_number_series
            ),
            self.column_names.inlet_density: calculated_series.inlet_density_series,
            self.column_names.liquid_transit_time: calculated_series.liquid_transit_time_series,
        }

        for column, series in series_by_column.items():
            result.loc[calculated_series.data_row_index, column] = series

        return result


# =========================================================
# 10. Avg 평균행 추가하기
# =========================================================
class AverageRowAppender:
    """
    엑셀 기준 3행에 Avg 평균값 행을 추가하는 클래스.

    저장 결과:
    - 엑셀 1행: Description 컬럼명
    - 엑셀 2행: Unit
    - 엑셀 3행: Avg 평균값
    - 엑셀 4행 이후: 원본 및 계산 데이터

    평균행의 첫 번째 칸에는 'Avg'를 기록하고,
    나머지 숫자형 열에는 데이터 전체의 산술평균을 기록한다.
    """

    unit_row_index: int = 0

    def __init__(self, decimal_places: int = 3, average_label: str = "Avg"):
        self.decimal_places = decimal_places
        self.average_label = average_label

    def add_average_row_under_unit_row(self, converted_df: pd.DataFrame) -> pd.DataFrame:
        if converted_df.empty or len(converted_df.columns) == 0:
            return converted_df.copy()

        # 현재 DataFrame의 0번 행은 단위행이며, 평균 계산에서는 제외한다.
        data_df = converted_df.drop(index=self.unit_row_index, errors="ignore")

        average_values: dict[str, object] = {}
        for column in converted_df.columns:
            numeric_series = pd.to_numeric(data_df[column], errors="coerce")

            if numeric_series.notna().any():
                average_values[column] = round(
                    float(numeric_series.mean()),
                    self.decimal_places,
                )
            else:
                average_values[column] = ""

        # 평균행임을 알아볼 수 있도록 첫 번째 열에는 Avg를 기록한다.
        first_column = converted_df.columns[0]
        average_values[first_column] = self.average_label

        unit_row = converted_df.iloc[[self.unit_row_index]]
        data_rows = converted_df.drop(index=self.unit_row_index, errors="ignore")
        average_row = pd.DataFrame([average_values], columns=converted_df.columns)

        return pd.concat(
            [unit_row, average_row, data_rows],
            ignore_index=True,
        )


# =========================================================
# 11. 변환 순서 제어
# =========================================================
class OrderedExcelConversionPipeline:
    """
    사용자가 지정한 작업 순서를 그대로 실행하는 클래스

    1. xls 파일 불러오기
    2. 컬럼 이름 변경하기
    3. TK2 Inlet P에 +98 kPa, TK2 Outlet P에 +81.5 kPa를 더해 절대압력으로 변환
    4. 행 추가해서 단위 작성
    5. 변경된 이름으로 입·출구 T_sat, T_sub, TK2 DP_inout 및 열수력 상태 계산하기
    6. 계산한 입·출구 T_sat, T_sub 및 단위 추가하기
    7. Outlet T_sub 오른쪽에 TK2 DP_inout 및 단위 추가하기
    8. TK2 DP_inout 오른쪽에 열수력 상태 컬럼 및 단위 추가하기
    9. Avg 평균행 추가하기
    10. 저장하기
    """

    def __init__(
        self,
        xls_loader: TabSeparatedXlsFileLoader,
        column_renamer: SensorColumnDescriptionRenamer,
        absolute_pressure_converter: AbsolutePressureColumnConverter,
        unit_row_appender: UnitRowAppender,
        thermal_column_calculator: ThermalColumnCalculator,
        thermal_column_appender: ThermalColumnAppender,
        differential_pressure_calculator: DifferentialPressureCalculator,
        differential_pressure_column_appender: DifferentialPressureColumnAppender,
        thermal_hydraulic_state_calculator: ThermalHydraulicStateCalculator,
        thermal_hydraulic_state_column_appender: ThermalHydraulicStateColumnAppender,
        average_row_appender: AverageRowAppender,
    ):
        self.xls_loader = xls_loader
        self.column_renamer = column_renamer
        self.absolute_pressure_converter = absolute_pressure_converter
        self.unit_row_appender = unit_row_appender
        self.thermal_column_calculator = thermal_column_calculator
        self.thermal_column_appender = thermal_column_appender
        self.differential_pressure_calculator = differential_pressure_calculator
        self.differential_pressure_column_appender = differential_pressure_column_appender
        self.thermal_hydraulic_state_calculator = thermal_hydraulic_state_calculator
        self.thermal_hydraulic_state_column_appender = thermal_hydraulic_state_column_appender
        self.average_row_appender = average_row_appender

    def create_converted_dataframe_from_xls_file(self, input_file: Path) -> pd.DataFrame:
        # 1. xls 파일 불러오기
        raw_df = self.xls_loader.load_xls_file(input_file)

        # 2. 컬럼 이름 변경하기
        description_named_df = self.column_renamer.change_tag_columns_to_description_names(raw_df)

        # 3. TK2 입·출구 게이지압력을 절대압력(kPa)으로 변환
        absolute_pressure_df = (
            self.absolute_pressure_converter.convert_tk2_pressures_to_absolute(
                description_named_df
            )
        )

        # 4. 행 추가해서 단위 작성
        unit_row_df = self.unit_row_appender.add_unit_row_under_description_header(absolute_pressure_df)

        # 5. 변경된 이름으로 입·출구 T_sat 및 T_sub 계산하기
        calculated_thermal_series = (
            self.thermal_column_calculator.calculate_tsat_and_tsub_using_description_names(
                unit_row_df,
                file_name=input_file.name,
            )
        )

        # TK2 Inlet P - TK2 Outlet P로 TK2 DP_inout 계산하기
        calculated_dp_inout_series = (
            self.differential_pressure_calculator.calculate_dp_inout_using_description_names(
                unit_row_df,
                file_name=input_file.name,
            )
        )

        # 입구 T1, 질량유량, 열출력 및 입·출구 압력으로 열수력 상태 계산
        calculated_thermal_hydraulic_series = (
            self.thermal_hydraulic_state_calculator.calculate_using_description_names(
                unit_row_df,
                file_name=input_file.name,
            )
        )

        # 6. 계산한 입·출구 T_sat, T_sub 및 단위 추가하기
        converted_df = self.thermal_column_appender.add_calculated_tsat_tsub_and_unit_columns(
            unit_row_df,
            calculated_thermal_series,
        )

        # 7. Outlet T_sub 오른쪽에 TK2 DP_inout 및 단위 추가하기
        converted_df = (
            self.differential_pressure_column_appender.add_calculated_dp_inout_and_unit_column(
                converted_df,
                calculated_dp_inout_series,
            )
        )

        # 8. TK2 DP_inout 오른쪽에 열수력 상태 계산값과 단위 추가
        converted_df = self.thermal_hydraulic_state_column_appender.add_calculated_columns(
            converted_df,
            calculated_thermal_hydraulic_series,
        )

        # 9. 엑셀 3행에 Avg 평균값 추가
        converted_df_with_average = self.average_row_appender.add_average_row_under_unit_row(
            converted_df
        )

        return converted_df_with_average


# =========================================================
# 12. 추후 플롯 기능을 위한 데이터 준비 위치
# =========================================================
class PlotDataFramePreparer:
    """
    추후 플롯 기능 추가 시 사용하는 전처리 클래스.

    변환 결과 DataFrame 기준:
    - index 0: 단위행(엑셀 2행)
    - index 1: Avg 평균행(엑셀 3행)
    - index 2 이후: 실제 데이터(엑셀 4행 이후)

    따라서 플롯에는 단위행과 평균행을 모두 제외한다.
    """

    metadata_row_indices: tuple[int, int] = (0, 1)

    def remove_metadata_rows_for_plot(self, converted_df: pd.DataFrame) -> pd.DataFrame:
        return converted_df.drop(
            index=list(self.metadata_row_indices),
            errors="ignore",
        ).reset_index(drop=True)

    # 기존 코드와의 호환성을 위해 함수명은 유지한다.
    # Avg 행이 추가되었으므로 실제로는 단위행과 평균행을 함께 제거한다.
    def remove_unit_row_for_plot(self, converted_df: pd.DataFrame) -> pd.DataFrame:
        return self.remove_metadata_rows_for_plot(converted_df)

    def convert_columns_to_numeric_for_plot(
        self,
        plot_df: pd.DataFrame,
        columns: Iterable[str],
    ) -> pd.DataFrame:
        result = plot_df.copy()
        for column in columns:
            if column in result.columns:
                result[column] = pd.to_numeric(result[column], errors="coerce")
        return result


# =========================================================
# 13. 저장하기
# =========================================================
class ConvertedExcelFileSaver:
    """변환된 DataFrame을 .xlsx 파일로 저장하는 클래스"""

    def __init__(self, config: ConverterConfig):
        self.config = config

    def save_converted_excel_file(self, converted_df: pd.DataFrame, output_file: Path) -> None:
        converted_df.to_excel(output_file, index=False, engine=self.config.excel_engine)


# =========================================================
# 14. 파일 변환 실행
# =========================================================
class ExcelBatchConverter:
    """폴더 내 .xls 파일을 읽어 .xlsx로 일괄 변환하는 클래스"""

    def __init__(self, config: ConverterConfig):
        self.config = config
        self.catalog = ColumnCatalog.default()
        self.thermal_column_names = ThermalCalculationColumnNames()
        self.thermal_hydraulic_column_names = ThermalHydraulicColumnNames()

        self.xls_loader = TabSeparatedXlsFileLoader(config=self.config)
        self.column_renamer = SensorColumnDescriptionRenamer(catalog=self.catalog)
        self.absolute_pressure_converter = AbsolutePressureColumnConverter(config=self.config)
        self.unit_row_appender = UnitRowAppender(catalog=self.catalog)
        self.sat_calculator = SaturationTemperatureCalculator()
        self.thermal_column_calculator = ThermalColumnCalculator(
            sat_calculator=self.sat_calculator,
            column_names=self.thermal_column_names,
            unit_row_index=self.unit_row_appender.unit_row_index,
        )
        self.thermal_column_appender = ThermalColumnAppender(
            column_names=self.thermal_column_names,
            unit_row_index=self.unit_row_appender.unit_row_index,
        )
        self.differential_pressure_calculator = DifferentialPressureCalculator(
            column_names=self.thermal_column_names,
            unit_row_index=self.unit_row_appender.unit_row_index,
        )
        self.differential_pressure_column_appender = DifferentialPressureColumnAppender(
            column_names=self.thermal_column_names,
            unit_row_index=self.unit_row_appender.unit_row_index,
        )
        self.thermal_hydraulic_state_calculator = ThermalHydraulicStateCalculator(
            config=self.config,
            column_names=self.thermal_hydraulic_column_names,
            unit_row_index=self.unit_row_appender.unit_row_index,
        )
        self.thermal_hydraulic_state_column_appender = ThermalHydraulicStateColumnAppender(
            column_names=self.thermal_hydraulic_column_names,
            thermal_column_names=self.thermal_column_names,
            unit_row_index=self.unit_row_appender.unit_row_index,
        )
        self.average_row_appender = AverageRowAppender(
            decimal_places=self.config.average_decimal_places,
        )
        self.conversion_pipeline = OrderedExcelConversionPipeline(
            xls_loader=self.xls_loader,
            column_renamer=self.column_renamer,
            absolute_pressure_converter=self.absolute_pressure_converter,
            unit_row_appender=self.unit_row_appender,
            thermal_column_calculator=self.thermal_column_calculator,
            thermal_column_appender=self.thermal_column_appender,
            differential_pressure_calculator=self.differential_pressure_calculator,
            differential_pressure_column_appender=self.differential_pressure_column_appender,
            thermal_hydraulic_state_calculator=self.thermal_hydraulic_state_calculator,
            thermal_hydraulic_state_column_appender=self.thermal_hydraulic_state_column_appender,
            average_row_appender=self.average_row_appender,
        )
        self.file_saver = ConvertedExcelFileSaver(config=self.config)

    def prepare_output_folder(self) -> None:
        self.config.output_folder.mkdir(parents=True, exist_ok=True)

    def get_input_files(self) -> list[Path]:
        return sorted(self.config.input_folder.glob(self.config.input_pattern))

    def output_path_for(self, input_file: Path) -> Path:
        return self.config.output_folder / f"{input_file.stem}.xlsx"

    def convert_one_file(self, input_file: Path) -> None:
        output_file = self.output_path_for(input_file)

        converted_df = self.conversion_pipeline.create_converted_dataframe_from_xls_file(input_file)

        # 10. 저장하기
        self.file_saver.save_converted_excel_file(converted_df, output_file)
        print(f"✔️ 변환 완료: {input_file.name}  ->  {output_file.name}")

    def convert_all(self) -> None:
        self.prepare_output_folder()
        file_list = self.get_input_files()

        if not file_list:
            print("해당 폴더에 .xls 파일이 없습니다.")
            return

        print(f"총 {len(file_list)}개의 파일을 변환합니다...\n")

        for file_path in file_list:
            try:
                self.convert_one_file(file_path)
            except Exception as error:
                print(f"❌ 오류 발생 ({file_path.name}): {error}")

        print("\n🎉 모든 변환 및 데이터 추가 작업이 완료되었습니다!")
        print(f"결과 확인: {self.config.output_folder}")


# =========================================================
# 15. 실행부
# =========================================================
def main() -> None:
    config = ConverterConfig()
    converter = ExcelBatchConverter(config)
    converter.convert_all()


if __name__ == "__main__":
    main()