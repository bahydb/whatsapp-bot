"""
-منشن الكل (-all, -everyone), alone or with an announcement: mentions everybody in the group.

Allowed for the owner, right hands and the numbers in MENTION_ALL_WHITELIST (.env), or for all
members when that is switched on in the dashboard.
"""

import logging
import os
import re
from typing import Dict, Optional

from app import whatsapp
from app.bot_texts import get_command_words, is_command_enabled
from app.core.config import DEFAULT_ADMIN_PHONE
from app.core.phones import digits_of, phones_match
from app.core.text import normalize_text, split_leading_dash
from app.database import get_setting
from app.messages.message import Message
from app.whatsapp import as_dict, id_text

logger = logging.getLogger("group_mentions")

ALSO_ALLOWED = [n.strip() for n in f"{os.getenv('MENTION_ALL_WHITELIST', '')},{DEFAULT_ADMIN_PHONE}".split(",") if n.strip()]


def read_announcement(text: str) -> Optional[str]:
    """Returns the text behind the command ("" when there is none). None: this is not the command."""
    has_dash, clean = split_leading_dash(text)
    if not has_dash or not is_command_enabled("mention_all"):
        return None
    words = {word.replace("_", " ") for word in get_command_words("mention_all")}
    for gap in re.finditer(r"[\s:،,\-!؟?.]+|$", clean[:60]):
        if normalize_text(clean[:gap.start()].replace("_", " ")) in words:
            return clean[gap.end():].strip()
    return None


async def may_mention_all(message: Message) -> bool:
    if message.is_admin or get_setting("mention_all_allow_all_members", "0") == "1":
        return True
    data = as_dict(message.payload.get("_data"))
    ids = [*message.sender_ids, as_dict(data.get("id")).get("participant")]
    ids += [data.get(name) for name in ("author", "participant", "from", "sender", "pn")]
    if message.lid:
        ids.append(await whatsapp.resolve_lid_to_phone(message.lid, message.session))
    return any(phones_match(id_text(jid), number) for jid in ids if jid for number in ALSO_ALLOWED)


async def mention_ids(members, session: str) -> Dict[str, str]:
    """Returns {number: id} for a list of members. The text needs "@number", WhatsApp needs the id."""
    phones = await whatsapp.resolve_lids_to_phones((m for m in members if "@lid" in m), session)
    found = {}
    for member in members:
        number = digits_of(phones.get(member) or member)
        if number:
            found[number] = f"{number}@lid" if "@lid" in member and not phones.get(member) else f"{number}@c.us"
    return found


async def answer(message: Message) -> bool:
    announcement = read_announcement(message.text) if message.is_group else None
    if announcement is None:
        return False
    if not await may_mention_all(message):
        logger.info("%s may not mention everybody in %s", message.phone or message.sender, message.chat_id)
        return True

    members = await whatsapp.get_group_participants(message.chat_id, session_name=message.session)
    bot = await whatsapp.get_bot_identity(message.session)
    people = await mention_ids([m for m in members if not whatsapp.belongs_to(m, bot)], message.session)
    if not people:
        logger.warning("Nobody to mention in %s", message.chat_id)
        return False
    text = "\n\n".join(filter(None, ("📢 *@all*", announcement, " ".join(f"@{number}" for number in people))))
    quoted = whatsapp.extract_quoted_message_id(message.payload)
    sent = await whatsapp.send_text(
        chat_id=message.chat_id, text=text, session_name=message.session, reply_to=quoted or message.id,
        mentions=list(people.values()),
    )
    return sent.get("status_code") in (200, 201)
