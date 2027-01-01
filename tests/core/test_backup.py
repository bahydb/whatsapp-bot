"""The daily copy of the database."""

import sqlite3
from contextlib import closing

import pytest

from app.database import back_up_database, core, get_db, init_db, set_setting


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.delenv("BOT_DB_PATH", raising=False)
    monkeypatch.setattr(core, "DB_PATH", tmp_path / "bot_database.db")
    init_db()
    return tmp_path / "backups"


def setting(path, key):
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("pragma integrity_check").fetchone() == ("ok",)
        return db.execute("select value from settings where key = ?", (key,)).fetchone()[0]


def test_one_copy_for_every_day(folder):
    with closing(get_db()):  # the bot is running and has the database open
        set_setting("bot_name", "first")
        copy = back_up_database()
        assert copy.parent == folder and setting(copy, "bot_name") == "first"

        set_setting("bot_name", "second")
        assert back_up_database() is None  # today's copy is there already
        assert setting(copy, "bot_name") == "first"
    assert [file.name for file in folder.iterdir()] == [copy.name]
    assert copy.read_bytes()[18:20] == b"\x01\x01"  # no "WAL" mode, so nobody gets helper files by looking into it


def test_the_bot_starts_with_a_copy(folder):
    set_setting("bot_name", "from the copy")
    copy = back_up_database()
    database = folder.parent / "bot_database.db"
    for file in folder.parent.glob("bot_database.db*"):
        file.unlink()
    copy.rename(database)
    init_db()
    with closing(get_db()) as db:
        assert db.execute("select value from settings where key = 'bot_name'").fetchone()[0] == "from the copy"
        assert db.execute("pragma journal_mode").fetchone()[0] == "wal"


def test_only_the_last_seven_copies_are_kept(folder):
    folder.mkdir()
    for day in range(1, 10):
        (folder / f"bot_database-2020-01-0{day}.db").write_bytes(b"old")
    (folder / "my own copy.db").write_bytes(b"not ours")
    copy = back_up_database()
    names = sorted(file.name for file in folder.iterdir())
    assert names == [f"bot_database-2020-01-0{day}.db" for day in range(4, 10)] + [copy.name, "my own copy.db"]


def test_a_copy_that_was_interrupted_does_not_matter(folder):
    folder.mkdir()
    (folder / "unfinished.db").write_bytes(b"half of a database" * 100)
    set_setting("bot_name", "still here")
    assert setting(back_up_database(), "bot_name") == "still here"
    assert not (folder / "unfinished.db").exists()
