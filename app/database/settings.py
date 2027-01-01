"""The settings table: name -> text."""

from typing import Dict, Optional

from app.database.core import db_session, remember

SAVE = "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value"


@remember
def _all_settings() -> Dict[str, Optional[str]]:
    with db_session() as conn:
        return {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM settings")}


def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    value = _all_settings().get(key)
    return default if value is None else value


def set_setting(key: str, value: str) -> None:
    set_settings({key: value})


def set_settings(values: Dict[str, str]) -> None:
    """Saves several settings at once: all of them, or none when something goes wrong."""
    with db_session() as conn:
        conn.executemany(SAVE, [(key, str(value)) for key, value in values.items()])


def delete_setting(key: str) -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
