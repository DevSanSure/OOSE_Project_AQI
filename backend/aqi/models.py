"""Domain model: City is composed of its Readings (see class diagram, Figure 3)."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# Pollutants the system understands, in display order.
POLLUTANTS = ("pm25", "pm10", "o3", "no2", "so2", "co")

POLLUTANT_LABELS = {
    "pm25": "PM2.5",
    "pm10": "PM10",
    "o3": "Ozone (O₃)",
    "no2": "Nitrogen dioxide (NO₂)",
    "so2": "Sulphur dioxide (SO₂)",
    "co": "Carbon monoxide (CO)",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def slugify(*parts: str) -> str:
    text = "-".join(parts).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


@dataclass(frozen=True)
class Reading:
    """One measurement of one pollutant at one time."""

    pollutant: str
    value: float
    unit: str
    measured_at: datetime
    source: str = ""


@dataclass
class City:
    """A tracked city, its coordinates and its latest Readings."""

    id: str
    name: str
    province: str
    lat: float
    lon: float
    country: str = "Canada"
    aqi: int | None = None
    dominant_pollutant: str | None = None
    sub_indices: dict[str, int] = field(default_factory=dict)
    readings: list[Reading] = field(default_factory=list)
    updated_at: datetime | None = None

    @classmethod
    def create(cls, name: str, province: str, lat: float, lon: float, country: str = "Canada") -> "City":
        return cls(id=slugify(name, province), name=name, province=province, lat=lat, lon=lon, country=country)

    def reading_for(self, pollutant: str) -> Reading | None:
        return next((r for r in self.readings if r.pollutant == pollutant), None)


def load_seed_cities(path: Path) -> list[City]:
    with open(path, newline="", encoding="utf-8") as fh:
        return [
            City.create(row["name"], row["province"], float(row["lat"]), float(row["lon"]))
            for row in csv.DictReader(fh)
        ]
