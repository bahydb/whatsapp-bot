"""Creates the database on the first start, and adds what is missing in an older one."""

import hashlib
import secrets
import sqlite3
import time

from app.core.config import ADMIN_PASSWORD_GENERATED, DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from app.database.core import db_session, get_db
from app.database.defaults import DEFAULT_SETTINGS
from app.database.passwords import hash_password

TABLES = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS media_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    original_name TEXT NOT NULL,
    mimetype TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    triggers TEXT NOT NULL,
    match_type TEXT NOT NULL,
    response_type TEXT NOT NULL,
    response_text TEXT,
    media_id INTEGER REFERENCES media_files(id),
    is_active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS blacklist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone_number TEXT UNIQUE NOT NULL,
    reason TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    token TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS wrong_logins (visitor TEXT NOT NULL, tried_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS group_alerts (
    group_id TEXT PRIMARY KEY,
    group_name TEXT,
    added_by TEXT,
    alerted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status TEXT DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS hidden_ids (lid TEXT PRIMARY KEY, phone TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS group_mention_lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    name_display TEXT NOT NULL,
    members_json TEXT NOT NULL DEFAULT '[]',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(group_id, name_norm)
);

CREATE TABLE IF NOT EXISTS scheduled_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT DEFAULT '',
    repeat TEXT NOT NULL,
    time TEXT NOT NULL,
    weekday INTEGER,
    day_of_month INTEGER,
    date TEXT DEFAULT '',
    chats TEXT NOT NULL DEFAULT '[]',
    text TEXT DEFAULT '',
    media_id INTEGER REFERENCES media_files(id),
    is_active INTEGER DEFAULT 1,
    next_at INTEGER,
    last_sent_at INTEGER,
    last_result TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_scheduled_due ON scheduled_messages(is_active, next_at);
"""

# Columns the commands table got later.
NEW_COMMAND_COLUMNS = {
    "reply_to_message": "INTEGER DEFAULT 1",
    "admin_only": "INTEGER DEFAULT 0",
    "target_quoted": "INTEGER DEFAULT 0",
    "require_bot_mention": "INTEGER DEFAULT 0",
    "allowed_numbers": "TEXT DEFAULT ''",
}

# Fingerprints (SHA-256) of the help texts of older versions. Whoever changes a help text adds the old one here.
OLD_HELP_TEXTS = {
    "649046a252a1e079c4e9bdc36db9d71493844a15409889f09311400840641850",
    "5a1df5e42844b4f2b665884ee5a16f4d2ca02e6b5c1f2a20d19f9a53bf86abfa",
    "848c76b524195696d06a7a2eecd59ddc4474d206850da5d913598f98f9e3d26b",
    "ccc4f9835f230ec15b0266ced95f958e42eae8e1b150465ba39a3b89f88365c2",
    "7a974a79c50e4bb8ad4bcea66871b41a8d7e3a286ec0e9f822696f90ea1de7ef",
    "865ffaa1835da5d18240ce6e8d9d44333aa3f67116535c7cc08e8a157be58319",
}


def _use_wal() -> None:
    """
    In "WAL" mode, reading and writing at the same time is possible. The file remembers the mode.

    On the first start all workers want to switch it on at the same moment. SQLite then refuses
    all but one of them at once, without waiting, so the others have to try again.
    """
    for wait in (0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, None):
        conn = get_db()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if wait is None:
                raise
            time.sleep(wait)
        finally:
            conn.close()


def _create_admin_account(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM settings WHERE key = 'admin_password_hash'").fetchone():
        return
    account = {"admin_username": DEFAULT_ADMIN_USERNAME, "admin_password_hash": hash_password(DEFAULT_ADMIN_PASSWORD)[0]}
    conn.executemany("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", account.items())
    if ADMIN_PASSWORD_GENERATED:
        print(f"ADMIN_PASSWORD is not set. Generated dashboard password: {DEFAULT_ADMIN_PASSWORD}", flush=True)


def _update_old_help_texts(conn: sqlite3.Connection) -> None:
    """A saved help text that nobody has edited gets the new commands. Edited texts stay as they are."""
    from app.bot_texts import DEFAULT_HELP_AR, DEFAULT_HELP_EN

    for language, new_text in (("ar", DEFAULT_HELP_AR), ("en", DEFAULT_HELP_EN)):
        for key in (f"help_template_{language}", f"msg_text_sys_help_{language}"):
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            if row and hashlib.sha256((row["value"] or "").encode("utf-8")).hexdigest() in OLD_HELP_TEXTS:
                conn.execute("UPDATE settings SET value = ? WHERE key = ?", (new_text, key))


def _forget_old_countdown_texts(conn: sqlite3.Connection) -> None:
    """Countdowns to day zones that nobody gave own words get the new usual ones."""
    from app.features.custom_commands.countdown_dates import forget_old_texts

    for row in conn.execute("SELECT id, response_text FROM commands WHERE response_type = 'countdown'").fetchall():
        text = forget_old_texts(row["response_text"] or "")
        if text != (row["response_text"] or ""):
            conn.execute("UPDATE commands SET response_text = ? WHERE id = ?", (text, row["id"]))


def _spell_mention_lists_again(conn: sqlite3.Connection) -> None:
    """
    The names are saved in simple spelling. When its rules change, the lists must still be found.
    Two lists of a group whose names are the same now: the second one gets a number.
    """
    from app.core.text import normalize_text

    for row in conn.execute("SELECT id, name_norm, name_display FROM group_mention_lists").fetchall():
        shown = row["name_display"] or ""
        if normalize_text(shown) in ("", row["name_norm"]):
            continue
        for number in range(1, 100):
            name = shown if number == 1 else f"{shown} {number}"
            change = "UPDATE OR IGNORE group_mention_lists SET name_norm = ?, name_display = ? WHERE id = ?"
            if conn.execute(change, (normalize_text(name), name, row["id"])).rowcount:
                break


def init_db() -> None:
    """Every worker calls this when it starts. "IMMEDIATE" makes them wait for each other."""
    _use_wal()
    with db_session() as conn:
        conn.executescript("BEGIN IMMEDIATE;" + TABLES)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(commands)")}
        for name, kind in NEW_COMMAND_COLUMNS.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE commands ADD COLUMN {name} {kind}")
        settings = {**DEFAULT_SETTINGS, "webhook_key": secrets.token_hex(32)}
        conn.executemany("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", settings.items())
        _create_admin_account(conn)
        _update_old_help_texts(conn)
        # For one day (27 December 2026) a countdown to several dates had its own name.
        conn.execute("UPDATE commands SET response_type = 'countdown' WHERE response_type = 'holidays'")
        _forget_old_countdown_texts(conn)
        _spell_mention_lists_again(conn)
