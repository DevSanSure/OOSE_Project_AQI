"""Factory that builds the CityRepository from configuration."""
from __future__ import annotations

import os

from . import config
from .repository import CityRepository, Database


def build_repository() -> CityRepository:
    url = config.database_url()
    if not url and (os.environ.get("VERCEL") or os.environ.get("GITHUB_ACTIONS")):
        raise RuntimeError("DATABASE_URL is not set. Add it to Vercel / GitHub secrets.")
    return CityRepository(Database(url, sqlite_path=config.LOCAL_SQLITE_PATH))
