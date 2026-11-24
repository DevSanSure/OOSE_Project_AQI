from datetime import datetime, timedelta, timezone

from aqi.models import City, Reading
from aqi.sources import OpenAQSource, OpenMeteoSource
from aqi.sources.base import DataSource

NOW = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
VAN = City.create("Vancouver", "BC", 49.2827, -123.1207)
KEL = City.create("Kelowna", "BC", 49.888, -119.496)


class FakeSource(DataSource):
    def __init__(self, readings):
        super().__init__("fake")
        self._readings = readings

    def fetch(self, cities):
        return self._readings

    def normalize(self, raw, cities):
        return {cities[0].id: raw}


def test_template_method_validates_readings():
    readings = [
        Reading("pm25", 10, "µg/m³", NOW - timedelta(hours=2)),
        Reading("pm25", 12, "µg/m³", NOW),                       # newest wins
        Reading("o3", -5, "ppb", NOW),                           # negative dropped
        Reading("no2", 20, "ppb", NOW - timedelta(hours=10)),    # stale dropped
        Reading("benzene", 3, "µg/m³", NOW),                     # unknown dropped
        Reading("co", float("nan"), "ppm", NOW),                 # NaN dropped
    ]
    result = FakeSource(readings).collect([VAN])
    assert result == {VAN.id: [Reading("pm25", 12, "µg/m³", NOW)]}


def test_openmeteo_adapter_normalizes_json():
    stamp = NOW.strftime("%Y-%m-%dT%H:%M")
    payload = {
        "current": {"time": stamp, "pm2_5": 14.1, "pm10": 20.0, "ozone": 50.0,
                    "nitrogen_dioxide": None, "sulphur_dioxide": 1.0, "carbon_monoxide": 200.0},
        "current_units": {"pm2_5": "μg/m³", "pm10": "μg/m³", "ozone": "μg/m³",
                          "sulphur_dioxide": "μg/m³", "carbon_monoxide": "μg/m³"},
    }
    readings = OpenMeteoSource().normalize([(VAN, payload)], [VAN])[VAN.id]
    by_pollutant = {r.pollutant: r for r in readings}
    assert set(by_pollutant) == {"pm25", "pm10", "o3", "so2", "co"}
    assert by_pollutant["pm25"].value == 14.1
    assert by_pollutant["pm25"].measured_at == NOW
    assert by_pollutant["pm25"].source == "openmeteo"


def test_openaq_disabled_without_key():
    assert OpenAQSource(api_key="").enabled is False
    assert OpenAQSource(api_key="abc").enabled is True


def test_openaq_assigns_nearest_fresh_station_and_normalizes():
    src = OpenAQSource(api_key="test", request_gap_s=0)
    fresh = {"utc": NOW.isoformat().replace("+00:00", "Z")}
    stale = {"utc": (NOW - timedelta(days=3)).isoformat().replace("+00:00", "Z")}
    locations = [
        {"id": 1, "coordinates": {"latitude": 49.26, "longitude": -123.11}, "datetimeLast": fresh,
         "sensors": [{"id": 11, "parameter": {"name": "pm25", "units": "µg/m³"}},
                     {"id": 12, "parameter": {"name": "o3", "units": "ppm"}}]},
        {"id": 2, "coordinates": {"latitude": 49.28, "longitude": -123.12}, "datetimeLast": stale,
         "sensors": [{"id": 21, "parameter": {"name": "pm25", "units": "µg/m³"}}]},
    ]
    assignments = src._assign_nearest([VAN, KEL], locations)
    assert assignments == {VAN.id: 1}  # stale station 2 ignored, Kelowna too far

    raw = {"locations": {1: locations[0]}, "assignments": assignments,
           "latest": {1: [{"sensorsId": 11, "value": 8.2, "datetime": fresh},
                          {"sensorsId": 12, "value": 0.031, "datetime": fresh}]}}
    readings = {r.pollutant: r for r in src.normalize(raw, [VAN])[VAN.id]}
    assert readings["pm25"].value == 8.2
    assert readings["o3"].unit == "ppm"
    assert readings["o3"].source == "openaq"
