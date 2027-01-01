"""Whole-message tests for a countdown to one time, like the release of a game, every year and every day."""

from datetime import datetime

import pytest

from app.core.config import TIMEZONE
from app.features.custom_commands.countdown import get_next_daily_date, get_next_yearly_date
from tests.flows.harness import as_json

SOON, PAST = "2099-11-18T14:00", "2020-11-18T14:00"
TOO_LATE = "🎉 حان موعد 'GTA 6' أو انتهى وقت العد التنازلي!"


@pytest.mark.parametrize("settings, answer", [
    ({"target_datetime": PAST}, TOO_LATE),
    ({"target_datetime": PAST, "after": ""}, TOO_LATE),
    ({"target_datetime": PAST, "after": None}, TOO_LATE),
    ({"target_datetime": PAST, "after": "{title} is out!"}, "GTA 6 is out!"),
    ({"target_datetime": PAST, "title": "{days}"}, "🎉 حان موعد '{days}' أو انتهى وقت العد التنازلي!"),
    ({"target_datetime": PAST, "title": ""}, "🎉 حان موعد أو انتهى وقت العد التنازلي!"),
    ({"target_datetime": SOON, "before": "Wait for {title}"}, "Wait for GTA 6"),
    ({"target_datetime": SOON, "before": "Soon\n---\nSoon", "after": "Out"}, "Soon"),
    ({"target_datetime": SOON, "before": "new {title}", "template": "old {days}"}, "new GTA 6"),
])
def test_its_texts(bot, settings, answer):
    bot.add_command(triggers="gta", response_type="countdown", response_text=as_json({"mode": "specific", "title": "GTA 6", **settings}))
    assert bot.say("-gta") == [answer]


def _at(text):
    return datetime.fromisoformat(text).replace(tzinfo=TIMEZONE)


@pytest.mark.parametrize("first, now, expected", [
    ("2027-05-01T18:00", "2026-12-27T12:00", "2027-05-01T18:00"),  # the first time is still to come
    ("1999-05-01T18:00", "2026-04-30T12:00", "2026-05-01T18:00"),
    ("2026-05-01T18:00", "2026-05-01T17:59", "2026-05-01T18:00"),
    ("2026-05-01T18:00", "2026-05-01T18:00", "2027-05-01T18:00"),
    ("1999-12-31T23:59", "2026-12-31T23:59", "2027-12-31T23:59"),
    ("2024-02-29T10:00", "2026-12-27T12:00", "2027-02-28T10:00"),
    ("2024-02-29T10:00", "2027-03-01T12:00", "2028-02-29T10:00"),
])
def test_every_year(first, now, expected):
    assert get_next_yearly_date(_at(first), _at(now)) == _at(expected)


@pytest.mark.parametrize("time, now, expected", [
    ("20:00", "2026-12-31T19:59", "2026-12-31T20:00"),
    ("20:00", "2026-12-31T20:00", "2027-01-01T20:00"),
    ("00:00", "2026-12-31T00:01", "2027-01-01T00:00"),
])
def test_every_day(time, now, expected):
    assert get_next_daily_date(time, _at(now)) == _at(expected)


def test_a_yearly_and_a_daily_countdown_are_never_over(bot):
    for word, settings in (
        ("birthday", {"mode": "specific", "target_datetime": PAST, "yearly": True, "before": "{title}: {days}", "after": "over"}),
        ("shop", {"mode": "daily", "time": "20:00"}),
    ):
        bot.add_command(triggers=word, response_type="countdown", response_text=as_json({"title": "GTA 6", **settings}))
    yearly, daily = bot.say("-birthday")[0], bot.say("-shop")[0]
    assert yearly.startswith("GTA 6: ") and 0 <= int(yearly.split()[-1]) <= 366
    assert daily.startswith("GTA 6\n") and "يوم" not in daily and "حان" not in daily
