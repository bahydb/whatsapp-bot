"""Database access for scheduled messages."""

import json
from typing import Any, Dict, List, Optional

from app.database import db_session

WITH_MEDIA = """
    SELECT s.*, m.original_name AS media_name, m.filename AS media_filename, m.mimetype AS media_mimetype
    FROM scheduled_messages s LEFT JOIN media_files m ON s.media_id = m.id
"""


def _parse_chats(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [str(item) for item in raw if item]
    try:
        parsed = json.loads(raw or "[]")
    except (ValueError, TypeError):
        return []
    return [str(item) for item in parsed if item] if isinstance(parsed, list) else []


def _parse_result(raw: Any) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, TypeError):
        pass
    return {"status": str(raw)}


def hydrate(row: Any) -> Dict[str, Any]:
    """Converts one SQLite row to a dictionary with parsed `chats` and `last_result`."""
    item = dict(row)
    item["chats"] = _parse_chats(item.get("chats"))
    item["last_result"] = _parse_result(item.get("last_result"))
    return item


def list_messages() -> List[Dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(f"{WITH_MEDIA} ORDER BY s.id DESC").fetchall()
    return [hydrate(row) for row in rows]


def get_message(message_id: int) -> Optional[Dict[str, Any]]:
    with db_session() as conn:
        row = conn.execute(f"{WITH_MEDIA} WHERE s.id = ?", (message_id,)).fetchone()
    return hydrate(row) if row else None


def create_message(values: Dict[str, Any]) -> int:
    data = {**values, "chats": json.dumps(values["chats"])}
    names, places = ", ".join(data), ", ".join("?" * len(data))
    sql = f"INSERT INTO scheduled_messages ({names}) VALUES ({places})"
    with db_session() as conn:
        return conn.execute(sql, tuple(data.values())).lastrowid


def update_message(message_id: int, values: Dict[str, Any]) -> bool:
    data = dict(values)
    if "chats" in data:
        data["chats"] = json.dumps(data["chats"])
    if not data:
        return True
    assignments = ", ".join(f"{name} = ?" for name in data)
    with db_session() as conn:
        cur = conn.execute(f"UPDATE scheduled_messages SET {assignments} WHERE id = ?", (*data.values(), message_id))
        return cur.rowcount == 1


def delete_message(message_id: int) -> bool:
    with db_session() as conn:
        return conn.execute("DELETE FROM scheduled_messages WHERE id = ?", (message_id,)).rowcount == 1


def list_due(now_ts: int) -> List[Dict[str, Any]]:
    """Returns raw rows whose time has come, oldest first."""
    with db_session() as conn:
        rows = conn.execute(
            f"{WITH_MEDIA} WHERE s.is_active = 1 AND s.next_at IS NOT NULL AND s.next_at <= ? "
            "ORDER BY s.next_at ASC, s.id ASC",
            (now_ts,),
        ).fetchall()
    return [dict(row) for row in rows]


def claim_due(message_id: int, old_next_at: int, new_next_at: Optional[int], deactivate: bool = False) -> bool:
    """Atomically moves next_at forward so only one worker can claim and send this occurrence."""
    with db_session() as conn:
        if deactivate:
            cur = conn.execute(
                "UPDATE scheduled_messages SET next_at = ?, is_active = 0 "
                "WHERE id = ? AND is_active = 1 AND next_at = ?",
                (new_next_at, message_id, old_next_at),
            )
        else:
            cur = conn.execute(
                "UPDATE scheduled_messages SET next_at = ? WHERE id = ? AND is_active = 1 AND next_at = ?",
                (new_next_at, message_id, old_next_at),
            )
        return cur.rowcount == 1


def record_result(message_id: int, result: Dict[str, Any], sent_at: Optional[int] = None) -> None:
    encoded = json.dumps(result)
    with db_session() as conn:
        if sent_at is not None:
            conn.execute(
                "UPDATE scheduled_messages SET last_sent_at = ?, last_result = ? WHERE id = ?",
                (sent_at, encoded, message_id),
            )
        else:
            conn.execute("UPDATE scheduled_messages SET last_result = ? WHERE id = ?", (encoded, message_id))


def known_active_groups() -> Dict[str, str]:
    """{id: name} of the groups the bot remembers, for when WhatsApp does not answer."""
    with db_session() as conn:
        rows = conn.execute("SELECT group_id, group_name FROM group_alerts WHERE status = 'active'").fetchall()
    return {row["group_id"]: row["group_name"] or "" for row in rows}
