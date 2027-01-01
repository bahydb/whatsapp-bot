"""Gets the photo, video, sticker or voice note of a message out of WhatsApp."""

import base64
import io
import logging
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any, AsyncIterator, Dict, Iterable, List, Optional, Tuple

from PIL import Image

from app import whatsapp
from app.core.config import WAHA_SESSION, WAHA_URL
from app.whatsapp.client import api_url, get_headers
from app.whatsapp.incoming import Subject, as_dict, message_id_variants

logger = logging.getLogger("whatsapp")

# Names under which WAHA may write its own address inside a link.
WAHA_HOSTS = re.compile(r"http://(?:localhost|127\.0\.0\.1|host\.docker\.internal|waha):3000")


@dataclass
class Media:
    data: bytes
    mimetype: str = ""

    @property
    def is_webp(self) -> bool:
        return self.data[:4] == b"RIFF" and self.data[8:12] == b"WEBP"


def is_low_res_thumbnail(data: bytes) -> bool:
    """Is this only the tiny preview that WhatsApp sends along, and not the real file?"""
    if not data or len(data) < 50:
        return True
    is_sticker = data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if is_sticker and (len(data) > 10240 or b"ANIM" in data[:128]):
        return False
    if not is_sticker and len(data) < 8192:
        return True
    try:
        with Image.open(io.BytesIO(data)) as picture:
            return max(picture.size) <= (120 if is_sticker else 160)
    except Exception:
        if is_sticker:
            return False
        is_video = data[:3] == b"\0\0\0" or b"ftyp" in data[:32]
        return len(data) < 15000 if is_video else True


# -- files that are already inside the message ------------------------------------------------


def _texts_that_may_be_files(part: Dict[str, Any]) -> Iterable[str]:
    media, body, text = as_dict(part.get("media")).get("data"), part.get("body"), part.get("text")
    if isinstance(media, str):
        yield media
    if isinstance(body, str) and len(body) > 40 and not body.startswith("http"):
        yield body
    if isinstance(text, str) and len(text) > 40 and text.startswith(("data:", "UklGR")):
        yield text


def extract_inline_base64_media(message: Any, allow_thumbnails: bool = False) -> Optional[bytes]:
    """Returns the picture, sticker or video written inside a message (or inside the quoted one)."""
    message = as_dict(message)
    data, reply_to = as_dict(message.get("_data")), as_dict(message.get("replyTo"))
    reply_data = as_dict(reply_to.get("_data"))
    places = (message, data, as_dict(data.get("quotedMsg")), reply_to, reply_data,
              as_dict(reply_data.get("quotedMsg")), as_dict(message.get("quotedMsg")))
    for text in (t for place in places for t in _texts_that_may_be_files(place)):
        try:
            content = base64.b64decode(text.split(",", 1)[-1].strip())
        except ValueError:
            continue
        if len(content) <= 50:
            continue
        if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
            return content
        is_picture_or_video = content.startswith((b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"\0\0\0")) or b"ftyp" in content[:32]
        if is_picture_or_video and (allow_thumbnails or not is_low_res_thumbnail(content)):
            return content
    return None


# -- files that must be downloaded ------------------------------------------------------------


async def download_media(url: str) -> Optional[bytes]:
    """Downloads a file that WAHA has saved for us."""
    if not url:
        return None
    url = f"{WAHA_URL}{url}" if url.startswith("/") else WAHA_HOSTS.sub(WAHA_URL, url)
    headers = get_headers() if url.startswith(f"{WAHA_URL}/") else None  # our key is only for WAHA
    try:
        resp = await whatsapp.get_http_client().get(url, headers=headers, timeout=30.0)
        if resp.status_code == 200:
            return resp.content
        logger.warning("WAHA answered %s for the file %s", resp.status_code, url)
    except Exception as e:
        logger.error("Could not download %s: %s", url, e)
    return None


async def _find_message(
    chat_id: str, message_id: str, session_name: str, with_file: bool, short_id: Optional[str] = None
) -> AsyncIterator[Dict[str, Any]]:
    """Asks WhatsApp for a message: by its id, and then among the latest messages of the chat."""
    messages = f"{session_name}/chats/{urllib.parse.quote(chat_id, safe='')}/messages"
    ids = message_id_variants(message_id) if message_id else []
    pages = [f"{messages}/{urllib.parse.quote(i, safe='')}?downloadMedia={str(with_file).lower()}" for i in ids]
    pages.append(f"{messages}?limit={25 if with_file else 50}&downloadMedia={str(with_file).lower()}")
    short_id = short_id or (message_id.split("_")[2] if message_id.count("_") >= 2 else message_id)
    for page in pages:
        try:
            resp = await whatsapp.get_http_client().get(api_url(page), headers=get_headers(), timeout=30.0)
            answer = resp.json() if resp.status_code == 200 and resp.content else None
        except Exception as e:
            logger.warning("Could not ask WhatsApp for a message: %s", e)
            continue
        if isinstance(answer, dict):
            yield answer
        for message in answer if isinstance(answer, list) else []:
            if short_id and short_id in str(message.get("id") or ""):
                yield message


async def fetch_message_media_from_waha(
    chat_id: str, message_id: str, session_name: str = WAHA_SESSION
) -> Tuple[Optional[bytes], Optional[str]]:
    """Asks WhatsApp to download the file of a message again. Returns (file, mimetype)."""
    if not chat_id or not message_id:
        return None, None
    async for message in _find_message(chat_id, message_id, session_name, with_file=True):
        media = as_dict(message.get("media"))
        content = await whatsapp.download_media(media.get("url") or "") or extract_inline_base64_media(message)
        if content:
            return content, media.get("mimetype") or as_dict(message.get("_data")).get("mimetype")
    return None, None


def sticker_audio_of(message: Any) -> Optional[Dict[str, Any]]:
    """Returns where the sound of a sound sticker is stored, when the message says so."""
    message = as_dict(message)
    for audio in (message.get("stickerAudio"), as_dict(message.get("_data")).get("stickerAudio")):
        if isinstance(audio, dict) and (audio.get("mediaKey") or audio.get("directPath")):
            return audio
    return None


async def fetch_message_sticker_audio_from_waha(
    chat_id: str, message_id: str, session_name: str = WAHA_SESSION, stanza_id: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Asks WhatsApp for the sound of a sound sticker."""
    if chat_id and (message_id or stanza_id):
        async for message in _find_message(chat_id, message_id or "", session_name, with_file=False, short_id=stanza_id):
            audio = sticker_audio_of(message)
            if audio:
                return audio
    return None


async def get_media(
    message: Dict[str, Any], subject: Subject, chat_id: str, session_name: str = WAHA_SESSION, accept_preview: bool = False
) -> Optional[Media]:
    """
    Gets the file a command is about. Tries, in this order: the file inside the message, its
    link, asking WhatsApp for it again, and (only if accepted) the small preview picture.
    """
    content = extract_inline_base64_media(message)
    if content:
        return Media(content, subject.mimetype)
    for part in subject.parts:
        content = await whatsapp.download_media(as_dict(part.get("media")).get("url") or "")
        is_picture = (content or b"").startswith((b"\xff\xd8\xff", b"\x89PNG"))
        if content and not (is_picture and is_low_res_thumbnail(content)):
            return Media(content, subject.mimetype)
    if subject.is_reply or message.get("hasMedia") is not False:
        content, mimetype = await whatsapp.fetch_message_media_from_waha(chat_id, subject.message_id, session_name)
        if content:
            return Media(content, subject.mimetype or mimetype or "")
    content = extract_inline_base64_media(message, allow_thumbnails=True) if accept_preview else None
    return Media(content, subject.mimetype) if content else None


async def get_recent_messages(chat_id: str, session_name: str = WAHA_SESSION, limit: int = 6) -> List[Dict[str, Any]]:
    """Returns the latest messages of a chat, with their files ready to download."""
    page = f"{session_name}/chats/{urllib.parse.quote(chat_id, safe='')}/messages?limit={limit}&downloadMedia=true"
    try:
        resp = await whatsapp.get_http_client().get(api_url(page), headers=get_headers(), timeout=10.0)
        messages = resp.json() if resp.status_code == 200 else []
    except Exception as e:
        logger.debug("Could not read the latest messages: %s", e)
        return []
    return [m for m in messages if isinstance(m, dict)] if isinstance(messages, list) else []
