"""
Answers -حملها / -download: finds the link, downloads the video (or the pictures of a post) and sends it.

When something fails, only admins get a message. Everybody else gets nothing, except when an Instagram video is
too long: then everybody is told.
"""

import asyncio
import logging
import os
import tempfile
from typing import List, Optional, Tuple

import httpx

from app import whatsapp
from app.bot_texts import get_bot_message_text, is_message_silent, send_bot_message
from app.core.config import WAHA_SESSION
from app.core.heavy import shared_slot
from app.database import get_setting
from app.features.downloads.common import (
    detect_video_trigger_lang,
    extract_single_valid_video_url,
    is_video_download_trigger,
    read_video_link,
)
from app.features.downloads.instagram import VideoTooLongError, download_instagram
from app.features.downloads.tiktok import download_tiktok
from app.features.downloads.twitter import download_twitter_videos_with_caption
from app.features.downloads.twitter_caption import prepare_twitter_caption
from app.features.downloads.twitter_pictures import download_x_pictures
from app.features.downloads.youtube import download_youtube_video
from app.messages.message import Message

logger = logging.getLogger("downloads")

SEND_NEXT_AFTER_SECONDS = 0.3
DOWNLOADS_AT_ONCE = 4  # the others wait for their turn
MAX_FILES = 20  # a TikTok post can have 35 pictures; so many messages at once look like spam to WhatsApp


def _download(url: str, folder: str) -> Tuple[List[str], Optional[str]]:
    """
    Returns the downloaded files and, for X, the text of the post. A post can have several videos, or
    pictures (.jpg).
    """
    site, _ = read_video_link(url)
    if site == "x":
        videos, post_text = download_twitter_videos_with_caption(url, folder)
        return (videos, post_text) if videos else download_x_pictures(url, folder)
    if site == "tiktok":
        return download_tiktok(url, folder), None
    if site == "instagram":
        return download_instagram(url, folder), None
    path = download_youtube_video(url, folder)
    return [path] if path else [], None


async def handle_video_download_command(
    text: str,
    chat_id: str,
    message_id: str,
    session_name: str = WAHA_SESSION,
    is_group: bool = False,
    msg_payload: Optional[dict] = None,
    quoted_text: Optional[str] = None,
    is_admin: bool = False,
) -> bool:
    quoted_text = quoted_text or whatsapp.extract_quoted_text(msg_payload)
    url = extract_single_valid_video_url(text, is_group=is_group, quoted_text=quoted_text)
    if not url:
        return False
    address = {"chat_id": chat_id, "session_name": session_name, "reply_to": message_id}
    lang = detect_video_trigger_lang(text, is_group=is_group)
    is_too_long = False

    with tempfile.TemporaryDirectory() as folder:
        async with shared_slot("downloads", DOWNLOADS_AT_ONCE):
            try:
                paths, post_text = await asyncio.to_thread(_download, url, folder)
            except VideoTooLongError as e:
                paths, post_text, is_too_long = e.files, None, True
        paths = [path for path in paths or [] if path and os.path.exists(path)][:MAX_FILES]
        if is_too_long:
            logger.info("A video is too long: %s", url)
            await send_bot_message(key="err_video_too_long", lang=lang, **address)
            if not paths:
                return True
        if not paths:
            logger.warning("No video from %s", url)
            if is_admin:
                await _explain_failed_download(read_video_link(url)[0], lang, address)
            return True

        caption = (await prepare_twitter_caption(post_text) if post_text else "") or _own_caption(url)
        problems = await _send_files(paths, caption or None, address)
    if len(problems) == len(paths) and is_admin:
        await send_bot_message(key="err_video_send", lang=lang, placeholders={"reason": problems[-1][:180]}, **address)
    return True


def _own_caption(url: str) -> str:
    """The caption from the dashboard (none by default)."""
    if is_message_silent("sys_video_caption"):
        return ""
    return get_bot_message_text("sys_video_caption").replace("{url}", url).strip()


async def _send_file(path: str, number: int, count: int, caption: Optional[str], address: dict) -> dict:
    with open(path, "rb") as file:
        content = file.read()
    if path.endswith(".jpg"):
        name = f"picture_{number}.jpg"
        return await whatsapp.send_image(
            file_bytes=content, filename=name, mimetype="image/jpeg", caption=caption, **address
        )
    name = "video.mp4" if count == 1 else f"video_{number}.mp4"
    return await whatsapp.send_video(file_bytes=content, filename=name, caption=caption, **address)


async def _send_files(paths: List[str], caption: Optional[str], address: dict) -> List[str]:
    """Sends the videos or pictures one by one. Returns what went wrong, one text for each file that was not sent."""
    problems, count = [], len(paths)
    is_album = any(path.endswith(".jpg") for path in paths)
    for number, path in enumerate(paths, start=1):
        if is_album and number > 1:
            # Only the first one has the caption and is a reply, so WhatsApp can show them together.
            caption, address = None, {**address, "reply_to": None}
        if not is_album and count > 1 and (number > 1 or not caption):
            caption = f"({number}/{count})"
        try:
            sent = await _send_file(path, number, count, caption, address) or {}
        except httpx.HTTPError as e:  # one lost file must not stop the others
            sent = {"status_code": 0, "data": str(e) or type(e).__name__}
        if sent.get("status_code", 200) in (200, 201):
            logger.info("Sent file %d/%d (%.1f MB)", number, count, os.path.getsize(path) / 1e6)
        else:
            data = sent.get("data")
            reason = data.get("message") or data.get("error") or data if isinstance(data, dict) else data or ""
            problems.append(f"HTTP {sent['status_code']}: {reason}")
            logger.error("File %d/%d was not sent: %s", number, count, problems[-1])
        if number < count:
            await asyncio.sleep(SEND_NEXT_AFTER_SECONDS)
    return problems


async def _explain_failed_download(site: str, lang: str, address: dict) -> None:
    reason = (get_setting("youtube_last_error", "") or "").strip()[:160] if site == "youtube" else ""
    if reason:
        reason = f"\n\nLast reason: `{reason}`" if lang == "en" else f"\n\nالسبب الأخير: `{reason}`"
    await send_bot_message(key=f"err_video_{site}", lang=lang, placeholders={"reason": reason}, **address)


async def answer(message: Message) -> bool:
    quoted = whatsapp.extract_quoted_text(message.payload)
    if not is_video_download_trigger(message.text, is_group=message.is_group, quoted_text=quoted):
        return False
    await handle_video_download_command(
        **message.basics, text=message.text, is_group=message.is_group, quoted_text=quoted, is_admin=message.is_admin
    )
    return True
