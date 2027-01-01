"""Shows and saves the Google Gemini key. The dashboard never gets the whole key back."""

import os
from typing import Any, Dict

from app.core.config import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from app.database import get_setting, set_setting, verify_password

HIDDEN = "••••••••"


def _is_dashboard_password(key: str) -> bool:
    """Browsers sometimes fill the saved dashboard password into the field of the key."""
    if key.lower() in ("admin", "password", DEFAULT_ADMIN_PASSWORD.lower(), DEFAULT_ADMIN_USERNAME.lower()):
        return True
    password_hash = get_setting("admin_password_hash", "")
    return bool(password_hash) and verify_password(key, password_hash)


def describe() -> Dict[str, Any]:
    key = (get_setting("gemini_api_key", "") or "").strip()
    if key and not key.startswith("AIza") and _is_dashboard_password(key):
        key = ""
    key = key or os.getenv("GEMINI_API_KEY", "").strip()
    return {"has_gemini_api_key": bool(key), "gemini_api_key": key and HIDDEN + (key[-4:] if len(key) >= 8 else "")}


def save(key: str) -> None:
    """Saves a new key. An empty text removes the old one."""
    key = key.strip()
    if key.startswith(HIDDEN[:4]) or (key and _is_dashboard_password(key)):
        return
    set_setting("gemini_api_key", key)
