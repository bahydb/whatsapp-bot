"""
Every group can have its own mention lists. Admins make them, all members can use them:

    -add @user1 @user2 family     makes the list "family", or adds these members to it
    -remove @user1 family         takes members out (an empty list disappears)
    -delete family                deletes the list
    -family                       mentions everybody in it
"""

import logging
import re
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from app import whatsapp
from app.bot_texts import BUILTIN_COMMANDS_REGISTRY, get_command_words, is_command_enabled
from app.core.phones import canonicalize_member_jid
from app.core.text import normalize_text, split_leading_dash
from app.database import (
    delete_group_mention_list,
    get_active_commands,
    get_group_mention_list,
    remove_members_from_group_mention_list,
    upsert_group_mention_list,
)
from app.features.custom_commands.triggers import parse_triggers
from app.features.group_mentions.mention_all import mention_ids
from app.messages.message import Message

logger = logging.getLogger("group_mentions")

ACTIONS = ("add", "remove", "delete")
OTHER_RESERVED_WORDS = {"ban", "unban", "right hand", "righthand", "guess", "bot", "البوت"}


Reply = Tuple[str, Dict[str, Any]]  # the name of the text to send, and the values for its {placeholders}


class ListCommand(NamedTuple):
    action: str
    name: str  # as typed
    key: str  # in simple spelling: this is how the list is saved
    members: List[str]


def parse_list_command(text: str, payload: Dict[str, Any]) -> Optional[ListCommand]:
    """Reads "-add @user1 @user2 family". Returns None for other messages."""
    has_dash, clean = split_leading_dash(text)
    action, rest = (clean.split(maxsplit=1) + ["", ""])[:2]
    if not has_dash or action.lower() not in ACTIONS:
        return None
    name = " ".join(split_leading_dash(re.sub(r"@\S+", " ", rest))[1].split())
    return ListCommand(action.lower(), name, normalize_text(name), whatsapp.extract_mentioned_jids(payload, text))


def is_name_taken(key: str) -> bool:
    """A list cannot have the name of a command, because "-name" would then mean two things."""
    if normalize_text(key).split(" ")[0] in (*ACTIONS, "guess") or key in OTHER_RESERVED_WORDS:
        return True
    if any(key in get_command_words(command) for command in BUILTIN_COMMANDS_REGISTRY):
        return True
    words = (trigger.word for c in get_active_commands() for trigger in parse_triggers(c.get("triggers")))
    return any(key in (word, word.lstrip("-").strip()) for word in words)


async def _with_phones(members: List[str], session: str, keep_lids: bool) -> List[str]:
    """Replaces hidden ids by phone ids when WhatsApp knows the number."""
    phones = await whatsapp.resolve_lids_to_phones((m for m in members if "@lid" in m), session)
    result = []
    for member in members:
        phone = phones.get(member)
        result += [member] if keep_lids or not phone else []
        result += [canonicalize_member_jid(phone)] if phone else []
    return list(dict.fromkeys(result))


async def _add(command: ListCommand, message: Message) -> Reply:
    if not command.key or not command.members:
        return "err_mention_list_format", {}
    if not get_group_mention_list(message.chat_id, command.key) and is_name_taken(command.key):
        return "err_mention_list_duplicate", {}
    members = await _with_phones(command.members, message.session, keep_lids=False)
    everybody, added, is_new = upsert_group_mention_list(
        group_id=message.chat_id, name_norm=command.key, name_display=command.name, new_members=members
    )
    text = "sys_mention_list_created" if is_new else "sys_mention_list_updated"
    return text, {"added": added, "count": len(everybody)}


async def _remove(command: ListCommand, message: Message) -> Reply:
    if not command.key or not command.members:
        return "err_mention_list_remove_format", {}
    members = await _with_phones(command.members, message.session, keep_lids=True)
    left, removed, is_gone = remove_members_from_group_mention_list(
        group_id=message.chat_id, name_norm=command.key, members_to_remove=members
    )
    if left is None:
        return "err_mention_list_not_found", {}
    if not removed:
        return "err_mention_list_member_not_found", {}
    text = "sys_mention_list_emptied" if is_gone else "sys_mention_list_removed_members"
    return text, {"removed": removed, "count": len(left)}


async def _delete(command: ListCommand, message: Message) -> Reply:
    if not command.key:
        return "err_mention_list_delete_format", {}
    was_there = delete_group_mention_list(message.chat_id, command.key)
    return "sys_mention_list_deleted" if was_there else "err_mention_list_not_found", {}


async def _mention(message: Message) -> bool:
    """-family: mentions everybody in the list. Returns False when there is no such list."""
    name = normalize_text(message.without_dash)
    saved = get_group_mention_list(message.chat_id, name) or get_group_mention_list(message.chat_id, name.rstrip("!؟?.،, "))
    people = await mention_ids(saved["members"], message.session) if saved else {}
    if not people:
        return False
    quoted = whatsapp.extract_quoted_message_id(message.payload)
    await whatsapp.send_text(
        chat_id=message.chat_id, text=" ".join(f"@{number}" for number in people), session_name=message.session,
        reply_to=quoted or message.id, mentions=list(people.values()),
    )
    return True


async def answer(message: Message) -> bool:
    if not message.is_group or not message.has_dash or message.is_media or not is_command_enabled("group_mention_lists"):
        return False
    command = parse_list_command(message.text, message.payload)
    if not command:
        return await _mention(message)
    if message.is_admin:
        text, values = await {"add": _add, "remove": _remove, "delete": _delete}[command.action](command, message)
        await message.reply_with(text, placeholders={"name_display": command.name, **values})
    else:
        logger.info("Only admins can change mention lists (tried by %s)", message.phone or message.sender)
    return True
