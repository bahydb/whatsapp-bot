"""Sending: texts, stickers, pictures, videos, files. Also "typing..." and deleting a message."""

import asyncio
import base64
import logging
import re
import urllib.parse
from typing import Any, Dict, Optional

import httpx

from app import whatsapp
from app.core.config import WAHA_SESSION
from app.core.phones import normalize_phone
from app.database import get_setting
from app.whatsapp.client import answer_of, api_url, get_headers, is_ok
from app.whatsapp.incoming import message_id_variants

logger = logging.getLogger("whatsapp")

QUOTE_FIELDS = ("reply_to", "replyTo")


async def _post(endpoint: str, body: Dict[str, Any], optional_fields=(QUOTE_FIELDS,)) -> Dict[str, Any]:
    """Sends a request. When WhatsApp refuses it, tries again without the optional fields."""
    client = whatsapp.get_http_client()
    resp = await client.post(api_url(endpoint), headers=get_headers(), json=body)
    for fields in optional_fields:
        if is_ok(resp):
            break
        if any(f in body for f in fields):
            logger.warning("%s was refused (%s), trying again without %s", endpoint, resp.status_code, fields[0])
            body = {k: v for k, v in body.items() if k not in fields}
            resp = await client.post(api_url(endpoint), headers=get_headers(), json=body)
    if not is_ok(resp):
        logger.error("WhatsApp refused %s (%s): %s", endpoint, resp.status_code, resp.text[:200])
    return answer_of(resp)


async def _message_body(chat_id: str, session_name: str, reply_to: Optional[str], **fields) -> Dict[str, Any]:
    body = {"session": session_name, "chatId": await whatsapp.normalize_chat_id(chat_id, session_name), **fields}
    if reply_to:
        body.update(dict.fromkeys(QUOTE_FIELDS, reply_to))
    return body


def _file(file_bytes: bytes, filename: str, mimetype: str) -> Dict[str, str]:
    return {"mimetype": mimetype, "filename": filename, "data": base64.b64encode(file_bytes).decode("ascii")}


async def send_text(
    chat_id: str,
    text: str,
    session_name: str = WAHA_SESSION,
    reply_to: Optional[str] = None,
    mentions: Optional[list] = None,
) -> Dict[str, Any]:
    # A link preview makes WhatsApp slower, so it is only asked for when there is a link.
    has_link = bool(re.search(r"https?://", text))
    body = await _message_body(chat_id, session_name, reply_to, text=text, linkPreview=has_link)
    if mentions:
        body["mentions"] = mentions
    return await _post("sendText", body)


def tell_owner(text: str) -> bool:
    """
    Sends a text to the owner of the bot. Returns True when WhatsApp took it.
    This is for work in a helper thread, where the shared connections of the other functions cannot be used.
    """
    owner = normalize_phone(get_setting("admin_phone_number", "") or "")
    if not owner:
        return False
    body = {"session": WAHA_SESSION, "chatId": f"{owner}@c.us", "text": text}
    try:
        return is_ok(httpx.post(api_url("sendText"), headers=get_headers(), json=body, timeout=10.0))
    except httpx.HTTPError as e:
        logger.warning("Could not send a text to the owner: %s", e)
        return False


async def send_sticker(
    chat_id: str,
    file_bytes: bytes,
    mimetype: str = "image/webp",
    session_name: str = WAHA_SESSION,
    reply_to: Optional[str] = None,
    sticker_audio: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    body = await _message_body(chat_id, session_name, reply_to, file=_file(file_bytes, "sticker.webp", mimetype))
    if sticker_audio:
        body["stickerAudio"] = sticker_audio
    return await _post("sendSticker", body, optional_fields=(QUOTE_FIELDS, ("stickerAudio",)))


async def _send_media(endpoint, chat_id, file, caption, session_name, reply_to) -> Dict[str, Any]:
    body = await _message_body(chat_id, session_name, reply_to, file=file)
    if caption:
        body["caption"] = caption
    return await _post(endpoint, body)


async def send_image(
    chat_id: str, file_bytes: bytes, filename: str, mimetype: str, caption: Optional[str] = None,
    session_name: str = WAHA_SESSION, reply_to: Optional[str] = None,
) -> Dict[str, Any]:
    return await _send_media("sendImage", chat_id, _file(file_bytes, filename, mimetype), caption, session_name, reply_to)


async def send_file(
    chat_id: str, file_bytes: bytes, filename: str, mimetype: str, caption: Optional[str] = None,
    session_name: str = WAHA_SESSION, reply_to: Optional[str] = None,
) -> Dict[str, Any]:
    return await _send_media("sendFile", chat_id, _file(file_bytes, filename, mimetype), caption, session_name, reply_to)


async def send_video(
    chat_id: str, file_bytes: bytes, filename: str = "video.mp4", mimetype: str = "video/mp4",
    caption: Optional[str] = None, session_name: str = WAHA_SESSION, reply_to: Optional[str] = None,
) -> Dict[str, Any]:
    """Videos are big: this waits longer, sends only once, and never raises an error."""
    body = await _message_body(chat_id, session_name, reply_to, file=_file(file_bytes, filename, mimetype))
    if caption:
        body["caption"] = caption
    try:
        resp = await whatsapp.get_http_client().post(
            api_url("sendVideo"), headers=get_headers(), json=body, timeout=120.0
        )
        if not is_ok(resp):
            logger.error("WhatsApp refused the video (%s): %s", resp.status_code, resp.text)
        return answer_of(resp)
    except Exception as e:
        logger.error("Could not send the video: %s", e)
        return {"status_code": 500, "data": {"error": str(e)}}


async def _typing(endpoint: str, chat_id: str, session_name: str) -> None:
    """Only for show, so a failure is ignored."""
    try:
        chat = await whatsapp.normalize_chat_id(chat_id, session_name)
        await whatsapp.get_http_client().post(
            api_url(endpoint), headers=get_headers(), json={"session": session_name, "chatId": chat}, timeout=2.0
        )
    except Exception as e:
        logger.debug("%s failed: %s", endpoint, e)


async def send_typing(chat_id: str, session_name: str = WAHA_SESSION) -> None:
    await _typing("startTyping", chat_id, session_name)


async def keep_typing(chat_id: str, session_name: str = WAHA_SESSION) -> None:
    """Shows "typing…" until this task is cancelled. WhatsApp hides it by itself after a while."""
    while True:
        await whatsapp.send_typing(chat_id, session_name=session_name)
        await asyncio.sleep(20)


async def stop_typing(chat_id: str, session_name: str = WAHA_SESSION) -> None:
    await _typing("stopTyping", chat_id, session_name)


async def delete_message(chat_id: str, message_id: str, session_name: str = WAHA_SESSION) -> Dict[str, Any]:
    """Deletes a message for everyone."""
    if not chat_id or not message_id:
        return {"status_code": 400, "error": "missing chat_id or message_id"}
    chat = urllib.parse.quote(await whatsapp.normalize_chat_id(chat_id, session_name), safe="")
    status, problem = 500, ""
    for one_id in message_id_variants(message_id):
        path = f"{session_name}/chats/{chat}/messages/{urllib.parse.quote(one_id, safe='')}"
        try:
            resp = await whatsapp.get_http_client().delete(api_url(path), headers=get_headers(), timeout=8.0)
            if resp.status_code in (200, 201, 204):
                return {"status_code": resp.status_code, "message_id": one_id}
            status, problem = resp.status_code, resp.text
        except Exception as e:
            problem = str(e)
    logger.warning("Could not delete %s (%s): %s", message_id, status, problem[:200])
    return {"status_code": status, "error": problem}
