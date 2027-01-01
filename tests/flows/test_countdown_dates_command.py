"""Whole-message tests for a countdown to several dates."""

from datetime import datetime
from unittest.mock import patch

from app.core.config import TIMEZONE
from app.features.custom_commands import countdown_dates
from tests.flows.harness import MEMBER, OTHER_MEMBER, as_json


def _freeze(year: int, month: int, day: int, hour: int = 12, minute: int = 0, second: int = 0):
    fixed = datetime(year, month, day, hour, minute, second, tzinfo=TIMEZONE)
    real = countdown_dates.format_dates
    target = "app.features.custom_commands.countdown.format_dates"
    return patch(target, side_effect=lambda saved: real(saved, now=fixed))


def test_a_countdown_to_dates_before_during_after_and_mentions(bot):
    saved = as_json({
        "periods": [
            {"title": "Eid", "start": "2027-03-09", "end": "2027-03-11", "yearly": False},
            {"title": "Summer", "start": "2027-07-01", "end": "2027-07-05", "yearly": False},
        ],
        "before": "Hey {mention}, {title} in {days}d {hours}h",
        "during": "{title}: day {day} of {total}\n---\nEnjoy {title} ({day}/{total})",
        "after": "No holidays left",
    })
    bot.add_command(triggers="holiday, الاجازة", response_type="countdown", response_text=saved)
    bot.add_command(triggers="bad_holiday", response_type="countdown", response_text="not-json")

    # Before Eid, replying to another member replaces {mention} and populates mentions list
    with _freeze(2027, 3, 7, 12, 0, 0):
        sent = bot.send("-holiday", sender=MEMBER, reply_to=OTHER_MEMBER)[0]["body"]
    assert sent["text"] == f"Hey @{OTHER_MEMBER.phone}, Eid in 1d 12h"
    assert OTHER_MEMBER.jid in sent["mentions"]

    # During Eid -> picks one of the "---" options
    with _freeze(2027, 3, 10, 9, 0, 0):
        reply = bot.say("الاجازة", sender=MEMBER)[0]
    assert reply in ("Eid: day 2 of 3", "Enjoy Eid (2/3)")

    # After Eid -> counts down to Summer
    with _freeze(2027, 3, 12, 0, 0, 0):
        reply = bot.say("-holiday", sender=MEMBER)[0]
    assert "Summer" in reply and "111d" in reply

    # After all periods -> after text
    with _freeze(2027, 8, 1, 0, 0, 0):
        assert bot.say("-holiday", sender=MEMBER) == ["No holidays left"]

    # Broken saved data -> Arabic warning, never crashes
    assert bot.say("-bad_holiday", sender=MEMBER)[0].startswith("⚠️")
