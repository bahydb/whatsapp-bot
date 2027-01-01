"""Did the bot itself just join or leave a group? WAHA tells this in several ways."""

from typing import Any, Dict, List

from app import whatsapp
from app.database import normalize_group_jid
from app.whatsapp import as_dict, id_text

JOINED, LEFT = "joined", "left"
WORDS = {
    **dict.fromkeys(("join", "add", "invite", "invite_link", "linked_group_join", "create"), JOINED),
    **dict.fromkeys(("leave", "left", "remove", "removed", "kick"), LEFT),
}


def group_id_of(payload: Dict[str, Any]) -> str:
    """Returns the id of the group, or "" when the event is not about a group."""
    group = as_dict(payload.get("group")).get("id") or payload.get("chatId") or payload.get("from")
    return normalize_group_jid(id_text(group))


def _what_happened(event_name: str, payload: Dict[str, Any]) -> str:
    """Returns JOINED, LEFT or "", without looking at who it was."""
    if event_name.startswith("group.") and event_name.endswith((".join", ".leave")):
        return JOINED if event_name.endswith(".join") else LEFT
    fields = ("action", "type") if event_name.endswith(".participants") else ("subtype",)
    places = (payload, as_dict(payload.get("_data")))
    word = next((str(place[field]) for place in places for field in fields if place.get(field)), "")
    return WORDS.get(word.lower(), "")


def _people_in(payload: Dict[str, Any]) -> List[Any]:
    """Returns who joined or left."""
    data = as_dict(payload.get("_data"))
    people = (
        payload.get("recipientIds") or data.get("recipientIds") or data.get("recipients") or payload.get("participants")
        or as_dict(payload.get("id")).get("participant") or as_dict(data.get("id")).get("participant") or []
    )
    return list(people) if isinstance(people, (list, tuple, set)) else [people]


async def what_happened_to_bot(event_name: str, event: Dict[str, Any], session: str) -> str:
    """Returns JOINED or LEFT when the event is about the bot itself, else ""."""
    payload = as_dict(event.get("payload"))
    what = _what_happened(event_name or "message", payload)
    if not what:
        return ""
    people = _people_in(payload)
    if not people:  # these two events are only sent about the bot
        return what if event_name in ("group.v2.join", "group.v2.leave") else ""

    bot = await whatsapp.get_bot_identity(session)
    for person in people:
        names = ("id", "phone", "pn", "_serialized")
        for jid in [person.get(n) for n in names] if isinstance(person, dict) else [person]:
            if whatsapp.belongs_to(jid, bot) or whatsapp.belongs_to(jid, event.get("me")):
                return what
    return ""
