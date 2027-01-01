"""Sends due scheduled messages, claiming each occurrence once before sending."""

import asyncio
import logging
import random
from datetime import datetime
from typing import Any, Dict, List, Optional

from app import whatsapp
from app.core.config import WAHA_SESSION
from app.database import get_setting
from app.features.custom_commands.answers import pick_random_response
from app.features.custom_commands.handler import file_kind, send_saved_file
from app.features.scheduled_messages import store
from app.features.scheduled_messages.times import local_now, next_timestamp

logger = logging.getLogger("scheduled_messages")

MAX_LATE_SECONDS = 60 * 60  # messages older than 60 minutes are skipped and marked "missed"
CHAT_PAUSE_SECONDS = (2.0, 4.0)  # many messages at the same moment look like spam to WhatsApp


def _accepted(answer: Optional[Dict[str, Any]]) -> bool:
    return isinstance(answer, dict) and answer.get("status_code") in (200, 201)


async def send_one(row: Dict[str, Any], chat_id: str) -> bool:
    """Sends one scheduled message (text and/or file) to one chat. Returns True if WhatsApp accepted it."""
    text = pick_random_response(row.get("text") or "").strip()
    filename = row.get("media_filename") or ""
    address = {"chat_id": chat_id, "session_name": WAHA_SESSION}
    try:
        if filename:
            kind = file_kind(row.get("media_mimetype") or "", filename)
            answer = await send_saved_file(
                kind, filename, row.get("media_mimetype"), row.get("media_name") or "",
                "" if kind == "sticker" else text, address,
            )
            if not _accepted(answer):
                return False
            if kind == "sticker" and text:
                return _accepted(await whatsapp.send_text(text=text, **address))
            return True
        if not text:
            return False
        return _accepted(await whatsapp.send_text(text=text, **address))
    except Exception as e:
        logger.warning("Scheduled message #%s failed for %s: %s", row.get("id"), chat_id, e)
        return False


async def send_to_chats(row: Dict[str, Any], chats: List[str]) -> Dict[str, Any]:
    sent_count = 0
    failed: List[str] = []
    for index, chat_id in enumerate(chats):
        if index:
            await asyncio.sleep(random.uniform(*CHAT_PAUSE_SECONDS))
        if await send_one(row, chat_id):
            sent_count += 1
        else:
            failed.append(chat_id)
    status = "sent" if sent_count > 0 else "failed"
    return {"status": status, "sent": sent_count, "failed": failed}


async def _process_row(row: Dict[str, Any], current: datetime, now_ts: int) -> bool:
    row_id = row["id"]
    old_next_at = int(row["next_at"])
    is_once = str(row.get("repeat") or "").strip().lower() == "once"
    new_next_at = None if is_once else next_timestamp(row, current)

    if not store.claim_due(row_id, old_next_at, new_next_at, deactivate=is_once):
        return False

    if now_ts - old_next_at > MAX_LATE_SECONDS:
        store.record_result(row_id, {"status": "missed"})
        logger.info("Scheduled message #%s was %d minutes late, marked missed", row_id, (now_ts - old_next_at) // 60)
        return True

    row = store.get_message(row_id)  # the owner may have changed it while the messages before it were sent
    if not row:
        return True
    result = await send_to_chats(row, row["chats"])
    store.record_result(row_id, result, sent_at=now_ts)
    logger.info(
        "Scheduled message #%s finished: sent=%d failed=%d",
        row_id, result["sent"], len(result["failed"]),
    )
    return True


async def send_due_messages(now: Optional[datetime] = None) -> int:
    """Checks for due scheduled messages, claims each once, and sends them. Returns how many rows were processed."""
    if get_setting("bot_enabled", "1") != "1":
        return 0
    current = local_now(now)
    now_ts = int(current.timestamp())
    due = store.list_due(now_ts)
    if not due:
        return 0

    session = await whatsapp.get_sessions()
    if not session.get("online") or session.get("status") != "WORKING":
        logger.info("Waiting to send %d scheduled message(s): WhatsApp status is %s", len(due), session.get("status"))
        return 0

    processed = 0
    for row in due:
        try:
            if await _process_row(row, current, now_ts):
                processed += 1
        except Exception as e:
            logger.error("Broken scheduled message #%s skipped: %s", row.get("id"), e)
    return processed
