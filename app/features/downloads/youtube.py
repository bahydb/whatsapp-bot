"""
Downloads YouTube Shorts. YouTube blocks many servers, so there are four ways. They are tried in
this order until one works:

1. through a home connection, without cookies (only when such a proxy is running)
2. directly, with the cookies of the logged-in account
3. the same, but acting like the TV and phone apps of YouTube
4. directly, without cookies

Cookies never go through the proxy: YouTube ends a login that is used from two places.
"""

import logging
import os
from pathlib import Path
from typing import Any, List, Optional

from app.database import get_setting, set_setting
from app.features.downloads import ytdlp
from app.features.downloads.common import get_residential_proxy_url
from app.features.downloads.youtube_cookies import (
    has_authenticated_youtube_cookies,
    read_youtube_cookies,
    save_youtube_cookies,
)
from app.features.downloads.youtube_health import is_login_error, is_outdated_error, record_failure, record_success
from app.features.downloads.youtube_login import POT_SERVER
from app.features.downloads.ytdlp_update import auto_update_ytdlp_if_needed

logger = logging.getLogger("downloads")

# Small enough for WhatsApp if possible, and H.264 (avc1), which plays on every phone.
FORMAT = (
    "bv*[vcodec^=avc1][filesize<42M][ext=mp4]+ba[ext=m4a]/"
    "bv*[vcodec^=avc1][filesize_approx<42M][ext=mp4]+ba[ext=m4a]/"
    "bv*[vcodec^=avc1][ext=mp4]+ba[ext=m4a]/"
    "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
)


class _Download:
    """Tries to download one video in different ways and remembers what went wrong."""

    def __init__(self, url: str, folder: str):
        self.url, self.folder = url, folder
        self.errors: List[str] = []
        self.login_is_over = False

    def attempt(self, way: str, **options: Any) -> Optional[str]:
        logger.info("YouTube: trying %s", way)
        try:
            return ytdlp.run(self.url, self.folder, format=FORMAT, remote_components=["ejs:github"], **options)
        except Exception as e:
            logger.warning("YouTube: %s failed: %s", way, e)
            self.errors.append(str(e))
            return None

    def attempt_with_cookies(self, way: str, cookies: str, **apps: Any) -> Optional[str]:
        path = os.path.join(self.folder, "temp_cookies.txt")
        Path(path).write_text(cookies, encoding="utf-8")
        video = self.attempt(way, cookiefile=path, extractor_args={**POT_SERVER, **apps})
        renewed = Path(path).read_text(encoding="utf-8").strip()  # YouTube often renews the cookies
        if has_authenticated_youtube_cookies(cookies) and not has_authenticated_youtube_cookies(renewed):
            self.login_is_over = True  # YouTube took it away, also when this video works for guests
        elif video:
            if renewed != cookies and has_authenticated_youtube_cookies(renewed):
                save_youtube_cookies(renewed)
            record_success("authenticated" if has_authenticated_youtube_cookies(cookies) else "guest_only")
        return video


def _remember_problem(error: str, login_is_over: bool) -> None:
    """Updates yt-dlp, or asks the owner to log in again, depending on the error."""
    if is_outdated_error(error):
        auto_update_ytdlp_if_needed(error)
    if login_is_over:
        record_failure(error or "YouTube has signed the bot out", "expired", is_sure=True)
    elif is_outdated_error(error):
        record_failure(error, "extractor_error")
    elif is_login_error(error):
        cookies = read_youtube_cookies()
        if has_authenticated_youtube_cookies(cookies):
            record_failure(error, "expired")
        elif get_setting("youtube_cookie_status", "") != "expired":
            set_setting("youtube_cookie_status", "guest_only" if cookies else "missing")
    elif error:
        set_setting("youtube_last_error", error[:300])


def download_youtube_video(url: str, folder: str) -> Optional[str]:
    """Returns the path of the finished video, or None."""
    ytdlp.add_deno_to_path()
    download = _Download(url, folder)
    video = None

    proxy = get_residential_proxy_url()
    if proxy:
        video = download.attempt("the home connection", proxy=proxy, extractor_args={"youtube": {"fetch_pot": ["never"]}})
    cookies = "" if video else read_youtube_cookies()
    if cookies:
        video = download.attempt_with_cookies("with cookies", cookies)
        if not video and not download.login_is_over:
            other_apps = {"player_client": ["tv", "mweb", "web"]}
            video = download.attempt_with_cookies("with cookies as another app", cookies, youtube=other_apps)
    if not video:
        other_apps = {"youtube": {"player_client": ["mweb", "tv", "web"]}}
        video = download.attempt("without cookies", extractor_args={**other_apps, **POT_SERVER})
    if not video or download.login_is_over:
        _remember_problem(" | ".join(download.errors), download.login_is_over)
    return video
