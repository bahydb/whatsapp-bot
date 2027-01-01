"""Saves the login of the YouTube account: the cookies that a browser would keep."""

import logging
import os
import tempfile
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.core.config import COOKIES_FILE
from app.core.locks import COOKIE_OPS_LOCK_PATH, CrossProcessFileLock
from app.database import get_setting, set_setting, set_settings

logger = logging.getLogger("downloads")

TEST_VALUES = ("fake_psid", "aie9_fake", "dummy_token")


def now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_valid_youtube_cookie(cookies: Optional[str]) -> bool:
    text = (cookies or "").strip().lower()
    return len(text) >= 20 and not any(value in text for value in TEST_VALUES)


def has_authenticated_youtube_cookies(cookies: Optional[str]) -> bool:
    """
    Do these cookies belong to somebody who is logged in to YouTube?
    Only LOGIN_INFO tells: YouTube takes it away when the login has ended, and the other cookies stay. yt-dlp
    looks at it, too, and asks like a stranger without it.
    """
    if not is_valid_youtube_cookie(cookies):
        return False
    texts = [line.strip().removeprefix("#HttpOnly_") for line in cookies.splitlines()]  # a mark, not a comment
    lines = [text.split("\t") for text in texts if text and not text.startswith("#")]
    rows = [line for line in lines if len(line) >= 7]  # address, ..., name, value
    if rows:
        return any("youtube.com" in row[0].lower() and row[5].strip() == "LOGIN_INFO" and row[6].strip() for row in rows)
    return any(form in cookies for form in ("\tLOGIN_INFO\t", " LOGIN_INFO=", "\tLOGIN_INFO "))


def write_safely(path: Path, text: str) -> None:
    """Writes a file in one step, so that nobody ever reads a half-written one."""
    file = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".new_", delete=False) as file:
            file.write(text)
        os.replace(file.name, path)
    except OSError as e:
        logger.warning("Could not write %s: %s", path.name, e)
        if file:
            with suppress(OSError):
                os.unlink(file.name)  # it holds a login


def save_without_lock(cookies: Optional[str], force: bool = False) -> bool:
    """Like save_youtube_cookies, for callers that already hold the lock."""
    cookies = (cookies or "").strip()
    if not is_valid_youtube_cookie(cookies):
        return False
    logged_in = has_authenticated_youtube_cookies(cookies)
    if not logged_in and not force and has_authenticated_youtube_cookies(get_setting("youtube_cookies", "")):
        logger.warning("Kept the old YouTube cookies, because the new ones are not logged in")
        return False

    values = {
        "youtube_cookies": cookies,
        "youtube_last_export_at": now_text(),
        "youtube_cookie_status": "authenticated" if logged_in else "guest_only",
    }
    if logged_in:
        values.update(youtube_expiry_notified="0", youtube_consecutive_failures="0", youtube_first_failure_ts="")
    set_settings(values)
    write_safely(COOKIES_FILE, cookies)
    return True


def save_youtube_cookies(cookies: Optional[str], force: bool = False) -> bool:
    """Saves new cookies. Cookies of a login are never replaced by ones without it, except with force=True."""
    with CrossProcessFileLock(COOKIE_OPS_LOCK_PATH):
        return save_without_lock(cookies, force)


def read_youtube_cookies() -> str:
    """Returns the newest cookies from the database, else those in cookies.txt, else ""."""
    saved = (get_setting("youtube_cookies", "") or "").strip()
    if is_valid_youtube_cookie(saved):
        return saved
    if saved:
        logger.warning("Removed YouTube cookies that cannot work")
        set_setting("youtube_cookies", "")
    try:
        text = COOKIES_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    return text if is_valid_youtube_cookie(text) else ""


def clear_youtube_cookies() -> None:
    set_settings({
        "youtube_cookies": "", "youtube_cookie_status": "missing", "youtube_consecutive_failures": "0",
        "youtube_first_failure_ts": "", "youtube_expiry_notified": "0",
    })
    COOKIES_FILE.unlink(missing_ok=True)
