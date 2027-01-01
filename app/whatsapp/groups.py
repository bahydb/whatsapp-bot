"""Groups: which ones exist, who is in them, who is an admin, and removing members."""

import logging
import re
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Set

from app import whatsapp
from app.core.config import WAHA_SESSION
from app.whatsapp.client import api_url, get_headers, is_ok
from app.whatsapp.ids import id_text, id_variants

logger = logging.getLogger("whatsapp")

GROUPS_CACHE_SECONDS = 300
_GROUPS_CACHE: Dict[str, Any] = {"timestamp": 0.0, "group_participants": {}, "group_names": {}}


async def _get(path: str, older_path: str, timeout: float) -> Any:
    """Asks WAHA; older versions answer under another address."""
    client = whatsapp.get_http_client()
    resp = await client.get(api_url(path), headers=get_headers(), timeout=timeout)
    if resp.status_code != 200:
        resp = await client.get(api_url(older_path), headers=get_headers(), timeout=timeout)
    if resp.status_code != 200:
        logger.warning("WAHA answered %s for %s", resp.status_code, path)
        return None
    return resp.json()


async def _get_group(group_id: str, session_name: str, timeout: float) -> Dict[str, Any]:
    group = urllib.parse.quote(group_id)
    data = await _get(f"{session_name}/groups/{group}", f"groups/{group}?session={session_name}", timeout)
    return data if isinstance(data, dict) else {}


def _people_in(group: Dict[str, Any]) -> list:
    people = (group.get("groupMetadata") or {}).get("participants") or group.get("participants")
    return people if isinstance(people, list) else []


def _id_of(person: Any) -> str:
    """Returns the id of a participant, without the device number (":12") that WhatsApp may add."""
    jid = re.sub(r":\d+", "", id_text(person.get("id") if isinstance(person, dict) else person))
    return f"{jid}@c.us" if jid and "@" not in jid else jid


def _ids_in(group: Dict[str, Any]) -> List[str]:
    return list(dict.fromkeys(filter(None, map(_id_of, _people_in(group)))))


async def get_groups_membership(session_name: str = WAHA_SESSION, force_refresh: bool = False) -> Dict[str, Any]:
    """Returns {"group_names": {id: name}, "group_participants": {id: [members]}} of all groups.
    Remembered for 5 minutes; when WhatsApp does not answer, the older list is used."""
    if not force_refresh and time.time() - _GROUPS_CACHE["timestamp"] < GROUPS_CACHE_SECONDS:
        return _GROUPS_CACHE
    try:
        groups = await _get(f"{session_name}/groups", f"groups?session={session_name}", timeout=25.0)
        if isinstance(groups, list):
            names, members = {}, {}
            for group in groups:
                group_id = id_text(group.get("id"))
                if group_id:
                    names[group_id] = group.get("name") or group.get("subject") or group_id
                    members[group_id] = _ids_in(group)
            _GROUPS_CACHE.update(timestamp=time.time(), group_participants=members, group_names=names)
            logger.info("Read the members of %d groups.", len(members))
    except Exception as e:
        logger.warning("Could not read the groups: %s", e)
    return _GROUPS_CACHE


async def get_groups_without_bot(members: Dict[str, List[str]], session_name: str = WAHA_SESSION) -> Set[str]:
    """
    WhatsApp also lists groups the bot has left or was removed from. Returns their ids.
    `members` is the "group_participants" of get_groups_membership.

    Only groups where this is certain: the members are known, and the bot is not one of them.
    """
    bot = await whatsapp.get_bot_identity(session_name)
    bot_ids = id_variants(bot.get("id")) | id_variants(bot.get("phone")) | id_variants(bot.get("lid"))
    groups = {group for group, people in members.items() if people and not any(id_variants(jid) & bot_ids for jid in people)}
    if not bot.get("lid"):  # the bot may be one of the hidden ids
        groups = {group for group in groups if not any("@lid" in jid for jid in members[group])}
    return groups if bot.get("id") else set()


async def get_group_name(group_id: str, session_name: str = WAHA_SESSION) -> str:
    try:
        group = await _get_group(group_id, session_name, timeout=5.0)
    except Exception as e:
        logger.debug("Could not read the name of %s: %s", group_id, e)
        return ""
    details = group.get("groupMetadata") or group
    return details.get("subject") or details.get("name") or ""


async def get_group_participants(group_id: str, session_name: str = WAHA_SESSION) -> List[str]:
    """Returns the ids of all members of a group."""
    if not group_id or "@g.us" not in group_id:
        return []
    try:
        members = _ids_in(await _get_group(group_id, session_name, timeout=10.0))
        if members:
            return members
    except Exception as e:
        logger.warning("Could not read the members of %s: %s", group_id, e)
    groups = await whatsapp.get_groups_membership(session_name, force_refresh=True)
    return list(groups.get("group_participants", {}).get(group_id, []))


async def get_group_admin_status(
    group_id: str,
    user_phone: str = "",
    user_lid: str = "",
    user_raw: str = "",
    session_name: str = WAHA_SESSION,
) -> Dict[str, bool]:
    """Is the bot an admin of this group? And this member?"""
    status = {"is_bot_group_admin": False, "is_user_group_admin": False}
    if not group_id or "@g.us" not in group_id:
        return status
    try:
        people = _people_in(await _get_group(group_id, session_name, timeout=8.0))
        admins = [p for p in people if isinstance(p, dict) and (p.get("isAdmin") or p.get("isSuperAdmin"))]

        bot = await whatsapp.get_bot_identity(session_name)
        bot_ids = id_variants(bot.get("id")) | id_variants(bot.get("phone")) | id_variants(bot.get("lid"))
        user_ids = id_variants(user_raw) | id_variants(user_phone) | id_variants(user_lid)
        for lid in filter(None, (user_lid, user_raw if "@lid" in str(user_raw) else "")):
            user_ids |= id_variants(await whatsapp.resolve_lid_to_phone(lid, session_name))

        def compare(admin_ids: set) -> None:
            status["is_bot_group_admin"] |= bool(admin_ids & bot_ids)
            status["is_user_group_admin"] |= bool(admin_ids & user_ids)

        for admin in admins:
            compare(id_variants(_id_of(admin)) | id_variants(admin.get("lid")))
        # Someone was not found: the group may list its admins under LIDs that we do not know yet.
        for lid in (jid for jid in map(_id_of, admins) if "@lid" in jid):
            if status["is_bot_group_admin"] and (status["is_user_group_admin"] or not user_ids):
                break
            compare(id_variants(await whatsapp.resolve_lid_to_phone(lid, session_name)))
    except Exception as e:
        logger.warning("Could not check the admins of %s: %s", group_id, e)
    return status


class RemovalResult(dict):
    """The answer to a removal. It counts as True only when WhatsApp accepted it."""

    def __bool__(self) -> bool:
        return self.get("status_code") in (200, 201, 204)


async def remove_group_participants(
    group_id: str, target_jids: List[str], session_name: str = WAHA_SESSION
) -> RemovalResult:
    """Removes members from a group. The bot must be an admin there."""
    if not group_id or "@g.us" not in group_id or not target_jids:
        return RemovalResult(status_code=400, error="invalid group_id or empty target_jids", removed_jids=[])

    # WhatsApp only accepts the exact id under which someone is listed in the group.
    members = await whatsapp.get_group_participants(group_id, session_name=session_name)
    exact_ids: List[str] = []
    for target in filter(None, (str(t).strip() for t in target_jids)):
        if "@lid" in target:
            await whatsapp.resolve_lid_to_phone(target, session_name)
        wanted = id_variants(target)
        listed: Optional[str] = next((m for m in members if id_variants(m) & wanted), None)
        exact_ids.append(listed or _id_of(target))
    exact_ids = list(dict.fromkeys(exact_ids))
    if not exact_ids:
        return RemovalResult(status_code=400, error="no resolved JIDs", removed_jids=[])

    group = urllib.parse.quote(group_id, safe="")
    body = {"participants": [{"id": jid} for jid in exact_ids]}
    client = whatsapp.get_http_client()
    try:
        for path in (f"{session_name}/groups/{group}/participants/remove",
                     f"groups/{group}/participants/remove?session={session_name}"):
            resp = await client.post(api_url(path), headers=get_headers(), json=body, timeout=10.0)
            if is_ok(resp):
                _GROUPS_CACHE["timestamp"] = 0.0
                logger.info("Removed %s from %s", exact_ids, group_id)
                return RemovalResult(status_code=resp.status_code, removed_jids=exact_ids)
        logger.warning("Could not remove members, WAHA answered %s: %s", resp.status_code, resp.text[:200])
        return RemovalResult(status_code=resp.status_code, error=resp.text, removed_jids=[])
    except Exception as e:
        logger.error("Could not remove members from %s: %s", group_id, e)
        return RemovalResult(status_code=500, error=str(e), removed_jids=[])
