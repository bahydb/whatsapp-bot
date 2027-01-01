"""
Shared Gemini request budget.

The bot runs as several Gunicorn processes, so an in-memory counter lets every process
spend the full per-minute allowance on its own. SqliteBudgetStore keeps one sliding
window for all of them; MemoryBudgetStore offers the same rules inside one process.

Two lanes share the budget:
- "interactive" (default): short jobs, may use the whole per-minute allowance.
- "bulk": pieces of long recordings, must leave BULK_RESERVE requests free.
Google also limits each model separately. Those limits are learned from its 429 replies.
"""

import re
import time
import asyncio
import logging
import threading
import contextvars
from contextlib import contextmanager
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("transcription.quota")

LANE_INTERACTIVE = "interactive"
LANE_BULK = "bulk"
WINDOW_SECONDS = 60.0
BULK_RESERVE = 5
# A long job that has waited this long may use the reserved requests, so it always finishes.
BULK_MAX_WAIT_SECONDS = 90.0
MODEL_LIMIT_TTL_SECONDS = 6 * 3600.0

_LANE: contextvars.ContextVar[str] = contextvars.ContextVar("gemini_lane", default=LANE_INTERACTIVE)


@contextmanager
def gemini_lane(lane: str):
    """Runs the enclosed Gemini calls (and the tasks they start) in the given lane."""
    token = _LANE.set(lane)
    try:
        yield
    finally:
        _LANE.reset(token)


def current_lane() -> str:
    return _LANE.get()


def lane_allowance(rpm: int, lane: str, waited: float) -> int:
    """Requests per minute that may be in use before this lane has to wait."""
    if lane != LANE_BULK or waited >= BULK_MAX_WAIT_SECONDS:
        return rpm
    return max(1, rpm - min(BULK_RESERVE, rpm // 2))


def seconds_until_slot(timestamps: List[float], allowance: int, now: float) -> float:
    """0.0 when a request may start now, otherwise how long until enough old ones expire."""
    recent = sorted(t for t in timestamps if now - t < WINDOW_SECONDS)
    if len(recent) < allowance:
        return 0.0
    return max(0.1, recent[len(recent) - allowance] + WINDOW_SECONDS - now + 0.05)


def parse_model_limit(error: str) -> Tuple[Optional[int], Optional[float]]:
    """
    Reads (requests per minute, seconds to leave the model alone) from a Gemini 429 error.
    A used-up daily limit gives (None, time until it resets).
    """
    compact = error.lower().replace(" ", "")
    delay = re.search(r"retryDelay\W+(\d+(?:\.\d+)?)s", error)
    if "perday" in compact:
        return None, min(float(delay.group(1)), 86400.0) if delay else 1800.0
    if "perminute" not in compact:
        return None, None
    value = re.search(r"quotaValue\W+(\d+)", error)
    return (max(1, int(value.group(1))) if value else None), (float(delay.group(1)) if delay else None)


class MemoryBudgetStore:
    """Budget for a single process."""

    def __init__(self):
        self._lock = threading.Lock()
        self._rows: List[Tuple[float, str]] = []
        self._limits: Dict[str, Tuple[int, float, float]] = {}

    def reserve(self, rpm: int, lane: str, model: str, waited: float) -> Tuple[float, bool]:
        """Returns (seconds to wait, blocked by the model's own limit). (0.0, False) means reserved."""
        with self._lock:
            now = time.time()
            self._rows = [r for r in self._rows if now - r[0] < WINDOW_SECONDS]
            wait, by_model = _evaluate(self._rows, self._limits.get(model), rpm, lane, model, waited, now)
            if wait <= 0:
                self._rows.append((now, model))
            return wait, by_model

    def recent_count(self) -> int:
        now = time.time()
        with self._lock:
            return sum(1 for t, _ in self._rows if now - t < WINDOW_SECONDS)

    def learn(self, model: str, rpm: Optional[int], cooldown: float) -> None:
        now = time.time()
        with self._lock:
            old = self._limits.get(model)
            self._limits[model] = (rpm or (old[0] if old else 0), now + cooldown, now)

    def model_busy(self, model: str) -> bool:
        with self._lock:
            return _model_wait(self._rows, self._limits.get(model), model, time.time()) > 0


class SqliteBudgetStore:
    """Budget shared by every worker process through the bot database."""

    @staticmethod
    def _ensure(conn) -> None:
        conn.execute("CREATE TABLE IF NOT EXISTS gemini_requests (ts REAL NOT NULL, model TEXT NOT NULL)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS gemini_model_limits "
            "(model TEXT PRIMARY KEY, rpm INTEGER NOT NULL, cooldown_until REAL NOT NULL, learned_at REAL NOT NULL)"
        )

    @staticmethod
    def _limit(conn, model: str) -> Optional[Tuple[int, float, float]]:
        row = conn.execute(
            "SELECT rpm, cooldown_until, learned_at FROM gemini_model_limits WHERE model = ?", (model,)
        ).fetchone()
        return tuple(row) if row else None

    def reserve(self, rpm: int, lane: str, model: str, waited: float) -> Tuple[float, bool]:
        from app.database import db_session
        with db_session() as conn:
            self._ensure(conn)
            conn.commit()
            # Take the write lock before counting, so two processes cannot claim the same slot.
            conn.execute("BEGIN IMMEDIATE")
            now = time.time()
            conn.execute("DELETE FROM gemini_requests WHERE ts < ?", (now - WINDOW_SECONDS,))
            rows = [tuple(r) for r in conn.execute("SELECT ts, model FROM gemini_requests")]
            wait, by_model = _evaluate(rows, self._limit(conn, model), rpm, lane, model, waited, now)
            if wait <= 0:
                conn.execute("INSERT INTO gemini_requests (ts, model) VALUES (?, ?)", (now, model))
            return wait, by_model

    def recent_count(self) -> int:
        from app.database import db_session
        with db_session() as conn:
            self._ensure(conn)
            return conn.execute(
                "SELECT COUNT(*) FROM gemini_requests WHERE ts >= ?", (time.time() - WINDOW_SECONDS,)
            ).fetchone()[0]

    def learn(self, model: str, rpm: Optional[int], cooldown: float) -> None:
        from app.database import db_session
        now = time.time()
        with db_session() as conn:
            self._ensure(conn)
            conn.execute(
                "INSERT INTO gemini_model_limits (model, rpm, cooldown_until, learned_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(model) DO UPDATE SET cooldown_until = excluded.cooldown_until, "
                "learned_at = excluded.learned_at, "
                "rpm = CASE WHEN excluded.rpm > 0 THEN excluded.rpm ELSE rpm END",
                (model, rpm or 0, now + cooldown, now),
            )

    def model_busy(self, model: str) -> bool:
        from app.database import db_session
        now = time.time()
        with db_session() as conn:
            self._ensure(conn)
            rows = [tuple(r) for r in conn.execute(
                "SELECT ts, model FROM gemini_requests WHERE model = ? AND ts >= ?", (model, now - WINDOW_SECONDS)
            )]
            return _model_wait(rows, self._limit(conn, model), model, now) > 0


def _model_wait(rows, limit, model: str, now: float) -> float:
    if not model or not limit:
        return 0.0
    rpm, cooldown_until, learned_at = limit
    wait = max(0.0, cooldown_until - now)
    if rpm > 0 and now - learned_at < MODEL_LIMIT_TTL_SECONDS:
        wait = max(wait, seconds_until_slot([t for t, m in rows if m == model], rpm, now))
    return wait


def _evaluate(rows, limit, rpm, lane, model, waited, now) -> Tuple[float, bool]:
    model_wait = _model_wait(rows, limit, model, now)
    if model_wait > 0:
        return model_wait, True
    return seconds_until_slot([t for t, _ in rows], lane_allowance(rpm, lane, waited), now), False


async def in_thread(func, *args):
    """Keeps SQLite waits off the event loop."""
    return await asyncio.to_thread(func, *args)
