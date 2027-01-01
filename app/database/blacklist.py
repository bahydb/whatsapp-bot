"""People the bot ignores (ban / unban, and the Blacklist page of the dashboard)."""

from typing import Any, Dict, List

from app.core.phones import normalize_phone, phones_match
from app.database.core import db_session, remember
from app.database.hidden_ids import phone_behind, with_phones


def list_blacklist() -> List[Dict[str, Any]]:
    """Returns every row, the newest first. The date is called banned_at in old databases."""
    with db_session() as conn:
        rows = map(dict, conn.execute("SELECT * FROM blacklist ORDER BY id DESC").fetchall())
    return [
        {"id": row["id"], "phone_number": row["phone_number"], "reason": row["reason"],
         "created_at": row.get("created_at") or row.get("banned_at")}
        for row in rows
    ]


@remember
def _numbers() -> List[str]:
    with db_session() as conn:
        return with_phones([row["phone_number"] for row in conn.execute("SELECT phone_number FROM blacklist")])


def is_phone_blacklisted(phone: str) -> bool:
    return bool(phone) and any(phones_match(phone, number) for number in _numbers())


def add_phone_to_blacklist(phone: str, reason: str = "Banned via WhatsApp") -> bool:
    number = normalize_phone(phone)
    if not number:
        return False
    with db_session() as conn:
        conn.execute(
            "INSERT INTO blacklist (phone_number, reason) VALUES (?, ?) "
            "ON CONFLICT(phone_number) DO UPDATE SET reason = excluded.reason",
            (number, reason),
        )
    return True


def remove_phone_from_blacklist(blacklist_id: int) -> bool:
    with db_session() as conn:
        row = conn.execute("SELECT phone_number FROM blacklist WHERE id = ?", (blacklist_id,)).fetchone()
    return bool(row) and remove_phone_from_blacklist_by_number(row["phone_number"])


def remove_phone_from_blacklist_by_number(phone: str) -> bool:
    """Somebody can be in the list twice, with the phone number and with the hidden id: both have to go."""
    person = phone_behind(phone)
    with db_session() as conn:
        rows = conn.execute("SELECT id, phone_number FROM blacklist").fetchall()
        found = [(row["id"],) for row in rows if phones_match(person, phone_behind(row["phone_number"]))]
        conn.executemany("DELETE FROM blacklist WHERE id = ?", found)
    return bool(found)
