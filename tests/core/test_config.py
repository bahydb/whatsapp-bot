"""Settings from .env that a new owner can write in a wrong way."""

import logging
import os
import subprocess
import sys

import pytest

from app.core.config import read_timezone


def test_the_time_zone_can_be_empty():
    assert str(read_timezone("")) == "Asia/Riyadh"
    assert str(read_timezone(" Europe/London ")) == "Europe/London"


def test_an_unknown_time_zone_does_not_stop_the_bot(caplog):
    with caplog.at_level(logging.ERROR):
        assert str(read_timezone("Mars/Base")) == "UTC"
        assert str(read_timezone("../secret")) == "UTC"
    assert "Mars/Base" in caplog.text


@pytest.mark.parametrize("written,used", [("mybot", "mybot"), ("", "default")])
def test_the_name_of_the_whatsapp_session(tmp_path, written, used):
    code = (
        "from app.database import init_db; init_db(); "
        "from app.dashboard.api.settings_table import read_setting; print(read_setting('waha_session'))"
    )
    env = {**os.environ, "BOT_DATA_DIR": str(tmp_path), "WAHA_SESSION": written}
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert result.stdout.strip() == used
