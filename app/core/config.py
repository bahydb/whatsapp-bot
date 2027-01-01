"""The settings the bot reads when it starts: folders, addresses and defaults. All of them can be changed in .env."""

import logging
import os
import secrets
import zoneinfo
from pathlib import Path

from app.core.env_file import read_env_file

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def get_secret(name: str) -> str:
    """Reads a secret from the environment, or from the private file .env."""
    return (os.getenv(name) or "").strip() or read_env_file().get(name, "")


def require_secret(name: str) -> str:
    """Like get_secret, but stop with a clear message when the secret is missing."""
    value = get_secret(name)
    if not value:
        raise SystemExit(f"{name} is not set. Add it to {BASE_DIR / '.env'} (see .env.example).")
    return value


DATA_DIR = BASE_DIR / os.getenv("BOT_DATA_DIR", "")  # "./data/bot" is a folder inside the project
ASSETS_DIR = DATA_DIR / "assets"
DB_PATH = DATA_DIR / "bot_database.db"
COOKIES_FILE = DATA_DIR / "cookies.txt"
IG_COOKIES_FILE = DATA_DIR / "instagram_cookies.txt"

# Ensure data & assets directories exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
ASSETS_DIR.mkdir(parents=True, exist_ok=True)

# WAHA configuration
WAHA_URL = os.getenv("WAHA_URL", "http://127.0.0.1:3000").rstrip("/")
WAHA_SESSION = os.getenv("WAHA_SESSION") or "default"
WAHA_API_KEY = os.getenv("WAHA_API_KEY", "")

# YouTube PO token provider & Live Browser microservice
BGUTIL_POT_URL = os.getenv("BGUTIL_POT_URL", "http://127.0.0.1:4416").rstrip("/")
YT_BROWSER_URL = (os.getenv("YT_BROWSER_URL", "") or "").strip().rstrip("/")
YT_BROWSER_VNC_HOST = (os.getenv("YT_BROWSER_VNC_HOST", "127.0.0.1") or "127.0.0.1").strip()
YT_BROWSER_VNC_PORT = int(os.getenv("YT_BROWSER_VNC_PORT", "5999"))

# Server configuration
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8080"))
# Where WAHA sends new messages: the address of this bot, as WAHA sees it.
WAHA_WEBHOOK_URL = os.getenv("WAHA_WEBHOOK_URL", "").strip() or f"http://127.0.0.1:{PORT}/webhook"



def read_timezone(name: str) -> zoneinfo.ZoneInfo:
    """A typing mistake in .env must not keep the bot from starting. The dashboard shows which zone is used."""
    try:
        return zoneinfo.ZoneInfo(name.strip() or "Asia/Riyadh")
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
        logging.getLogger("config").error('TIMEZONE "%s" in .env is unknown, using UTC. Write it like Asia/Riyadh.', name)
        return zoneinfo.ZoneInfo("UTC")


# Used by countdowns and dates in messages
TIMEZONE = read_timezone(os.getenv("TIMEZONE", ""))

# Login to the dashboard, and defaults that .env can change
SESSION_COOKIE_NAME = "waha_session_token"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 days

DEFAULT_ADMIN_USERNAME = get_secret("ADMIN_USERNAME") or "admin"
# Only used when a new database is created. Without ADMIN_PASSWORD, a random one is generated.
_configured_admin_password = get_secret("ADMIN_PASSWORD")
ADMIN_PASSWORD_GENERATED = not _configured_admin_password
DEFAULT_ADMIN_PASSWORD = _configured_admin_password or secrets.token_urlsafe(16)
DEFAULT_ADMIN_PHONE = (os.getenv("ADMIN_PHONE_NUMBER", "") or "").strip()
DEFAULT_WAHA_DASHBOARD_URL = os.getenv("WAHA_DASHBOARD_URL", "http://localhost:3000/dashboard")
DEFAULT_TICKET_ALERT_MESSAGE = os.getenv("TICKET_ALERT_MESSAGE", "🔔 New support ticket received.")
DEFAULT_STICKER_PACK_AUTHOR = os.getenv("STICKER_PACK_AUTHOR", "")

# Allowed media upload types
ALLOWED_EXTENSIONS = {
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".pdf": "application/pdf",
    ".mp4": "video/mp4"
}
