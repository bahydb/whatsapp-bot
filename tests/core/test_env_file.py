"""Reading the settings file .env."""

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from app.core.env_file import load_env_file, read_env_file
from app.database import verify_password

PROJECT = Path(__file__).resolve().parents[2]


def test_reads_names_and_values(tmp_path):
    file = tmp_path / ".env"
    file.write_text("# a comment\nA=1\n B = two words \nC=\"in quotes\"\nEMPTY=\nA=2\nno equals sign\nD=a=b\n", encoding="utf-8-sig")
    assert read_env_file(file) == {"A": "2", "B": "two words", "C": "in quotes", "EMPTY": "", "D": "a=b"}


def test_a_missing_file_is_no_problem(tmp_path):
    assert read_env_file(tmp_path / ".env") == {}


def test_a_setting_that_is_there_already_stays(tmp_path, monkeypatch):
    file = tmp_path / ".env"
    file.write_text("TEST_SET=file\nTEST_NEW=file\n", encoding="utf-8")
    monkeypatch.setenv("TEST_SET", "docker")
    monkeypatch.setenv("TEST_NEW", "")
    monkeypatch.delenv("TEST_NEW")
    load_env_file(file)
    assert (os.environ["TEST_SET"], os.environ["TEST_NEW"]) == ("docker", "file")


def test_a_new_password_without_docker_goes_into_the_database_of_the_bot(tmp_path):
    """Like somebody who installed the bot with the README: the folder of the database is written in .env."""
    project, elsewhere = tmp_path / "bot", tmp_path / "elsewhere"
    elsewhere.mkdir()
    for folder in ("app", "scripts"):
        shutil.copytree(PROJECT / folder, project / folder, ignore=shutil.ignore_patterns("__pycache__", "web"))
    (project / ".env").write_text("BOT_DATA_DIR=./data/bot\nADMIN_USERNAME=me\n", encoding="utf-8")
    clean = {name: value for name, value in os.environ.items() if not name.startswith(("BOT_", "ADMIN_"))}
    done = subprocess.run(
        [sys.executable, str(project / "scripts" / "reset_password.py")], input="a new password\n",
        cwd=elsewhere, env=clean, capture_output=True, text=True, check=True,
    )
    assert "Log in as me with the password: a new password" in done.stdout
    databases = [file.relative_to(tmp_path).as_posix() for file in tmp_path.rglob("*.db")]
    assert databases == ["bot/data/bot/bot_database.db"]
    conn = sqlite3.connect(tmp_path / databases[0])
    saved = conn.execute("SELECT value FROM settings WHERE key = 'admin_password_hash'").fetchone()[0]
    conn.close()
    assert verify_password("a new password", saved)
