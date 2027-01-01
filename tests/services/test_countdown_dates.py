"""Unit tests for a countdown to dates and API validation."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.auth import require_auth
from app.core.config import TIMEZONE
from app.database import db_session
from app.database.create import init_db
from app.features.custom_commands import countdown_dates
from app.features.custom_commands.countdown_dates import (
    DEFAULT_AFTER,
    DEFAULT_BEFORE,
    DEFAULT_DURING,
    MAX_PERIODS,
    OLD_TEXTS,
    forget_old_texts,
    format_dates,
)
from app.main import app


def _at(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=TIMEZONE)


def _saved(periods, **texts) -> str:
    return json.dumps({"periods": periods, **texts}, ensure_ascii=False)


def test_before_first_second_middle_last_second_and_second_after():
    data = _saved([{"title": "Eid", "start": "2027-03-09", "end": "2027-03-11", "yearly": False}])

    # One second before start -> before text
    assert format_dates(data, _at(2027, 3, 8, 23, 59, 59)) == "Eid\nباقي ثانية\nمدتها : 3 أيام"
    # Earlier before start -> exact days/hours/minutes/seconds
    assert format_dates(data, _at(2027, 3, 7, 21, 30, 15)) == "Eid\nباقي يوم وساعتان و29 دقيقة و45 ثانية\nمدتها : 3 أيام"

    # First second of the period -> during, day 1 of 3
    assert format_dates(data, _at(2027, 3, 9, 0, 0, 0)) == "Eid\nالموعد جارٍ الآن، اليوم 1 من 3\nبقي : 3 أيام"
    # Middle of the period -> during, day 2 of 3
    assert format_dates(data, _at(2027, 3, 10, 14, 15, 0)) == "Eid\nالموعد جارٍ الآن، اليوم 2 من 3\nبقي : يوم و9 ساعات و45 دقيقة"
    # Last second of the period -> during, day 3 of 3
    assert format_dates(data, _at(2027, 3, 11, 23, 59, 59)) == "Eid\nالموعد جارٍ الآن، اليوم 3 من 3\nبقي : ثانية"

    # The exact second after the period ends -> after text
    assert format_dates(data, _at(2027, 3, 12, 0, 0, 0)) == DEFAULT_AFTER


def test_between_two_periods_all_over_and_wrong_order():
    # Saved out of order: autumn first, spring second
    data = _saved([
        {"title": "Autumn", "start": "2027-10-10", "end": "2027-10-12", "yearly": False},
        {"title": "Spring", "start": "2027-04-01", "end": "2027-04-03", "yearly": False},
    ])

    # Before both -> picks Spring even though it was saved second
    assert format_dates(data, _at(2027, 3, 30, 0, 0, 0)).startswith("Spring\nباقي يومان")
    # Between Spring and Autumn -> counts down to Autumn
    assert format_dates(data, _at(2027, 4, 4, 0, 0, 0)).startswith("Autumn\n")
    # After both -> all over
    assert format_dates(data, _at(2027, 10, 13, 0, 0, 0)) == DEFAULT_AFTER


def test_overlap_and_touching_periods():
    data = _saved(
        [
            {"title": "Long Break", "start": "2027-05-01", "end": "2027-05-10", "yearly": False},
            {"title": "Special Days", "start": "2027-05-04", "end": "2027-05-06", "yearly": False},
            {"title": "Touching Next", "start": "2027-05-11", "end": "2027-05-12", "yearly": False},
        ],
        during="{title} ({day}/{total})",
    )

    assert format_dates(data, _at(2027, 5, 3, 12, 0, 0)) == "Long Break (3/10)"
    # During overlap, the period that started last wins
    assert format_dates(data, _at(2027, 5, 4, 0, 0, 0)) == "Special Days (1/3)"
    assert format_dates(data, _at(2027, 5, 6, 23, 59, 59)) == "Special Days (3/3)"
    # Once the inner one ends, the outer one is active again
    assert format_dates(data, _at(2027, 5, 7, 0, 0, 0)) == "Long Break (7/10)"
    # Touching boundary: last second of Long Break vs first second of Touching Next
    assert format_dates(data, _at(2027, 5, 10, 23, 59, 59)) == "Long Break (10/10)"
    assert format_dates(data, _at(2027, 5, 11, 0, 0, 0)) == "Touching Next (1/2)"


def test_one_day_period():
    data = _saved(
        [{"title": "Founding Day", "start": "2027-02-22", "end": "2027-02-22", "yearly": False}],
        before="{title} {total} {days}:{hours}:{minutes}:{seconds}",
        during="{title} {day}/{total} {days}:{hours}:{minutes}:{seconds}",
    )

    assert format_dates(data, _at(2027, 2, 21, 23, 0, 0)) == "Founding Day 1 0:1:0:0"
    assert format_dates(data, _at(2027, 2, 22, 0, 0, 0)) == "Founding Day 1/1 1:0:0:0"
    assert format_dates(data, _at(2027, 2, 22, 23, 59, 59)) == "Founding Day 1/1 0:0:0:1"
    assert format_dates(data, _at(2027, 2, 23, 0, 0, 0)) == DEFAULT_AFTER


def test_a_date_that_starts_at_a_time_of_the_day():
    data = _saved(
        [{"title": "Launch", "start": "2027-11-18", "time": "14:00", "end": "2027-11-19"}],
        before="{title} {days}:{hours}:{minutes}:{seconds}",
        during="{title} {day}/{total}",
        after="{title} is over",
    )
    assert format_dates(data, _at(2027, 11, 17, 13, 0, 0)) == "Launch 1:1:0:0"
    assert format_dates(data, _at(2027, 11, 18, 13, 59, 59)) == "Launch 0:0:0:1"
    assert format_dates(data, _at(2027, 11, 18, 14, 0, 0)) == "Launch 1/2"
    assert format_dates(data, _at(2027, 11, 19, 1, 0, 0)) == "Launch 2/2"
    assert format_dates(data, _at(2027, 11, 20, 0, 0, 0)) == "Launch is over"


def test_yearly_normal_over_new_year_and_feb_29():
    # Normal yearly holiday
    national = _saved(
        [{"title": "National Day", "start": "2025-09-23", "end": "2025-09-23", "yearly": True}],
        before="{title} {start}->{end} ({days}d)",
        during="{title} {start}->{end} day {day}/{total}",
    )
    assert format_dates(national, _at(2027, 9, 20, 0, 0, 0)) == "National Day 2027-09-23->2027-09-23 (3d)"
    assert format_dates(national, _at(2027, 9, 23, 12, 0, 0)) == "National Day 2027-09-23->2027-09-23 day 1/1"
    assert format_dates(national, _at(2027, 9, 24, 0, 0, 0)) == "National Day 2028-09-23->2028-09-23 (365d)"

    # Yearly holiday crossing New Year (30 Dec - 2 Jan)
    new_year = _saved(
        [{"title": "New Year", "start": "2025-12-30", "end": "2026-01-02", "yearly": True}],
        before="{title} {start}..{end}",
        during="{title} {start}..{end} {day}/{total}",
    )
    assert format_dates(new_year, _at(2026, 12, 29, 12, 0, 0)) == "New Year 2026-12-30..2027-01-02"
    assert format_dates(new_year, _at(2026, 12, 31, 10, 0, 0)) == "New Year 2026-12-30..2027-01-02 2/4"
    assert format_dates(new_year, _at(2027, 1, 1, 10, 0, 0)) == "New Year 2026-12-30..2027-01-02 3/4"
    assert format_dates(new_year, _at(2027, 1, 2, 23, 59, 59)) == "New Year 2026-12-30..2027-01-02 4/4"
    assert format_dates(new_year, _at(2027, 1, 3, 0, 0, 0)) == "New Year 2027-12-30..2028-01-02"

    # 29 February in a normal year becomes 28 February, and stays 29 February in a leap year
    leap = _saved(
        [{"title": "Leap Day", "start": "2024-02-29", "end": "2024-02-29", "yearly": True}],
        before="{title} {start}",
        during="{title} {start} {day}/{total}",
    )
    assert format_dates(leap, _at(2027, 2, 27, 0, 0, 0)) == "Leap Day 2027-02-28"
    assert format_dates(leap, _at(2027, 2, 28, 12, 0, 0)) == "Leap Day 2027-02-28 1/1"
    assert format_dates(leap, _at(2027, 3, 1, 0, 0, 0)) == "Leap Day 2028-02-29"
    assert format_dates(leap, _at(2028, 2, 29, 12, 0, 0)) == "Leap Day 2028-02-29 1/1"


def test_placeholders_braces_and_timezone_conversion():
    data = _saved(
        [{"title": "Trip {days}", "start": "2027-06-10", "end": "2027-06-12", "yearly": False}],
        before="[{title}] {start} to {end} ({total}d) left={days}d {hours}h {minutes}m {seconds}s {unknown} { } {0}",
        during="[{title}] {start}..{end} day={day}/{total} left={days}d {hours}h {minutes}m {seconds}s {nope} {",
    )

    # {title} containing "{days}" must not be substituted a second time
    before_out = format_dates(data, _at(2027, 6, 9, 22, 58, 55))
    assert before_out == "[Trip {days}] 2027-06-10 to 2027-06-12 (3d) left=0d 1h 1m 5s {unknown} { } {0}"

    # During: time left is until the end (2027-06-13 00:00:00 in TIMEZONE)
    during_out = format_dates(data, _at(2027, 6, 11, 20, 30, 15))
    assert during_out == "[Trip {days}] 2027-06-10..2027-06-12 day=2/3 left=1d 3h 29m 45s {nope} {"

    # Passing a UTC timestamp converts into TIMEZONE (Asia/Riyadh is UTC+3)
    utc_time = datetime(2027, 6, 9, 21, 0, 0, tzinfo=timezone.utc)  # 2027-06-10 00:00:00 in UTC+3
    if _at(2027, 6, 10, 0, 0, 0).utcoffset().total_seconds() == 3 * 3600:
        assert "day=1/3" in format_dates(data, utc_time)


def test_multiple_answers_with_separator():
    data = _saved(
        [{"title": "Break", "start": "2027-08-01", "end": "2027-08-02", "yearly": False}],
        before="Soon {title}\n---\nAlmost {title}",
        during="Enjoy {day}\n---\nRelax {day}",
        after="All done\n---\nNo more",
    )
    assert format_dates(data, _at(2027, 7, 30)) in ("Soon Break", "Almost Break")
    assert format_dates(data, _at(2027, 8, 1)) in ("Enjoy 1", "Relax 1")
    assert format_dates(data, _at(2027, 8, 5)) in ("All done", "No more")


def test_broken_saved_data_warns_without_hiding_good_periods():
    for bad in ("", "not json", "[]", "{}", json.dumps({"periods": "bad"}), json.dumps({"periods": []})):
        out = format_dates(bad, _at(2027, 1, 1))
        assert out.startswith("⚠️"), bad

    # All periods broken -> clear Arabic warning
    all_bad = _saved([
        "not a dict",
        {"title": "Missing", "start": "", "end": "2027-03-10"},
        {"title": "Reversed", "start": "2027-03-10", "end": "2027-03-09"},
        {"title": "Fake date", "start": "2027-02-29", "end": "2027-03-01"},
    ])
    assert format_dates(all_bad, _at(2027, 1, 1)).startswith("⚠️")

    # One broken period alongside a good period must not hide the good one
    mixed = json.dumps({
        "periods": [
            {"title": "Broken", "start": "2027-99-99", "end": "2027-03-10"},
            {"title": "Reversed", "start": "2027-03-12", "end": "2027-03-10"},
            {"title": "Good", "start": "2027-03-09", "end": "2027-03-10", "yearly": False},
        ],
        "before": 123,  # non-string falls back to default
        "during": None,
        "after": ["bad"],
    })
    assert format_dates(mixed, _at(2027, 3, 8, 0, 0, 0)) == "Good\nباقي يوم\nمدتها : يومان"
    assert format_dates(mixed, _at(2027, 3, 9, 12, 0, 0)) == "Good\nالموعد جارٍ الآن، اليوم 1 من 2\nبقي : يوم و12 ساعة"
    assert format_dates(mixed, _at(2027, 3, 15, 0, 0, 0)) == DEFAULT_AFTER


def test_api_accepts_valid_dates_and_refuses_every_invalid_case():
    app.dependency_overrides[require_auth] = lambda: "admin"
    client = TestClient(app)
    try:
        def post(response_text):
            return client.post("/api/commands", json={
                "triggers": "holiday",
                "match_type": "exact",
                "response_type": "countdown",
                "response_text": response_text,
            })

        # Refusals (400)
        assert post('{"mode": "dates"}').status_code == 400
        assert post(_saved([{"title": "A", "start": "2027-03-10", "end": "2027-03-10", "time": "25:00"}])).status_code == 400
        assert post(_saved([{"title": "A", "start": "2027-03-10", "end": "2027-03-10", "time": "1٢:30"}])).status_code == 400
        assert post(_saved([])).status_code == 400
        assert post(_saved(["bad"])).status_code == 400
        assert post(_saved([{"title": "A", "start": "", "end": "2027-03-10"}])).status_code == 400
        assert post(_saved([{"title": "A", "start": "2027-03-10", "end": "bad"}])).status_code == 400
        assert post(_saved([{"title": "A", "start": "2027-02-29", "end": "2027-03-01"}])).status_code == 400
        assert post(_saved([{"title": "A", "start": "2027-03-12", "end": "2027-03-10"}])).status_code == 400
        too_many = [{"title": f"H{i}", "start": "2027-03-09", "end": "2027-03-09"} for i in range(MAX_PERIODS + 1)]
        assert post(_saved(too_many)).status_code == 400

        # Valid: up to MAX_PERIODS periods
        valid_max = [{"title": f"H{i}", "start": "2027-03-09", "end": "2027-03-09"} for i in range(MAX_PERIODS)]
        ok = post(_saved(valid_max))
        assert ok.status_code == 200
        cmd_id = ok.json()["id"]

        # PUT also refuses invalid periods
        bad_put = client.put(f"/api/commands/{cmd_id}", json={
            "response_text": _saved([{"title": "Bad", "start": "2027-04-10", "end": "2027-04-05"}]),
        })
        assert bad_put.status_code == 400

        # PUT with valid data succeeds
        good_put = client.put(f"/api/commands/{cmd_id}", json={
            "response_text": _saved([{"title": "Eid", "start": "2027-03-09", "end": "2027-03-13", "yearly": True}]),
        })
        assert good_put.status_code == 200
        assert client.delete(f"/api/commands/{cmd_id}").status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_commands_saved_as_holidays_become_countdowns():
    with db_session() as conn:
        sql = "INSERT INTO commands (triggers, match_type, response_type) VALUES ('old', 'exact', 'holidays')"
        new = conn.execute(sql).lastrowid
    init_db()
    with db_session() as conn:
        assert conn.execute("SELECT response_type FROM commands WHERE id = ?", (new,)).fetchone()[0] == "countdown"
        conn.execute("DELETE FROM commands WHERE id = ?", (new,))


def test_how_long_the_zone_is_in_words():
    def line(end):
        data = _saved([{"title": "Eid", "start": "2027-03-09", "time": "00:01", "end": end}])
        return format_dates(data, _at(2027, 3, 1)).splitlines()[-1]

    assert line("2027-03-09") == "مدتها : يوم"
    assert line("2027-03-10") == "مدتها : يومان"
    assert line("2027-03-24") == "مدتها : 16 يوم"


def test_old_usual_texts_get_the_new_lines_and_own_texts_stay():
    zone = [{"title": "Eid", "start": "2027-03-09", "end": "2027-03-11"}]
    lines_taken_out = {"version": 2, "before": OLD_TEXTS["before"], "during": OLD_TEXTS["during"]}  # on the page of today
    saved_and_kept = {
        "old": (_saved(zone, **OLD_TEXTS), {"periods": zone}),
        "own": (_saved(zone, **{**OLD_TEXTS, "before": "My own {days}"}), {"periods": zone, "before": "My own {days}"}),
        "own last text": (_saved(zone, **{**OLD_TEXTS, "after": "Over"}), {"periods": zone, "after": "Over"}),
        "lines taken out": (_saved(zone, **lines_taken_out), {"periods": zone, **lines_taken_out}),
        "one moment": ('{"mode": "daily"}', {"mode": "daily"}),
    }
    app.dependency_overrides[require_auth] = lambda: "admin"
    client, ids = TestClient(app), []
    try:
        for name, (saved, kept) in saved_and_kept.items():
            # When the bot starts
            with db_session() as conn:
                sql = "INSERT INTO commands (triggers, match_type, response_type, response_text) VALUES (?, 'exact', 'countdown', ?)"
                ids.append(conn.execute(sql, (name, saved)).lastrowid)
            init_db()
            assert json.loads(client.get(f"/api/commands/{ids[-1]}").json()["response_text"]) == kept, name

            # When a page that is open since before the update saves the command again, or makes a new one
            assert client.put(f"/api/commands/{ids[-1]}", json={"triggers": "more", "response_text": saved}).status_code == 200
            assert json.loads(client.get(f"/api/commands/{ids[-1]}").json()["response_text"]) == kept, name
            new = {"triggers": name, "match_type": "exact", "response_type": "countdown", "response_text": saved}
            ids.append(client.post("/api/commands", json=new).json()["id"])
            assert json.loads(client.get(f"/api/commands/{ids[-1]}").json()["response_text"]) == kept, name

        assert forget_old_texts("{broken") == "{broken"
    finally:
        app.dependency_overrides.clear()
        with db_session() as conn:
            conn.executemany("DELETE FROM commands WHERE id = ?", [(i,) for i in ids])


def test_the_dashboard_shows_the_same_usual_texts():
    script = Path(countdown_dates.__file__).parents[2] / "dashboard/web/js/helpers.js"
    shown = dict(re.findall(r"^  (before|during|after): '(.*)',$", script.read_text(encoding="utf-8"), re.M))
    known = {"before": DEFAULT_BEFORE, "during": DEFAULT_DURING, "after": DEFAULT_AFTER}
    assert {name: text.replace("\\n", "\n") for name, text in shown.items()} == known
