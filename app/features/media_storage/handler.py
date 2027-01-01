"""Answers -save (-saveit, -حفظ): puts the photo, video, sticker or file of a message into the media library."""

import asyncio
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from PIL import Image

from app import whatsapp
from app.bot_texts import get_command_words, is_command_enabled, send_bot_message
from app.core.config import WAHA_SESSION
from app.core.text import normalize_text
from app.features.media_storage import library
from app.features.stickers.animated import open_sticker
from app.features.stickers.media_info import is_animated_webp, is_video_or_gif
from app.messages.message import Message

logger = logging.getLogger("media_storage")

LABELS = {
    "video": ("Video", "فيديو"),
    "image": ("Image", "صورة"),
    "audio": ("Audio", "مقطع صوتي"),
    "file": ("File", "ملف"),
    "sticker_photo": ("Image (Static Sticker)", "صورة (ملصق ثابت)"),
    "animated_sticker": ("Video (Animated Sticker)", "فيديو (ملصق متحرك)"),
    "animated_sticker.webp": ("Animated Sticker (WebP)", "ملصق متحرك (WebP)"),  # could not become a video
}


def convert_animated_webp_to_mp4(webp: bytes) -> Optional[bytes]:
    """Turns a moving sticker into a normal video."""
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, "video.mp4")
        try:
            command = [
                shutil.which("ffmpeg") or "ffmpeg", "-y", *open_sticker(webp, folder).ffmpeg_input,
                # Video formats need an even width and height.
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-threads", "4", target,
            ]
            subprocess.run(command, capture_output=True, timeout=45, check=True)
            return Path(target).read_bytes()
        except Exception as e:
            logger.error("Could not turn the sticker into a video: %s", e)
            return None


def convert_webp_to_png(webp: bytes) -> bytes:
    file = io.BytesIO()
    with Image.open(io.BytesIO(webp)) as picture:
        picture.convert("RGBA").save(file, format="PNG")
    return file.getvalue()


def _prepare(media: whatsapp.Media, subject: whatsapp.Subject) -> Tuple[str, str, str, bytes]:
    """Returns (kind, file ending, mimetype, content) for the library."""
    data, mimetype = media.data, media.mimetype.split(";")[0].strip().lower()
    if media.is_webp:
        if is_animated_webp(data) or subject.is_animated:
            video = convert_animated_webp_to_mp4(data)
            return ("animated_sticker", ".mp4", "video/mp4", video) if video else ("animated_sticker", ".webp", "image/webp", data)
        try:
            return "sticker_photo", ".png", "image/png", convert_webp_to_png(data)
        except Exception as e:
            logger.warning("Could not turn the sticker into a photo: %s", e)
            return "sticker_photo", ".webp", "image/webp", data
    if data.startswith(b"GIF8"):
        return "image", ".gif", "image/gif", data
    if subject.is_voice or data.startswith(b"OggS"):
        return "audio", ".ogg" if data.startswith(b"OggS") else ".mp3", mimetype or "audio/ogg", data
    if is_video_or_gif(mimetype) or b"ftyp" in data[:32]:
        return "video", ".mp4", "video/mp4", data
    if data.startswith(b"\xff\xd8\xff"):
        return "image", ".jpg", "image/jpeg", data
    if data.startswith(b"\x89PNG"):
        return "image", ".png", "image/png", data
    if data.startswith(b"%PDF"):
        return "file", ".pdf", "application/pdf", data
    ending = Path(subject.filename).suffix.lower() or ".bin"
    return "file", ending, mimetype or "application/octet-stream", data


async def handle_saveit_command(
    msg_payload: Dict[str, Any], chat_id: str, message_id: str, session_name: str = WAHA_SESSION, lang: str = "en"
) -> bool:
    address = {"chat_id": chat_id, "session_name": session_name, "reply_to": message_id, "lang": lang}
    subject = whatsapp.find_subject(msg_payload, message_id)
    media = await whatsapp.get_media(msg_payload, subject, chat_id, session_name, accept_preview=True)
    if not media:
        await send_bot_message(key="err_saveit_no_media", **address)
        return True

    kind, ending, mimetype, content = await asyncio.to_thread(_prepare, media, subject)
    name = subject.filename if kind == "file" and subject.filename else f"{'photo' if kind == 'image' else kind}_{int(time.time())}{ending}"
    file = library.add_file(content, name, mimetype)
    logger.info("Saved file #%s (%s) in the media library", file["id"], file["formatted_size"])
    placeholders = {"name": name, "type": (LABELS.get(kind + ending) or LABELS[kind])[0 if lang == "en" else 1], "size": file["formatted_size"]}
    await send_bot_message(key="sys_saveit_success", placeholders=placeholders, **address)
    return True


def _save_word(message: Message) -> str:
    """Returns the word that starts the command, or "". More words may follow: "-حفظ الصورة". Groups need the "-"."""
    if message.is_group and not message.has_dash:
        return ""
    text = normalize_text(message.command)
    return next((word for word in get_command_words("save_it") if re.match(rf"{re.escape(word)}(?!\w)", text)), "")


async def answer(message: Message) -> bool:
    word = _save_word(message)
    if not word or not is_command_enabled("save_it"):
        return False
    if not message.is_admin:
        logger.info("Only admins can save files (tried by %s)", message.phone or message.sender)
        return message.has_dash  # without the "-" it may be a word of a custom command
    return await handle_saveit_command(**message.basics, lang="en" if word.isascii() else "ar")
