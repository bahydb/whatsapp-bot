"""What every test gets: a data folder and an empty database of its own, no internet and no WhatsApp."""

import atexit
import os
import shutil
import socket
import tempfile
from pathlib import Path

import httpx
import pytest

# This has to happen before the bot is imported for the first time. From now on no test can see or change
# the real database, files and logins on this computer.
TEST_FOLDER = tempfile.mkdtemp(prefix="bot-tests-")
atexit.register(shutil.rmtree, TEST_FOLDER, ignore_errors=True)
os.environ["BOT_DATA_DIR"] = TEST_FOLDER
os.environ.pop("BOT_DB_PATH", None)

import app.database  # noqa: E402
from app.whatsapp import client as whatsapp_client  # noqa: E402


@pytest.fixture(scope="session")
def new_database() -> bytes:
    """The file of a new database. Copying it for every test is much faster than making it every time."""
    app.database.init_db()
    with app.database.db_session() as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return Path(TEST_FOLDER, "bot_database.db").read_bytes()


@pytest.fixture(autouse=True)
def own_database(new_database, monkeypatch):
    """Every test starts with an empty database, so no test depends on another one."""
    handle, path = tempfile.mkstemp(suffix=".db", dir=TEST_FOLDER)
    with os.fdopen(handle, "wb") as file:
        file.write(new_database)
    monkeypatch.setenv("BOT_DB_PATH", path)


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """A test that forgets to replace a website fails at once, instead of only now and then."""
    find_address = socket.getaddrinfo

    def only_this_computer(host, *args, **kwargs):
        if host in (None, "", "localhost", "127.0.0.1", "::1", b"localhost", b"127.0.0.1"):
            return find_address(host, *args, **kwargs)
        raise socket.gaierror(f"tests have no internet (this one asked for {host})")

    monkeypatch.setattr(socket, "getaddrinfo", only_this_computer)


@pytest.fixture(autouse=True)
def no_real_whatsapp(monkeypatch):
    """No test can write to a real WhatsApp, even when WAHA runs on this computer: every request is refused at once."""

    def refuse(request):
        raise httpx.ConnectError("there is no WAHA in the tests", request=request)

    monkeypatch.setattr(whatsapp_client, "_http_client", httpx.AsyncClient(transport=httpx.MockTransport(refuse)))


@pytest.fixture
def bot():
    """A fresh bot with an empty database and a pretend WhatsApp."""
    from tests.flows.harness import new_bot

    the_bot, clean_up = new_bot()
    yield the_bot
    clean_up()
