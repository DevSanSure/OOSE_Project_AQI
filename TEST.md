# TEST.md — how to test this project (for Claude)

Use this when running/adding tests, verifying a change, or checking the scheduled collector.
Always report actual command output; if a step can't run (no credentials, no network), say so.

## 1. Unit/integration suite — run after every change

```bash
python -m pytest -q        # from repo root; currently 47 tests, ~1 s, no network, in-memory SQLite
```

| File | What it pins |
|---|---|
| `backend/tests/test_aqi_calculator.py` | EPA breakpoints per pollutant (PM2.5 2024 edges 9.0→50, 9.1→51, 35.4→100, 35.5→101), truncation, unit conversion, max-sub-index + dominant, categories/colours, invalid input → None |
| `backend/tests/test_sources.py` | `_validate` (stale >3 h, negative, NaN, unknown pollutant, newest wins), Open-Meteo + OpenAQ adapters, nearest-fresh-station assignment, OpenAQ disabled without key |
| `backend/tests/test_scheduler_and_api.py` | Priority merge + gap fill, fallback when a source raises, admin enable/disable, all API routes, 404, admin 401 |

Rules for new tests:
- No network calls. Subclass `DataSource` with a stub (see `StubSource` / `FakeSource`) or feed raw JSON to `normalize()`.
- Use `CityRepository(Database("", sqlite_path=":memory:"))` and `create_app(AirQualityFacade(repo))`.
- Compute expected AQI by hand from the EPA formula `I = (Ihi−Ilo)/(Chi−Clo)·(C−Clo)+Ilo`, rounded half up, and comment the arithmetic. (Example: PM2.5 5.0 → 50/9·5 = 27.8 → 28.)
- A new `DataSource` subclass needs an adapter test with a realistic sample payload.

## 2. Local end-to-end (real APIs)
**Warning:** if the root `.env` has `DATABASE_URL`, local runs read/write the PRODUCTION TiDB database.
Temporarily rename `.env` (or unset `DATABASE_URL`) to use a throwaway local SQLite file instead.

```bash
cd backend
python -m aqi.scheduler run        # expect "updated 145/145 cities (openmeteo: ok (145 cities))"
python -m aqi.scheduler backfill   # expect "backfilled ~3480 history points" in a few seconds
python app.py                      # run in background; http://127.0.0.1:5000
```
With `OPENAQ_API_KEY` set, also expect `openaq: ok (N cities)`; the run then takes 1–3 min (1.1 s spacing).
Exit code 1 from `run` means zero cities updated — treat as failure.

Smoke checks (expect HTTP 200 and the noted content):
```bash
curl -s localhost:5000/api/health                    # {"status":"ok"}
curl -s localhost:5000/api/map                       # 145 cities, 6 categories, updated_at recent
curl -s localhost:5000/api/city/vancouver-bc         # history ≈ 24 points after backfill
curl -s "localhost:5000/api/search?q=van"            # Vancouver first
curl -s localhost:5000/api/sources                   # last_run / last_status per source
curl -s -o /dev/null -w "%{http_code}" localhost:5000/api/city/nope-xx   # 404
```

## 3. Scheduled run in production (GitHub Actions → TiDB → Vercel)

Requires the user to have set secrets (see README.md). Use `gh` if authenticated:
```bash
gh workflow run collect.yml -f command=init      # then backfill, then run
gh run list --workflow=collect.yml --limit 5
gh run view <id> --log | tail -20                # expect "run complete: updated 145/145 cities"
```
Then verify the deployed site read the new data:
```bash
curl -s https://<vercel-app>/api/sources         # openmeteo.last_run within minutes, "ok (145 cities)"
curl -s https://<vercel-app>/api/map | python -c "import json,sys;d=json.load(sys.stdin);print(d['updated_at'],len(d['cities']))"
```
Scheduled-trigger check: after the next :07 UTC, `gh run list` shows an event `schedule` run and
`/api/map.updated_at` advances ~1 h. GitHub can delay cron runs 5–20 min; >80 min stale = investigate.
`/api/map` is CDN-cached (s-maxage=300), so allow up to 5 min after a run.

Failure triage:
| Log message | Cause |
|---|---|
| `DATABASE_URL is not set` | Missing GitHub secret / Vercel env var |
| `Access denied` / SSL errors | Wrong TiDB user (needs `prefix.root`), password not URL-encoded, or wrong host/port 4000 |
| `openaq: error ... not authorised` | Bad/missing OpenAQ key — Open-Meteo still fills, job stays green |
| `openaq: HTTP 429 after 3 retries` | Rate limit — fallback covers it; consider raising `request_gap_s` |
| Vercel 500 on `/api/*` | Check Vercel function logs; usually `DATABASE_URL` or a missing package in `requirements.txt` |

## 4. Fallback and admin checks
- Fallback: run the scheduler with an invalid `OPENAQ_API_KEY`; expect an openaq error, openmeteo ok, all cities updated.
- Admin toggle (needs `ADMIN_TOKEN`):
  ```bash
  curl -X POST <base>/api/admin/sources/openaq -H "Authorization: Bearer $ADMIN_TOKEN" \
       -H "Content-Type: application/json" -d '{"enabled": false}'   # 200; without header → 401
  ```
  The next `run` skips that source. Re-enable with `{"enabled": true}`.

## 5. UI verification (when frontend changes)
Check locally (`python backend/app.py` → http://127.0.0.1:5000) and on https://canada-aqi-map.vercel.app (hard refresh):
- Sidebar: search (`/` focuses it; ↑/↓/Enter), pollutant chips recolour markers (missing → grey "–"),
  BC/Canada toggle updates average AQI + category bar + "Most polluted / Cleanest" list.
- Markers: colour matches legend; shrink at zoom < 7, dots at < 5; Unhealthy+ (>150) pulse.
- Click a marker / ranking row / search result → map flies there, drawer opens (gauge, advice,
  pollutant cards, 24 h chart), URL becomes `#city-id`; Esc or × closes. Reloading with `#city-id` reopens it.
- Map style button (bottom-right): Grey / Streets / Terrain / Satellite, choice persists after reload;
  Grey follows the light/dark toggle. Tiles must show no watermark (verify on the prod domain, not just localhost).
- No console errors; works at 375 px width (sidebar collapses, drawer = bottom sheet) and in dark mode.
