"""Flask REST API. Reads only from our database through AirQualityFacade."""
from __future__ import annotations

import hmac
import logging

from flask import Flask, jsonify, request, send_from_directory

from aqi import config
from aqi.facade import AirQualityFacade

log = logging.getLogger(__name__)


def create_app(facade: AirQualityFacade | None = None) -> Flask:
    app = Flask(__name__, static_folder=str(config.PUBLIC_DIR), static_url_path="")
    state: dict[str, AirQualityFacade | None] = {"facade": facade}

    def get_facade() -> AirQualityFacade:
        if state["facade"] is None:
            from aqi.db import build_repository

            state["facade"] = AirQualityFacade(build_repository())
        return state["facade"]

    def cached(response, seconds: int = 300):
        # Vercel's CDN honours s-maxage, so most map loads never hit the function.
        response.headers["Cache-Control"] = f"public, max-age=60, s-maxage={seconds}, stale-while-revalidate=3600"
        return response

    @app.errorhandler(Exception)
    def handle_error(exc):
        log.exception("API error")
        code = getattr(exc, "code", 500)
        if not isinstance(code, int):
            code = 500
        return jsonify(error=str(exc) if code < 500 else "Server error - data temporarily unavailable"), code

    @app.get("/api/health")
    def health():
        return jsonify(status="ok")

    @app.get("/api/map")
    def get_map():
        return cached(jsonify(get_facade().get_map()))

    @app.get("/api/city/<city_id>")
    def get_city(city_id: str):
        city = get_facade().get_city(city_id)
        if city is None:
            return jsonify(error="City not found"), 404
        return cached(jsonify(city))

    @app.get("/api/search")
    def search():
        query = request.args.get("q", "")[:60]
        return cached(jsonify(results=get_facade().search(query)), 600)

    @app.get("/api/sources")
    def sources():
        return jsonify(sources=get_facade().get_sources())

    @app.post("/api/admin/sources/<name>")
    def set_source(name: str):
        token = config.admin_token()
        supplied = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if not token or not hmac.compare_digest(supplied, token):
            return jsonify(error="Unauthorised"), 401
        body = request.get_json(silent=True) or {}
        if "enabled" not in body:
            return jsonify(error="Body must be {\"enabled\": true|false}"), 400
        if not get_facade().set_source_enabled(name, bool(body["enabled"])):
            return jsonify(error="Unknown source"), 404
        return jsonify(sources=get_facade().get_sources())

    @app.get("/")
    def index():  # local development; on Vercel the CDN serves public/ directly
        return send_from_directory(config.PUBLIC_DIR, "index.html")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
