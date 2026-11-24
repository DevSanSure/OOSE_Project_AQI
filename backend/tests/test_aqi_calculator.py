from datetime import datetime, timezone

import pytest

from aqi.aqi_calculator import AQICalculator, AQICategory
from aqi.models import Reading

calc = AQICalculator()
NOW = datetime.now(timezone.utc)


@pytest.mark.parametrize("value,expected", [
    (0.0, 0), (9.0, 50), (9.1, 51), (12.0, 56), (14.1, 60), (35.4, 100), (35.5, 101),
    (35.9, 102), (55.4, 150), (125.4, 200), (225.4, 300), (325.4, 500), (900, 500),
])
def test_pm25_2024_breakpoints(value, expected):
    assert calc.sub_index("pm25", value, "µg/m³") == expected


def test_pm25_truncates_to_one_decimal():
    # 9.09 truncates to 9.0 -> still Good (50), not 51
    assert calc.sub_index("pm25", 9.09, "ug/m3") == 50


@pytest.mark.parametrize("pollutant,value,unit,expected", [
    ("pm10", 54, "µg/m³", 50),
    ("pm10", 155, "µg/m³", 101),
    ("o3", 0.070, "ppm", 100),
    ("o3", 54, "ppb", 50),
    ("no2", 100, "ppb", 100),
    ("so2", 35, "ppb", 50),
    ("co", 4.4, "ppm", 50),
    ("co", 9.4, "ppm", 100),
])
def test_other_pollutant_breakpoints(pollutant, value, unit, expected):
    assert calc.sub_index(pollutant, value, unit) == expected


def test_unit_conversion_ugm3_to_ppb():
    # 100 µg/m³ of O3 = 100 * 24.45 / 48 ≈ 50.9 ppb -> truncated 50 -> AQI 46
    assert calc.to_standard_unit("o3", 100, "μg/m³") == pytest.approx(50.94, abs=0.01)
    assert calc.sub_index("o3", 100, "μg/m³") == 46
    # CO in µg/m³ becomes ppm
    assert calc.to_standard_unit("co", 1145, "µg/m³") == pytest.approx(0.9995, abs=0.001)


def test_rejects_unknown_input():
    assert calc.sub_index("pm25", -1, "µg/m³") is None
    assert calc.sub_index("pm25", 10, "furlongs") is None
    assert calc.sub_index("benzene", 10, "µg/m³") is None


def test_overall_aqi_is_max_subindex_and_dominant():
    readings = [
        Reading("pm25", 40.0, "µg/m³", NOW),   # 112
        Reading("o3", 30, "ppb", NOW),        # 28
        Reading("no2", 120, "ppb", NOW),      # ~104
    ]
    result = calc.evaluate(readings)
    assert result.aqi == calc.sub_index("pm25", 40.0, "µg/m³") == 112
    assert result.dominant_pollutant == "pm25"
    assert set(result.sub_indices) == {"pm25", "o3", "no2"}
    assert calc.calculate(readings) == 112


def test_no_readings_gives_none():
    assert calc.evaluate([]).aqi is None


@pytest.mark.parametrize("aqi,key", [
    (0, "good"), (50, "good"), (51, "moderate"), (101, "usg"), (151, "unhealthy"),
    (201, "very_unhealthy"), (301, "hazardous"), (500, "hazardous"),
])
def test_categories(aqi, key):
    assert AQICategory.for_aqi(aqi).key == key


def test_category_colours():
    assert calc.colour(10) == "#00E400"
    assert calc.colour(400) == "#7E0023"
    assert calc.colour(None) == "#9e9e9e"
