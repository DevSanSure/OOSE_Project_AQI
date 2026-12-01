"""DataScheduler: the Scheduler (timer job) actor.

Strategy pattern: holds a list of interchangeable DataSource objects and runs
the enabled ones in priority order. If OpenAQ fails (e.g. rate limit) or has no
nearby station for a pollutant, Open-Meteo's readings are used instead.

Run hourly by GitHub Actions:   python -m aqi.scheduler run
Backfill 24 h of chart history: python -m aqi.scheduler backfill
"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass, field

from . import config
from .aqi_calculator import AQICalculator
from .models import City, Reading, load_seed_cities, utc_now
from .repository import CityRepository
from .sources import DataSource, OpenMeteoSource, build_default_sources

log = logging.getLogger("aqi.scheduler")


@dataclass
class RunSummary:
    cities_updated: int = 0
    cities_total: int = 0
    source_status: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        sources = ", ".join(f"{k}: {v}" for k, v in self.source_status.items())
        return f"updated {self.cities_updated}/{self.cities_total} cities ({sources})"


class DataScheduler:
    def __init__(self, repository: CityRepository, sources: list[DataSource],
                 calculator: AQICalculator | None = None) -> None:
        self._repo = repository
        self._sources = sorted(sources, key=lambda s: s.priority)
        self._calc = calculator or AQICalculator()

    def prepare(self) -> list[City]:
        self._repo.init_schema()
        self._repo.seed_cities(load_seed_cities(config.CITIES_CSV))
        self._repo.ensure_sources([(s.name, s.priority) for s in self._sources])
        return self._repo.find_all()

    def active_sources(self) -> list[DataSource]:
        """Sources that are configured (e.g. have an API key) AND enabled by the admin."""
        admin_enabled = {row["name"]: row["enabled"] for row in self._repo.get_sources()}
        return [s for s in self._sources if s.enabled and admin_enabled.get(s.name, True)]

    def run_hourly(self) -> RunSummary:
        cities = self.prepare()
        summary = RunSummary(cities_total=len(cities))
        merged: dict[str, dict[str, Reading]] = {c.id: {} for c in cities}

        for source in self._sources:
            if not source.enabled:  # e.g. missing API key: say so instead of leaving last_run empty
                log.warning("source %s skipped: not configured", source.name)
                summary.source_status[source.name] = "skipped: not configured"
                self._repo.record_source_run(source.name, "skipped: not configured")

        for source in self.active_sources():
            try:
                results = source.collect(cities)
            except Exception as exc:  # one failing source must not stop the others
                log.warning("source %s failed: %s", source.name, exc)
                summary.source_status[source.name] = f"error: {exc}"
                self._repo.record_source_run(source.name, f"error: {exc}")
                continue
            for city_id, readings in results.items():
                for reading in readings:
                    merged.setdefault(city_id, {}).setdefault(reading.pollutant, reading)  # higher priority wins
            status = f"ok ({len(results)} cities)"
            summary.source_status[source.name] = status
            self._repo.record_source_run(source.name, status)

        now = utc_now()
        with self._repo.batch():
            for city in cities:
                readings = list(merged.get(city.id, {}).values())
                if self._apply_aqi(city, readings):
                    self._repo.save_readings(city, readings, recorded_at=now)
                    summary.cities_updated += 1
            self._repo.prune()
        return summary

    def backfill(self, hours: int = 24) -> int:
        """Fill the AQI history chart from Open-Meteo's recent hourly data."""
        cities = self.prepare()
        source = next((s for s in self._sources if isinstance(s, OpenMeteoSource)), OpenMeteoSource())
        history = source.fetch_history(cities, hours=hours)
        points = 0
        with self._repo.batch():
            for city in cities:
                for hour, readings in sorted(history.get(city.id, {}).items()):
                    if self._apply_aqi(city, readings):
                        self._repo.save_readings(city, readings, recorded_at=hour, update_current=False)
                        points += 1
        return points

    def _apply_aqi(self, city: City, readings: list[Reading]) -> bool:
        result = self._calc.evaluate(readings)
        if result.aqi is None:
            return False
        city.aqi, city.dominant_pollutant, city.sub_indices = result.aqi, result.dominant_pollutant, result.sub_indices
        city.readings = readings
        return True


def main(argv: list[str] | None = None) -> int:
    from .db import build_repository

    parser = argparse.ArgumentParser(description="Collect air-quality data and store AQI.")
    parser.add_argument("command", choices=["run", "backfill", "init"], nargs="?", default="run")
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    scheduler = DataScheduler(build_repository(), build_default_sources())
    if args.command == "init":
        log.info("schema ready, %d cities", len(scheduler.prepare()))
    elif args.command == "backfill":
        log.info("backfilled %d history points", scheduler.backfill(args.hours))
    else:
        summary = scheduler.run_hourly()
        log.info("run complete: %s", summary)
        if summary.cities_updated == 0:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
