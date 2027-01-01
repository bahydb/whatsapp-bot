"""One WhatsApp message, with everything the features need to know about it."""

import logging
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

from app import whatsapp
from app.bot_texts import send_bot_message
from app.core.text import split_leading_dash
from app.database import is_phone_blacklisted, is_phone_right_hand

logger = logging.getLogger("messages")


@dataclass
class Message:
    payload: Dict[str, Any]  # exactly what WAHA sent us
    session: str
    chat_id: str
    id: Optional[str]
    sender: str  # the id WhatsApp wrote: a phone number, or a hidden id (LID)
    text: str
    phone: str = ""  # the sender's number
    lid: str = ""  # the sender's hidden id, when known
    from_me: bool = False  # written on the bot's own phone
    owner: Optional[Dict[str, Any]] = None  # phone and hidden id of the bot's owner
    is_owner: bool = False
    is_right_hand: bool = False  # an assistant the owner has chosen

    # -- what kind of message is it -----------------------------------------------------------

    @property
    def is_admin(self) -> bool:
        return self.is_owner or self.is_right_hand

    @property
    def is_group(self) -> bool:
        return any("@g.us" in place for place in (self.chat_id, str(self.payload.get("from") or ""), self.sender))

    @property
    def is_media(self) -> bool:
        return whatsapp.is_media_message(self.payload)

    @property
    def has_dash(self) -> bool:
        return split_leading_dash(self.text)[0]

    @property
    def without_dash(self) -> str:
        return split_leading_dash(self.text)[1]

    @property
    def command(self) -> str:
        """The text in small letters and without the "-", to compare it with command words."""
        return self.without_dash.lower()

    @property
    def sender_ids(self) -> List[str]:
        """Every id under which we know the sender."""
        ids = (self.phone, self.lid, self.sender, str(self.payload.get("from") or ""))
        return [i for i in ids if i and "@g.us" not in i]

    # -- the people in it ---------------------------------------------------------------------

    async def people(self) -> List[str]:
        """Returns whom a command is about: everybody mentioned, else the person replied to."""
        mentioned = whatsapp.extract_mentioned_jids(self.payload, self.text)
        quoted = whatsapp.extract_quoted_target(self.payload)
        people = mentioned or ([quoted] if quoted else [])
        # Ask who is behind the hidden ids now. Otherwise nobody would notice that one of them is the owner.
        await whatsapp.resolve_lids_to_phones((jid for jid in people if "@lid" in jid), self.session)
        return people

    def is_about_owner(self, *ids: Optional[str]) -> bool:
        return any(whatsapp.belongs_to(i, self.owner) for i in ids if i)

    # -- answering ----------------------------------------------------------------------------

    @property
    def address(self) -> Dict[str, Any]:
        """Where an answer goes. Used as whatsapp.send_...(..., **message.address)."""
        return {"chat_id": self.chat_id, "session_name": self.session, "reply_to": self.id}

    @property
    def basics(self) -> Dict[str, Any]:
        """What nearly every command needs."""
        return {
            "msg_payload": self.payload, "chat_id": self.chat_id, "message_id": self.id, "session_name": self.session,
        }

    async def reply(self, text: str, mentions: Optional[List[str]] = None) -> Dict[str, Any]:
        return await whatsapp.send_text(text=text, mentions=mentions, **self.address)

    async def reply_with(self, key: str, **options) -> None:
        """Answers with one of the bot's texts, see app/bot_texts. Options: lang, placeholders, mentions."""
        await send_bot_message(key=key, **self.address, **options)


def _any(check, ids: Iterable[str]) -> bool:
    return any(check(i) for i in ids)


async def read_message(payload: Dict[str, Any], session: str) -> Optional[Message]:
    """Finds out who wrote a message and what. Returns None when nobody should answer it."""
    from_jid = str(payload.get("from") or "")
    chat_id = payload.get("chatId") or from_jid
    if not chat_id:
        return None
    sender = str(payload.get("author") or payload.get("participant") or from_jid)
    person = await whatsapp.resolve_sender_identity(sender, session)
    message = Message(
        payload=payload, session=session, chat_id=chat_id, id=payload.get("id"), sender=sender,
        text=whatsapp.text_of(payload), phone=person["phone"] or "", lid=person["lid"] or "",
        from_me=bool(payload.get("fromMe")), owner=await whatsapp.get_admin_identity(session),
    )

    message.is_owner = message.from_me or message.is_about_owner(*message.sender_ids)
    if not message.is_owner:
        if _any(is_phone_blacklisted, [*message.sender_ids, chat_id]):
            logger.info("Ignored a message from a blocked sender: %s", message.phone or sender)
            return None
        message.is_right_hand = _any(is_phone_right_hand, message.sender_ids)
    return message if message.text else None
