"""
Reading a message that WhatsApp sent us.

The same information can sit in different places of a message, depending on its type. These
functions know all the places, so the features do not have to.
"""

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from app.core.phones import canonicalize_member_jid, digits_of
from app.whatsapp.ids import id_text, looks_like_lid


def as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def message_id_variants(message_id: str) -> List[str]:
    """
    Returns the ids under which WhatsApp may know this message, the most likely first.
    An id looks like "false_<chat>_<short id>_<sender>"; "true_" means: sent by the bot.
    """
    ids = [message_id]
    if message_id.startswith("false_"):
        ids.append("true_" + message_id[6:])
    elif message_id.startswith("true_"):
        ids.append("false_" + message_id[5:])
    return ids + ["_".join(i.split("_")[:3]) for i in ids if i.count("_") >= 3]


def is_file_data(text: str) -> bool:
    """
    WhatsApp sometimes puts a small preview picture (base64) where the text should be: a very long
    "word" of small letters, capital letters and digits.
    """
    return bool(
        re.match(r"/9j/|data:[a-z]+/|iVBORw0KGgo|UklGR|RIFF", text)
        or (len(text) > 100 and re.fullmatch(r"(?=.*[A-Z])(?=.*[a-z])(?=.*\d)[A-Za-z0-9+/=]+", text))
    )


def is_media_message(message: Dict[str, Any]) -> bool:
    kind = str(message.get("type") or "").lower()
    return bool(message.get("hasMedia")) or kind in ("image", "video", "sticker", "audio", "ptt", "document")


def text_of(message: Dict[str, Any]) -> str:
    """
    Returns what the sender typed. For photos and videos that is only the caption: their body
    may hold a small preview picture instead of text.
    """
    data = as_dict(message.get("_data"))
    names = ("caption",) if is_media_message(message) else ("body", "text")
    text = next((str(d[n]) for d in (message, data) for n in names if d.get(n)), "")
    return "" if is_file_data(text) else text


# -- the message that was replied to ----------------------------------------------------------


def _reply_parts(message: Any) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Returns the three places that describe a reply: replyTo, _data and the quoted message."""
    message = as_dict(message)
    data = as_dict(message.get("_data"))
    return as_dict(message.get("replyTo")), data, as_dict(data.get("quotedMsg")) or as_dict(message.get("quotedMsg"))


def _full_id(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("_serialized") or value.get("$1") or "")
    return value if isinstance(value, str) and "_" in value else ""


def extract_quoted_message_id(message: Any) -> Optional[str]:
    """Returns the full id of the message that was replied to, or None."""
    reply_to, data, quoted = _reply_parts(message)

    # A downloaded file is named after its message.
    for part in (reply_to, quoted):
        url = str(as_dict(part.get("media")).get("url") or "")
        if "/api/files/" in url:
            name = os.path.splitext(url.split("/")[-1].split("?")[0])[0]
            if name.startswith(("true_", "false_")):
                return name

    known = _full_id(quoted.get("id")) or _full_id(as_dict(reply_to.get("_data")).get("id")) or _full_id(reply_to.get("id"))
    if known:
        return known

    # Only the short id is there: put the full one together.
    short_id = data.get("quotedStanzaID") or reply_to.get("id")
    chat_id = as_dict(message).get("chatId") or as_dict(message).get("from")
    if not short_id or not chat_id:
        return None
    from_bot = True in (as_dict(quoted.get("id")).get("fromMe"), quoted.get("fromMe"), reply_to.get("fromMe"))
    sender = id_text(data.get("quotedParticipant") or reply_to.get("participant"))
    full_id = f"{'true' if from_bot else 'false'}_{chat_id}_{short_id}"
    return f"{full_id}_{sender}" if "@g.us" in chat_id and sender else full_id


def extract_quoted_target(message: Dict[str, Any]) -> Optional[str]:
    """Returns who wrote the message that was replied to; without a reply, the first person mentioned."""
    if isinstance(message.get("replyTo"), str) and "@" in message["replyTo"]:
        return message["replyTo"]
    reply_to, data, quoted = _reply_parts(message)
    for part in (reply_to, {"author": data.get("quotedParticipant")}, quoted, as_dict(message.get("quotedMsg"))):
        sender = id_text(part.get("author") or part.get("participant") or part.get("from"))
        if sender:
            return sender
    mentions = data.get("mentionedJidList") or message.get("mentionedIds") or message.get("mentions")
    return (id_text(mentions[0]) or None) if isinstance(mentions, list) and mentions else None


def extract_quoted_text(message: Any) -> str:
    """Returns the text or caption of the message that was replied to."""
    reply_to, data, quoted = _reply_parts(message)
    for part in (reply_to, as_dict(reply_to.get("_data")), quoted, as_dict(as_dict(message).get("quotedMsg"))):
        for name in ("body", "caption", "text"):
            text = part.get(name)
            if isinstance(text, str) and text.strip() and not is_file_data(text.strip()):
                return text.strip()
    return ""


# -- mentions ---------------------------------------------------------------------------------


def extract_mentioned_jids(message: Any, raw_body: str = "") -> List[str]:
    """Returns the ids of the people mentioned with "@", in order, each one once."""
    message = as_dict(message)
    data = as_dict(message.get("_data"))
    found: List[str] = []
    for mentions in (data.get("mentionedJidList"), message.get("mentionedIds"), message.get("mentions")):
        if isinstance(mentions, list):
            found = [id_text(as_dict(m).get("id") or m) for m in mentions if m]
        if any(found):
            break
    if not any(found):  # WhatsApp gave no list of mentions: look for numbers in the text
        typed = re.findall(r"@(\d{7,20}(?:@(?:c\.us|lid|s\.whatsapp\.net))?)\b", raw_body or "", re.IGNORECASE)
        found = [f"{jid}@lid" if "@" not in jid and looks_like_lid(jid) else jid for jid in typed]
    people = {}
    for jid in map(canonicalize_member_jid, found):
        if jid:
            people.setdefault(digits_of(jid), jid)
    return list(people.values())


# -- the message a command is about -----------------------------------------------------------


@dataclass
class Subject:
    """The message a command is about: the one replied to, or the command message itself."""

    message_id: str
    is_reply: bool
    parts: List[Dict[str, Any]] = field(default_factory=list)  # every place that describes it

    def _first(self, name: str) -> Any:
        places = (d for p in self.parts for d in (as_dict(p.get("media")), p, as_dict(p.get("_data"))))
        return next((d[name] for d in places if d.get(name)), None)

    @property
    def mimetype(self) -> str:
        return str(self._first("mimetype") or "")

    @property
    def filename(self) -> str:
        return str(self._first("filename") or "")

    @property
    def is_animated(self) -> bool:
        return bool(self._first("isAnimated"))

    @property
    def has_media(self) -> bool:
        return bool(self._first("hasMedia") or any(p.get("media") for p in self.parts))

    @property
    def is_voice(self) -> bool:
        kinds = [str(as_dict(p).get("type") or "").lower() for p in self.parts]
        kinds += [str(as_dict(p.get("_data")).get("type") or "").lower() for p in self.parts]
        return "audio" in self.mimetype or any(k in ("ptt", "audio", "voice") for k in kinds)

    @property
    def is_picture(self) -> bool:
        return self.mimetype.startswith("image/") or self._first("type") in ("image", "sticker")


def find_subject(message: Dict[str, Any], message_id: str) -> Subject:
    """
    Finds the message that a command like -sticker or -transcribe is about: the one that was replied to,
    or the command's own file when there is none in the other one.
    """
    own = Subject(message_id, False, [message])
    reply_to, _, quoted = _reply_parts(message)
    quoted_id = extract_quoted_message_id(message)
    if not (quoted_id or reply_to or quoted):
        return own
    parts = [p for p in (reply_to, quoted, as_dict(reply_to.get("_data")), as_dict(message.get("quotedMsg"))) if p]
    replied = Subject(str(quoted_id or reply_to.get("id") or message_id), True, parts)
    return own if own.has_media and not (replied.has_media or replied.is_voice) else replied
