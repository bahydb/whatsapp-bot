"""Remembers in which groups the bot is, so the owner gets one alert for every new group."""

import re
from typing import List, Set, Tuple

from app.database.core import db_session, remember

ADD = "INSERT OR IGNORE INTO group_alerts (group_id, group_name, added_by) VALUES (?, ?, ?)"


def normalize_group_jid(group_id: str) -> str:
    """Returns "<id>@g.us", or "" when this is not the id of a group."""
    name, _, server = re.sub(r":\d+", "", str(group_id or "").strip()).partition("@")
    is_group = server == "g.us" or (not server and ("-" in name or len(name) >= 15))
    return f"{name}@g.us" if is_group else ""


@remember
def _groups_with_bot() -> Set[str]:
    with db_session() as conn:
        return {row["group_id"] for row in conn.execute("SELECT group_id FROM group_alerts WHERE status = 'active'")}


def is_group_alerted(group_id: str) -> bool:
    return normalize_group_jid(group_id) in _groups_with_bot()


def claim_group_alert(group_id: str, group_name: str = "", added_by: str = "") -> bool:
    """
    Returns True only for the first one who asks: this worker sends the alert.
    After the bot has left the group, the next time counts as new again.
    """
    group = normalize_group_jid(group_id)
    if not group:
        return False
    with db_session() as conn:
        came_back = conn.execute(
            "UPDATE group_alerts SET status = 'active', alerted_at = CURRENT_TIMESTAMP, "
            "group_name = COALESCE(NULLIF(?, ''), group_name), added_by = COALESCE(NULLIF(?, ''), added_by) "
            "WHERE group_id = ? AND status != 'active'",
            (group_name or "", added_by or "", group),
        ).rowcount
        return bool(came_back or conn.execute(ADD, (group, group_name or "", added_by or "")).rowcount)


def record_group_leave(group_id: str) -> None:
    with db_session() as conn:
        conn.execute("UPDATE group_alerts SET status = 'left' WHERE group_id = ?", (normalize_group_jid(group_id),))


def seed_known_groups(groups: List[Tuple[str, str]]) -> None:
    """Remembers the groups the bot was already in, so they do not cause an alert."""
    known = [(normalize_group_jid(group), name or "", "pre_existing") for group, name in groups]
    with db_session() as conn:
        conn.executemany(ADD, [group for group in known if group[0]])
