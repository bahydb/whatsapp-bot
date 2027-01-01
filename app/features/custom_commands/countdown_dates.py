"""
A countdown to day zones, like holidays: how long until the next ones, or which day of them it is today.

Saved in response_text as JSON ("time" is when the first day starts, and may be missing):
    {"mode": "dates", "before": "...", "during": "...", "after": "...",
     "periods": [{"title": "Eid", "start": "2027-03-09", "time": "18:00", "end": "2027-03-13", "yearly": false}]}
"before", "during" and "after" are only there if the owner changed them. The dashboard adds "version": 2, see forget_old_texts.
"""

import calendar
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as clock
from typing import Any, Dict, List, Optional

from app.core.config import TIMEZONE
from app.core.text import read_json_object
from app.features.custom_commands.answers import pick_random_response
from app.features.custom_commands.counting import fill, time_parts

MAX_PERIODS = 100
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLOCK = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")

DEFAULT_BEFORE = "{title}\nباقي {days} يوم و{hours} ساعة و{minutes} دقيقة و{seconds} ثانية\nمدتها : {total} يوم"
DEFAULT_DURING = (
    "{title}\nالموعد جارٍ الآن، اليوم {day} من {total}"
    "\nبقي : {days} يوم و{hours} ساعة و{minutes} دقيقة و{seconds} ثانية"
)
DEFAULT_AFTER = "لا توجد مواعيد قادمة حالياً."
OLD_TEXTS = {  # until January 2027
    "before": "{title}\nباقي {days} يوم و{hours} ساعة و{minutes} دقيقة و{seconds} ثانية",
    "during": "{title}\nالموعد جارٍ الآن، اليوم {day} من {total}",
    "after": DEFAULT_AFTER,
}
WARNING_MISSING = "⚠️ لم يتم تحديد أي موعد للعد التنازلي."
WARNING_INVALID = "⚠️ مواعيد العد التنازلي غير صالحة."


@dataclass(frozen=True)
class _Period:
    title: str
    start: date
    time: clock
    end: date
    yearly: bool


@dataclass(frozen=True)
class _Window:
    title: str
    start: date
    end: date
    start_dt: datetime
    end_dt: datetime


def _local(moment: Optional[datetime]) -> datetime:
    if moment is None:
        return datetime.now(TIMEZONE)
    return moment.astimezone(TIMEZONE) if moment.tzinfo else moment.replace(tzinfo=TIMEZONE)


def _parse_date(value: Any) -> Optional[date]:
    """Reads YYYY-MM-DD as a calendar date. Anything else returns None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not ISO_DATE.fullmatch(text):
        return None
    try:
        day = date.fromisoformat(text)
    except ValueError:
        return None
    return day if day.year < date.max.year else None  # there is no day after the last one Python knows


def _parse_clock(value: Any) -> Optional[clock]:
    """Reads HH:MM. Without a time, the first day starts at midnight. Anything else returns None."""
    if value is None or value == "":
        return clock()
    return clock.fromisoformat(value) if isinstance(value, str) and CLOCK.fullmatch(value) else None


def as_bool(value: Any) -> bool:
    """Reads a switch that is saved as true, 1 or "yes"."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return False


def _read_period(item: Any) -> Optional[_Period]:
    if not isinstance(item, dict):
        return None
    start = _parse_date(item.get("start"))
    time = _parse_clock(item.get("time"))
    end = _parse_date(item.get("end"))
    if not start or time is None or not end or end < start:
        return None
    return _Period(str(item.get("title") or "").strip(), start, time, end, as_bool(item.get("yearly")))


def _safe_date(year: int, month: int, day: int) -> date:
    """29 February becomes 28 February in a normal year."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _make_window(period: _Period, start: date, end: date) -> _Window:
    after_end = end + timedelta(days=1)
    return _Window(
        title=period.title,
        start=start,
        end=end,
        start_dt=datetime.combine(start, period.time, tzinfo=TIMEZONE),
        end_dt=datetime(after_end.year, after_end.month, after_end.day, tzinfo=TIMEZONE),
    )


def _windows_of(period: _Period, year: int) -> List[_Window]:
    if not period.yearly:
        return [_make_window(period, period.start, period.end)]
    crosses_year = (period.end.month, period.end.day) < (period.start.month, period.start.day)
    span = 1 if crosses_year else 0
    return [
        _make_window(
            period,
            _safe_date(y, period.start.month, period.start.day),
            _safe_date(y + span, period.end.month, period.end.day),
        )
        for y in (year - 1, year, year + 1)
    ]


def pick_template(config: Dict[str, Any], key: str, default: str) -> str:
    """Returns the owner's own text, or the usual one if there is none."""
    raw = config.get(key)
    text = raw.strip() if isinstance(raw, str) and raw.strip() else default
    return pick_random_response(text)


def forget_old_texts(saved: str) -> str:
    """
    Takes the old usual texts out of a saved countdown, so that it gets the new ones.

    The dashboard saved them with every command until January 2027, and a page that is still open since then does it
    today. The page of today marks what it saves with "version": 2. So an owner who takes the new lines out again keeps
    the texts without them.
    """
    config = read_json_object(saved)
    if not config or "periods" not in config or "version" in config:
        return saved
    kept = {name: value for name, value in config.items() if name not in OLD_TEXTS or value != OLD_TEXTS[name]}
    return saved if kept == config else json.dumps(kept, ensure_ascii=False)


def validate_dates(saved: str) -> Optional[str]:
    """Checks the saved dates for the API. Returns an error message, or None if valid."""
    config = read_json_object(saved)
    periods = config.get("periods") if config else None
    if not isinstance(periods, list) or not periods:
        return "A countdown needs at least one date"
    if len(periods) > MAX_PERIODS:
        return f"Too many dates in the countdown (maximum is {MAX_PERIODS})"
    for index, item in enumerate(periods, 1):
        if not isinstance(item, dict):
            return f"Date {index} of the countdown is invalid"
        start = _parse_date(item.get("start"))
        end = _parse_date(item.get("end"))
        if not start or not end:
            return f"Date {index} of the countdown needs a valid first and last day (YYYY-MM-DD)"
        if _parse_clock(item.get("time")) is None:
            return f"Date {index} of the countdown needs a valid time (HH:MM)"
        if end < start:
            return f"Date {index} of the countdown ends before it starts"
    return None


def format_dates(saved: str, now: Optional[datetime] = None) -> str:
    """Returns the answer of a countdown to dates at `now` (defaults to the current time in TIMEZONE)."""
    if not saved or not isinstance(saved, str):
        return WARNING_MISSING
    config = read_json_object(saved)
    raw_periods = config.get("periods") if config else None
    if not isinstance(raw_periods, list):
        return WARNING_INVALID
    if not raw_periods:
        return WARNING_MISSING

    periods = [p for p in (_read_period(item) for item in raw_periods) if p is not None]
    if not periods:
        return WARNING_INVALID

    current = _local(now)
    windows = [w for period in periods for w in _windows_of(period, current.year)]

    active = [w for w in windows if w.start_dt <= current < w.end_dt]
    if active:
        chosen = max(active, key=lambda w: w.start_dt)
        values = {
            "title": chosen.title,
            "start": chosen.start.isoformat(),
            "end": chosen.end.isoformat(),
            "total": (chosen.end - chosen.start).days + 1,
            "day": (current.date() - chosen.start).days + 1,
            **time_parts(int((chosen.end_dt - current).total_seconds())),
        }
        return fill(pick_template(config, "during", DEFAULT_DURING), values).strip()

    upcoming = [w for w in windows if w.start_dt > current]
    if upcoming:
        chosen = min(upcoming, key=lambda w: w.start_dt)
        values = {
            "title": chosen.title,
            "start": chosen.start.isoformat(),
            "end": chosen.end.isoformat(),
            "total": (chosen.end - chosen.start).days + 1,
            **time_parts(int((chosen.start_dt - current).total_seconds())),
        }
        return fill(pick_template(config, "before", DEFAULT_BEFORE), values).strip()

    last = max(windows, key=lambda w: w.end_dt)
    return fill(pick_template(config, "after", DEFAULT_AFTER), {"title": last.title}).strip()
