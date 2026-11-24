"""CityRepository: the ONLY class that reads from or writes to the database.

Repository pattern: the rest of the code works with City/Reading objects and
never sees SQL. Production uses MySQL (TiDB Serverless) via DATABASE_URL;
local development and tests fall back to SQLite, which also shows how the
database can change without touching any other class.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, unquote, urlparse

from .models import City, Reading, from_iso, to_iso, utc_now


class Database:
    """Thin connection wrapper hiding the differences between MySQL and SQLite."""

    def __init__(self, url: str = "", sqlite_path: str | Path = ":memory:") -> None:
        self.url = url
        self.dialect = "mysql" if url.startswith("mysql") else "sqlite"
        if url.startswith("sqlite:///"):
            sqlite_path = url[len("sqlite:///"):]
        self._sqlite_path = str(sqlite_path)
        self._conn: Any = None
        self._batch_depth = 0
        # One connection per process; the lock stops concurrent requests (threads on
        # Vercel / Flask dev server) from interleaving packets on it.
        self._lock = threading.RLock()

    @contextmanager
    def batch(self):
        """Group many writes into one transaction (one commit at the end)."""
        with self._lock:
            yield from self._batch()

    def _batch(self):
        conn = self.connection()
        if self.dialect == "mysql" and self._batch_depth == 0:
            conn.autocommit(False)
        self._batch_depth += 1
        try:
            yield
            if self._batch_depth == 1:
                conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            self._batch_depth -= 1
            if self.dialect == "mysql" and self._batch_depth == 0:
                conn.autocommit(True)

    def _commit(self, conn: Any) -> None:
        if self._batch_depth == 0:
            conn.commit()

    def _connect(self) -> Any:
        if self.dialect == "sqlite":
            conn = sqlite3.connect(self._sqlite_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            return conn
        import pymysql  # imported lazily so SQLite-only use needs no driver

        parsed = urlparse(self.url)
        query = parse_qs(parsed.query)
        host = parsed.hostname or "localhost"
        kwargs: dict[str, Any] = dict(
            host=host,
            port=parsed.port or 3306,
            user=unquote(parsed.username or ""),
            password=unquote(parsed.password or ""),
            database=(parsed.path or "/").lstrip("/") or None,
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=True,
            connect_timeout=10,
            charset="utf8mb4",
        )
        use_ssl = query.get("ssl", ["true"])[0].lower() != "false" and host not in ("localhost", "127.0.0.1")
        if use_ssl:
            import certifi

            kwargs.update(ssl_ca=certifi.where(), ssl_verify_cert=True, ssl_verify_identity=True)
        return pymysql.connect(**kwargs)

    def connection(self) -> Any:
        if self._conn is None:
            self._conn = self._connect()
        elif self.dialect == "mysql":
            self._conn.ping(reconnect=True)
        return self._conn

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.dialect == "mysql" else sql

    def execute(self, sql: str, params: Iterable = ()) -> None:
        with self._lock:
            conn = self.connection()
            cur = conn.cursor()
            try:
                cur.execute(self._sql(sql), tuple(params))
            finally:
                cur.close()
            self._commit(conn)

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        if not rows:
            return
        with self._lock:
            conn = self.connection()
            cur = conn.cursor()
            try:
                cur.executemany(self._sql(sql), rows)
            finally:
                cur.close()
            self._commit(conn)

    def query(self, sql: str, params: Iterable = ()) -> list[dict]:
        with self._lock:
            conn = self.connection()
            cur = conn.cursor()
            try:
                cur.execute(self._sql(sql), tuple(params))
                return [dict(row) for row in cur.fetchall()]
            finally:
                cur.close()

    # dialect-specific statement builders
    def upsert(self, table: str, columns: list[str], keys: list[str]) -> str:
        cols = ", ".join(columns)
        marks = ", ".join("?" for _ in columns)
        updates = [c for c in columns if c not in keys]
        if self.dialect == "mysql":
            sets = ", ".join(f"{c}=VALUES({c})" for c in updates)
            return f"INSERT INTO {table} ({cols}) VALUES ({marks}) ON DUPLICATE KEY UPDATE {sets}"
        sets = ", ".join(f"{c}=excluded.{c}" for c in updates)
        return f"INSERT INTO {table} ({cols}) VALUES ({marks}) ON CONFLICT({', '.join(keys)}) DO UPDATE SET {sets}"

    def insert_ignore(self, table: str, columns: list[str]) -> str:
        verb = "INSERT IGNORE" if self.dialect == "mysql" else "INSERT OR IGNORE"
        return f"{verb} INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})"


_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS cities (
        id VARCHAR(80) NOT NULL PRIMARY KEY,
        name VARCHAR(120) NOT NULL,
        province VARCHAR(8) NOT NULL,
        country VARCHAR(60) NOT NULL,
        lat DOUBLE NOT NULL,
        lon DOUBLE NOT NULL,
        aqi INT NULL,
        dominant_pollutant VARCHAR(8) NULL,
        pollutants_json TEXT NULL,
        updated_at VARCHAR(32) NULL)""",
    """CREATE TABLE IF NOT EXISTS readings (
        city_id VARCHAR(80) NOT NULL,
        pollutant VARCHAR(8) NOT NULL,
        measured_at VARCHAR(32) NOT NULL,
        value DOUBLE NOT NULL,
        unit VARCHAR(16) NOT NULL,
        source VARCHAR(32) NOT NULL,
        PRIMARY KEY (city_id, pollutant, measured_at))""",
    """CREATE TABLE IF NOT EXISTS aqi_history (
        city_id VARCHAR(80) NOT NULL,
        recorded_at VARCHAR(32) NOT NULL,
        aqi INT NOT NULL,
        PRIMARY KEY (city_id, recorded_at))""",
    """CREATE TABLE IF NOT EXISTS data_sources (
        name VARCHAR(32) NOT NULL PRIMARY KEY,
        enabled INT NOT NULL,
        priority INT NOT NULL,
        last_run VARCHAR(32) NULL,
        last_status VARCHAR(255) NULL)""",
]


def hour_floor(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


class CityRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def dialect(self) -> str:
        return self._db.dialect

    def batch(self):
        """Context manager: perform many saves in one database transaction."""
        return self._db.batch()

    # ---- schema & seed ----------------------------------------------------
    def init_schema(self) -> None:
        for statement in _SCHEMA:
            self._db.execute(statement)

    def seed_cities(self, cities: list[City]) -> None:
        sql = self._db.upsert("cities", ["id", "name", "province", "country", "lat", "lon"], ["id"])
        self._db.executemany(sql, [(c.id, c.name, c.province, c.country, c.lat, c.lon) for c in cities])

    # ---- cities -----------------------------------------------------------
    def find_all(self) -> list[City]:
        return [self._to_city(r) for r in self._db.query("SELECT * FROM cities ORDER BY name")]

    def find_by_id(self, city_id: str) -> City | None:
        rows = self._db.query("SELECT * FROM cities WHERE id = ?", (city_id,))
        return self._to_city(rows[0]) if rows else None

    def find_by_name(self, name: str, limit: int = 10) -> list[City]:
        q = name.strip().lower()
        if not q:
            return []
        rows = self._db.query(
            "SELECT * FROM cities WHERE LOWER(name) LIKE ? ORDER BY "
            "CASE WHEN LOWER(name) LIKE ? THEN 0 ELSE 1 END, name LIMIT ?",
            (f"%{q}%", f"{q}%", int(limit)),
        )
        return [self._to_city(r) for r in rows]

    def save_readings(self, city: City, readings: list[Reading], recorded_at: datetime | None = None,
                      update_current: bool = True) -> None:
        """Store raw readings, the AQI history point and (optionally) the city's current snapshot."""
        recorded_at = recorded_at or utc_now()
        self._db.executemany(
            self._db.insert_ignore("readings", ["city_id", "pollutant", "measured_at", "value", "unit", "source"]),
            [(city.id, r.pollutant, to_iso(r.measured_at), r.value, r.unit, r.source) for r in readings],
        )
        if city.aqi is not None:
            self._db.execute(self._db.upsert("aqi_history", ["city_id", "recorded_at", "aqi"],
                                             ["city_id", "recorded_at"]),
                             (city.id, to_iso(hour_floor(recorded_at)), city.aqi))
        if update_current:
            pollutants = {
                r.pollutant: {"value": round(r.value, 3), "unit": r.unit, "aqi": city.sub_indices.get(r.pollutant),
                              "source": r.source, "measured_at": to_iso(r.measured_at)}
                for r in readings
            }
            self._db.execute(
                "UPDATE cities SET aqi = ?, dominant_pollutant = ?, pollutants_json = ?, updated_at = ? WHERE id = ?",
                (city.aqi, city.dominant_pollutant, json.dumps(pollutants), to_iso(recorded_at), city.id),
            )

    def get_history(self, city_id: str, hours: int = 24) -> list[tuple[datetime, int]]:
        since = to_iso(hour_floor(utc_now()) - timedelta(hours=hours))
        rows = self._db.query(
            "SELECT recorded_at, aqi FROM aqi_history WHERE city_id = ? AND recorded_at >= ? ORDER BY recorded_at",
            (city_id, since),
        )
        return [(from_iso(r["recorded_at"]), int(r["aqi"])) for r in rows]

    def prune(self, keep_days: int = 14) -> None:
        cutoff = to_iso(utc_now() - timedelta(days=keep_days))
        self._db.execute("DELETE FROM readings WHERE measured_at < ?", (cutoff,))
        self._db.execute("DELETE FROM aqi_history WHERE recorded_at < ?", (cutoff,))

    # ---- data sources (Admin use case) -------------------------------------
    def ensure_sources(self, defaults: list[tuple[str, int]]) -> None:
        sql = self._db.insert_ignore("data_sources", ["name", "enabled", "priority"])
        self._db.executemany(sql, [(name, 1, priority) for name, priority in defaults])

    def get_sources(self) -> list[dict]:
        rows = self._db.query("SELECT * FROM data_sources ORDER BY priority")
        for r in rows:
            r["enabled"] = bool(r["enabled"])
        return rows

    def set_source_enabled(self, name: str, enabled: bool) -> bool:
        if not self._db.query("SELECT name FROM data_sources WHERE name = ?", (name,)):
            return False
        self._db.execute("UPDATE data_sources SET enabled = ? WHERE name = ?", (1 if enabled else 0, name))
        return True

    def record_source_run(self, name: str, status: str) -> None:
        self._db.execute("UPDATE data_sources SET last_run = ?, last_status = ? WHERE name = ?",
                         (to_iso(utc_now()), status[:255], name))

    # ---- mapping ------------------------------------------------------------
    @staticmethod
    def _to_city(row: dict) -> City:
        pollutants = json.loads(row["pollutants_json"]) if row.get("pollutants_json") else {}
        readings = [Reading(p, d["value"], d["unit"], from_iso(d["measured_at"]), d.get("source", ""))
                    for p, d in pollutants.items()]
        return City(
            id=row["id"], name=row["name"], province=row["province"], country=row["country"],
            lat=float(row["lat"]), lon=float(row["lon"]),
            aqi=row.get("aqi"), dominant_pollutant=row.get("dominant_pollutant"),
            sub_indices={p: d["aqi"] for p, d in pollutants.items() if d.get("aqi") is not None},
            readings=readings, updated_at=from_iso(row.get("updated_at")),
        )
