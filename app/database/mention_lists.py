"""The mention lists of every group (-add @user1 @user2 family)."""

import json
from typing import Any, Dict, List, Optional, Tuple

from app.core.phones import canonicalize_member_jid, phones_match
from app.database.alerts import normalize_group_jid
from app.database.core import db_session

FIND = "SELECT * FROM group_mention_lists WHERE group_id = ? AND name_norm = ?"


def _group(group_id: str) -> str:
    return normalize_group_jid(group_id) or str(group_id or "").strip()


def _find(conn, group_id: str, name_norm: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(FIND, (_group(group_id), name_norm)).fetchone()
    if not row:
        return None
    try:
        members = json.loads(row["members_json"] or "[]")
    except ValueError:
        members = []
    return {**dict(row), "members": members if isinstance(members, list) else []}


def _clean(members: List[str]) -> List[str]:
    return list(dict.fromkeys(filter(None, map(canonicalize_member_jid, members))))


def _same_person(one: str, other: str) -> bool:
    """Hidden ids ("@lid") say nothing about the number, so they have to be exactly the same."""
    return one == other or ("@lid" not in one and "@lid" not in other and phones_match(one, other))


def _save(conn, list_id: int, members: List[str]) -> None:
    text = json.dumps(members, ensure_ascii=False)
    conn.execute("UPDATE group_mention_lists SET members_json = ? WHERE id = ?", (text, list_id))


def get_group_mention_list(group_id: str, name_norm: str) -> Optional[Dict[str, Any]]:
    """Returns {name_display, members, ...} or None."""
    with db_session() as conn:
        return _find(conn, group_id, name_norm)


def upsert_group_mention_list(
    group_id: str, name_norm: str, name_display: str, new_members: List[str]
) -> Tuple[List[str], int, bool]:
    """Makes a list, or adds members to it. Returns (all members, how many are new, is it a new list)."""
    if not _group(group_id) or not name_norm:
        return [], 0, False
    new = _clean(new_members)
    with db_session() as conn:
        found = _find(conn, group_id, name_norm)
        if not found:
            conn.execute(
                "INSERT INTO group_mention_lists (group_id, name_norm, name_display, members_json) VALUES (?, ?, ?, ?)",
                (_group(group_id), name_norm, name_display.strip() or name_norm, json.dumps(new, ensure_ascii=False)),
            )
            return new, len(new), True
        members = list(found["members"])
        for person in new:
            if not any(_same_person(person, str(member)) for member in members):
                members.append(person)
        _save(conn, found["id"], members)
    return members, len(members) - len(found["members"]), False


def remove_members_from_group_mention_list(
    group_id: str, name_norm: str, members_to_remove: List[str]
) -> Tuple[Optional[List[str]], int, bool]:
    """
    Returns (members that are left, how many were removed, is the list gone).
    An empty list is deleted. When there is no such list, the first value is None.
    """
    gone = _clean(members_to_remove)
    with db_session() as conn:
        found = _find(conn, group_id, name_norm)
        if not found:
            return None, 0, False
        left = [member for member in found["members"] if not any(_same_person(person, str(member)) for person in gone)]
        removed = len(found["members"]) - len(left)
        if not left:
            conn.execute("DELETE FROM group_mention_lists WHERE id = ?", (found["id"],))
        elif removed:
            _save(conn, found["id"], left)
    return left, removed, not left


def delete_group_mention_list(group_id: str, name_norm: str) -> bool:
    with db_session() as conn:
        return conn.execute(
            "DELETE FROM group_mention_lists WHERE group_id = ? AND name_norm = ?", (_group(group_id), name_norm)
        ).rowcount > 0
