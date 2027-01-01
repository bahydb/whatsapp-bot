"""Computes the next time a scheduled message should be sent, in the bot's time zone."""

import calendar
import re
from datetime import date, datetime, timedelta
from typing import Any, Mapping, Optional, Tuple

from app.core.config import TIMEZONE

REPEATS = ("once", "daily", "weekly", "monthly", "yearly")
TIME_PATTERN = re.compile(r"^(\d{1,2}):(\d{2})$")
DATE_PATTERN = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def local_now(moment: Optional[datetime] = None) -> datetime:
    """Returns `moment` in TIMEZONE, or the current time if omitted."""
    if moment is None:
        return datetime.now(TIMEZONE)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=TIMEZONE)
    return moment.astimezone(TIMEZONE)


def parse_time(text: str) -> Tuple[int, int]:
    """Reads 'HH:MM' into (hour, minute). Raises ValueError on bad input."""
    match = TIME_PATTERN.fullmatch(str(text or "").strip())
    if not match:
        raise ValueError("Time must be in HH:MM format")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Time must be between 00:00 and 23:59")
    return hour, minute


def format_time(text: str) -> str:
    """Normalizes '9:05' or '09:05' to '09:05'."""
    hour, minute = parse_time(text)
    return f"{hour:02d}:{minute:02d}"


def parse_date(text: str) -> Tuple[int, int, int]:
    """Reads a real calendar date 'YYYY-MM-DD' into (year, month, day)."""
    match = DATE_PATTERN.fullmatch(str(text or "").strip())
    if not match:
        raise ValueError("Date must be in YYYY-MM-DD format")
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    date(year, month, day)  # checks real calendar dates, including leap years
    return year, month, day


def _at(day: date, hour: int, minute: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TIMEZONE)


def next_time(row: Mapping[str, Any], now: Optional[datetime] = None) -> Optional[datetime]:
    """
    Returns the next aware datetime strictly after `now`, or None for a one-time message in the past.
    Short months clamp day 31 to their last day; 29 February becomes 28 February in non-leap years.
    """
    current = local_now(now)
    repeat = str(row.get("repeat") or "").strip().lower()
    hour, minute = parse_time(str(row.get("time") or ""))

    if repeat == "once":
        year, month, day = parse_date(str(row.get("date") or ""))
        candidate = datetime(year, month, day, hour, minute, tzinfo=TIMEZONE)
        return candidate if candidate > current else None

    if repeat == "daily":
        today = current.date()
        candidate = _at(today, hour, minute)
        return candidate if candidate > current else _at(today + timedelta(days=1), hour, minute)

    if repeat == "weekly":
        raw_weekday = row.get("weekday")
        if raw_weekday is None or isinstance(raw_weekday, bool):
            raise ValueError("Weekday is required")
        weekday = int(raw_weekday)
        if not 0 <= weekday <= 6:
            raise ValueError("Weekday must be between 0 (Monday) and 6 (Sunday)")
        day = current.date() + timedelta(days=(weekday - current.weekday()) % 7)
        candidate = _at(day, hour, minute)
        return candidate if candidate > current else _at(day + timedelta(days=7), hour, minute)

    if repeat == "monthly":
        raw_day = row.get("day_of_month")
        if raw_day is None or isinstance(raw_day, bool):
            raise ValueError("Day of month is required")
        wanted = int(raw_day)
        if not 1 <= wanted <= 31:
            raise ValueError("Day of month must be between 1 and 31")
        year, month = current.year, current.month
        while True:
            day = min(wanted, calendar.monthrange(year, month)[1])
            candidate = datetime(year, month, day, hour, minute, tzinfo=TIMEZONE)
            if candidate > current:
                return candidate
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)

    if repeat == "yearly":
        _, month, wanted = parse_date(str(row.get("date") or ""))
        year = current.year
        while True:
            day = min(wanted, calendar.monthrange(year, month)[1])
            candidate = datetime(year, month, day, hour, minute, tzinfo=TIMEZONE)
            if candidate > current:
                return candidate
            year += 1

    raise ValueError(f"Invalid repeat: {repeat}")


def next_timestamp(row: Mapping[str, Any], now: Optional[datetime] = None) -> Optional[int]:
    """Returns next_time as unix seconds, or None."""
    moment = next_time(row, now)
    return int(moment.timestamp()) if moment is not None else None
