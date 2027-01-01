"""The helper that every whole-message test uses.

Example:

    def test_ping(bot):
        bot.add_command(triggers="ping", response_text="pong")
        assert bot.say("-ping") == ["pong"]

`bot.say(...)` plays a WhatsApp message to the bot and returns the texts it sent back.
`bot.whatsapp.sent` has the full messages (stickers, photos, who was mentioned, which message was replied to).
`bot.whatsapp.calls` has every request, also deleting a message or removing a member.
"""

import asyncio
import json
import os
import tempfile

import app.database
from tests.flows import app_adapter
from tests.flows.fake_whatsapp import (  # noqa: F401  (tests import the people and groups from here)
    BANNED, BOT, GROUP, GROUP_ADMIN, GROUP_WITHOUT_ADMIN_BOT, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND, FakeWhatsApp, Person,
)

DM = "dm"


class Bot:
    def __init__(self):
        self.whatsapp = FakeWhatsApp()
        self._count = 0

    # ---------------------------------------------------------------- playing messages to the bot

    def say(self, text: str = "", **kwargs) -> list:
        """Like send(), but returns only the texts of the bot's answers."""
        return [m["body"].get("text") for m in self.send(text, **kwargs) if m["path"].endswith("sendText")]

    def send(self, text: str = "", *, sender: Person = MEMBER, chat: str = GROUP, use_lid: bool = False, hide_others: bool = False,
             reply_to: Person | None = None, reply_text: str = "an older message", reply_id: str | None = None,
             mentions: tuple = (), media: bytes | None = None, mimetype: str = "image/jpeg", kind: str = "chat") -> list:
        """Plays one incoming message and returns the messages the bot sent because of it.

        chat      GROUP, GROUP_WITHOUT_ADMIN_BOT or DM (a private chat with the sender)
        use_lid   the sender shows up as a hidden WhatsApp id instead of a phone number
        hide_others  the same for the person replied to and the people mentioned
        reply_to  the message is a reply to something this person wrote (BOT for the bot's own message)
        media     the message is a photo/video/voice note with this content, and `text` is its caption
        """
        before = len(self.whatsapp.sent)
        self.play(self.message(text, sender=sender, chat=chat, use_lid=use_lid, hide_others=hide_others, reply_to=reply_to,
                               reply_text=reply_text, reply_id=reply_id, mentions=mentions, media=media, mimetype=mimetype, kind=kind))
        return self.whatsapp.sent[before:]

    def play(self, event: dict) -> None:
        """Gives one raw WAHA event to the bot and waits until the bot is done with it."""
        app_adapter.use_whatsapp(self.whatsapp.client())
        asyncio.run(app_adapter.handle_event(event))

    def message(self, text, *, sender=MEMBER, chat=GROUP, use_lid=False, hide_others=False, reply_to=None, reply_text="",
                reply_id=None, mentions=(), media=None, mimetype="image/jpeg", kind="chat") -> dict:
        """Builds the same kind of event that WAHA sends for a new message."""
        self._count += 1
        who = sender.lid_jid if use_lid else sender.jid
        chat_id = who if chat == DM else chat
        in_group = chat_id.endswith("@g.us")
        stanza = f"3A{self._count:06d}"
        from_me = sender is BOT
        full_id = f"{'true' if from_me else 'false'}_{chat_id}_{stanza}" + (f"_{who}" if in_group else "")
        data = {"id": {"fromMe": from_me, "remote": chat_id, "id": stanza, "_serialized": full_id}, "type": kind,
                "notifyName": sender.name, "from": chat_id, "to": BOT.jid, "mentionedJidList": [p.lid_jid if hide_others else p.jid for p in mentions]}
        payload = {"id": full_id, "timestamp": 1766500000 + self._count, "from": chat_id, "fromMe": from_me, "to": BOT.jid,
                   "body": text, "hasMedia": False, "media": None, "replyTo": None, "_data": data}
        if in_group:
            payload["participant"] = data["author"] = who
        if media is not None:
            kind = kind if kind != "chat" else mimetype.split("/")[0]
            data.update(type=kind, mimetype=mimetype, caption=text)
            self.whatsapp.add_media(full_id, media, mimetype, f"{full_id}.bin")
            payload.update(hasMedia=True, caption=text, media=self.whatsapp.messages[full_id]["media"])
        if reply_to is not None:
            by_bot = reply_to is BOT
            author = reply_to.lid_jid if hide_others else reply_to.jid
            quoted_id = reply_id or f"{'true' if by_bot else 'false'}_{chat_id}_3AOLD_{author}"
            payload["replyTo"] = {"id": "3AOLD", "participant": author, "body": reply_text, "_data": {}}
            data["quotedStanzaID"] = "3AOLD"
            data["quotedParticipant"] = dict(zip(("_serialized", "user", "server"), (author, *author.split("@"))))
            data["quotedMsg"] = {"id": {"_serialized": quoted_id, "fromMe": by_bot}, "body": reply_text, "type": "chat"}
        me = {"id": BOT.jid, "lid": BOT.lid_jid, "pushName": BOT.name}
        return {"event": "message", "session": "default", "me": me, "payload": payload}

    # ---------------------------------------------------------------- preparing the bot

    def set(self, **settings) -> None:
        """Changes settings the way the dashboard does, for example bot.set(reply_in_groups="1")."""
        for key, value in settings.items():
            app.database.set_setting(key, value)

    def add_command(self, triggers: str, response_text: str = "", match_type: str = "exact", response_type: str = "text",
                    **columns) -> int:
        """Adds a custom command, like the "Add command" button."""
        row = {"triggers": triggers, "match_type": match_type, "response_type": response_type,
               "response_text": response_text, **columns}
        with app.database.db_session() as conn:
            names = ", ".join(row)
            marks = ", ".join("?" * len(row))
            new_id = conn.execute(f"INSERT INTO commands ({names}) VALUES ({marks})", tuple(row.values())).lastrowid
        return new_id

    def ban(self, person: Person) -> None:
        app.database.add_phone_to_blacklist(person.phone, reason="test")

    # ---------------------------------------------------------------- looking at the result

    def deleted_messages(self) -> list:
        return [c["path"].rsplit("/", 1)[-1] for c in self.whatsapp.calls if c["method"] == "DELETE"]

    def removed_members(self) -> list:
        calls = [c for c in self.whatsapp.calls if c["path"].endswith("/participants/remove")]
        return [p["id"] for c in calls for p in c["body"]["participants"]]


def new_bot() -> tuple:
    """A bot with an empty database of its own. Returns (bot, clean-up function)."""
    handle, path = tempfile.mkstemp(suffix=".db")
    os.close(handle)
    old = os.environ.get("BOT_DB_PATH")
    os.environ["BOT_DB_PATH"] = path
    app.database.init_db()
    app_adapter.forget_everything()
    app_adapter.know_groups([GROUP, GROUP_WITHOUT_ADMIN_BOT])
    app.database.set_setting("admin_phone_number", OWNER.phone)
    app.database.set_setting("right_hand_numbers", RIGHT_HAND.phone)
    app.database.set_setting("reply_in_groups", "1")
    app.database.set_setting("groups_read_for", BOT.phone)  # the bot already knows its older groups, see app/startup.py

    def clean_up():
        app_adapter.use_whatsapp(None)
        app_adapter.forget_everything()
        if old is None:
            os.environ.pop("BOT_DB_PATH", None)
        else:
            os.environ["BOT_DB_PATH"] = old
        for ending in ("", "-wal", "-shm"):
            if os.path.exists(path + ending):
                os.remove(path + ending)

    return Bot(), clean_up


def as_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
