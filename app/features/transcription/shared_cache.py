"""
Short-lived results (transcripts, summaries) shared by all worker processes, so a repeated
request is answered without Gemini. After two hours they are deleted.
"""

import time
import logging
from typing import Optional

from app.database import db_session

logger = logging.getLogger("transcription.cache")

TTL_SECONDS = 7200.0


def message_key(message_id: str) -> str:
    """Chat plus WhatsApp's own id: the same for 'true_' / 'false_' and quoted variants."""
    parts = str(message_id or "").split("_")
    return "_".join(parts[1:3]) if len(parts) >= 3 and parts[0] in ("true", "false") else str(message_id or "")


def _ensure(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ai_cache "
        "(kind TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, ts REAL NOT NULL, PRIMARY KEY (kind, key))"
    )


def get(kind: str, message_id: str, ttl: float = TTL_SECONDS) -> Optional[str]:
    try:
        with db_session() as conn:
            _ensure(conn)
            row = conn.execute(
                "SELECT value FROM ai_cache WHERE kind = ? AND key = ? AND ts >= ?",
                (kind, message_key(message_id), time.time() - ttl),
            ).fetchone()
            return row["value"] if row else None
    except Exception as e:
        logger.warning(f"Shared cache read failed: {e}")
        return None


def put(kind: str, message_id: str, value: str) -> None:
    now = time.time()
    try:
        with db_session() as conn:
            _ensure(conn)
            conn.execute("DELETE FROM ai_cache WHERE ts < ?", (now - TTL_SECONDS,))
            conn.execute(
                "INSERT OR REPLACE INTO ai_cache (kind, key, value, ts) VALUES (?, ?, ?, ?)",
                (kind, message_key(message_id), value, now),
            )
    except Exception as e:
        logger.warning(f"Shared cache write failed: {e}")


def forget_old() -> None:
    """Deletes what is older than two hours, also when nobody asks for anything new."""
    with db_session() as conn:
        _ensure(conn)
        conn.execute("DELETE FROM ai_cache WHERE ts < ?", (time.time() - TTL_SECONDS,))
