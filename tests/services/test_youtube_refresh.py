"""The YouTube login is renewed every 12 hours, also when the bot restarts in between."""

import pytest

from app.database import get_setting, set_setting
from app.features.downloads import youtube_login

HOUR = 3600
START = 1_800_000_000


@pytest.fixture
def clock(monkeypatch):
    """A clock to turn by hand, and the answers that YouTube gives."""

    class Clock:
        now, status, asked = START, "authenticated", 0

        def after(self, hours):
            self.now += hours * HOUR
            return youtube_login.refresh_when_due()

    clock = Clock()

    def refresh():
        clock.asked += 1
        if clock.status == "crash":
            raise OSError("no internet")
        return {"success": clock.status in ("authenticated", "recovered", "live_login_active"), "status": clock.status}

    monkeypatch.setattr(youtube_login.time, "time", lambda: clock.now)
    monkeypatch.setattr(youtube_login, "refresh_youtube_cookies", refresh)
    set_setting("youtube_next_refresh_ts", "")
    yield clock
    set_setting("youtube_next_refresh_ts", "")


def test_every_12_hours(clock):
    assert clock.after(0)["success"]
    assert clock.after(0.1) is None  # like a restart of the bot
    assert clock.after(11.8) is None
    assert clock.after(0.1)["success"]
    assert clock.asked == 2


@pytest.mark.parametrize("status, hours", [
    ("retrying", 3), ("still_working", 3), ("live_login_active", 0.25), ("expired", 3), ("extractor_error", 3), ("invalid", 3), ("missing", 12), ("recovered", 12),
])
def test_when_it_asks_again(clock, status, hours):
    clock.status = status
    clock.after(0)
    assert float(get_setting("youtube_next_refresh_ts")) == START + hours * HOUR


def test_a_crash_does_not_stop_it(clock):
    clock.status = "crash"
    with pytest.raises(OSError):
        clock.after(0)
    clock.status = "authenticated"
    assert clock.after(1) is None
    assert clock.after(2)["success"]


def test_a_time_far_away_is_not_believed(clock):
    """For example after the clock of the server was wrong."""
    set_setting("youtube_next_refresh_ts", str(START + 500 * HOUR))
    assert clock.after(0)["success"]
