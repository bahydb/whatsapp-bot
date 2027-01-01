"""Saving the YouTube login must not end it: Google signs out a login that another kind of browser seems to use."""

from pathlib import Path
from unittest.mock import patch

import pytest

from app.database import get_setting, set_settings
from app.features.downloads import browser_cookies, youtube, youtube_browser, youtube_cookies, youtube_health, youtube_login
from app.features.downloads.youtube_cookies import has_authenticated_youtube_cookies, save_youtube_cookies

LOGGED_IN = [{"domain": ".youtube.com", "name": name, "value": "x", "expires": 1999999999} for name in ("SID", "SAPISID", "LOGIN_INFO")]
ENDED = LOGGED_IN[:2]  # YouTube takes only LOGIN_INFO away


@pytest.fixture
def programs(monkeypatch, tmp_path):
    """Instead of starting programs, this notes their commands."""
    started = []

    class Program:
        pid = 4242

        def __init__(self, command, **options):
            started.append(command)

    monkeypatch.delenv("YT_BROWSER_URL", raising=False)
    monkeypatch.setattr(youtube_browser, "YT_BROWSER_URL", "")
    monkeypatch.setattr(youtube_browser, "YT_PROFILE_DIR", tmp_path)
    monkeypatch.setattr(youtube_browser, "SESSION_FILE", tmp_path / "session.json")
    monkeypatch.setattr(youtube_browser, "find_chromium_binary", lambda: "chromium")
    monkeypatch.setattr(youtube_browser.shutil, "which", lambda name: name)
    monkeypatch.setattr(youtube_browser.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(youtube_browser.subprocess, "Popen", Program)
    monkeypatch.setattr(youtube_browser.processes, "wait_until", lambda *args, **more: True)
    monkeypatch.setattr(youtube_browser.processes, "is_running", lambda pid: False)
    monkeypatch.setattr(browser_cookies, "_wait_for_cdp_ws_url", lambda port, timeout: "ws://test")
    monkeypatch.setattr(browser_cookies, "_cdp_fetch_cookies_sync", lambda url, timeout: LOGGED_IN)
    return started


def test_reading_the_cookies_never_goes_to_the_internet(programs):
    assert browser_cookies.refresh_and_export_cookies_from_profile(wait_seconds=0)["authenticated"]
    assert len(programs) == 1 and "--headless=new" in programs[0]
    assert programs[0][-1] == "about:blank"
    assert any(part.startswith("--host-resolver-rules=MAP * ~NOTFOUND") for part in programs[0])


def test_youtube_only_sees_the_browser_of_the_login(programs, monkeypatch):
    browser_cookies.refresh_and_export_cookies_from_profile(wait_seconds=7)
    visits = [command for command in programs if any("youtube.com" in part for part in command)]
    assert visits == [youtube_browser.chromium_command("chromium", youtube_browser.YOUTUBE)]
    assert not any("headless" in part or "debugging" in part for part in visits[0])

    programs.clear()
    monkeypatch.setattr(youtube_browser.processes, "is_running", lambda pid: True)
    youtube_browser._start_programs("chromium", {}, None)
    assert programs[-1] == [*visits[0][:-1], youtube_browser.LOGIN_PAGE]


def test_without_login_info_nobody_is_logged_in():
    ended, _ = browser_cookies._cdp_cookies_to_netscape(ENDED)
    alive, _ = browser_cookies._cdp_cookies_to_netscape(LOGGED_IN)
    for is_logged_in in (has_authenticated_youtube_cookies, browser_cookies._has_auth_yt_cookies):
        assert is_logged_in(alive) and not is_logged_in(ended)
    # A file from a browser extension marks such cookies with #HttpOnly_
    assert has_authenticated_youtube_cookies(ended + alive.splitlines()[-1].replace(".youtube", "#HttpOnly_.youtube"))


@pytest.mark.parametrize("first, visits", [(True, [0]), (False, [0, 7.0])])
def test_after_the_login_youtube_is_only_visited_when_needed(first, visits):
    asked = []

    def export(wait_seconds):
        asked.append(wait_seconds)
        return {"success": True, "authenticated": first or wait_seconds > 0, "cookies": "x" * 30, "cookie_count": 3}

    with patch.object(youtube_browser, "stop_live_login"), patch.object(youtube_browser, "forget_login") as forget, \
         patch.object(browser_cookies, "refresh_and_export_cookies_from_profile", side_effect=export), \
         patch.object(youtube_login, "save_youtube_cookies"), \
         patch.object(youtube_login, "refresh_youtube_cookies", return_value={"success": True}):
        assert youtube_login.finish_live_login()["authenticated"] is True
    assert asked == visits
    forget.assert_called_once_with()


def test_the_browser_is_empty_after_the_login_was_saved(programs, tmp_path):
    (tmp_path / "Default").mkdir()
    (tmp_path / "Default" / "Cookies").write_text("a login")
    youtube_browser.forget_login()
    assert not (tmp_path / "Default").exists() and programs == []


def _check_with(monkeypatch, error, cookies_left):
    """Plays the check every 12 hours: yt-dlp fails with this error and leaves these cookies behind."""

    class Program:
        def __init__(self, options):
            self.file = Path(options["cookiefile"])

        def __enter__(self):
            return self

        def __exit__(self, *problem):
            self.file.write_text(browser_cookies._cdp_cookies_to_netscape(cookies_left)[0], encoding="utf-8")

        def extract_info(self, url, download):
            if error:
                raise RuntimeError(error)

    monkeypatch.setattr(youtube_login.ytdlp, "open_ytdlp", Program)
    monkeypatch.setattr(youtube_browser, "is_live_login_active", lambda: False)
    monkeypatch.setattr(youtube_browser, "visit_youtube", lambda *args: pytest.fail("YouTube saw the login in the browser"))
    save_youtube_cookies(browser_cookies._cdp_cookies_to_netscape(LOGGED_IN)[0], force=True)
    set_settings({"youtube_expiry_notified": "0", "youtube_consecutive_failures": "0", "youtube_first_failure_ts": ""})
    with patch.object(youtube_health.whatsapp, "tell_owner", return_value=True) as tell_owner:
        return youtube_login.refresh_youtube_cookies()["status"], tell_owner.call_count


def test_the_owner_hears_at_once_that_youtube_ended_the_login(monkeypatch, tmp_path):
    monkeypatch.setattr(youtube_cookies, "COOKIES_FILE", tmp_path / "cookies.txt")
    monkeypatch.setattr(youtube_health, "get_residential_proxy_url", lambda: "")
    sign_in = "Sign in to confirm you're not a bot"
    assert _check_with(monkeypatch, sign_in, ENDED) == ("expired", 1)
    assert _check_with(monkeypatch, sign_in, LOGGED_IN) == ("retrying", 0)  # the login is still there: maybe only for now
    assert _check_with(monkeypatch, "timed out", ENDED) == ("retrying", 0)
    assert _check_with(monkeypatch, "", ENDED) == ("expired", 1)  # the test video also works for guests
    assert _check_with(monkeypatch, "", LOGGED_IN) == ("authenticated", 0)


@pytest.mark.parametrize("works_as, told", [("signed out", 1), ("guest", 1), ("signed in", 0)])
def test_a_download_notices_that_the_login_ended(monkeypatch, tmp_path, works_as, told):
    """Guests still get many videos. The owner must hear about the login all the same."""
    monkeypatch.setattr(youtube_cookies, "COOKIES_FILE", tmp_path / "cookies.txt")
    monkeypatch.setattr(youtube, "get_residential_proxy_url", lambda: "")
    save_youtube_cookies(browser_cookies._cdp_cookies_to_netscape(LOGGED_IN)[0], force=True)
    set_settings({"youtube_expiry_notified": "0", "youtube_consecutive_failures": "0", "youtube_first_failure_ts": ""})

    logins_used = []

    def run(url, folder, cookiefile=None, **options):
        logins_used.append(bool(cookiefile))
        if cookiefile and works_as != "signed in":
            Path(cookiefile).write_text(browser_cookies._cdp_cookies_to_netscape(ENDED)[0], encoding="utf-8")
        if cookiefile and works_as == "guest":
            raise RuntimeError("Sign in to confirm you're not a bot")
        return "video.mp4"

    monkeypatch.setattr(youtube.ytdlp, "run", run)
    with patch.object(youtube_health.whatsapp, "tell_owner", return_value=True) as tell_owner:
        assert youtube.download_youtube_video("https://youtube.com/shorts/x", str(tmp_path)) == "video.mp4"
    assert tell_owner.call_count == told
    assert logins_used.count(True) == 1  # an ended login is not tried again
    assert get_setting("youtube_cookie_status", "") == ("expired" if told else "authenticated")
