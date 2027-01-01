"""Pool of Gemini API keys: reads saved keys, picks an active one and rotates away from exhausted keys."""

import logging
import os
import re
import time
from typing import Any, Dict, List, Optional

from app.database import get_setting

logger = logging.getLogger("transcription.keys")


class GeminiKeyPool:
    """
    Keeps all configured Gemini API keys, tracks which ones are on cooldown after
    hitting a quota limit, and rotates to the next healthy key automatically.
    """

    def __init__(self) -> None:
        self._keys: List[str] = []
        self._key_status: Dict[str, Dict[str, Any]] = {}
        self._active_index: int = 0
        self._last_sync_str: str = ""

    @property
    def keys(self) -> List[str]:
        return list(self._keys)

    def sync_from_settings(self, raw_setting: str, env_key: Optional[str] = None) -> None:
        """Refreshes the key list from the database setting and the environment variable."""
        clean_keys: List[str] = []
        parts = re.split(r"[\r\n,;]+", raw_setting or "")
        if env_key:
            parts.extend(re.split(r"[\r\n,;]+", env_key))

        for part in parts:
            key = part.strip()
            if key and not key.startswith("••••") and len(key) > 10 and key not in clean_keys:
                clean_keys.append(key)

        sync_str = "|".join(clean_keys)
        if sync_str != self._last_sync_str:
            self._keys = clean_keys
            self._last_sync_str = sync_str
            for key in self._keys:
                if key not in self._key_status:
                    self._key_status[key] = {
                        "state": "ready",
                        "exhausted_until": 0.0,
                        "last_used": 0.0,
                        "last_error": None,
                    }
            if self._active_index >= len(self._keys):
                self._active_index = 0

    def get_active_key(self) -> Optional[str]:
        if not self._keys:
            return None
        now = time.time()
        for offset in range(len(self._keys)):
            idx = (self._active_index + offset) % len(self._keys)
            key = self._keys[idx]
            status = self._key_status.get(key, {})
            if status.get("state") != "exhausted" or now >= status.get("exhausted_until", 0.0):
                self._active_index = idx
                status["state"] = "active"
                status["last_used"] = now
                return key
        # Every key is cooling down; return the one whose cooldown ends first.
        sorted_keys = sorted(self._keys, key=lambda k: self._key_status.get(k, {}).get("exhausted_until", 0.0))
        return sorted_keys[0]

    def mark_key_exhausted(self, key: str, duration_seconds: float = 3600.0, reason: str = "Quota exceeded") -> None:
        status = self._key_status.setdefault(key, {})
        status["state"] = "exhausted"
        status["exhausted_until"] = time.time() + duration_seconds
        status["last_error"] = reason
        if self._keys:
            self._active_index = (self._active_index + 1) % len(self._keys)
        logger.warning(
            "GeminiKeyPool: Key %s... marked exhausted (%s). Rotated active key to index %s.",
            key[:6],
            reason,
            self._active_index,
        )

    def get_pool_status(self) -> List[Dict[str, Any]]:
        now = time.time()
        rows = []
        for index, key in enumerate(self._keys):
            status = self._key_status.get(key, {})
            is_exhausted = status.get("state") == "exhausted" and now < status.get("exhausted_until", 0.0)
            masked = "••••••••" + (key[-4:] if len(key) >= 8 else "")
            rows.append({
                "index": index + 1,
                "masked_key": masked,
                "is_active": index == self._active_index,
                "status": "exhausted" if is_exhausted else ("active" if index == self._active_index else "ready"),
                "cooldown_remaining": max(0, int(status.get("exhausted_until", 0.0) - now)) if is_exhausted else 0,
                "last_error": status.get("last_error"),
            })
        return rows


GLOBAL_KEY_POOL = GeminiKeyPool()


def get_key_pool() -> GeminiKeyPool:
    raw_setting = get_setting("gemini_api_key", "") or ""
    env_key = os.getenv("GEMINI_API_KEY", "")
    GLOBAL_KEY_POOL.sync_from_settings(raw_setting, env_key)
    return GLOBAL_KEY_POOL


def get_gemini_api_key() -> Optional[str]:
    """Returns the currently active Gemini API key from the pool."""
    return get_key_pool().get_active_key()
