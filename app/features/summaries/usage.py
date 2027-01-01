"""
Per-person limit for '-لخصها', counted across all worker processes.
"""

import time
from typing import Optional, Tuple

from app.database import db_session


def _ensure(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS summary_usage (user_id TEXT NOT NULL, ts REAL NOT NULL)")


def take(user_id: str, limit: int, window_minutes: int) -> Tuple[Optional[int], float]:
    """
    Uses one request. Returns (ticket, 0) when allowed, or (None, seconds until the next one).
    Give the ticket to refund() when the summary could not be made.
    """
    window = window_minutes * 60.0
    with db_session() as conn:
        _ensure(conn)
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        now = time.time()
        conn.execute("DELETE FROM summary_usage WHERE ts < ?", (now - 86400.0,))
        used = [r["ts"] for r in conn.execute(
            "SELECT ts FROM summary_usage WHERE user_id = ? AND ts > ? ORDER BY ts", (user_id, now - window)
        )]
        if len(used) >= limit:
            return None, used[len(used) - limit] + window - now
        return conn.execute("INSERT INTO summary_usage (user_id, ts) VALUES (?, ?)", (user_id, now)).lastrowid, 0.0


def refund(ticket: Optional[int]) -> None:
    if ticket is not None:
        with db_session() as conn:
            conn.execute("DELETE FROM summary_usage WHERE rowid = ?", (ticket,))
