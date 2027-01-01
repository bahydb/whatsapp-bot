"""Who sent this message, who owns the bot, and which number is the bot itself?"""

import logging
import re
import time
from typing import Any, Dict

from app import whatsapp
from app.core.config import DEFAULT_ADMIN_PHONE, WAHA_SESSION
from app.core.phones import digits_of, normalize_phone
from app.database import get_setting
from app.whatsapp.client import api_url, get_headers
from app.whatsapp.ids import LID_CACHE, PHONE_TO_LID_CACHE, belongs_to, id_text, looks_like_lid, update_lid_cache
from app.whatsapp.incoming import as_dict, extract_mentioned_jids, extract_quoted_target

logger = logging.getLogger("whatsapp")

ADMIN_IDENTITY_CACHE: Dict[str, Dict[str, Any]] = {}
BOT_IDENTITY_CACHE: Dict[str, Dict[str, Any]] = {}
BOT_IDENTITY_SECONDS = 300


async def resolve_sender_identity(raw_sender: str, session_name: str = WAHA_SESSION) -> Dict[str, Any]:
    """Returns {"phone", "lid", "raw"} for any id. When the phone is unknown, "phone" holds the LID number."""
    raw = str(raw_sender or "").strip()
    digits = digits_of(raw)
    if not digits:
        return {"phone": "", "lid": None, "raw": raw}
    if digits in LID_CACHE:
        return {"phone": LID_CACHE[digits], "lid": digits, "raw": raw}
    if not looks_like_lid(raw):
        return {"phone": normalize_phone(raw) or digits, "lid": None, "raw": raw}
    phone = await whatsapp.resolve_lid_to_phone(digits, session_name)
    return {"phone": phone or normalize_phone(raw) or digits, "lid": digits, "raw": raw}


async def get_admin_identity(session_name: str = WAHA_SESSION, force_refresh: bool = False) -> Dict[str, Any]:
    """Returns the phone and the LID of the bot's owner (the owner's number is set in the dashboard)."""
    phone = normalize_phone(get_setting("admin_phone_number", DEFAULT_ADMIN_PHONE))
    cache_key = f"{phone}:{session_name}"
    if not force_refresh and cache_key in ADMIN_IDENTITY_CACHE:
        return ADMIN_IDENTITY_CACHE[cache_key]

    lid = PHONE_TO_LID_CACHE.get(phone)
    if phone and not lid:
        try:
            resp = await whatsapp.get_http_client().get(
                api_url(f"contacts/check-exists?phone={phone}&session={session_name}"),
                headers=get_headers(), timeout=2.0,
            )
            chat_id = resp.json().get("chatId", "") if resp.status_code == 200 else ""
            if "@lid" in chat_id:
                lid = digits_of(chat_id)
                update_lid_cache(lid, phone)
        except Exception as e:
            logger.debug("Could not look up the owner's LID: %s", e)

    ADMIN_IDENTITY_CACHE[cache_key] = {"phone": phone, "lid": lid}
    return ADMIN_IDENTITY_CACHE[cache_key]


async def get_bot_identity(session_name: str = WAHA_SESSION, force_refresh: bool = False) -> Dict[str, Any]:
    """Returns the bot's own {"id", "phone", "lid", "push_name"}. Remembered for 5 minutes."""
    known = BOT_IDENTITY_CACHE.get(session_name)
    if known and not force_refresh and time.time() - known["timestamp"] < BOT_IDENTITY_SECONDS:
        return known

    me = ((await whatsapp.get_sessions()).get("target_session") or {}).get("me") or {}
    bot = {
        "id": id_text(me.get("id")),
        "phone": normalize_phone(id_text(me.get("id"))),
        "lid": id_text(me.get("lid")),
        "push_name": str(me.get("pushName") or ""),
        "timestamp": time.time(),
    }
    if bot["id"]:  # nothing to remember while WhatsApp is still starting
        BOT_IDENTITY_CACHE[session_name] = bot
    return bot


async def is_bot_addressed(message: Dict[str, Any], session_name: str = WAHA_SESSION) -> bool:
    """Is a message meant for the bot: is it mentioned, called by name, or is this a reply to it?"""
    bot = await whatsapp.get_bot_identity(session_name)
    if any(belongs_to(jid, bot) for jid in (*extract_mentioned_jids(message), extract_quoted_target(message))):
        return True
    places = (message, as_dict(message.get("_data")))
    text = next((str(place[name]) for place in places for name in ("body", "text") if place.get(name)), "")
    names = ("bot", "البوت", bot.get("phone"), digits_of(bot.get("lid")), bot.get("push_name"))
    return bool(re.search(rf"@(?:{'|'.join(re.escape(name) for name in names if name)})(?!\w)", text, re.IGNORECASE))


async def name_of_bot_as_mention(text: str, session_name: str = WAHA_SESSION) -> str:
    """Writes "@bot" where somebody typed "@" and the bot's name, so the commands only have to know "@bot"."""
    name = (await whatsapp.get_bot_identity(session_name)).get("push_name")
    return re.sub(rf"@{re.escape(name)}(?!\w)", "@bot", text, flags=re.IGNORECASE) if name else text


async def normalize_chat_id(chat_id: str, session_name: str = WAHA_SESSION) -> str:
    """Private chats can arrive with a LID, but messages must be sent to the phone id, when it is known."""
    if chat_id and "@lid" in chat_id and "@g.us" not in chat_id:
        phone = await whatsapp.resolve_lid_to_phone(chat_id, session_name)
        if phone:
            return f"{phone}@c.us"
    return chat_id or ""


async def get_sender_name(message: Dict[str, Any], session_name: str = WAHA_SESSION) -> str:
    """Returns the name the sender shows in WhatsApp. Without a name: their number."""
    data = as_dict(message.get("_data"))
    sender = as_dict(data.get("sender"))
    names = [data.get("notifyName"), message.get("notifyName"), message.get("pushName"), data.get("pushName")]
    names += [sender.get("pushname"), sender.get("name"), sender.get("shortName")]
    jid = message.get("participant") or message.get("author") or message.get("from") or data.get("author") or data.get("from")
    if jid and not any(names):
        try:
            resp = await whatsapp.get_http_client().get(
                api_url("contacts"), params={"contactId": jid, "session": session_name}, headers=get_headers(), timeout=4.0
            )
            contact = as_dict(resp.json()) if resp.status_code == 200 and resp.content else {}
            names = [contact.get(n) for n in ("pushname", "name", "shortName", "verifiedName")]
        except Exception as e:
            logger.debug("Could not ask WhatsApp for the name of %s: %s", jid, e)
    return next((n.strip() for n in names if isinstance(n, str) and n.strip()), "") or digits_of(jid)
