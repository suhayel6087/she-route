"""Centralized environment and application configuration for SHE-Route."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def _load_dotenv() -> None:
    """Load key=value pairs from she-route/.env if present without external deps."""
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv()


def _get_or_create_secret_key() -> str:
    env_key = os.environ.get("SHE_ROUTE_SECRET_KEY", "").strip()
    if env_key:
        return env_key
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key_file = DATA_DIR / ".secret_key"
    if key_file.exists():
        stored = key_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    return generated


ENV = os.environ.get("SHE_ROUTE_ENV", "development").strip()
DB_PATH = Path(os.environ.get("SHE_ROUTE_DB_PATH", str(DATA_DIR / "sheroute.db")))
SECRET_KEY = _get_or_create_secret_key()
TOKEN_MAX_AGE_SECONDS = int(os.environ.get("SHE_ROUTE_TOKEN_TTL", str(7 * 24 * 3600)))

API_HOST = os.environ.get("SHE_ROUTE_API_HOST", "127.0.0.1").strip()
API_PORT = int(os.environ.get("SHE_ROUTE_API_PORT", "8000"))
API_URL = os.environ.get("SHE_ROUTE_API_URL", f"http://{API_HOST}:{API_PORT}").rstrip("/")

MODERATOR_KEY = os.environ.get("SHE_ROUTE_MODERATOR_KEY", "SHEROUTE-MOD-2026").strip()

NOMINATIM_URL = os.environ.get("SHE_ROUTE_NOMINATIM_URL", "https://nominatim.openstreetmap.org").rstrip("/")
NOMINATIM_TIMEOUT_SECONDS = float(os.environ.get("SHE_ROUTE_NOMINATIM_TIMEOUT", "10"))
NOMINATIM_MIN_INTERVAL_SECONDS = float(os.environ.get("SHE_ROUTE_NOMINATIM_INTERVAL", "1.05"))

OSRM_URL = os.environ.get("SHE_ROUTE_OSRM_URL", "https://router.project-osrm.org").rstrip("/")
OSRM_TIMEOUT_SECONDS = float(os.environ.get("SHE_ROUTE_OSRM_TIMEOUT", "25"))

OVERPASS_URL = os.environ.get("SHE_ROUTE_OVERPASS_URL", "https://overpass-api.de/api/interpreter").strip()
_OVERPASS_FALLBACKS_RAW = os.environ.get(
    "SHE_ROUTE_OVERPASS_FALLBACK_URLS",
    "https://overpass.kumi.systems/api/interpreter,https://lz4.overpass-api.de/api/interpreter",
)
OVERPASS_ENDPOINTS: list[str] = list(
    dict.fromkeys(
        u.strip()
        for u in [OVERPASS_URL, *_OVERPASS_FALLBACKS_RAW.split(",")]
        if u and u.strip()
    )
)
OVERPASS_TIMEOUT_SECONDS = float(os.environ.get("SHE_ROUTE_OVERPASS_TIMEOUT", "16"))
USER_AGENT = os.environ.get("SHE_ROUTE_USER_AGENT", "SHE-Route-SafetyTravelApp/2.0").strip()

# Optional free weather and keyed live pricing APIs (never hardcode secrets)
OPEN_METEO_URL = os.environ.get("SHE_ROUTE_OPEN_METEO_URL", "https://api.open-meteo.com/v1").rstrip("/")
AMADEUS_BASE_URL = os.environ.get("SHE_ROUTE_AMADEUS_BASE_URL", "https://test.api.amadeus.com").rstrip("/")
AMADEUS_CLIENT_ID = os.environ.get("SHE_ROUTE_AMADEUS_CLIENT_ID", "").strip()
AMADEUS_CLIENT_SECRET = os.environ.get("SHE_ROUTE_AMADEUS_CLIENT_SECRET", "").strip()

# Official WhatsApp Business Cloud API (Meta Graph API — credentials via environment only)
WHATSAPP_API_VERSION = os.environ.get("SHE_ROUTE_WHATSAPP_API_VERSION", "v21.0").strip()
WHATSAPP_ACCESS_TOKEN = os.environ.get("SHE_ROUTE_WHATSAPP_ACCESS_TOKEN", "").strip()
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("SHE_ROUTE_WHATSAPP_PHONE_NUMBER_ID", "").strip()
WHATSAPP_TEMPLATE_NAME = os.environ.get("SHE_ROUTE_WHATSAPP_TEMPLATE_NAME", "").strip()
WHATSAPP_TEMPLATE_LANG = os.environ.get("SHE_ROUTE_WHATSAPP_TEMPLATE_LANG", "en_US").strip()
WHATSAPP_WEBHOOK_VERIFY_TOKEN = os.environ.get("SHE_ROUTE_WHATSAPP_WEBHOOK_VERIFY_TOKEN", "").strip()
PUBLIC_BASE_URL = os.environ.get("SHE_ROUTE_PUBLIC_BASE_URL", "").rstrip("/")


