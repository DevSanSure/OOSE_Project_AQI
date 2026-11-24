"""OpenMeteoSource: modelled air quality for any coordinates (no API key).

Used as the backup source: fills pollutants OpenAQ has no station for.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ..models import City, Reading, utc_now
from .base import DataSource

_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
# Open-Meteo variable name -> our pollutant key
_VARIABLES = {
    "pm2_5": "pm25",
    "pm10": "pm10",
    "ozone": "o3",
    "nitrogen_dioxide": "no2",
    "sulphur_dioxide": "so2",
    "carbon_monoxide": "co",
}
_BATCH = 50  # coordinates per request


class OpenMeteoSource(DataSource):
    def __init__(self, enabled: bool = True, priority: int = 2) -> None:
        super().__init__("openmeteo", enabled=enabled, priority=priority)

    # ---- template-method steps -------------------------------------------
    def fetch(self, cities: list[City]) -> list[tuple[City, dict]]:
        return self._fetch_batches(cities, {"current": ",".join(_VARIABLES)})

    def normalize(self, raw: list[tuple[City, dict]], cities: list[City]) -> dict[str, list[Reading]]:
        out: dict[str, list[Reading]] = {}
        for city, payload in raw:
            current = payload.get("current") or {}
            units = payload.get("current_units") or {}
            measured_at = _parse_time(current.get("time"))
            if measured_at is None:
                continue
            out[city.id] = [
                Reading(pollutant, float(current[var]), units.get(var, "μg/m³"), measured_at, self.name)
                for var, pollutant in _VARIABLES.items()
                if current.get(var) is not None
            ]
        return out

    # ---- extra capability: hourly history for backfilling charts ----------
    def fetch_history(self, cities: list[City], hours: int = 24) -> dict[str, dict[datetime, list[Reading]]]:
        raw = self._fetch_batches(cities, {"hourly": ",".join(_VARIABLES), "past_days": 2, "forecast_days": 1})
        now = utc_now()
        start = now - timedelta(hours=hours)
        history: dict[str, dict[datetime, list[Reading]]] = {}
        for city, payload in raw:
            hourly = payload.get("hourly") or {}
            units = payload.get("hourly_units") or {}
            per_hour: dict[datetime, list[Reading]] = {}
            for i, stamp in enumerate(hourly.get("time", [])):
                t = _parse_time(stamp)
                if t is None or t < start or t > now:
                    continue
                readings = []
                for var, pollutant in _VARIABLES.items():
                    values = hourly.get(var) or []
                    if i < len(values) and values[i] is not None and values[i] >= 0:
                        readings.append(Reading(pollutant, float(values[i]), units.get(var, "μg/m³"), t, self.name))
                if readings:
                    per_hour[t] = readings
            history[city.id] = per_hour
        return history

    # ---- helpers ----------------------------------------------------------
    def _fetch_batches(self, cities: list[City], extra: dict) -> list[tuple[City, dict]]:
        pairs: list[tuple[City, dict]] = []
        for start in range(0, len(cities), _BATCH):
            batch = cities[start:start + _BATCH]
            params = {
                "latitude": ",".join(f"{c.lat:.4f}" for c in batch),
                "longitude": ",".join(f"{c.lon:.4f}" for c in batch),
                "timezone": "GMT",
                **extra,
            }
            data: Any = self._get_json(_URL, params=params)
            payloads = data if isinstance(data, list) else [data]
            pairs.extend(zip(batch, payloads))
        return pairs


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
