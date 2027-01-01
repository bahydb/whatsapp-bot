from app.messages.message import Message


def make_message(payload, **details):
    """Returns the Message a feature gets for this WAHA payload. `details` replaces single fields, like is_owner."""
    fields = {
        "payload": payload, "session": "default", "chat_id": payload["chatId"], "id": payload.get("id"),
        "sender": payload.get("author") or "966500000208@c.us", "text": payload.get("body", ""),
        "from_me": bool(payload.get("fromMe")), "owner": {"phone": "15550001111", "lid": ""},
    }
    return Message(**{**fields, "phone": str(fields["sender"]).split("@")[0], **details})
