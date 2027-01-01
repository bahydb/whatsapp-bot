"""
-kick (-اطرد), as a reply or with @mentions: removes members from the group.

Allowed for the owner, right hands and admins of the group; the bot has to be an admin too.
Nobody can kick the owner or the bot. Who tries to kick the owner gets the owner's own sticker.
"""

import base64
import logging
import re

from app import whatsapp
from app.bot_texts import get_bot_message_text, is_message_silent, read_command
from app.core.phones import digits_of
from app.database import get_setting
from app.messages.message import Message

logger = logging.getLogger("moderation")


def is_kick_command_trigger(text: str, is_group: bool = True) -> bool:
    """Only in groups. People may be mentioned before or after the word."""
    return is_group and bool(read_command("kick_member", re.sub(r"@\S+", " ", text or ""), is_group))


async def _send_owner_sticker(message: Message) -> None:
    sticker = get_setting("owner_protect_sticker", "") or ""
    if not sticker:
        return
    try:
        content = base64.b64decode(sticker.split(",", 1)[-1])
        await whatsapp.send_sticker(file_bytes=content, mimetype="image/webp", **message.address)
    except Exception as e:
        logger.error("Could not send the owner's sticker: %s", e)


async def _phone_of(jid: str, session: str) -> str:
    if "@lid" in jid:
        return (await whatsapp.resolve_sender_identity(jid, session))["phone"] or digits_of(jid)
    return digits_of(jid)


async def answer(message: Message) -> bool:
    if message.is_media or not is_kick_command_trigger(message.text, message.is_group):
        return False

    people = await message.people()
    others = [jid for jid in people if not message.is_about_owner(jid)]
    if len(others) < len(people):
        logger.info("%s tried to kick the owner in %s", message.phone or message.sender, message.chat_id)
        await _send_owner_sticker(message)
        if not others:
            return True

    rights = await whatsapp.get_group_admin_status(
        group_id=message.chat_id, user_phone=message.phone, user_lid=message.lid, user_raw=message.sender,
        session_name=message.session,
    )
    if not message.is_admin and not rights.get("is_user_group_admin"):
        logger.info("%s may not kick in %s", message.phone or message.sender, message.chat_id)
        return True
    if not rights.get("is_bot_group_admin"):
        await message.reply_with("err_bot_not_admin")
        return True
    bot = await whatsapp.get_bot_identity(message.session)
    others = [jid for jid in others if not whatsapp.belongs_to(jid, bot)]
    if not others or not await whatsapp.remove_group_participants(
        group_id=message.chat_id, target_jids=others, session_name=message.session
    ):
        return True

    if not is_message_silent("sys_kick_confirmation"):
        text, lines, mentions = get_bot_message_text("sys_kick_confirmation"), [], []
        for jid in others:
            phone = await _phone_of(jid, message.session)
            lines.append(text.replace("{mention}", phone).replace("{phone}", phone))
            mentions += [f"{phone}@c.us", jid]
        await message.reply("\n".join(lines), mentions=list(dict.fromkeys(mentions)))
    return True
