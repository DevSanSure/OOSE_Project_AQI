"""OpenAQSource: measured station data from the OpenAQ v3 API (needs an API key).

Rate-limit strategy (progress report, section 7):
  * one paged call lists every Canadian station once per run,
  * only the nearest fresh station per tracked city is queried,
  * calls are spaced ~1.1 s apart (OpenAQ allows 60/min),
  * HTTP 429 -> wait and retry (handled in DataSource._get_json).
"""
from __future__ import annotations

import math
import time
from datetime import timedelta
from typing import Any

from ..models import City, Reading, from_iso, utc_now
from .base import DataSource, SourceError

_BASE = "https://api.openaq.org/v3"
_PARAMETERS = {"pm25", "pm10", "o3", "no2", "so2", "co"}


class OpenAQSource(DataSource):
    def __init__(self, api_key: str, country_iso: str = "CA", radius_km: float = 25.0,
                 request_gap_s: float = 1.1, enabled: bool = True, priority: int = 1) -> None:
        super().__init__("openaq", enabled=enabled and bool(api_key), priority=priority)
        self._api_key = api_key
        self._country = country_iso
        self._radius_km = radius_km
        self._gap = request_gap_s

    # ---- template-method steps -------------------------------------------
    def fetch(self, cities: list[City]) -> dict[str, Any]:
        if not self._api_key:
            raise SourceError("openaq: OPENAQ_API_KEY is not set")
        locations = self._list_locations()
        assignments = self._assign_nearest(cities, locations)
        latest: dict[int, list[dict]] = {}
        for loc_id in sorted(set(assignments.values())):
            latest[loc_id] = self._request(f"/locations/{loc_id}/latest").get("results", [])
        return {"locations": {loc["id"]: loc for loc in locations},
                "assignments": assignments, "latest": latest}

    def normalize(self, raw: dict[str, Any], cities: list[City]) -> dict[str, list[Reading]]:
        out: dict[str, list[Reading]] = {}
        for city_id, loc_id in raw["assignments"].items():
            location = raw["locations"][loc_id]
            sensors = {s["id"]: s.get("parameter", {}) for s in location.get("sensors", [])}
            readings = []
            for item in raw["latest"].get(loc_id, []):
                param = sensors.get(item.get("sensorsId"), {})
                name = param.get("name")
                measured_at = from_iso((item.get("datetime") or {}).get("utc"))
                if name in _PARAMETERS and measured_at and item.get("value") is not None:
                    readings.append(Reading(name, float(item["value"]), param.get("units", ""),
                                            measured_at, self.name))
            out[city_id] = readings
        return out

    # ---- helpers ----------------------------------------------------------
    def _request(self, path: str, params: dict | None = None) -> dict:
        data = self._get_json(_BASE + path, params=params, headers={"X-API-Key": self._api_key})
        time.sleep(self._gap)
        return data

    def _list_locations(self) -> list[dict]:
        locations, page = [], 1
        while True:
            data = self._request("/locations", {"iso": self._country, "limit": 1000, "page": page})
            results = data.get("results", [])
            locations.extend(results)
            if len(results) < 1000 or page >= 10:
                return locations
            page += 1

    def _assign_nearest(self, cities: list[City], locations: list[dict]) -> dict[str, int]:
        """Map each city to its nearest station that reported recently and measures a pollutant we use."""
        fresh_after = utc_now() - timedelta(hours=6)
        candidates = []
        for loc in locations:
            coords = loc.get("coordinates") or {}
            last = from_iso((loc.get("datetimeLast") or {}).get("utc"))
            params = {s.get("parameter", {}).get("name") for s in loc.get("sensors", [])}
            if coords.get("latitude") is None or not last or last < fresh_after or not params & _PARAMETERS:
                continue
            candidates.append((loc["id"], coords["latitude"], coords["longitude"]))
        assignments = {}
        for city in cities:
            best = min(candidates, key=lambda c: _haversine_km(city.lat, city.lon, c[1], c[2]), default=None)
            if best and _haversine_km(city.lat, city.lon, best[1], best[2]) <= self._radius_km:
                assignments[city.id] = best[0]
        return assignments


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
