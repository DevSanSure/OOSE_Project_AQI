"""AQICalculator and AQICategory.

The EPA breakpoint tables and the interpolation formula are kept private to
AQICalculator (encapsulation); callers only see calculate()/evaluate().

Breakpoints follow the U.S. EPA AQI Technical Assistance Document including the
February 2024 PM2.5 update. Simplification (documented for the report): we apply
the tables to the latest hourly concentration instead of the official 24-hour
(PM) / 8-hour (O3, CO) averages, which is the common approach for live maps.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .models import POLLUTANTS, Reading

_MOLAR_VOLUME = 24.45  # litres per mole at 25 °C, 1 atm
_MOLECULAR_WEIGHT = {"o3": 48.00, "no2": 46.01, "so2": 64.07, "co": 28.01}


@dataclass(frozen=True)
class AQICategory:
    """Maps an AQI score to its EPA label and map colour."""

    key: str
    label: str
    low: int
    high: int
    colour: str
    text_colour: str
    advice: str

    @classmethod
    def all(cls) -> tuple["AQICategory", ...]:
        return _CATEGORIES

    @classmethod
    def for_aqi(cls, aqi: int | None) -> "AQICategory | None":
        if aqi is None:
            return None
        for category in _CATEGORIES:
            if aqi <= category.high:
                return category
        return _CATEGORIES[-1]

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "low": self.low,
            "high": self.high,
            "colour": self.colour,
            "text_colour": self.text_colour,
            "advice": self.advice,
        }


_CATEGORIES = (
    AQICategory("good", "Good", 0, 50, "#00E400", "#0b2e0b",
                "Air quality is satisfactory and poses little or no risk."),
    AQICategory("moderate", "Moderate", 51, 100, "#FFFF00", "#3a3a00",
                "Unusually sensitive people should consider reducing prolonged outdoor exertion."),
    AQICategory("usg", "Unhealthy for Sensitive Groups", 101, 150, "#FF7E00", "#3d1e00",
                "Children, older adults and people with heart or lung disease should limit prolonged outdoor exertion."),
    AQICategory("unhealthy", "Unhealthy", 151, 200, "#FF0000", "#ffffff",
                "Everyone may begin to feel effects; sensitive groups should avoid prolonged outdoor exertion."),
    AQICategory("very_unhealthy", "Very Unhealthy", 201, 300, "#8F3F97", "#ffffff",
                "Health alert: everyone should reduce outdoor activity."),
    AQICategory("hazardous", "Hazardous", 301, 500, "#7E0023", "#ffffff",
                "Health warning of emergency conditions: everyone should avoid outdoor activity."),
)


@dataclass(frozen=True)
class AQIResult:
    aqi: int | None
    dominant_pollutant: str | None
    sub_indices: dict[str, int] = field(default_factory=dict)


class AQICalculator:
    """Turns Readings into an AQI score (0-500) using the EPA breakpoint table."""

    # (C_low, C_high, I_low, I_high) in the pollutant's standard unit.
    _BREAKPOINTS: dict[str, tuple[tuple[float, float, int, int], ...]] = {
        "pm25": (  # µg/m³, 2024 update
            (0.0, 9.0, 0, 50), (9.1, 35.4, 51, 100), (35.5, 55.4, 101, 150),
            (55.5, 125.4, 151, 200), (125.5, 225.4, 201, 300), (225.5, 325.4, 301, 500)),
        "pm10": (  # µg/m³
            (0, 54, 0, 50), (55, 154, 51, 100), (155, 254, 101, 150),
            (255, 354, 151, 200), (355, 424, 201, 300), (425, 604, 301, 500)),
        "o3": (  # ppb (8-hour table; values above 200 ppb mapped to the hazardous band)
            (0, 54, 0, 50), (55, 70, 51, 100), (71, 85, 101, 150),
            (86, 105, 151, 200), (106, 200, 201, 300), (201, 604, 301, 500)),
        "no2": (  # ppb
            (0, 53, 0, 50), (54, 100, 51, 100), (101, 360, 101, 150),
            (361, 649, 151, 200), (650, 1249, 201, 300), (1250, 2049, 301, 500)),
        "so2": (  # ppb
            (0, 35, 0, 50), (36, 75, 51, 100), (76, 185, 101, 150),
            (186, 304, 151, 200), (305, 604, 201, 300), (605, 1004, 301, 500)),
        "co": (  # ppm
            (0.0, 4.4, 0, 50), (4.5, 9.4, 51, 100), (9.5, 12.4, 101, 150),
            (12.5, 15.4, 151, 200), (15.5, 30.4, 201, 300), (30.5, 50.4, 301, 500)),
    }
    # Decimal places each pollutant is truncated to before lookup (EPA rule).
    _DECIMALS = {"pm25": 1, "pm10": 0, "o3": 0, "no2": 0, "so2": 0, "co": 1}

    # ---- public API -------------------------------------------------------
    def calculate(self, readings: list[Reading]) -> int | None:
        """Overall AQI = highest pollutant sub-index."""
        return self.evaluate(readings).aqi

    def evaluate(self, readings: list[Reading]) -> AQIResult:
        sub_indices: dict[str, int] = {}
        for reading in readings:
            index = self.sub_index(reading.pollutant, reading.value, reading.unit)
            if index is not None:
                sub_indices[reading.pollutant] = max(index, sub_indices.get(reading.pollutant, 0))
        if not sub_indices:
            return AQIResult(None, None, {})
        dominant = max(sub_indices, key=lambda p: (sub_indices[p], -POLLUTANTS.index(p)))
        return AQIResult(sub_indices[dominant], dominant, sub_indices)

    def sub_index(self, pollutant: str, value: float, unit: str) -> int | None:
        if pollutant not in self._BREAKPOINTS or value is None or value < 0:
            return None
        concentration = self.to_standard_unit(pollutant, value, unit)
        if concentration is None:
            return None
        return self._interpolate(pollutant, self._truncate(pollutant, concentration))

    def colour(self, aqi: int | None) -> str:
        category = AQICategory.for_aqi(aqi)
        return category.colour if category else "#9e9e9e"

    @staticmethod
    def to_standard_unit(pollutant: str, value: float, unit: str) -> float | None:
        """Convert to µg/m³ (PM), ppb (O3/NO2/SO2) or ppm (CO)."""
        u = _canonical_unit(unit)
        if pollutant in ("pm25", "pm10"):
            return {"ug/m3": value, "mg/m3": value * 1000}.get(u)
        mw = _MOLECULAR_WEIGHT.get(pollutant)
        if mw is None:
            return None
        if u == "ug/m3":
            ppb = value * _MOLAR_VOLUME / mw
        elif u == "mg/m3":
            ppb = value * 1000 * _MOLAR_VOLUME / mw
        elif u == "ppm":
            ppb = value * 1000
        elif u == "ppb":
            ppb = value
        else:
            return None
        return ppb / 1000 if pollutant == "co" else ppb

    # ---- private helpers --------------------------------------------------
    def _truncate(self, pollutant: str, value: float) -> float:
        factor = 10 ** self._DECIMALS[pollutant]
        return math.floor(value * factor + 1e-9) / factor

    def _interpolate(self, pollutant: str, c: float) -> int:
        for c_lo, c_hi, i_lo, i_hi in self._BREAKPOINTS[pollutant]:
            if c <= c_hi:
                c = max(c, c_lo)  # falls in a rounding gap -> snap to band start
                return int((i_hi - i_lo) / (c_hi - c_lo) * (c - c_lo) + i_lo + 0.5)
        return 500  # beyond the table


def _canonical_unit(unit: str) -> str:
    u = (unit or "").strip().lower()
    u = u.replace("μ", "u").replace("µ", "u").replace("³", "3").replace(" ", "")
    return {"ug/m3": "ug/m3", "ugm-3": "ug/m3", "mg/m3": "mg/m3", "ppm": "ppm", "ppb": "ppb"}.get(u, u)
