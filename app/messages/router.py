"""
What happens with every message.

The features below are asked one after the other. The first one that says "this was for me"
(returns True) ends it, so the order matters: the built-in commands come before the custom ones.
"""

import logging
from typing import Any, Dict

from app.core.config import WAHA_SESSION
from app.database import get_setting
from app.features import (
    custom_commands,
    downloads,
    group_alerts,
    help_menu,
    media_storage,
    stickers,
    summaries,
    transcription,
)
from app.features.group_mentions import mention_all, mention_lists
from app.features.help_menu import ping
from app.features.moderation import ban, delete, kick, right_hand
from app.messages.message import read_message

logger = logging.getLogger("messages")

FEATURES = (
    ban,
    media_storage,
    mention_all,
    delete,
    kick,
    right_hand,
    mention_lists,
    downloads,
    stickers,
    transcription,
    summaries,
    help_menu,
    custom_commands,
    ping,  # last: a custom command may also be called "ping"
)


async def process_incoming_message(event: Dict[str, Any]) -> None:
    """Handles one event from WAHA: a message, or something that happened in a group."""
    try:
        if get_setting("bot_enabled", "1") != "1":
            return
        name = event.get("event")
        session = event.get("session") or get_setting("waha_session") or WAHA_SESSION
        payload = event.get("payload") or (event if "from" in event else {})

        await group_alerts.check(name, event, session)
        if name not in (None, "", "message"):
            return
        message = await read_message(payload, session)
        if not message:
            return
        for feature in FEATURES:
            if await feature.answer(message):
                logger.info("%s answered a message in %s", feature.__name__, message.chat_id)
                return
    except Exception as e:
        logger.exception("Could not handle a message: %s", e)
