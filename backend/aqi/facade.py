"""AirQualityFacade: the single entry point the Flask API uses.

Facade pattern: three simple calls (get_map, get_city, search) hide the
repository, model and AQI classes behind them.
"""
from __future__ import annotations

from .aqi_calculator import AQICalculator, AQICategory
from .models import POLLUTANT_LABELS, POLLUTANTS, City, to_iso
from .repository import CityRepository


class AirQualityFacade:
    def __init__(self, repository: CityRepository, calculator: AQICalculator | None = None) -> None:
        self._repo = repository
        self._calc = calculator or AQICalculator()

    def get_map(self) -> dict:
        cities = self._repo.find_all()
        stamps = [c.updated_at for c in cities if c.updated_at]
        return {
            "updated_at": to_iso(max(stamps)) if stamps else None,
            "categories": [c.to_dict() for c in AQICategory.all()],
            "pollutants": [{"key": p, "label": POLLUTANT_LABELS[p]} for p in POLLUTANTS],
            "cities": [self._summary(c) for c in cities],
        }

    def get_city(self, city_id: str) -> dict | None:
        city = self._repo.find_by_id(city_id)
        if city is None:
            return None
        data = self._summary(city)
        data["history"] = [{"time": to_iso(t), "aqi": aqi} for t, aqi in self._repo.get_history(city.id)]
        return data

    def search(self, name: str, limit: int = 10) -> list[dict]:
        return [self._summary(c) for c in self._repo.find_by_name(name, limit)]

    # admin
    def get_sources(self) -> list[dict]:
        return self._repo.get_sources()

    def set_source_enabled(self, name: str, enabled: bool) -> bool:
        return self._repo.set_source_enabled(name, enabled)

    def _summary(self, city: City) -> dict:
        category = AQICategory.for_aqi(city.aqi)
        pollutants = {}
        for p in POLLUTANTS:
            reading = city.reading_for(p)
            if reading is None:
                continue
            sub = city.sub_indices.get(p)
            pollutants[p] = {
                "label": POLLUTANT_LABELS[p],
                "value": reading.value,
                "unit": reading.unit,
                "aqi": sub,
                "colour": self._calc.colour(sub),
                "source": reading.source,
                "measured_at": to_iso(reading.measured_at),
            }
        return {
            "id": city.id,
            "name": city.name,
            "province": city.province,
            "country": city.country,
            "lat": city.lat,
            "lon": city.lon,
            "aqi": city.aqi,
            "category": category.to_dict() if category else None,
            "dominant_pollutant": city.dominant_pollutant,
            "pollutants": pollutants,
            "updated_at": to_iso(city.updated_at),
        }
