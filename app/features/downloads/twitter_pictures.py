"""The pictures of an X (Twitter) post. yt-dlp downloads only videos, but it can ask X what a post contains."""

import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.features.downloads.common import MAX_VIDEO_BYTES, make_jpeg
from app.features.downloads.twitter_caption import clean_tweet_caption
from app.features.downloads.ytdlp import QuietLogger, open_ytdlp

logger = logging.getLogger("downloads")


def _ask_x(number: str) -> Dict[str, Any]:
    options = {"quiet": True, "no_warnings": True, "socket_timeout": 20, "logger": QuietLogger()}
    with open_ytdlp(options) as program:
        return program.get_info_extractor("Twitter")._extract_status(number)


def _save_picture(web: httpx.Client, link: str, path: str) -> bool:
    try:
        picture = web.get(link, params={"name": "large"}).raise_for_status()  # at most 2048 pixels
        if len(picture.content) > MAX_VIDEO_BYTES:
            return False
        Path(path).write_bytes(picture.content)
        make_jpeg(path)
        return True
    except (httpx.HTTPError, OSError) as e:
        logger.warning("A picture of the X post is missing: %s", e)
        return False


def download_x_pictures(url: str, folder: str) -> Tuple[List[str], Optional[str]]:
    """Returns the pictures (.jpg) of a post and its text."""
    try:
        post = _ask_x(re.search(r"/status/(\d+)", url, re.IGNORECASE)[1])
    except Exception as e:
        logger.warning("X does not show this post: %s", e)
        return [], None
    media = (post.get("extended_entities") or {}).get("media") or []
    links = [part["media_url_https"] for part in media if part.get("type") == "photo"]
    pictures = [(link, os.path.join(folder, f"x_{number}.jpg")) for number, link in enumerate(links, start=1)]
    with httpx.Client(timeout=30, follow_redirects=True) as web:
        files = [path for link, path in pictures if _save_picture(web, link, path)]
    text = clean_tweet_caption(post.get("full_text") or post.get("text"))
    return (files, text) if files else ([], None)
