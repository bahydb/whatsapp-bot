"""
Every text the bot can send: finding the current wording, checking the silence switches, sending it.

The dashboard saves changes under these setting names:
    msg_text_<key>            the changed text
    msg_silent_<key>          "1" = never send this one
    msg_silent_all_error      "1" = send no error messages at all
    msg_silent_all_system     "1" = send no confirmations at all
"""

import logging
import re
from typing import Any, Dict, List, Optional

from app import whatsapp
from app.bot_texts.definitions import BotMessage
from app.bot_texts.texts.groups_and_help import GROUPS_AND_HELP_TEXTS
from app.bot_texts.texts.media import MEDIA_TEXTS
from app.bot_texts.texts.moderation import MODERATION_TEXTS
from app.bot_texts.texts.voice_and_summary import VOICE_AND_SUMMARY_TEXTS
from app.core.config import WAHA_SESSION
from app.core.text import split_leading_dash
from app.database import get_setting

logger = logging.getLogger("bot_texts")

ARABIC_LETTER = re.compile(r"[\u0600-\u06FF]")

BOT_MESSAGES_REGISTRY: Dict[str, BotMessage] = {
    m.key: m for m in (*MODERATION_TEXTS, *MEDIA_TEXTS, *VOICE_AND_SUMMARY_TEXTS, *GROUPS_AND_HELP_TEXTS)
}

# Older names of some texts: a change may still be saved under them.
MESSAGE_KEY_ALIASES = {m.legacy_setting_key: m.key for m in BOT_MESSAGES_REGISTRY.values() if m.legacy_setting_key}


def normalize_message_key(key: str) -> str:
    """Returns the main key of a text, also when another name is given."""
    clean = str(key).strip()
    return MESSAGE_KEY_ALIASES.get(clean, clean)


def _saved(*names: Optional[str]) -> Optional[str]:
    """Returns the first of these settings that has a value."""
    for name in dict.fromkeys(n for n in names if n):
        value = get_setting(name)
        if value is not None:
            return str(value)
    return None


def is_message_silent(key: str) -> bool:
    """Is this text switched off, alone or together with its whole section?"""
    main_key = normalize_message_key(key)
    message = BOT_MESSAGES_REGISTRY.get(main_key)
    if message:
        section = message.category.value
    else:
        section = {"err_": "error", "sys_": "system"}.get(main_key.lower()[:4])
    if section and get_setting(f"msg_silent_all_{section}", "0") == "1":
        return True

    older = message.legacy_setting_key if message else None
    return _saved(f"msg_silent_{main_key}", f"msg_silent_{key}", older and f"msg_silent_{older}") == "1"


def get_bot_message_text(key: str, default: Optional[str] = None, lang: str = "ar") -> str:
    """
    Returns the wording to send: the one changed in the dashboard, else `default`, else our own.
    For lang="en" a changed text only counts when it has no Arabic letters.
    """
    main_key = normalize_message_key(key)
    message = BOT_MESSAGES_REGISTRY.get(main_key)
    older = message.legacy_setting_key if message else None
    places = (f"msg_text_{main_key}", f"msg_text_{key}", key, older)

    if lang == "en" and message and message.default_text_en:
        english = _saved(f"msg_text_en_{main_key}")
        if english is not None:
            return english
        for name in places:
            text = _saved(name) or ""
            if text.strip() and text.strip() != message.default_text.strip() and not ARABIC_LETTER.search(text):
                return text
        return message.default_text_en

    changed = _saved(*places)
    if changed is not None:
        return changed
    if default is not None:
        return default
    return message.default_text if message else ""


async def send_bot_message(
    chat_id: str,
    key: str,
    placeholders: Optional[Dict[str, Any]] = None,
    session_name: str = WAHA_SESSION,
    reply_to: Optional[str] = None,
    mentions: Optional[List[str]] = None,
    default_text: Optional[str] = None,
    lang: str = "ar",
) -> Optional[Dict[str, Any]]:
    """Sends one of the texts, unless it is silenced. `placeholders` fills in the {words} inside it."""
    if is_message_silent(key):
        logger.info("Text '%s' is silenced, nothing was sent to %s.", key, chat_id)
        return None
    text = get_bot_message_text(key, default=default_text, lang=lang)
    if not text:
        return None
    for name, value in (placeholders or {}).items():
        text = text.replace(f"{{{name}}}", str(value))
    return await whatsapp.send_text(
        chat_id=chat_id, text=text, session_name=session_name, reply_to=reply_to, mentions=mentions
    )


def detect_command_language(text: Optional[str]) -> str:
    """Was the command written in Arabic ("ar") or in English ("en")? Looks at its first word."""
    words = split_leading_dash(re.sub(r"@\S+", " ", str(text or "")))[1].split()
    if not words or ARABIC_LETTER.search(words[0]):
        return "ar"
    if re.search(r"[A-Za-z]", words[0]):
        return "en"
    return "ar" if ARABIC_LETTER.search(" ".join(words)) else "en"
