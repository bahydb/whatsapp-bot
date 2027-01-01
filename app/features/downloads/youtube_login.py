"""
Keeps the YouTube login alive. This runs every 12 hours and from the dashboard button "Check now".

It asks YouTube about a test video with the saved cookies, and keeps the ones that YouTube renews.
Always directly, never through the proxy, and never with the browser on the server: YouTube ends a login
that is used from two places.
"""

import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional

from app.core.config import BGUTIL_POT_URL
from app.core.locks import COOKIE_OPS_LOCK_PATH, CrossProcessFileLock
from app.database import get_setting, set_setting
from app.features.downloads import browser_cookies, youtube_browser, ytdlp
from app.features.downloads.youtube_cookies import (
    has_authenticated_youtube_cookies,
    is_valid_youtube_cookie,
    read_youtube_cookies,
    save_without_lock,
    save_youtube_cookies,
)
from app.features.downloads.youtube_health import is_login_error, is_outdated_error, record_failure, record_success
from app.features.downloads.ytdlp_update import update_without_lock

logger = logging.getLogger("downloads")

TEST_VIDEO = "https://www.youtube.com/shorts/zbCPNqu6nXI"
HOUR = 3600
REFRESH_EVERY = 12 * HOUR
AFTER_A_FAILURE = 3 * HOUR
OTHER_TIMES = {"live_login_active": HOUR // 4, "missing": REFRESH_EVERY}  # the owner is logging in; nothing to refresh
POT_SERVER = {"youtubepot-bgutilhttp": {"base_url": [BGUTIL_POT_URL]}}  # proves that a real player is asking


class LoginEndedError(Exception):
    """YouTube itself took the login away, so trying again later cannot help."""


def _check(cookies: str) -> str:
    """Asks YouTube about the test video. Returns the cookies afterwards: YouTube often renews them."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "cookies.txt")
        Path(path).write_text(cookies, encoding="utf-8")
        options = {
            "cookiefile": path, "skip_download": True, "quiet": True, "no_warnings": True, "socket_timeout": 20,
            "remote_components": ["ejs:github"], "extractor_args": POT_SERVER,
        }
        def is_over() -> bool:
            left = Path(path).read_text(encoding="utf-8")
            return has_authenticated_youtube_cookies(cookies) and not has_authenticated_youtube_cookies(left)

        try:
            with ytdlp.open_ytdlp(options) as program:
                program.extract_info(TEST_VIDEO, download=False)
        except Exception as e:
            if is_login_error(str(e)) and is_over():
                raise LoginEndedError(str(e)) from e
            raise
        if is_over():  # the test video also works for guests
            raise LoginEndedError("YouTube has signed the bot out")
        return Path(path).read_text(encoding="utf-8").strip()


def _check_again() -> bool:
    cookies = read_youtube_cookies()
    if not has_authenticated_youtube_cookies(cookies):
        return False
    renewed = _check(cookies)
    if has_authenticated_youtube_cookies(renewed):
        save_without_lock(renewed)
    return True


def _answer(success: bool, status: str, message: str, **more: Any) -> Dict[str, Any]:
    return {"success": success, "status": status, "message": message, **more}


def refresh_youtube_cookies() -> Dict[str, Any]:
    """Renews and checks the login. Only one worker at a time does this."""
    ytdlp.add_deno_to_path()
    with CrossProcessFileLock(COOKIE_OPS_LOCK_PATH):
        youtube_browser.reap_expired_live_session()
        if youtube_browser.is_live_login_active():
            message = "Live browser sign-in in progress; skipping background refresh."
            return _answer(True, "live_login_active", message, authenticated=False)

        cookies = read_youtube_cookies()
        if not cookies:
            set_setting("youtube_cookie_status", "missing")
            return _answer(False, "missing", "No valid YouTube cookies configured to refresh")
        logged_in = has_authenticated_youtube_cookies(cookies)
        try:
            renewed = _check(cookies)
        except Exception as e:
            return _handle_failure(str(e), logged_in, is_over=isinstance(e, LoginEndedError))

        if not is_valid_youtube_cookie(renewed):
            return _answer(False, "invalid", "Refreshed cookie file was invalid or empty")
        still_logged_in = has_authenticated_youtube_cookies(renewed)
        if still_logged_in or not logged_in:
            save_without_lock(renewed)
        logged_in = logged_in or still_logged_in
        status = record_success("authenticated" if logged_in else "guest_only")
        logger.info("The YouTube login works: %s", status)
        message = (
            "Authenticated YouTube session verified and refreshed!" if logged_in
            else "Guest YouTube cookies refreshed (not signed into an account)."
        )
        return _answer(True, status, message, authenticated=logged_in, cookie_length=len(renewed))


def refresh_when_due() -> Optional[Dict[str, Any]]:
    """
    Refreshes the login when its time has come. Returns None when it is too early.
    The time is saved, so a restart of the bot does not ask Google more often than needed.
    """
    now, due = time.time(), float(get_setting("youtube_next_refresh_ts", "") or 0)
    if now < due <= now + REFRESH_EVERY:
        return None
    set_setting("youtube_next_refresh_ts", str(int(now + AFTER_A_FAILURE)))  # in case this time ends with an error
    result = refresh_youtube_cookies()
    pause = OTHER_TIMES.get(result["status"], REFRESH_EVERY if result["success"] else AFTER_A_FAILURE)
    set_setting("youtube_next_refresh_ts", str(int(now + pause)))
    return result


def _handle_failure(error: str, logged_in: bool, is_over: bool = False) -> Dict[str, Any]:
    logger.warning("The YouTube login could not be checked: %s", error)
    if is_outdated_error(error):
        logger.info("Result of the yt-dlp update: %s", update_without_lock(error))
        problem = "extractor_error"
    elif is_over or is_login_error(error) or not logged_in:
        problem = "expired"
    else:
        problem = "extractor_error"

    result = record_failure(error, problem, try_again=_check_again, is_sure=is_over)
    if result["recovered"]:
        message = "YouTube session recovered on fresh verification retry!"
        return _answer(True, "recovered", message, authenticated=True)
    return _answer(
        False, result["status"], f"YouTube check failed ({result['status']}): {error}",
        authenticated=logged_in and not (problem == "expired"), consecutive_failures=result["consecutive_failures"],
    )


def finish_live_login() -> Dict[str, Any]:
    """The owner logged in on the dashboard: closes that browser, saves its cookies and checks them."""
    youtube_browser.stop_live_login()
    export = browser_cookies.refresh_and_export_cookies_from_profile(wait_seconds=0)
    if export.get("success") and not export.get("authenticated"):  # logged in to Google, but not yet to YouTube
        export = browser_cookies.refresh_and_export_cookies_from_profile(wait_seconds=7.0)
    if not export.get("success"):
        message = f"Failed to export cookies from profile: {export.get('reason')}"
        return _answer(False, get_setting("youtube_cookie_status", "missing"), message, authenticated=False)

    logged_in, count = bool(export.get("authenticated")), export.get("cookie_count", 0)
    save_youtube_cookies(export.get("cookies"), force=logged_in)
    if logged_in:
        try:
            youtube_browser.forget_login()
        except Exception as e:  # an older browser container does not know this yet
            logger.warning("The browser could not forget the login: %s", e)
    check = refresh_youtube_cookies()
    return _answer(
        bool(check.get("success") or logged_in), get_setting("youtube_cookie_status", "missing"),
        f"Exported {count} cookies ({'signed in' if logged_in else 'not signed into an account yet'}).",
        authenticated=logged_in, cookie_count=count, verify=check,
    )
