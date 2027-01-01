"""Opening the database, one small SQLite file. Everything the bot has to remember is in it."""

import os
import sqlite3
import time
from contextlib import contextmanager
from functools import wraps
from typing import Any, Callable, Iterator, Tuple

from app.core.config import DB_PATH as DEFAULT_DB_PATH

DB_PATH = DEFAULT_DB_PATH
READ_AGAIN_AFTER = 30.0  # seconds

_own_changes = 0  # how often this process has written to the database


def database_path() -> str:
    return str(os.environ.get("BOT_DB_PATH") or DB_PATH)


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(database_path(), check_same_thread=False, timeout=10.0)  # waits when others are writing
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """with db_session() as conn: ...   Saves the changes at the end, or none of them after an error."""
    global _own_changes
    conn = get_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if conn.total_changes:
            _own_changes += 1
        conn.close()


def _last_change() -> Tuple[Any, ...]:
    """
    Something that is different after anybody has written to the database, also another worker.

    It only looks at the date and size of the two files, which is about 100 times faster than
    opening the database. New rows are first written to the "-wal" file.
    """
    path = database_path()
    seen = []
    for name in (path, path + "-wal"):
        try:
            file = os.stat(name)
            seen.append((file.st_mtime_ns, file.st_size) if file.st_size else None)
        except OSError:
            seen.append(None)
    return path, _own_changes, *seen


def remember(load: Callable[[], Any]) -> Callable[[], Any]:
    """Decorator: keeps the result in memory until somebody writes to the database."""
    saved = {"change": None, "time": 0.0, "value": None}

    @wraps(load)
    def get() -> Any:
        change = _last_change()
        if saved["change"] != change or time.monotonic() - saved["time"] > READ_AGAIN_AFTER:
            value = load()
            saved.update(change=change, time=time.monotonic(), value=value)
            return value
        return saved["value"]

    return get
