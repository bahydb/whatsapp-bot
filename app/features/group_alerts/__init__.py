"""
Tells the owner in a private message when somebody adds the bot to a group.

Every group gets one alert, also when several workers of the bot see the same event.
"""

import logging
from datetime import datetime
from typing import Any, Dict

from app import whatsapp
from app.bot_texts import send_bot_message
from app.core.config import TIMEZONE
from app.database import claim_group_alert, get_setting, is_group_alerted, record_group_leave
from app.features.group_alerts.events import JOINED, LEFT, group_id_of, what_happened_to_bot
from app.whatsapp import as_dict

logger = logging.getLogger("group_alerts")


async def check(event_name: str, event: Dict[str, Any], session: str) -> None:
    """Looks at every event: did the bot join or leave a group, or is this a group we never saw?"""
    payload = as_dict(event.get("payload"))
    group_id = group_id_of(payload)
    if not group_id:
        return
    change = await what_happened_to_bot(event_name, event, session)
    if change == LEFT:
        logger.info("The bot is no longer in group %s", group_id)
        record_group_leave(group_id)  # being added again is news
        return
    if is_group_alerted(group_id):
        return
    is_message = event_name in (None, "", "message")
    if change == JOINED or (is_message and await _knows_older_groups(session)):
        await send_group_alert(group_id, payload, session)


async def _knows_older_groups(session: str) -> bool:
    """With a new number, the groups it is already in are read first (app/startup.py). Until then, nothing is new."""
    phone = (await whatsapp.get_bot_identity(session))["phone"]
    return bool(phone) and get_setting("groups_read_for") == phone


async def send_group_alert(group_id: str, payload: Dict[str, Any], session: str) -> None:
    group, data = as_dict(payload.get("group")), as_dict(payload.get("_data"))
    name = group.get("subject") or group.get("name") or as_dict(data.get("chat")).get("name") or payload.get("chatName")
    name = name or await whatsapp.get_group_name(group_id, session) or "مجموعة بدون اسم"

    people = (data.get("author"), data.get("participant"), payload.get("author"), payload.get("participant"), data.get("from"))
    person = next(filter(None, map(whatsapp.id_text, people)), "")
    phone = (await whatsapp.resolve_sender_identity(person, session))["phone"]
    added_by = f"+{phone}" if phone else person or "رقم غير محدد / رابط دعوة"

    if not claim_group_alert(group_id, name, added_by):  # another worker was faster
        return
    owner = (await whatsapp.get_admin_identity(session))["phone"]
    if not owner:
        logger.warning("The bot was added to %s, but the owner's number is not set", group_id)
        return
    now = datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")
    await send_bot_message(
        chat_id=f"{owner}@c.us", key="sys_group_alert", session_name=session,
        placeholders={"group_name": name, "group_id": group_id, "added_by": added_by, "time": now},
    )
    logger.info("Told the owner about the new group %s", group_id)
