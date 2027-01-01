"""
-delete (-del, -احذفها), as a reply: deletes the message.

Everybody may delete messages of the bot. Other messages: only the owner and the admins of the
group, and the bot has to be an admin of the group too.
"""

import logging

from app import whatsapp
from app.bot_texts import read_command
from app.core.phones import phones_match
from app.messages.message import Message
from app.whatsapp import as_dict

logger = logging.getLogger("moderation")


def is_delete_message_trigger(text: str, is_group: bool = True) -> bool:
    return bool(read_command("delete_message", text, is_group))


async def is_message_of_bot(message: Message, quoted_id: str) -> bool:
    """Did the bot write the message that was replied to?"""
    payload = message.payload
    reply_to, data = as_dict(payload.get("replyTo")), as_dict(payload.get("_data"))
    quoted = as_dict(data.get("quotedMsg")) or as_dict(payload.get("quotedMsg"))
    places = (quoted, as_dict(quoted.get("id")), reply_to, as_dict(as_dict(reply_to.get("_data")).get("id")))
    if quoted_id.startswith("true_") or any(place.get("fromMe") is True for place in places):
        return True

    author = whatsapp.extract_quoted_target(payload)
    bot = await whatsapp.get_bot_identity(message.session)
    if author and whatsapp.belongs_to(author, bot):
        return True
    if author and "@lid" in author:
        phone = await whatsapp.resolve_lid_to_phone(author, message.session)
        if phone and phones_match(phone, bot.get("phone")):
            return True
    # In private chats nothing says who wrote it, but the short ids of the bot's messages start with 3EB0.
    return not message.is_group and "_3EB0" in quoted_id


async def answer(message: Message) -> bool:
    if message.is_media or not is_delete_message_trigger(message.text, message.is_group):
        return False
    quoted_id = whatsapp.extract_quoted_message_id(message.payload)
    if not quoted_id:
        return True

    of_bot = await is_message_of_bot(message, quoted_id)
    rights = {}
    if message.is_group:
        rights = await whatsapp.get_group_admin_status(
            group_id=message.chat_id, user_phone=message.phone, user_lid=message.lid, user_raw=message.sender,
            session_name=message.session,
        )
    bot_is_admin = rights.get("is_bot_group_admin")
    if of_bot:
        if quoted_id.startswith("false_"):
            quoted_id = "true_" + quoted_id[6:]
    else:
        if not message.is_group or not (message.is_owner or rights.get("is_user_group_admin")):
            logger.info("%s may not delete this message in %s", message.phone or message.sender, message.chat_id)
            return True
        if not bot_is_admin:
            await message.reply_with("err_bot_not_admin")
            return True

    await whatsapp.delete_message(chat_id=message.chat_id, message_id=quoted_id, session_name=message.session)
    if bot_is_admin and message.id:  # the command itself disappears too
        await whatsapp.delete_message(chat_id=message.chat_id, message_id=message.id, session_name=message.session)
    return True
