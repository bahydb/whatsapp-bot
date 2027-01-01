"""
Finds the message to summarize and downloads its media to disk.
"""

import os
import logging
import urllib.parse
from dataclasses import dataclass
from typing import Any, Dict, Optional

from app import whatsapp
from app.core.config import WAHA_URL
from app.whatsapp import as_dict

logger = logging.getLogger("summarizer.source")

MAX_MEDIA_BYTES = 200 * 1024 * 1024
_TYPE_TO_KIND = {
    "chat": "text", "text": "text", "ptt": "audio", "audio": "audio", "voice": "audio",
    "image": "image", "video": "video", "gif": "video", "ptv": "video",
}


class MediaUnavailableError(Exception):
    pass


class MediaTooLargeError(Exception):
    pass


@dataclass
class Target:
    message_id: str
    kind: str
    """text, audio, image, video, unsupported, or "" when the payload does not say."""
    text: str = ""
    duration: float = 0.0


def _clean_text(value: Any) -> str:
    """Message text, or "" for the small preview picture WhatsApp puts in the body of media messages."""
    text = value.strip() if isinstance(value, str) else ""
    return "" if whatsapp.is_file_data(text) else text


def describe(message: Dict[str, Any], message_id: str) -> Target:
    """Reads the kind, text and length out of a WAHA or whatsapp-web.js message."""
    data = as_dict(message.get("_data"))
    media = as_dict(message.get("media"))
    wa_type = str(data.get("type") or message.get("type") or "").lower()
    mimetype = str(media.get("mimetype") or data.get("mimetype") or message.get("mimetype") or "").lower()
    mimetype = mimetype.replace("application/ogg", "audio/ogg")  # some phones call a sound file like this
    has_media = bool(message.get("hasMedia") or media or mimetype)

    if wa_type == "sticker":
        kind = "unsupported"
    elif mimetype.split("/")[0] in ("audio", "image", "video"):
        kind = mimetype.split("/")[0]
    elif wa_type in _TYPE_TO_KIND:
        kind = _TYPE_TO_KIND[wa_type]
    elif wa_type or mimetype:
        kind = "unsupported"
    else:
        kind = ""

    caption = _clean_text(data.get("caption") or message.get("caption"))
    body = _clean_text(message.get("body") or data.get("body") or message.get("text"))
    if not kind and body and not has_media:
        kind = "text"
    try:
        duration = float(data.get("duration") or message.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return Target(message_id, kind, body if kind == "text" else (caption or body), duration)


def find_target(msg_payload: Dict[str, Any]) -> Optional[Target]:
    """The quoted message, or the command's own media when it was typed as a caption."""
    reply_to = as_dict(msg_payload.get("replyTo"))
    quoted = as_dict(as_dict(msg_payload.get("_data")).get("quotedMsg")) or as_dict(msg_payload.get("quotedMsg"))
    quoted_id = whatsapp.extract_quoted_message_id(msg_payload)
    if quoted_id or reply_to or quoted:
        merged = {**quoted, **{k: v for k, v in reply_to.items() if v}}
        merged["_data"] = {**quoted, **as_dict(reply_to.get("_data"))}
        return describe(merged, str(quoted_id or reply_to.get("id") or ""))
    if msg_payload.get("hasMedia"):
        target = describe(msg_payload, str(msg_payload.get("id") or ""))
        target.text = ""  # The caption is the command itself.
        return target
    return None


async def fetch_message(chat_id: str, message_id: str, session_name: str) -> Dict[str, Any]:
    """The full message from WAHA, which also downloads its media from WhatsApp."""
    client = whatsapp.get_http_client()
    chat = urllib.parse.quote(chat_id, safe="")
    for mid in whatsapp.message_id_variants(message_id):
        url = whatsapp.api_url(f"{session_name}/chats/{chat}/messages/{urllib.parse.quote(mid, safe='')}?downloadMedia=true")
        try:
            resp = await client.get(url, headers=whatsapp.get_headers(), timeout=120.0)
            if resp.status_code == 200 and isinstance(resp.json(), dict):
                return resp.json()
            logger.warning(f"WAHA returned HTTP {resp.status_code} for the message to summarize")
        except Exception as e:
            logger.warning(f"Could not fetch the message to summarize: {e!r}")
    return {}


async def download_media_file(message: Dict[str, Any], path: str) -> None:
    """Streams the media to disk, so a large video never sits in memory."""
    parts = urllib.parse.urlsplit(str(as_dict(message.get("media")).get("url") or ""))
    if not parts.path:
        raise MediaUnavailableError("WAHA has no file for this message")
    # Only WAHA's own address is ever contacted, whatever host the message names.
    url = f"{WAHA_URL}{parts.path}" + (f"?{parts.query}" if parts.query else "")
    size = 0
    async with whatsapp.get_http_client().stream("GET", url, headers=whatsapp.get_headers(), timeout=60.0) as resp:
        if resp.status_code != 200:
            raise MediaUnavailableError(f"WAHA returned HTTP {resp.status_code} for the file")
        with open(path, "wb") as f:
            async for block in resp.aiter_bytes(262144):
                size += len(block)
                if size > MAX_MEDIA_BYTES:
                    raise MediaTooLargeError()
                f.write(block)
    if not size or not os.path.getsize(path):
        raise MediaUnavailableError("The downloaded file is empty")
