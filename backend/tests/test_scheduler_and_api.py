from datetime import datetime, timezone

import pytest

from aqi.facade import AirQualityFacade
from aqi.models import Reading
from aqi.repository import CityRepository, Database
from aqi.scheduler import DataScheduler
from aqi.sources.base import DataSource, SourceError
from app import create_app

NOW = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


class StubSource(DataSource):
    def __init__(self, name, priority, data=None, fail=False):
        super().__init__(name, priority=priority)
        self._data, self._fail = data or {}, fail

    def fetch(self, cities):
        if self._fail:
            raise SourceError(f"{self.name}: HTTP 429")
        return self._data

    def normalize(self, raw, cities):
        return raw


@pytest.fixture
def repo():
    return CityRepository(Database("", sqlite_path=":memory:"))


def r(pollutant, value, unit, source):
    return Reading(pollutant, value, unit, NOW, source)


def test_higher_priority_source_wins_and_backup_fills_gaps(repo):
    primary = StubSource("openaq", 1, {"vancouver-bc": [r("pm25", 40.0, "µg/m³", "openaq")]})
    backup = StubSource("openmeteo", 2, {
        "vancouver-bc": [r("pm25", 5.0, "µg/m³", "openmeteo"), r("o3", 30, "ppb", "openmeteo")],
        "kelowna-bc": [r("pm25", 5.0, "µg/m³", "openmeteo")],
    })
    summary = DataScheduler(repo, [backup, primary]).run_hourly()
    assert summary.cities_updated == 2

    van = repo.find_by_id("vancouver-bc")
    assert van.aqi == 112 and van.dominant_pollutant == "pm25"
    assert van.reading_for("pm25").source == "openaq"     # measured beats modelled
    assert van.reading_for("o3").source == "openmeteo"    # gap filled by backup
    assert repo.find_by_id("kelowna-bc").aqi == 28  # 5.0 µg/m³ -> 50/9 * 5 = 27.8


def test_failing_source_falls_back(repo):
    primary = StubSource("openaq", 1, fail=True)
    backup = StubSource("openmeteo", 2, {"victoria-bc": [r("pm25", 9.0, "µg/m³", "openmeteo")]})
    summary = DataScheduler(repo, [primary, backup]).run_hourly()
    assert summary.source_status["openaq"].startswith("error")
    assert repo.find_by_id("victoria-bc").aqi == 50
    statuses = {s["name"]: s["last_status"] for s in repo.get_sources()}
    assert statuses["openaq"].startswith("error")


def test_unconfigured_source_is_recorded_as_skipped(repo):
    unconfigured = StubSource("openaq", 1, {"vancouver-bc": [r("pm25", 40.0, "µg/m³", "openaq")]})
    unconfigured.enabled = False  # what a missing API key does
    backup = StubSource("openmeteo", 2, {"vancouver-bc": [r("pm25", 5.0, "µg/m³", "openmeteo")]})
    summary = DataScheduler(repo, [unconfigured, backup]).run_hourly()
    assert summary.source_status["openaq"] == "skipped: not configured"
    assert repo.find_by_id("vancouver-bc").reading_for("pm25").source == "openmeteo"
    statuses = {s["name"]: s for s in repo.get_sources()}
    assert statuses["openaq"]["last_status"] == "skipped: not configured"
    assert statuses["openaq"]["last_run"] is not None


def test_admin_can_disable_source(repo):
    primary = StubSource("openaq", 1, {"vancouver-bc": [r("pm25", 40.0, "µg/m³", "openaq")]})
    scheduler = DataScheduler(repo, [primary])
    scheduler.prepare()
    assert repo.set_source_enabled("openaq", False)
    assert scheduler.active_sources() == []
    assert not repo.set_source_enabled("nope", False)


@pytest.fixture
def client(repo, monkeypatch):
    source = StubSource("openmeteo", 2, {"vancouver-bc": [r("pm25", 14.1, "µg/m³", "openmeteo")]})
    DataScheduler(repo, [source]).run_hourly()
    monkeypatch.setenv("ADMIN_TOKEN", "secret")
    return create_app(AirQualityFacade(repo)).test_client()


def test_api_map(client):
    data = client.get("/api/map").get_json()
    assert len(data["cities"]) > 100
    van = next(c for c in data["cities"] if c["id"] == "vancouver-bc")
    assert van["aqi"] == 60 and van["category"]["key"] == "moderate"
    assert van["pollutants"]["pm25"]["aqi"] == 60
    assert len(data["categories"]) == 6


def test_api_city_and_history(client):
    data = client.get("/api/city/vancouver-bc").get_json()
    assert data["name"] == "Vancouver"
    assert data["history"] and data["history"][-1]["aqi"] == 60
    assert client.get("/api/city/atlantis-xx").status_code == 404


def test_api_search(client):
    names = [c["name"] for c in client.get("/api/search?q=vanc").get_json()["results"]]
    assert names[0] == "Vancouver"
    assert "North Vancouver" in names
    assert client.get("/api/search?q=").get_json()["results"] == []


def test_admin_endpoint_requires_token(client):
    assert client.post("/api/admin/sources/openmeteo", json={"enabled": False}).status_code == 401
    resp = client.post("/api/admin/sources/openmeteo", json={"enabled": False},
                       headers={"Authorization": "Bearer secret"})
    assert resp.status_code == 200
    assert resp.get_json()["sources"][0]["enabled"] is False


def test_concurrent_queries_share_connection_safely(tmp_path):
    """Regression: parallel requests on one connection used to interleave packets (HTTP 500s)."""
    from concurrent.futures import ThreadPoolExecutor

    repo = CityRepository(Database("", sqlite_path=tmp_path / "t.db"))
    DataScheduler(repo, [StubSource("openmeteo", 2, {"vancouver-bc": [r("pm25", 14.1, "µg/m³", "openmeteo")]})]).run_hourly()
    facade = AirQualityFacade(repo)
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda i: facade.search("van") if i % 2 else facade.get_map(), range(64)))
    assert all(results)
