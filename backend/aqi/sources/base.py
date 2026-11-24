"""DataSource: abstract base class for every air-quality source.

Template Method pattern: collect() fixes the algorithm (fetch -> normalize ->
validate); subclasses only implement fetch() and normalize().
Adapter pattern: each subclass's normalize() translates its API's JSON into the
shared Reading objects, so the rest of the system never sees API-specific data.
"""
from __future__ import annotations

import logging
import math
import time
from abc import ABC, abstractmethod
from datetime import timedelta
from typing import Any

import requests

from ..models import POLLUTANTS, City, Reading, utc_now

log = logging.getLogger(__name__)


class SourceError(Exception):
    """Raised when a source cannot deliver data (network, auth, rate limit)."""


class DataSource(ABC):
    USER_AGENT = "Team8-AQI-Map/1.0 (INFO 3150 student project)"

    def __init__(self, name: str, enabled: bool = True, priority: int = 100,
                 max_age: timedelta = timedelta(hours=3)) -> None:
        self.name = name
        self.enabled = enabled
        self.priority = priority  # lower runs first and wins when pollutants overlap
        self.max_age = max_age
        self._session = requests.Session()
        self._session.headers["User-Agent"] = self.USER_AGENT

    # ---- template method --------------------------------------------------
    def collect(self, cities: list[City]) -> dict[str, list[Reading]]:
        """Return validated Readings keyed by city id."""
        raw = self.fetch(cities)
        normalized = self.normalize(raw, cities)
        result = {}
        for city_id, readings in normalized.items():
            valid = self._validate(readings)
            if valid:
                result[city_id] = valid
        return result

    # ---- steps subclasses fill in ----------------------------------------
    @abstractmethod
    def fetch(self, cities: list[City]) -> Any:
        """Call the outside API and return its raw response(s)."""

    @abstractmethod
    def normalize(self, raw: Any, cities: list[City]) -> dict[str, list[Reading]]:
        """Translate raw API data into Reading objects keyed by city id."""

    # ---- shared, non-overridable step -------------------------------------
    def _validate(self, readings: list[Reading]) -> list[Reading]:
        """Drop unknown pollutants, bad values and stale or future timestamps;
        keep only the newest reading per pollutant."""
        now = utc_now()
        newest: dict[str, Reading] = {}
        for r in readings:
            if r.pollutant not in POLLUTANTS:
                continue
            if r.value is None or not math.isfinite(r.value) or r.value < 0:
                continue
            if r.measured_at < now - self.max_age or r.measured_at > now + timedelta(hours=1):
                continue
            current = newest.get(r.pollutant)
            if current is None or r.measured_at > current.measured_at:
                newest[r.pollutant] = r
        return [newest[p] for p in POLLUTANTS if p in newest]

    # ---- HTTP helper with polite retry on HTTP 429 -------------------------
    def _get_json(self, url: str, params: dict | None = None, headers: dict | None = None,
                  retries: int = 3, timeout: int = 30) -> Any:
        for attempt in range(retries + 1):
            try:
                resp = self._session.get(url, params=params, headers=headers, timeout=timeout)
            except requests.RequestException as exc:
                if attempt == retries:
                    raise SourceError(f"{self.name}: network error {exc}") from exc
                time.sleep(2 ** attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == retries:
                    raise SourceError(f"{self.name}: HTTP {resp.status_code} after {retries} retries")
                wait = _retry_after(resp) or 2 ** (attempt + 1)
                log.warning("%s: HTTP %s, waiting %ss", self.name, resp.status_code, wait)
                time.sleep(wait)
                continue
            if resp.status_code in (401, 403):
                raise SourceError(f"{self.name}: not authorised (HTTP {resp.status_code}) - check API key")
            if not resp.ok:
                raise SourceError(f"{self.name}: HTTP {resp.status_code} for {resp.url}")
            return resp.json()
        raise SourceError(f"{self.name}: request failed")


def _retry_after(resp: requests.Response) -> float | None:
    for header in ("Retry-After", "x-ratelimit-reset"):
        value = resp.headers.get(header)
        if value:
            try:
                return min(float(value), 60.0)
            except ValueError:
                pass
    return None
