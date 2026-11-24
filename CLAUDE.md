# CLAUDE.md

Air Quality Monitoring Web App — Team 8, INFO 3150 (Object Oriented Software Engineering).
Hourly, colour-coded US EPA AQI map of 145 Canadian cities (major cities + most of BC).
This is a graded OOSE course project: the class structure and design patterns below are
documented in the team's reports and must be preserved.

Read these when relevant:
- `TEST.md` — before running, changing or debugging tests, the collector, or the scheduled GitHub Actions run.
- `README.md` — before touching env vars, secrets, the database connection, or deployment (Vercel / TiDB / GitHub).

## Architecture (do not change without the user's approval)

Two separate paths:
- **Read path:** browser (`public/`) → `GET /api/*` → Flask (`backend/app.py`, run on Vercel via `api/index.py`) → `AirQualityFacade` → `CityRepository` → MySQL. The read path never calls outside APIs.
- **Write path:** GitHub Actions cron (`.github/workflows/collect.yml`, hourly at :07 UTC) → `python -m aqi.scheduler run` → `DataScheduler` → `DataSource` subclasses → `AQICalculator` → `CityRepository.save_readings()`.

Hosting: Vercel (static `public/` + Python function), TiDB Cloud Serverless (MySQL), GitHub Actions.
Locally, the root `.env` sets `DATABASE_URL`, so local runs hit the PRODUCTION TiDB; without it they use a throwaway SQLite file. Tests always use in-memory SQLite.

## Class → pattern map (report-mandated; keep names and responsibilities)

| Class | File | Pattern / rule |
|---|---|---|
| `DataSource` (abstract) | `backend/aqi/sources/base.py` | Template Method: `collect()` = `fetch()` → `normalize()` → `_validate()`. Subclasses implement only `fetch` + `normalize`. |
| `OpenAQSource` | `backend/aqi/sources/openaq_source.py` | Adapter. Measured data, priority 1, needs `OPENAQ_API_KEY` (auto-disabled without it). Nearest fresh station ≤25 km per city, 1.1 s between calls (60 req/min limit). |
| `OpenMeteoSource` | `backend/aqi/sources/openmeteo_source.py` | Adapter. Modelled data, priority 2, no key. 50 coords per request. `fetch_history()` for backfill. |
| `DataScheduler` | `backend/aqi/scheduler.py` | Strategy. Runs enabled sources by priority; per pollutant the first (higher-priority) source wins, lower fills gaps; a failing source is logged and skipped. |
| `AQICalculator`, `AQICategory` | `backend/aqi/aqi_calculator.py` | Encapsulation. EPA breakpoints (2024 PM2.5 update) are private. AQI = max sub-index. Units normalised to µg/m³ (PM), ppb (O3/NO2/SO2), ppm (CO). |
| `City`, `Reading` | `backend/aqi/models.py` | City is composed of its Readings. |
| `CityRepository`, `Database` | `backend/aqi/repository.py` | Repository. **Only place with SQL.** `Database` hides MySQL vs SQLite. |
| `AirQualityFacade` | `backend/aqi/facade.py` | Facade. `get_map()`, `get_city(id)`, `search(name)` (+ admin source toggles). Flask calls only this. |
| `MapView`, `CityPopup` | `public/js/` | Frontend classes from the class diagram (`CityPopup` renders the city detail drawer). |

New data source = new `DataSource` subclass + register in `build_default_sources()` (`backend/aqi/sources/__init__.py`) + tests. Don't modify the scheduler to special-case a source.

## Folder map

```
api/index.py                 Vercel entry; adds backend/ to sys.path, exposes Flask `app`
backend/app.py               Flask routes: /api/health, /api/map, /api/city/<id>, /api/search?q=,
                             /api/sources, POST /api/admin/sources/<name> (Bearer ADMIN_TOKEN);
                             serves public/ locally. CDN cache headers via cached().
backend/aqi/config.py        Paths + env getters; loads root .env
backend/aqi/db.py            build_repository(): DATABASE_URL → MySQL, else SQLite
                             (raises on Vercel/GitHub Actions if DATABASE_URL missing)
backend/aqi/models.py        City, Reading, POLLUTANTS, POLLUTANT_LABELS, to_iso/from_iso, slugify, load_seed_cities
backend/aqi/aqi_calculator.py AQICalculator, AQICategory, AQIResult
backend/aqi/sources/         base.py (DataSource, SourceError, HTTP retry), openaq_source.py, openmeteo_source.py, __init__.py
backend/aqi/repository.py    Database + CityRepository; schema (cities, readings, aqi_history, data_sources)
backend/aqi/scheduler.py     DataScheduler + CLI: run | backfill | init
backend/aqi/facade.py        AirQualityFacade (JSON shapes for the frontend)
backend/data/cities.csv      Seed cities (name,province,lat,lon); id = slug "name-province"
backend/tests/               pytest, in-memory SQLite, no network
public/index.html            Page shell: sidebar (search, pollutant chips, summary, ranking), drawer, legend, map-style button
public/js/theme.js           `Aqi` helper: category lookup, softened display palette, short/long pollutant labels, escape(), timeAgo()
public/js/api.js             AqiApi fetch wrapper
public/js/MapView.js         Leaflet map, AQI markers, filter, regions, selection, Esri basemap styles (BASEMAPS)
public/js/CityPopup.js       City detail drawer: gauge, advice, pollutant cards, 24 h SVG chart
public/js/main.js            UI wiring: theme + map style (localStorage), sidebar summary/ranking, search, #city deep links, auto-refresh
public/css/styles.css        Light/dark tokens, glass panels, markers, drawer, mobile layout
docs/Project_Reference.pdf   Team reference PDF: folder/file guide + every calculation. Regenerate if files or formulas change
.github/workflows/collect.yml Hourly collector (+ manual run/backfill/init)
.github/workflows/test.yml    pytest on push/PR
vercel.json, .vercelignore   Vercel auto-detects Flask (api/index.py) and routes all non-static paths to it; public/ served by CDN
pytest.ini                   pythonpath = backend
```

## Commands

```bash
python -m pytest -q                      # repo root; must pass before any commit
cd backend && python -m aqi.scheduler run       # collect now (local SQLite unless DATABASE_URL set)
cd backend && python -m aqi.scheduler backfill  # 24 h chart history from Open-Meteo
python backend/app.py                    # http://127.0.0.1:5000
```
Windows console: prefix with `PYTHONIOENCODING=utf-8` when printing API JSON (units contain "μ").

## Rules and gotchas

- SQL only in `repository.py`. Write SQL with `?` placeholders; `Database._sql()` converts to `%s` for MySQL. Use `Database.upsert()` / `insert_ignore()` for dialect-specific statements. Never put a literal `%` in SQL (pymysql formatting) — pass it as a parameter.
- Wrap bulk writes in `repo.batch()`; per-row commits made backfill take minutes instead of ~3 s.
- Timestamps are stored as ISO-8601 UTC strings (`YYYY-MM-DDTHH:MM:SSZ`); compare as strings.
- Never call OpenAQ / Open-Meteo from Flask routes. Never send API keys to the browser.
- Don't change EPA breakpoint values or category colours without citing the EPA source; tests pin them.
- Basemap = Esri Canvas tiles (no key). CARTO tiles look fine on localhost but show an "API KEY REQUIRED" watermark in production — always verify tiles with the prod Referer.
- Frontend uses plain scripts (no build step). Escape any API text inserted as HTML with `Aqi.escape`. Display colours come from `Aqi.palette` (softened EPA hues); the API's EPA `colour` fields are kept for API consumers.
- AQI simplification (latest hourly value, not 24 h / 8 h averages) is intentional and documented; keep it unless asked.
- `.env`, `.vercel/` and local `backend/aqi_local.db` are gitignored; never commit them.
- Don't commit or push unless the user asks.
