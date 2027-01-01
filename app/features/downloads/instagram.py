"""
Downloads Instagram reels, posts and stories. There are three ways, tried in this order:

1. yt-dlp with our cookies. It knows only videos
2. the address that the Instagram website itself uses. It also knows pictures and posts with several parts, so
   for a post ("/p/") this is the first way, and for a story the only one
3. the small page that other websites embed

When nothing works although the bot is logged in, everything is tried once more as a guest: an account that
Instagram has blocked cannot see anything, but a guest still sees most reels.

A video that is longer than three minutes is not downloaded: VideoTooLongError tells it to handler.py.
"""

import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import httpx

from app.features.downloads import ytdlp
from app.features.downloads.common import (
    MAX_VIDEO_BYTES,
    ensure_whatsapp_compatible_mp4,
    get_residential_proxy_url,
    make_jpeg,
    read_video_link,
    video_seconds,
)
from app.features.downloads.instagram_login import (
    USER_AGENT,
    InstagramSession,
    has_login,
    keep_if_renewed,
    read_instagram_cookies,
    refresh_instagram_cookies,
)

logger = logging.getLogger("downloads")

# Instagram writes the number of a post with these 64 characters.
DIGITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
FORMAT = "bv*[vcodec^=avc1][ext=mp4]+ba[ext=m4a]/bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
LONGEST_VIDEO = 3 * 60  # seconds
ROUNDING = 1  # a reel of "3 minutes" often has a little more


class VideoTooLongError(Exception):
    """A video is longer than three minutes. `files` are the other parts of the post."""

    def __init__(self, files: Optional[List[str]] = None):
        super().__init__("a video is longer than three minutes")
        self.files = files or []


def extract_shortcode(url: str) -> Optional[str]:
    """instagram.com/reel/DfUzzj2uQsc/ -> DfUzzj2uQsc"""
    found = re.search(r"/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)", url or "")
    return found.group(1) if found else None


def shortcode_to_media_id(shortcode: str) -> int:
    """DfUzzj2uQsc -> 4023068210713135900"""
    number = 0
    for character in shortcode:
        if character in DIGITS:
            number = number * 64 + DIGITS.index(character)
    return number


def _find_media_id(url: str) -> int:
    """The number of a post, or of a story: that one is already in its link."""
    story = re.search(r"/stories/[^/]+/(\d+)", url)
    return int(story.group(1)) if story else shortcode_to_media_id(extract_shortcode(url) or "")


def _open_share_link(url: str, cookies: str) -> str:
    """instagram.com/share/p/... only leads to the real link. Returns that one."""
    with tempfile.TemporaryDirectory() as folder:
        session = InstagramSession(cookies, folder)
        for _ in range(3):
            if "/share/" not in url:
                break
            try:
                answer = session.web.get(url, headers={"User-Agent": USER_AGENT}, timeout=15, allow_redirects=False)
            except Exception as e:
                logger.warning("Instagram: the share link did not open: %s", e)
                break
            site, link = read_video_link(urljoin(url, answer.headers.get("location") or ""))
            if site != "instagram" or link == url:  # another website is never opened
                break
            url = link
    return url


def _is_too_long(seconds: Any) -> bool:
    return float(seconds or 0) > LONGEST_VIDEO + ROUNDING


def _refuse_long_video(info: Dict[str, Any], **_: Any) -> None:
    """yt-dlp calls this before it downloads."""
    if _is_too_long(info.get("duration")):
        raise VideoTooLongError


def _with_ytdlp(url: str, folder: str, cookies: str) -> List[str]:
    path = ""
    if cookies:
        path = os.path.join(folder, "temp_ig_cookies.txt")
        Path(path).write_text(cookies, encoding="utf-8")
    video = ytdlp.run(
        url, folder, format=FORMAT, socket_timeout=30, cookiefile=path, proxy=get_residential_proxy_url(),
        match_filter=_refuse_long_video,
    )
    if path:
        keep_if_renewed(Path(path).read_text(encoding="utf-8").strip(), cookies)
    return [video] if video else []


def _save_part(session: InstagramSession, part: Dict[str, Any], folder: str) -> Optional[str]:
    """Saves one video or picture of a post in its best version."""
    is_video = bool(part.get("video_versions"))
    versions = part.get("video_versions") or (part.get("image_versions2") or {}).get("candidates") or []
    if not versions:
        return None
    best = max(versions, key=lambda version: (version.get("width") or 0) * (version.get("height") or 0))
    file = session.web.get(best["url"], headers={"User-Agent": USER_AGENT}, stream=True, timeout=30)
    if file.status_code != 200:
        return None
    os.makedirs(folder, exist_ok=True)
    path, size = os.path.join(folder, "video.mp4" if is_video else "picture.jpg"), 0
    with open(path, "wb") as saved:
        for piece in file.iter_content(chunk_size=65536):
            size += len(piece)
            if size > MAX_VIDEO_BYTES:
                logger.warning("A part of the Instagram post is too big for WhatsApp")
                return None
            saved.write(piece)
    if is_video:
        return ensure_whatsapp_compatible_mp4(path, folder)
    make_jpeg(path)
    return path


def _with_website_address(url: str, folder: str, cookies: str) -> List[str]:
    with tempfile.TemporaryDirectory() as cookie_folder:
        session = InstagramSession(cookies, cookie_folder)
        address = f"https://www.instagram.com/api/v1/media/{_find_media_id(url)}/info/"
        answer = session.web.get(address, headers=session.headers(url), timeout=20)
        if answer.status_code != 200:
            logger.warning("Instagram did not show the post (%s). It often wants a login", answer.status_code)
            return []
        post = (answer.json().get("items") or [{}])[0]
        parts, files = post.get("carousel_media") or [post], []
        for number, part in enumerate(parts, start=1):
            if _is_too_long(part.get("video_duration")):
                continue
            try:
                files.append(_save_part(session, part, os.path.join(folder, str(number))))
            except Exception as e:
                logger.warning("Instagram: part %d of the post is missing: %s", number, e)
        keep_if_renewed(session.cookies(), cookies)
    files = [file for file in files if file]
    if any(_is_too_long(part.get("video_duration")) for part in parts):
        raise VideoTooLongError(files)
    return files


def _with_embedded_page(shortcode: str, folder: str) -> List[str]:
    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30) as web:
        page = web.get(f"https://www.instagram.com/p/{shortcode}/embed/captioned/").text
        found = re.search(r'"video_url":("[^"]+")', page) or re.search(r'(https?:[\\/]+[^"\'\s]+\.mp4[^"\'\s]*)', page)
        if not found:
            return []
        address = found.group(1)
        address = json.loads(address) if address.startswith('"') else address.replace(r"\/", "/").replace(r"\u0026", "&")
        video = web.get(address).raise_for_status()
    path = os.path.join(folder, "raw_embed.mp4")
    Path(path).write_bytes(video.content)
    return [ensure_whatsapp_compatible_mp4(path, folder)]


def _without_long_videos(files: List[str]) -> List[str]:
    """Not every way knows how long a video is before it is here."""
    good = [file for file in files if file.endswith(".jpg") or not _is_too_long(video_seconds(file))]
    if len(good) < len(files):
        raise VideoTooLongError(good)
    return files


def _try_all_ways(url: str, folder: str, cookies: str) -> List[str]:
    ways = [
        ("yt-dlp", lambda: _with_ytdlp(url, folder, cookies)),
        ("the website address", lambda: _with_website_address(url, folder, cookies)),
        ("the embedded page", lambda: _with_embedded_page(extract_shortcode(url) or "", folder)),
    ]
    if "/stories/" in url:
        ways = ways[1:2]
    elif "/p/" in url:
        ways[0], ways[1] = ways[1], ways[0]
    for name, way in ways:
        try:
            files = way()
            if files:
                return _without_long_videos(files)
        except VideoTooLongError:
            raise  # the other ways would find the same video
        except Exception as e:
            logger.warning("Instagram: %s failed: %s", name, e)
    return []


def download_instagram(url: str, folder: str) -> List[str]:
    """Returns the files of a reel, a post or a story: videos (.mp4) and pictures (.jpg)."""
    if not read_instagram_cookies():
        refresh_instagram_cookies()  # the first download: the bot becomes a guest
    cookies = read_instagram_cookies()
    if "/share/" in url:
        url = _open_share_link(url, cookies)
    files = _try_all_ways(url, folder, cookies)
    if not files and has_login(cookies):
        status = refresh_instagram_cookies()
        logger.info("Trying once more as a guest. The Instagram login: %s", status)
        if "/share/" in url:  # the login was in the way of the real link too
            url = _open_share_link(url, "")
        files = _try_all_ways(url, folder, "")
    if not files:
        logger.error("Could not download %s", url)
    return files
