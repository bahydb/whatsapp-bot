"""Scheduled messages API: list, create, change, switch on or off, delete, groups list and test send."""

import re
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import whatsapp
from app.core.auth import require_auth
from app.core.config import WAHA_SESSION
from app.core.phones import SHORTEST_PHONE, normalize_phone
from app.database import db_session, get_setting
from app.features.scheduled_messages import store
from app.features.scheduled_messages.sender import send_one
from app.features.scheduled_messages.times import REPEATS, format_time, next_timestamp, parse_date

router = APIRouter(prefix="/api/scheduled-messages", tags=["scheduled_messages"], dependencies=[Depends(require_auth)])

MAX_CHATS = 50
MAX_PHONE_DIGITS = 15
TIMING = ("repeat", "time", "weekday", "day_of_month", "date")
GROUP_JID = re.compile(r"^[0-9][0-9-]{4,}@g\.us$", re.IGNORECASE)
PHONE_TEXT = re.compile(r"^[+\d\s().-]+$")


class ScheduleChanges(BaseModel):
    """Fields that may be changed on an existing scheduled message."""

    name: Optional[str] = None
    repeat: Optional[str] = None
    time: Optional[str] = None
    weekday: Optional[int] = None
    day_of_month: Optional[int] = None
    date: Optional[str] = None
    chats: Optional[List[str]] = None
    text: Optional[str] = None
    media_id: Optional[int] = None  # 0 = no file
    is_active: Optional[int] = None


class NewSchedule(ScheduleChanges):
    repeat: str
    time: str
    chats: List[str]


def _find(message_id: int) -> Dict[str, Any]:
    row = store.get_message(message_id)
    if not row:
        raise HTTPException(404, "Scheduled message not found")
    return row


def _normalize_chat(raw: Any) -> str:
    value = str(raw or "").strip()
    if not value:
        raise HTTPException(400, "Chat id cannot be empty")
    if "@" in value:
        if GROUP_JID.fullmatch(value):
            return value[:-5] + "@g.us"
        local, _, server = value.partition("@")
        if server.lower() in ("c.us", "s.whatsapp.net"):
            if not PHONE_TEXT.fullmatch(local):
                raise HTTPException(400, f"Invalid chat id: {value}")
            digits = normalize_phone(local)
            if SHORTEST_PHONE <= len(digits) <= MAX_PHONE_DIGITS:
                return f"{digits}@c.us"
        raise HTTPException(400, f"Invalid chat id: {value}")

    if not PHONE_TEXT.fullmatch(value):
        raise HTTPException(400, f"Invalid phone number: {value}")
    digits = normalize_phone(value)
    if not (SHORTEST_PHONE <= len(digits) <= MAX_PHONE_DIGITS):
        raise HTTPException(400, f"Phone number must have at least {SHORTEST_PHONE} digits: {value}")
    return f"{digits}@c.us"


def _normalize_chats(chats: List[str]) -> List[str]:
    if not isinstance(chats, list) or not chats:
        raise HTTPException(400, "At least one group or phone number is required")
    clean = list(dict.fromkeys(_normalize_chat(chat) for chat in chats))
    if len(clean) > MAX_CHATS:
        raise HTTPException(400, f"At most {MAX_CHATS} recipients are allowed")
    return clean


def _check_media(media_id: Optional[int]) -> Optional[int]:
    if media_id is None or media_id <= 0:
        return None
    with db_session() as conn:
        found = conn.execute("SELECT 1 FROM media_files WHERE id = ?", (media_id,)).fetchone()
    if not found:
        raise HTTPException(400, "Selected media file does not exist")
    return media_id


def _is_waiting(row: Dict[str, Any]) -> bool:
    """Its time has come, but it is not sent yet (WhatsApp may be away)."""
    return bool(row.get("is_active") and row.get("next_at") and row["next_at"] <= time.time())


def _validate(changes: Dict[str, Any], old: Dict[str, Any], is_new: bool) -> Dict[str, Any]:
    merged = {**old, **changes}

    repeat = str(merged.get("repeat") or "").strip().lower()
    if repeat not in REPEATS:
        raise HTTPException(400, f"Invalid repeat. Allowed: {', '.join(REPEATS)}")

    try:
        clock = format_time(str(merged.get("time") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))

    weekday: Optional[int] = None
    day_of_month: Optional[int] = None
    day_text = ""

    if repeat == "weekly":
        raw_weekday = merged.get("weekday")
        if raw_weekday is None or isinstance(raw_weekday, bool) or not (0 <= int(raw_weekday) <= 6):
            raise HTTPException(400, "Weekday must be between 0 (Monday) and 6 (Sunday)")
        weekday = int(raw_weekday)
    elif repeat == "monthly":
        raw_day = merged.get("day_of_month")
        if raw_day is None or isinstance(raw_day, bool) or not (1 <= int(raw_day) <= 31):
            raise HTTPException(400, "Day of month must be between 1 and 31")
        day_of_month = int(raw_day)
    elif repeat in ("once", "yearly"):
        day_text = str(merged.get("date") or "").strip()
        try:
            parse_date(day_text)
        except ValueError as e:
            raise HTTPException(400, str(e))

    chats = _normalize_chats(merged.get("chats"))
    text = str(merged.get("text") or "").strip()
    media_id = _check_media(changes["media_id"]) if "media_id" in changes else old.get("media_id")
    if not text and not media_id:
        raise HTTPException(400, "Message text or a media file is required")

    is_active = int(bool(merged.get("is_active", 1)))
    name = str(merged.get("name") or "").strip()[:120]

    record = {
        "name": name,
        "repeat": repeat,
        "time": clock,
        "weekday": weekday,
        "day_of_month": day_of_month,
        "date": day_text,
        "chats": chats,
        "text": text,
        "media_id": media_id,
        "is_active": is_active,
    }

    if is_active and _is_waiting(old) and all(record[key] == old[key] for key in TIMING):
        del record["is_active"]  # both are left as they are now: the bot may be sending it at this moment
        return record
    computed_next = next_timestamp(record)
    if repeat == "once" and computed_next is None and (is_new or is_active):
        raise HTTPException(400, "A one-time scheduled message must be in the future")
    record["next_at"] = computed_next if is_active else None
    return record


@router.get("")
def list_scheduled_messages():
    return store.list_messages()


@router.get("/chats")
async def list_chats():
    """
    All groups WhatsApp knows. "left" means the bot is not in it any more: the page does not offer it.
    A group without a name gets the name "", and comes last.
    """
    groups = await whatsapp.get_groups_membership(WAHA_SESSION)
    names = groups["group_names"] or store.known_active_groups()
    left = await whatsapp.get_groups_without_bot(groups.get("group_participants", {}), WAHA_SESSION)
    chats = [
        {"id": group, "name": "" if name == group else (name or "").strip(), "left": group in left}
        for group, name in names.items()
    ]
    return sorted(chats, key=lambda chat: (not chat["name"], chat["name"].lower()))


@router.get("/{message_id}")
def get_scheduled_message(message_id: int):
    return _find(message_id)


@router.post("")
def create_scheduled_message(item: NewSchedule):
    values = _validate(item.model_dump(exclude_none=True), {"is_active": 1, "name": "", "text": ""}, is_new=True)
    new_id = store.create_message(values)
    created = _find(new_id)
    return {**created, "message": "Scheduled message created"}


@router.put("/{message_id}")
def update_scheduled_message(message_id: int, changes: ScheduleChanges):
    old = _find(message_id)
    values = _validate(changes.model_dump(exclude_none=True), old, is_new=False)
    store.update_message(message_id, values)
    updated = _find(message_id)
    return {**updated, "message": "Scheduled message updated"}


@router.patch("/{message_id}/toggle")
def toggle_scheduled_message(message_id: int):
    row = _find(message_id)
    if row["is_active"]:
        store.update_message(message_id, {"is_active": 0, "next_at": None})
        return {"id": message_id, "is_active": 0, "next_at": None}

    new_next = next_timestamp(row)
    if new_next is None:
        raise HTTPException(400, "This one-time message is in the past. Choose a future date and time first.")
    store.update_message(message_id, {"is_active": 1, "next_at": new_next})
    return {"id": message_id, "is_active": 1, "next_at": new_next}


@router.delete("/{message_id}")
def delete_scheduled_message(message_id: int):
    _find(message_id)
    store.delete_message(message_id)
    return {"message": "Scheduled message deleted"}


@router.post("/{message_id}/test")
async def test_scheduled_message(message_id: int):
    row = _find(message_id)
    owner = normalize_phone(get_setting("admin_phone_number", "") or "")
    if len(owner) < SHORTEST_PHONE:
        raise HTTPException(400, "No owner WhatsApp number is set. Add it in Settings first.")
    recipient = f"{owner}@c.us"
    if not await send_one(row, recipient):
        raise HTTPException(502, "Could not send the test message. Check the WhatsApp connection.")
    return {"message": "Test message sent", "recipient": recipient}
