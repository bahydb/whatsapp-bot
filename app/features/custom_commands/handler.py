"""Answers a message with the custom command that fits, if there is one."""

import logging
from typing import Any, Dict, List, Optional

from app import whatsapp
from app.core.config import ASSETS_DIR
from app.database import get_active_commands, get_setting
from app.features.custom_commands.answers import format_copy_command, pick_random_response
from app.features.custom_commands.countdown import format_countdown
from app.features.custom_commands.matching import as_typed, find_matching_command
from app.features.stickers import add_our_name
from app.messages.message import Message

logger = logging.getLogger("custom_commands")

PERSON_WORDS = ("{mention}", "{target}", "{phone}")  # replaced by the person who was replied to
FILE_TYPES = ("sticker", "image", "document")
WITH_SETTINGS = ("countdown", "copy_command", "echo")  # their saved text is a small list of settings


async def answer(message: Message) -> bool:
    if message.is_media:
        return False
    is_bot_addressed = await whatsapp.is_bot_addressed(message.payload, message.session)
    if message.is_group and not (message.is_admin or is_bot_addressed or get_setting("reply_in_groups", "0") == "1"):
        return False
    who = [*message.sender_ids, message.chat_id]  # "allowed numbers" may also hold the id of a group
    text = await whatsapp.name_of_bot_as_mention(message.text, message.session)
    command = find_matching_command(text, get_active_commands(), is_bot_addressed, who, message.is_admin)
    if not command:
        return False
    logger.info("Custom command #%s in %s", command["id"], message.chat_id)
    await send_answer(command, message)
    return True


async def send_answer(command: Dict[str, Any], message: Message) -> None:
    kind = (command.get("response_type") or "text").lower().strip()
    text = command.get("response_text") or ""
    if kind not in WITH_SETTINGS:
        text = pick_random_response(text)

    # Which message do we reply to? Some commands answer the message that the sender replied to.
    about_quoted = command.get("target_quoted") == 1
    reply_to = whatsapp.extract_quoted_message_id(message.payload) if about_quoted else None
    if not reply_to and command.get("reply_to_message", 1) == 1:
        reply_to = message.id
    address = {**message.address, "reply_to": reply_to}

    mentions: List[str] = []
    target = whatsapp.extract_quoted_target(message.payload)
    if target and (about_quoted or any(word in text for word in PERSON_WORDS)):
        person = await whatsapp.resolve_sender_identity(target, message.session)
        phone, lid = person["phone"], person["lid"]
        mentions = list(dict.fromkeys(filter(None, (
            phone and f"{phone}@c.us", lid and f"{lid}@lid", target if "@" in target else "",
        ))))
        if phone:
            text = text.replace("{mention}", f"@{phone}").replace("{target}", f"@{phone}").replace("{phone}", phone)

    if kind in FILE_TYPES and command.get("filename"):
        await _send_file(kind, command, text, address)
        return
    typed = as_typed(message.without_dash, command["matched_trigger"])
    if kind == "countdown":
        text = format_countdown(text)
    elif kind in ("copy_command", "echo"):
        text = format_copy_command(text, typed)
    else:
        text = text.replace("{command}", typed).replace("{input}", message.without_dash)
    if text:
        await whatsapp.send_text(text=text, mentions=mentions or None, **address)


def file_kind(mimetype: str, filename: str = "") -> str:
    """Picks how WhatsApp should send a file from the media library."""
    mime = (mimetype or "").lower()
    if mime == "image/webp" or filename.lower().endswith(".webp"):
        return "sticker"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("image/"):
        return "image"
    return "document"


async def send_saved_file(
    kind: str,
    filename: str,
    mimetype: Optional[str],
    original_name: str,
    caption: str,
    address: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Sends a file from ASSETS_DIR as a sticker, image, video or document. Returns None if the file is missing."""
    path = ASSETS_DIR / filename
    if not path.exists():
        logger.error("Saved media file is gone: %s", path)
        return None
    content = path.read_bytes()
    if kind == "sticker":
        return await whatsapp.send_sticker(
            file_bytes=add_our_name(content), mimetype=mimetype or "image/webp", **address
        )
    mimetype = mimetype or ("image/jpeg" if kind == "image" else "video/mp4" if kind == "video" else "application/pdf")
    if kind == "video" or (kind == "image" and mimetype.startswith("video/")):
        send = whatsapp.send_video
    elif kind == "image":
        send = whatsapp.send_image
    else:
        send = whatsapp.send_file
    return await send(
        file_bytes=content, filename=original_name or path.name, mimetype=mimetype,
        caption=caption or None, **address,
    )


async def _send_file(kind: str, command: Dict[str, Any], caption: str, address: Dict[str, Any]) -> None:
    result = await send_saved_file(
        kind, command["filename"], command.get("mimetype"),
        command.get("original_name") or "", caption, address,
    )
    if result is None:
        logger.error("The file of custom command #%s is gone: %s", command["id"], ASSETS_DIR / command["filename"])
