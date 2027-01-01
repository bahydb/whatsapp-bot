"""
One summary at a time in each chat, first come first served, across all worker processes.
Every waiting or running request refreshes its row, so one that crashed is skipped.
"""

import time
import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Awaitable, Callable

from app.database import db_session

logger = logging.getLogger("summarizer.turns")

POLL_SECONDS = 1.0
REFRESH_SECONDS = 5.0
STALE_SECONDS = 40.0


def _ensure(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS summary_queue "
        "(id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL, seen REAL NOT NULL)"
    )


def join(chat_id: str) -> int:
    with db_session() as conn:
        _ensure(conn)
        return conn.execute(
            "INSERT INTO summary_queue (chat_id, seen) VALUES (?, ?)", (chat_id, time.time())
        ).lastrowid


def ahead(place: int, chat_id: str) -> int:
    """How many live requests in this chat came earlier."""
    with db_session() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM summary_queue WHERE chat_id = ? AND id < ? AND seen >= ?",
            (chat_id, place, time.time() - STALE_SECONDS),
        ).fetchone()[0]


def refresh(place: int) -> None:
    """Only updates: a refresh that arrives after leave() must not put the request back in line."""
    with db_session() as conn:
        conn.execute("UPDATE summary_queue SET seen = ? WHERE id = ?", (time.time(), place))


def leave(place: int) -> None:
    with db_session() as conn:
        conn.execute(
            "DELETE FROM summary_queue WHERE id = ? OR seen < ?", (place, time.time() - 10 * STALE_SECONDS)
        )


async def _keep_place(place: int) -> None:
    while True:
        await asyncio.sleep(REFRESH_SECONDS)
        try:
            await asyncio.to_thread(refresh, place)
        except Exception as e:
            logger.warning(f"Could not refresh the place in the summary queue: {e}")


@asynccontextmanager
async def my_turn(chat_id: str, on_wait: Callable[[int], Awaitable[None]]):
    """Waits for this chat's earlier summaries. Calls on_wait(number ahead) once if there are any."""
    place = await asyncio.to_thread(join, chat_id)
    keeper = asyncio.create_task(_keep_place(place))
    try:
        count = await asyncio.to_thread(ahead, place, chat_id)
        if count:
            await on_wait(count)
        while count:
            await asyncio.sleep(POLL_SECONDS)
            count = await asyncio.to_thread(ahead, place, chat_id)
        yield
    finally:
        keeper.cancel()
        await asyncio.to_thread(leave, place)
