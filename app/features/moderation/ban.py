"""
ban / حظر and unban / فك الحظر, as a reply to somebody's message: from now on the bot ignores this
person, or listens again. Groups need the "-" in front.
"""

import logging
from typing import Optional

from app import whatsapp
from app.core.phones import digits_of
from app.core.text import normalize_text
from app.database import (
    add_phone_to_blacklist,
    is_phone_right_hand,
    list_blacklist,
    remove_phone_from_blacklist_by_number,
    save_hidden_ids,
)
from app.messages.message import Message

logger = logging.getLogger("moderation")

ARABIC_WORDS = {"حظر": "ban", "فك الحظر": "unban"}


def _action(command: str) -> Optional[str]:
    """Returns "ban", "unban" or None. The Arabic words are also normal words, so they have to stand alone."""
    words = normalize_text(command).strip("!؟?.،, ")
    first_word = words.split(" ")[0]
    return first_word if first_word in ("ban", "unban") else ARABIC_WORDS.get(words)


async def answer(message: Message) -> bool:
    action = _action(message.command)
    if not action or not message.is_admin or (message.is_group and not message.has_dash):
        return False
    target = whatsapp.extract_quoted_target(message.payload)
    if not target:
        await message.reply_with(f"err_{action}_missing_target")
        return True

    person = await whatsapp.resolve_sender_identity(target, message.session)
    phone, ids = person["phone"], [i for i in (person["phone"], person["lid"], target) if i]
    bot = await whatsapp.get_bot_identity(message.session)
    if action == "ban" and (message.is_about_owner(*ids) or any(whatsapp.belongs_to(i, bot) for i in ids)):
        logger.warning("Nobody can ban the owner or the bot itself (tried by %s)", message.phone)
        return True
    if message.is_right_hand and any(map(is_phone_right_hand, ids)):
        logger.warning("Only the owner can %s a right hand (tried by %s)", action, message.phone)
        return True

    if person["lid"] and person["lid"] != phone:
        save_hidden_ids({person["lid"]: phone})  # a later "unban" has to find both
    if action == "unban":  # who is behind the hidden ids in the list? Maybe WhatsApp did not know it before
        numbers = [row["phone_number"] for row in list_blacklist()]
        await whatsapp.resolve_lids_to_phones(filter(whatsapp.looks_like_lid, numbers), message.session)
    for number in dict.fromkeys(map(digits_of, ids)):
        if action == "ban":
            hidden = " (LID)" if number == person["lid"] and number != phone else ""
            add_phone_to_blacklist(number, reason=f"Banned by Admin via WhatsApp reply{hidden}")
        else:
            remove_phone_from_blacklist_by_number(number)
    logger.info("%s: %s of %s", message.phone, action, phone)
    await message.reply_with(
        f"sys_{action}_confirmation",
        placeholders={"mention": phone, "phone": phone},
        mentions=[f"{phone}@c.us"] + ([target] if "@" in target else []),
    )
    return True
