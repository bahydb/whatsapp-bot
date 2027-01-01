"""
-add right hand / -remove right hand, as a reply or with @mentions. Only for the owner, in groups.

A right hand may use the admin commands of the bot.
"""

import logging
import re
from typing import Optional

from app import whatsapp
from app.bot_texts import get_bot_message_text, is_message_silent
from app.core.text import split_leading_dash
from app.database import add_right_hand_number, get_right_hand_numbers_list, remove_right_hand_number
from app.messages.message import Message

logger = logging.getLogger("moderation")


def parse_right_hand_command(text: str) -> Optional[str]:
    """Returns "add", "remove" or None."""
    has_dash, clean = split_leading_dash(re.sub(r"@\S+", " ", text or ""))
    words = clean.lower().split()
    if has_dash and words[:1] in (["add"], ["remove"]) and " ".join(words[1:]) in ("right hand", "righthand", "right_hand"):
        return words[0]
    return None


async def answer(message: Message) -> bool:
    action = parse_right_hand_command(message.text)
    if not action or not message.is_group or message.is_media:
        return False
    if not message.is_owner:
        logger.info("Only the owner can choose right hands (tried by %s)", message.phone or message.sender)
        return True
    people = await message.people()
    if not people:
        await message.reply_with("err_righthand_missing_target")
        return True

    # Who is behind the hidden ids in the list? Maybe WhatsApp did not know it before.
    await whatsapp.resolve_lids_to_phones(filter(whatsapp.looks_like_lid, get_right_hand_numbers_list()), message.session)
    phones = [(await whatsapp.resolve_sender_identity(jid, message.session))["phone"] for jid in people]
    phones = list(dict.fromkeys(filter(None, phones)))
    changed = [p for p in phones if (add_right_hand_number if action == "add" else remove_right_hand_number)(p)]
    key, already = {
        "add": ("sys_righthand_added", "is already a Right Hand"),
        "remove": ("sys_righthand_removed", "is not in Right Hand"),
    }[action]
    if is_message_silent(key):
        return True

    lines = []
    if changed:
        names, everybody = (" ".join(f"@{p}" for p in people) for people in (changed, get_right_hand_numbers_list()))
        text = get_bot_message_text(key)
        for word, value in {"count": len(changed), "added": names, "removed": names, "list": everybody}.items():
            text = text.replace(f"{{{word}}}", str(value))
        lines.append(text)
    lines += [f"@{phone} {already}" for phone in phones if phone not in changed]
    await message.reply("\n".join(lines) or "⚠️ No changes made.", mentions=[f"{phone}@c.us" for phone in phones])
    return True
