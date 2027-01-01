"""
Downloads a TikTok post: the video without the watermark, or the pictures of a photo post.

There are two ways, tried in this order:
1. yt-dlp (directly, then through the proxy). It knows only videos.
2. the website tikwm.com
"""

import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import httpx

from app.features.downloads.common import (
    MAX_VIDEO_BYTES,
    ensure_whatsapp_compatible_mp4,
    get_residential_proxy_url,
    make_jpeg,
)
from app.features.downloads.ytdlp import QuietLogger, open_ytdlp

logger = logging.getLogger("downloads")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
TIKWM = "https://www.tikwm.com"
TIKWM_TRIES, TIKWM_WAIT = 3, 1.5  # it allows one request per second

# WhatsApp plays H.264. TikTok has that in 540p, and sharper versions mostly as H.265, which we have to convert:
# about 5 seconds of work for half a minute of video. So a short video comes in 720p ("HD" in WhatsApp), and a
# long one in the version that is ready at once.
MAX_TO_CONVERT = 8 * 1024 * 1024  # about one minute
FITS = f"[filesize<?{MAX_VIDEO_BYTES}][vcodec!=?none]"
CLEAN = "[format_note!*=?watermark][format_id!*=?watermark][format_id!*=?download]"
FORMATS = "/".join((
    f"best[vcodec=h264][width>=720]{FITS}{CLEAN}",
    f"best[vcodec=h265][format_id*=720p][filesize<{MAX_TO_CONVERT}]{CLEAN}",
    f"best[vcodec=h264]{FITS}{CLEAN}",
    f"best{FITS}{CLEAN}",
    f"best{FITS}",
))


def _is_watermarked_info(info: Dict[str, Any]) -> bool:
    """Does the description of a format say that it has the TikTok watermark?"""
    fields = " ".join(str(info.get(k) or "") for k in ("format_note", "format_id", "format"))
    text = re.sub(r"[_-]", " ", fields.lower())
    return "watermark" in re.sub(r"\b(no|without)\s+watermark\b", "", text) or "download addr" in text


def _find_download(info: Dict[str, Any], folder: str) -> Optional[str]:
    """Returns the file yt-dlp has made, also when yt-dlp does not say its name."""
    named = ((info.get("requested_downloads") or [{}])[0]).get("filepath")
    if named and os.path.exists(named):
        return named
    return next((str(path) for path in Path(folder).glob("tiktok_ytdlp.*") if path.suffix != ".part"), None)


def _download_with_ytdlp(url: str, folder: str, proxy: Optional[str] = None) -> Optional[str]:
    options = {
        "format": FORMATS,
        "merge_output_format": "mp4",
        "outtmpl": os.path.join(folder, "tiktok_ytdlp.%(ext)s"),
        "max_filesize": MAX_VIDEO_BYTES,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
        "logger": QuietLogger(),
        "http_headers": {"User-Agent": USER_AGENT},
        **({"proxy": proxy} if proxy else {}),
    }
    try:
        with open_ytdlp(options) as program:
            info = program.extract_info(url, download=True) or {}
        path = _find_download(info, folder)
        if path and _is_watermarked_info(info):
            logger.info("yt-dlp found this TikTok video only with the watermark (%s)", info.get("format_id"))
            os.remove(path)
        elif path and 1000 < os.path.getsize(path) <= MAX_VIDEO_BYTES:
            return ensure_whatsapp_compatible_mp4(path, folder)
    except Exception as e:
        logger.warning("yt-dlp could not get the TikTok video (%s): %s", "proxy" if proxy else "direct", e)
    return None


def _ask_tikwm(client: httpx.Client, url: str) -> Dict[str, Any]:
    """Returns what tikwm.com knows about a post: links to the video or to the pictures."""
    for attempt in range(1, TIKWM_TRIES + 1):
        answer = client.get(f"{TIKWM}/api/", params={"url": url, "hd": "1"})
        found = answer.json() if answer.status_code == 200 else {}
        if found.get("code") == 0 and isinstance(found.get("data"), dict):
            return found["data"]
        problem = str(found.get("msg") or f"HTTP {answer.status_code}")
        logger.warning("tikwm.com does not know this TikTok post (try %d): %s", attempt, problem)
        if "limit" not in problem.lower() and answer.status_code != 429:
            break
        time.sleep(TIKWM_WAIT)
    return {}


def _save(client: httpx.Client, link: str, path: str) -> bool:
    """Saves a file. Returns False when it is too big, or not there."""
    size = 0
    with client.stream("GET", urljoin(TIKWM, link)) as answer, open(path, "wb") as file:
        if answer.status_code != 200:
            return False
        for part in answer.iter_bytes(65536):
            size += len(part)
            if size > MAX_VIDEO_BYTES:
                return False
            file.write(part)
    return size > 1000


def _save_picture(client: httpx.Client, link: str, path: str) -> bool:
    try:
        if not _save(client, link, path):
            return False
        make_jpeg(path)
        return True
    except (httpx.HTTPError, OSError) as e:
        logger.warning("A picture of the TikTok post is missing: %s", e)
        return False


def _download_with_tikwm(url: str, folder: str) -> List[str]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    with httpx.Client(timeout=25.0, follow_redirects=True, headers=headers) as client:
        post = _ask_tikwm(client, url)
        if post.get("images"):  # then the "video" of the post is only its music
            pictures = [(link, os.path.join(folder, f"tiktok_{n:02}.jpg")) for n, link in enumerate(post["images"], 1)]
            return [path for link, path in pictures if _save_picture(client, link, path)]
        # "hdplay" is sharper but has to be converted, "play" is ready at once.
        is_long = (post.get("hd_size") or 0) > MAX_TO_CONVERT
        for quality in ("play", "hdplay") if is_long else ("hdplay", "play"):
            path = os.path.join(folder, f"tiktok_{quality}.mp4")
            try:
                if post.get(quality) and _save(client, post[quality], path):
                    return [ensure_whatsapp_compatible_mp4(path, folder)]
            except httpx.HTTPError as e:
                logger.warning("tikwm.com could not send the version %s: %s", quality, e)
    return []


def download_tiktok(url: str, folder: str) -> List[str]:
    """Returns the files of a TikTok post: one video, or all pictures (.jpg) of a photo post."""
    if "/photo/" not in url:
        path = _download_with_ytdlp(url, folder)
        proxy = None if path else get_residential_proxy_url()
        if proxy:
            path = _download_with_ytdlp(url, folder, proxy)
        if path:
            return [path]
    try:
        return _download_with_tikwm(url, folder)
    except Exception as e:
        logger.warning("tikwm.com could not get the TikTok post: %s", e)
        return []
