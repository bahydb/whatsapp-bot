"""
The answer type "countdown": how long until a date?

The dashboard saves one of these:
    {"mode": "specific", "target_datetime": "2026-12-31T20:00", "title": "...", "yearly": false,
     "before": "...", "after": "..."}
    {"mode": "daily", "time": "08:00", "title": "..."}
    {"mode": "monthly", "day_of_month": 27, "time": "00:00", "title": "..."}
    {"mode": "weekly", "day_of_week": "friday", "time": "12:00", "title": "..."}
    {"mode": "dates", "periods": [...], ...}   day zones, like holidays, see countdown_dates.py
"specific" is for one time, or for every year with "yearly". Its texts "before" and "after" are only there if the owner changed them.
Older commands can have "2026-12-31 20:00 | title", or their text in "template". They still work.
"""

import calendar
import re
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

from app.core.config import TIMEZONE
from app.core.text import read_json_object
from app.features.custom_commands.countdown_dates import as_bool, format_dates, pick_template
from app.features.custom_commands.counting import fill, time_parts

FRIDAY = 4
WEEKDAYS = {name: number for number, names in enumerate((
    ("0", "mon", "monday", "الاثنين", "الإثنين"),
    ("1", "tue", "tuesday", "الثلاثاء"),
    ("2", "wed", "wednesday", "الأربعاء", "الاربعاء"),
    ("3", "thu", "thursday", "الخميس"),
    ("4", "fri", "friday", "الجمعة"),
    ("5", "sat", "saturday", "السبت"),
    ("6", "sun", "sunday", "الأحد", "الاحد"),
)) for name in names}
DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y %H:%M")


def _local(moment: Optional[datetime]) -> datetime:
    if moment is None:
        return datetime.now(TIMEZONE)
    return moment if moment.tzinfo else moment.replace(tzinfo=TIMEZONE)


def _clock(text: str) -> Tuple[int, int, int]:
    """Reads "20:30" or "20:30:15"."""
    numbers = [int(n) for n in re.findall(r"\d+", text or "")[:3]] + [0, 0, 0]
    return numbers[0], numbers[1], numbers[2]


def get_next_monthly_date(day_of_month: int, time_str: str = "00:00", now: Optional[datetime] = None) -> datetime:
    """Returns the next time this day comes. Day 31 means the last day in a short month."""
    now = _local(now)
    year, month = now.year, now.month
    while True:
        day = max(1, min(int(day_of_month), calendar.monthrange(year, month)[1]))
        date = datetime(year, month, day, *_clock(time_str), tzinfo=TIMEZONE)
        if date > now:
            return date
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def get_next_weekly_date(weekday: Any, time_str: str = "00:00", now: Optional[datetime] = None) -> datetime:
    """Returns the next time this weekday comes. Monday is 0; names work in Arabic and English."""
    now = _local(now)
    wanted = weekday % 7 if isinstance(weekday, int) else WEEKDAYS.get(str(weekday).strip().lower(), FRIDAY)
    date = datetime(now.year, now.month, now.day, *_clock(time_str), tzinfo=TIMEZONE)
    date += timedelta(days=(wanted - now.weekday()) % 7)
    return date if date > now else date + timedelta(days=7)


def get_next_daily_date(time_str: str = "00:00", now: Optional[datetime] = None) -> datetime:
    """Returns the next time the clock shows this time."""
    now = _local(now)
    date = datetime(now.year, now.month, now.day, *_clock(time_str), tzinfo=TIMEZONE)
    return date if date > now else date + timedelta(days=1)


def get_next_yearly_date(first: datetime, now: Optional[datetime] = None) -> datetime:
    """Returns `first`, or the same day of a later year once it is over. 29 February becomes 28 February in a normal year."""
    now, date = _local(now), first
    year = max(first.year, now.year - 1)
    while date <= now:
        year += 1
        date = first.replace(year=year, day=min(first.day, calendar.monthrange(year, first.month)[1]))
    return date


def _read_date(text: str) -> datetime:
    for read in (datetime.fromisoformat, *(lambda t, f=f: datetime.strptime(t, f) for f in DATE_FORMATS)):
        try:
            return _local(read(text.strip().replace("Z", "+00:00")))
        except ValueError:
            continue
    raise ValueError(f"not a date: {text}")


def _target(config: Dict[str, Any]) -> datetime:
    mode, time = str(config.get("mode") or "").lower().strip(), config.get("time") or "00:00"
    if mode == "monthly":
        day = str(config.get("day_of_month") or config.get("day") or 1)
        return get_next_monthly_date(int(day) if day.isdigit() else 1, time)
    if mode == "weekly":
        return get_next_weekly_date(config.get("day_of_week", config.get("weekday", "friday")), time)
    if mode == "daily":
        return get_next_daily_date(time)
    date = _read_date(str(config.get("target_datetime") or config.get("date") or ""))
    return get_next_yearly_date(date) if as_bool(config.get("yearly")) else date


def is_about_dates(config: Optional[Dict[str, Any]]) -> bool:
    """Is it a countdown to day zones, like holidays, and not to a single moment?"""
    return bool(config) and (config.get("mode") == "dates" or "periods" in config)


def format_countdown(saved: str) -> str:
    """Returns the title and the time that is left: "27 يوم و13 ساعة و4 دقائق و57 ثانية"."""
    if not saved:
        return "⚠️ التاريخ المستهدف للعد التنازلي غير محدد."
    config = read_json_object(saved)
    if not config:
        date, _, title = saved.partition("|")
        config = {"date": date, "title": title}
    if is_about_dates(config):
        return format_dates(saved)
    title = str(config.get("title") or "").strip()
    try:
        left = int((_target(config) - datetime.now(TIMEZONE)).total_seconds())
    except (ValueError, TypeError):
        return "⚠️ التاريخ المستهدف للعد التنازلي غير صالح."
    if left <= 0:
        event = "'{title}' " if title else ""
        after = pick_template(config, "after", f"🎉 حان موعد {event}أو انتهى وقت العد التنازلي!")
        return fill(after, {"title": title}).strip()

    parts = time_parts(left)
    usual = str(config.get("template") or "")
    if not any(f"{{{name}}}" in usual for name in parts):  # empty, or without the time that is left
        usual = "{title}\n{days} يوم و{hours} ساعة و{minutes} دقيقة و{seconds} ثانية"
    return fill(pick_template(config, "before", usual), {**parts, "title": title}).strip()
