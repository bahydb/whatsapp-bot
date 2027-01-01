"""Counts how often YouTube fails, and tells the owner once when it stays broken for hours."""

import logging
import time
from typing import Any, Callable, Dict, Optional

from app import whatsapp
from app.database import get_setting, set_setting, set_settings
from app.features.downloads.common import get_residential_proxy_url
from app.features.downloads.youtube_cookies import now_text

logger = logging.getLogger("downloads")

FAILURES_BEFORE_ALERT = 3
SECONDS_BEFORE_ALERT = 6 * 3600

LOGIN_ERRORS = ("sign in to confirm", "cookies are no longer valid", "login_required")
OUTDATED_ERRORS = (
    "requested format is not available", "unable to extract", "signature extraction failed", "addondisposecallback",
    "nsig extraction failed", "n challenge solving failed", "only images are available", "ejs", "sabr",
)

LOGIN_ALERT = (
    "⚠️ *YouTube login ended*\n\n"
    "YouTube has ended the login of the bot, so many videos cannot be downloaded any more.\n"
    "To log in again, open the dashboard: *Features > Video downloads > YouTube login*.\n\n"
    "⚠️ *انتهى تسجيل الدخول إلى يوتيوب*\n\n"
    "أنهى يوتيوب تسجيل دخول البوت، ولذلك لا يمكن تحميل كثير من المقاطع.\n"
    "لتسجيل الدخول من جديد افتح لوحة التحكم: *الميزات ← تحميل المقاطع ← تسجيل الدخول إلى يوتيوب*."
)
OUTDATED_ALERT = (
    "⚠️ *YouTube downloads do not work*\n\n"
    "The download program does not understand YouTube any more, although it has updated itself.\n"
    "Open the dashboard: *Features > Video downloads > YouTube login*. "
    "Press \"Update the program\", then \"Check now\".\n"
    "Reason: `{reason}`\n\n"
    "⚠️ *تحميل مقاطع يوتيوب لا يعمل*\n\n"
    "لم يعد برنامج التحميل يفهم يوتيوب رغم أنه حدّث نفسه.\n"
    "افتح لوحة التحكم: *الميزات ← تحميل المقاطع ← تسجيل الدخول إلى يوتيوب*، "
    "واضغط «تحديث البرنامج» ثم «فحص الآن»."
)


def is_login_error(error: Optional[str]) -> bool:
    """YouTube wants us to log in again."""
    return any(words in (error or "").lower() for words in LOGIN_ERRORS)


def is_outdated_error(error: Optional[str]) -> bool:
    """yt-dlp does not understand YouTube any more: it needs an update."""
    return any(words in (error or "").lower() for words in OUTDATED_ERRORS)


def failure_count() -> int:
    return int(get_setting("youtube_consecutive_failures", "0") or 0)


def record_success(status: str = "authenticated") -> str:
    """Starts counting from zero again. Returns the status that the dashboard shows."""
    if status == "authenticated" and failure_count():
        status = "recovered"
    set_settings({
        "youtube_consecutive_failures": "0", "youtube_first_failure_ts": "", "youtube_expiry_notified": "0",
        "youtube_last_error": "", "youtube_last_refresh_at": now_text(), "youtube_cookie_status": status,
    })
    return status


def tell_owner(status: str, reason: str) -> None:
    """Sends the owner one message. The next one can only come after YouTube worked again."""
    if get_setting("youtube_expiry_notified", "0") == "1":
        return
    set_setting("youtube_expiry_notified", "1")
    text = LOGIN_ALERT if status == "expired" else OUTDATED_ALERT.format(reason=(reason or "").strip()[:180])
    if not whatsapp.tell_owner(text):
        set_setting("youtube_expiry_notified", "0")  # the next failure tries again


def record_failure(
    reason: str, status: str, try_again: Optional[Callable[[], bool]] = None, is_sure: bool = False
) -> Dict[str, Any]:
    """
    Counts a failure. `status` is "expired" (log in again) or "extractor_error" (yt-dlp is too old).
    The owner is told after three failures in six hours, when trying once more does not help either,
    or at once with is_sure=True: YouTube itself took the login away.
    """
    now, failures = int(time.time()), failure_count() + 1
    first = get_setting("youtube_first_failure_ts", "") or ""
    first = int(first) if first.isdigit() else now
    set_settings({
        "youtube_first_failure_ts": str(first), "youtube_consecutive_failures": str(failures),
        "youtube_last_error": (reason or "")[:300],
    })

    if not is_sure and (failures < FAILURES_BEFORE_ALERT or now - first < SECONDS_BEFORE_ALERT):
        status = "still_working" if get_residential_proxy_url() else "retrying"
        set_setting("youtube_cookie_status", status)
        logger.info("YouTube failed %s times, the owner is not told yet: %s", failures, status)
        return {"alerted": False, "recovered": False, "status": status, "consecutive_failures": failures}

    try:
        if try_again and not is_sure and try_again():
            return {"alerted": False, "recovered": True, "status": record_success(), "consecutive_failures": 0}
    except Exception as e:
        logger.warning("YouTube also failed when trying again: %s", e)
    set_setting("youtube_cookie_status", status)
    tell_owner(status, reason)
    return {"alerted": True, "recovered": False, "status": status, "consecutive_failures": failures}
