# Air Quality Monitoring Web App

Team 8 · INFO 3150 Object Oriented Software Engineering

An hourly, colour-coded map of air quality for 145 Canadian cities (major cities plus most of British Columbia),
scored on the US EPA Air Quality Index (0–500).

**Live site:** https://canada-aqi-map.vercel.app

## Features

- Map of 145 cities, each marker coloured by its AQI category (Good → Hazardous)
- Search for a city; the map flies to it
- Filter the map by pollutant (PM2.5, PM10, O3, NO2, SO2, CO)
- City details: AQI gauge, health advice, pollutant readings and a 24-hour AQI chart
- British Columbia / Canada views, cleanest and most polluted rankings, dark mode, four map styles
- Measured station data from OpenAQ, with modelled Open-Meteo data filling the gaps

## How it works

The system has two separate paths:

- **Read path:** browser → Flask REST API (`backend/app.py`) → `AirQualityFacade` → `CityRepository` → MySQL.
  Visitors only ever read our own database, so the map stays fast and never calls an outside API.
- **Write path:** a GitHub Actions job runs every hour → `DataScheduler` → `OpenAQSource` and `OpenMeteoSource`
  → `AQICalculator` → `CityRepository` saves the readings and AQI.

Design patterns: Template Method (`DataSource.collect`), Adapter (the two sources), Strategy (`DataScheduler`),
Facade (`AirQualityFacade`) and Repository (`CityRepository`). The AQI formulas are documented in
[CLAUDE.md](CLAUDE.md#aqi-calculations-backendaqiaqi_calculatorpy) and the tests in [TEST.md](TEST.md).

Hosting: Vercel (website + API), TiDB Cloud Serverless (MySQL-compatible database), GitHub Actions (hourly collector).

## Running locally

```bash
pip install -r requirements-dev.txt
python -m pytest -q                         # run the test suite
cd backend
python -m aqi.scheduler run                 # collect readings now
python -m aqi.scheduler backfill            # fill 24 h of chart history
python app.py                               # http://127.0.0.1:5000
```

Without a `DATABASE_URL`, local runs use a throwaway SQLite file (`backend/aqi_local.db`).
If your `.env` sets `DATABASE_URL`, local runs read and write the production database.

## Environment variables

Copy `.env.example` to `.env` for local development. `.env` is gitignored; never commit real values.

| Variable | Used by | Required | Where to get it |
|---|---|---|---|
| `DATABASE_URL` | Collector and API | Yes in production; empty locally → SQLite | `mysql://USER:PASSWORD@HOST:4000/aqi` from TiDB Cloud → cluster → Connect |
| `OPENAQ_API_KEY` | Collector only | Optional | https://explore.openaq.org/register. Without it, only Open-Meteo is used |
| `ADMIN_TOKEN` | API only (`POST /api/admin/sources/<name>`) | Optional | Any random string. Without it, the admin endpoint always returns 401 |

| Where | Variables |
|---|---|
| GitHub → Settings → Secrets and variables → Actions | `DATABASE_URL`, `OPENAQ_API_KEY` |
| Vercel → Project → Settings → Environment Variables | `DATABASE_URL`, `ADMIN_TOKEN` |

`backend/aqi/db.py` refuses to start on Vercel or GitHub Actions without `DATABASE_URL`, so production never
writes to a temporary SQLite file by mistake.

**TiDB connection notes:** keep the cluster prefix in the username (`abc123xyz.root`), URL-encode special
characters in the password (`@` → `%40`, `/` → `%2F`, `:` → `%3A`, `#` → `%23`), and use port 4000. TLS is on by
default. Create the database once with `CREATE DATABASE aqi;`; tables are created by `python -m aqi.scheduler init`.

## Deployment

1. **Database:** create a free TiDB Serverless cluster, run `CREATE DATABASE aqi;` and build `DATABASE_URL`.
2. **GitHub:** add the Actions secrets, then run the *Hourly AQI collection* workflow once with `backfill` and
   once with `run`. After that it runs every hour at :07 UTC.
3. **Vercel:** import the repo. Vercel detects Flask from `api/index.py`, installs `requirements.txt` and serves
   `public/` from its CDN. Add the environment variables and deploy; pushes to `main` redeploy automatically.

Notes:
- The hourly job runs on GitHub Actions because Vercel's free cron only runs once a day.
- GitHub runs scheduled workflows on a best-effort basis and may delay them; it also pauses them after 60 days
  without repository activity (re-enable them in the Actions tab).
- Don't add a rewrite to `/api/index` in `vercel.json`: Flask would then see `/api/index` and every route would 404.
- API responses are cached by the Vercel CDN for 5 minutes (search: 10 minutes).

## Data sources and limits

| Source | Auth | Limits |
|---|---|---|
| [OpenAQ v3](https://docs.openaq.org) — measured station data | API key | 60 requests/min, 2,000/h → 1.1 s between calls, HTTP 429 retried |
| [Open-Meteo Air Quality](https://open-meteo.com/en/docs/air-quality-api) — modelled data | None | Free non-commercial tier; 50 cities per request |
| Esri basemap tiles | None | Attribution required (set in `public/js/MapView.js`) |

Frontend libraries: Leaflet 1.9.4 from unpkg; no build step. Python dependencies: `requirements.txt`
(flask, requests, pymysql, certifi) and `requirements-dev.txt` (adds pytest).
