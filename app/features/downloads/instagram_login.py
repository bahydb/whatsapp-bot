"""
Saves the Instagram login (cookies), checks it and keeps it alive.

Without a login the bot is a guest. Instagram shows a guest most reels, but hardly any posts with pictures.
When Instagram ends the login, the bot goes on as a guest and tells the owner once.
"""

import logging
import os
import re
import tempfile
from http.cookiejar import MozillaCookieJar
from pathlib import Path
from typing import Dict, Tuple
from urllib.parse import quote, unquote

from app import whatsapp
from app.core.config import IG_COOKIES_FILE
from app.core.locks import INSTAGRAM_LOCK_PATH, CrossProcessFileLock
from app.database import get_setting, set_setting, set_settings
from app.features.downloads.common import get_residential_proxy_url
from app.features.downloads.youtube_cookies import now_text, write_safely

logger = logging.getLogger("downloads")

HOME_PAGE = "https://www.instagram.com/"
ACCOUNT_PAGE = f"{HOME_PAGE}api/v1/accounts/edit/web_form_data/"  # only somebody who is logged in gets an answer
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
APP_ID = "936619743392459"

# Instagram sends us to one of these pages, or answers with one of these words, when it has ended a login.
LOGIN_ENDED = ("/accounts/login", "/challenge", "/accounts/suspended", "checkpoint_required", "login_required")

FILE_START = "# Netscape HTTP Cookie File\n"
SHORTEST_LOGIN = 20  # anything shorter cannot be a cookie

ENDED_MESSAGE = (
    "⚠️ *Instagram login ended*\n\n"
    "Instagram has ended the login of the bot. The bot now downloads as a guest: most reels still work, "
    "posts with pictures often do not.\n"
    "To log in again, open the dashboard: *Features > Video downloads > Instagram login*.\n\n"
    "⚠️ *انتهى تسجيل الدخول إلى إنستقرام*\n\n"
    "أنهى إنستقرام تسجيل دخول البوت. يحمّل البوت الآن كزائر: تعمل معظم مقاطع الريلز، أما المنشورات ذات الصور فغالباً لا تعمل.\n"
    "لتسجيل الدخول من جديد افتح لوحة التحكم: *الميزات ← تحميل المقاطع ← تسجيل الدخول إلى إنستقرام*."
)


def as_cookie_file(text: str) -> str:
    """Accepts a cookies.txt file, "name=value; name=value", or only the sessionid. Returns a cookies.txt file."""
    text = (text or "").strip()
    if "\t" in text:
        return text if text.startswith("# ") else FILE_START + text
    pairs = [part.split("=", 1) for part in text.removeprefix("Cookie:").split(";") if "=" in part]
    cookies = [(name.strip(), value.strip(' "')) for name, value in pairs if name.strip() and value.strip(' "')]
    if not cookies and len(text) > 10 and not re.search(r"\s", text):
        cookies = [("sessionid", quote(unquote(text.strip('"')), safe=""))]  # copied with ":" or with "%3A"
    if not cookies:
        return text
    return FILE_START + "".join(f".instagram.com\tTRUE\t/\tTRUE\t1893456000\t{n}\t{v}\n" for n, v in cookies)


def has_login(cookies: str) -> bool:
    """A guest has cookies too, but no sessionid."""
    return bool(re.search(r"\tsessionid\t[^\s\"]", cookies))


def read_instagram_cookies() -> str:
    """Returns the cookies from the database, else those in instagram_cookies.txt, else ""."""
    saved = (get_setting("instagram_cookies", "") or "").strip()
    if len(saved) > SHORTEST_LOGIN:
        return saved
    try:
        text = IG_COOKIES_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    if len(text) <= SHORTEST_LOGIN:
        return ""
    set_setting("instagram_cookies", text)
    return text


def save_instagram_cookies(cookies: str) -> None:
    set_setting("instagram_cookies", cookies)
    write_safely(IG_COOKIES_FILE, cookies)


def keep_if_renewed(new: str, old: str) -> None:
    """Instagram often renews the cookies during a download. Losing the login on the way is not a renewal."""
    if old and len(new) > 50 and new != old and has_login(new) == has_login(old) and read_instagram_cookies() == old:
        save_instagram_cookies(new)


class InstagramSession:
    """A connection to Instagram that looks like Chrome and uses our cookies."""

    def __init__(self, cookies: str, folder: str):
        try:
            from curl_cffi import requests  # looks exactly like a real Chrome

            self.web = requests.Session(impersonate="chrome124")
        except ImportError:
            import requests

            self.web = requests.Session()
        self.path = os.path.join(folder, "session_cookies.txt")
        self.jar = MozillaCookieJar(self.path)
        if cookies:
            Path(self.path).write_text(cookies, encoding="utf-8")
            try:
                self.jar.load(ignore_discard=True, ignore_expires=True)
            except OSError as e:
                logger.warning("The Instagram cookies cannot be read: %s", e)
        self.web.cookies = self.jar
        proxy = get_residential_proxy_url()
        if proxy:
            self.web.proxies = {"http": proxy, "https": proxy}

    def headers(self, page: str = HOME_PAGE) -> Dict[str, str]:
        headers = {
            "User-Agent": USER_AGENT, "X-IG-App-ID": APP_ID, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9",
            "Referer": page,
        }
        token = next((cookie.value for cookie in self.jar if cookie.name == "csrftoken"), "")
        return {**headers, "X-CSRFToken": token} if token else headers

    def cookies(self) -> str:
        """Returns the cookies as they are now: Instagram renews them often."""
        self.jar.save(self.path, ignore_discard=True, ignore_expires=True)
        return Path(self.path).read_text(encoding="utf-8").strip()


def _forget_login(ended: str = "") -> None:
    """`ended` is "new" when Instagram has ended the login, "told" when the owner knows it, otherwise empty."""
    checked_at = now_text() if ended else ""
    set_settings({
        "instagram_cookies": "", "instagram_account": "", "instagram_login_ended": ended, "instagram_checked_at": checked_at,
    })
    IG_COOKIES_FILE.unlink(missing_ok=True)


def _keep_login(cookies: str, account: str) -> None:
    save_instagram_cookies(cookies)
    set_settings({"instagram_account": account, "instagram_checked_at": now_text(), "instagram_login_ended": ""})


def _become_guest() -> None:
    """Visits Instagram like somebody new and keeps the cookies that every visitor gets."""
    with tempfile.TemporaryDirectory() as folder:
        session = InstagramSession("", folder)
        session.web.get(HOME_PAGE, headers={"User-Agent": USER_AGENT}, timeout=15)
        save_instagram_cookies(session.cookies())


def _ask_for_account(cookies: str) -> Tuple[str, str, str]:
    """
    Asks Instagram for the page "edit my account". Returns "logged_in", "ended", or "no_answer" when that is not clear,
    then the name of the account, and the cookies as they are now.
    """
    with tempfile.TemporaryDirectory() as folder:
        session = InstagramSession(cookies, folder)
        answer = session.web.get(ACCOUNT_PAGE, headers=session.headers(), timeout=15, allow_redirects=False)
        cookies = session.cookies()
    if answer.status_code == 200:
        return "logged_in", answer.json()["form_data"].get("first_name") or "", cookies
    reply = f"{answer.headers.get('location') or ''} {answer.text[:500]}"
    ended = not has_login(cookies) or any(words in reply for words in LOGIN_ENDED)
    return "ended" if ended else "no_answer", "", cookies


def _check_login() -> str:
    cookies = read_instagram_cookies()
    if not has_login(cookies):
        _become_guest()
        return "guest"
    status, account, renewed = _ask_for_account(cookies)
    if status == "ended":
        status, account, renewed = _ask_for_account(cookies)  # a login is only given up after asking twice
    if status == "logged_in":
        _keep_login(renewed, account)
    elif status == "ended":
        logger.warning("Instagram has ended the login, the bot is a guest now")
        _forget_login(ended="new")
        _become_guest()
    return status


def refresh_instagram_cookies() -> str:
    """
    Checks the login and renews it. This runs every few hours, so that Instagram does not end it.
    Returns "logged_in", "guest", "ended" (just now) or "no_answer" (then nothing changes).
    """
    try:
        with CrossProcessFileLock(INSTAGRAM_LOCK_PATH):  # one worker at a time, so that the owner is told only once
            status = _check_login()
            if get_setting("instagram_login_ended", "") == "new" and whatsapp.tell_owner(ENDED_MESSAGE):
                set_setting("instagram_login_ended", "told")
        return status
    except Exception as e:
        logger.warning("Could not check the Instagram login: %s", e)
        return "no_answer"


def log_in(text: str) -> str:
    """
    Takes over a login that the owner copied out of a browser, but only when Instagram accepts it.
    Returns "logged_in", "no_login" (there is none in the text), "ended" (Instagram refuses it) or "no_answer".
    """
    cookies = as_cookie_file(text)
    if not has_login(cookies):
        return "no_login"
    try:
        with CrossProcessFileLock(INSTAGRAM_LOCK_PATH):
            status, account, renewed = _ask_for_account(cookies)
            if status == "logged_in":
                _keep_login(renewed, account)
        return status
    except Exception as e:
        logger.warning("Could not check the new Instagram login: %s", e)
        return "no_answer"


def log_out() -> None:
    """The bot forgets the login and is a guest from now on."""
    _forget_login()


def describe_login() -> Dict[str, str]:
    """For the dashboard. The cookies themselves are secret and stay on the server."""
    if has_login(read_instagram_cookies()):
        status = "logged_in"
    else:
        status = "ended" if get_setting("instagram_login_ended", "") else "guest"
    return {
        "instagram_status": status,
        "instagram_account": get_setting("instagram_account", "") or "",
        "instagram_checked_at": get_setting("instagram_checked_at", "") or "",
    }
