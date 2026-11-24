"""Runtime configuration read from environment variables (and a local .env file)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
PUBLIC_DIR = ROOT / "public"
CITIES_CSV = BACKEND_DIR / "data" / "cities.csv"
LOCAL_SQLITE_PATH = BACKEND_DIR / "aqi_local.db"


def _load_dotenv() -> None:
    """Minimal .env loader so local development needs no extra dependency."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


def openaq_api_key() -> str:
    return os.environ.get("OPENAQ_API_KEY", "").strip()


def admin_token() -> str:
    return os.environ.get("ADMIN_TOKEN", "").strip()
