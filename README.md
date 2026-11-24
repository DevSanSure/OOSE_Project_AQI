# README.md — environment, keys and deployment (for Claude)

Use this when configuring env vars, debugging DB connections, or deploying.
Never print, log, commit or echo secret values. `.env` is gitignored; `.env.example` is the template.

## Environment variables

| Variable | Used by | Required | Value / source |
|---|---|---|---|
| `DATABASE_URL` | Collector (GitHub Actions) **and** API (Vercel) | Yes in prod; empty locally → SQLite at `backend/aqi_local.db` | `mysql://USER:PASSWORD@HOST:4000/aqi` from TiDB Cloud → cluster → Connect |
| `OPENAQ_API_KEY` | Collector only | Optional | https://explore.openaq.org/register → account settings. Missing → `OpenAQSource` disabled, Open-Meteo only |
| `ADMIN_TOKEN` | API only (`POST /api/admin/sources/<name>`) | Optional | Random string: `python -c "import secrets;print(secrets.token_urlsafe(32))"`. Missing → admin endpoint always 401 |

Read in `backend/aqi/config.py` (`database_url()`, `openaq_api_key()`, `admin_token()`); a root `.env` is auto-loaded for local dev.
`backend/aqi/db.py` raises if `DATABASE_URL` is empty while `VERCEL` or `GITHUB_ACTIONS` is set, so prod never silently writes to a throwaway SQLite file.

### Where each secret lives
| Place | Variables |
|---|---|
| GitHub → Settings → Secrets and variables → Actions | `DATABASE_URL`, `OPENAQ_API_KEY` |
| Vercel → Project → Settings → Environment Variables (Production) | `DATABASE_URL`, `ADMIN_TOKEN` |
| Local `.env` (optional) | any of the above |

### DATABASE_URL details (TiDB Cloud Serverless, MySQL-compatible)
- Username has a cluster prefix: `abc123xyz.root` — keep it.
- URL-encode special chars in the password (`@`→`%40`, `/`→`%2F`, `:`→`%3A`, `#`→`%23`).
- Port is `4000`. Create the DB once in TiDB's SQL editor: `CREATE DATABASE aqi;` (or use `test`).
- TLS is on by default for non-localhost hosts (`certifi` CA, verify cert + hostname). `?ssl=false` only for a local MySQL.
- Tables are created by `python -m aqi.scheduler init` (also runs at the start of every `run`/`backfill`).

## Deployment

1. **TiDB:** free Serverless cluster → `CREATE DATABASE aqi;` → build `DATABASE_URL`.
2. **GitHub:** repo public (unlimited Actions minutes); add Actions secrets. Then trigger the collector:
   `gh workflow run collect.yml -f command=backfill` then `-f command=run`. Cron then runs hourly at :07 UTC.
3. **Vercel:** already linked (`.vercel/`, gitignored). Framework auto-detected as **Flask** (entry `api/index.py`,
   deps from root `requirements.txt`, `public/` served by CDN). Add env vars → deploy.
   CLI alternative: `vercel link`, `vercel env add DATABASE_URL production`, `vercel --prod`.
4. Verify per TEST.md §3 (`/api/health`, `/api/sources`, `/api/map`).

Hosting notes:
- Vercel Hobby cron is daily-only, so the hourly collector deliberately runs on GitHub Actions, not Vercel.
- GitHub disables scheduled workflows after 60 days with no repo activity; re-enable in the Actions tab.
- Vercel auto-detects Flask from `api/index.py` and sends every non-static request to it. Do NOT add a rewrite to `/api/index` in `vercel.json` (Flask then sees `/api/index` and every route 404s). Project: `canada-aqi-map` (team scrazytubes-projects), prod URL https://canada-aqi-map.vercel.app, auto-deploys on push to main.
- API responses set `Cache-Control: s-maxage=300` (search 600) so the Vercel CDN absorbs most traffic.

## Dependencies
`requirements.txt` (runtime, used by Vercel + Actions): flask, requests, pymysql, certifi.
`requirements-dev.txt` adds pytest. Frontend libs come from unpkg (Leaflet 1.9.4) — no npm/build.

## External APIs and limits
| API | Auth | Limit / note |
|---|---|---|
| OpenAQ v3 `https://api.openaq.org/v3` | `X-API-Key` header | 60 req/min, 2,000/h → 1.1 s spacing; HTTP 429 retried with backoff |
| Open-Meteo Air Quality `https://air-quality-api.open-meteo.com/v1/air-quality` | none | Non-commercial free tier; batched 50 coordinates/request |
| Esri Canvas basemap tiles (`server.arcgisonline.com`, light/dark gray + reference labels) | none | Attribution required (set in `MapView.js`). Do NOT use CARTO basemaps: they watermark "API KEY REQUIRED" on non-localhost domains |
