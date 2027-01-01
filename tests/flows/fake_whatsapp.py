"""A small pretend WhatsApp server (WAHA) that lives in memory.

The bot talks to it exactly like it talks to the real one. It answers questions about groups, contacts and media,
and it writes down every request in `calls`, so a test can see what the bot really did.
"""

import json
import urllib.parse

import httpx

COUNTRY = "9665000000"


class Person:
    """Someone on WhatsApp. `lid` is the hidden id WhatsApp often shows instead of the phone number."""

    def __init__(self, number: str, name: str):
        self.phone = COUNTRY + number
        self.lid = "9000000000000" + number
        self.jid = f"{self.phone}@c.us"
        self.lid_jid = f"{self.lid}@lid"
        self.name = name

    def __repr__(self):
        return f"<{self.name}>"


OWNER = Person("01", "Owner")
RIGHT_HAND = Person("02", "Right Hand")
GROUP_ADMIN = Person("03", "Group Admin")
MEMBER = Person("04", "Member")
OTHER_MEMBER = Person("05", "Other Member")
BANNED = Person("06", "Banned")
BOT = Person("09", "Bot")
EVERYONE = [OWNER, RIGHT_HAND, GROUP_ADMIN, MEMBER, OTHER_MEMBER, BANNED, BOT]

GROUP = "120363000000000001@g.us"  # the bot is an admin here
GROUP_WITHOUT_ADMIN_BOT = "120363000000000002@g.us"

SEND_ACTIONS = ("sendText", "sendSticker", "sendImage", "sendFile", "sendVideo", "sendVoice")


class FakeWhatsApp:
    def __init__(self):
        self.calls = []  # every request the bot made: {"method", "path", "query", "body"}
        self.files = {}  # file name -> bytes, served from /api/files/...
        self.messages = {}  # message id -> the full message, for "give me this message with its media"
        self.broken = set()  # last word of a path that should fail with HTTP 500, for example {"sendText"}

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._answer))

    def add_media(self, message_id: str, data: bytes, mimetype: str, filename: str = "file") -> None:
        """Makes a message with a photo, video, voice note... that the bot can download."""
        self.files[filename] = data
        self.messages[message_id] = {
            "id": message_id,
            "hasMedia": True,
            "media": {"url": f"http://localhost:3000/api/files/default/{filename}", "mimetype": mimetype, "filename": None},
            "_data": {"mimetype": mimetype},
        }

    @property
    def sent(self) -> list:
        """Only the messages the bot sent (no typing signs, no questions about groups)."""
        return [c for c in self.calls if c["path"].rsplit("/", 1)[-1] in SEND_ACTIONS]

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path = urllib.parse.unquote(request.url.path)
        query = dict(request.url.params)
        body = json.loads(request.content) if request.content else None
        self.calls.append({"method": request.method, "path": path, "query": query, "body": body})
        if path.rsplit("/", 1)[-1] in self.broken:
            return httpx.Response(500, json={"error": "broken on purpose"})
        status, answer = self._route(request.method, path, query)
        if isinstance(answer, bytes):
            return httpx.Response(status, content=answer)
        return httpx.Response(status, json=answer)

    def _route(self, method: str, path: str, query: dict):
        parts = path.strip("/").split("/")[1:]  # without "api"
        if method == "POST":
            return 201, {"id": f"true_sent_{len(self.calls)}"}
        if method in ("DELETE", "PUT"):
            return 200, {}
        if parts == ["sessions"]:
            me = {"id": BOT.jid, "lid": BOT.lid_jid, "pushName": BOT.name}
            return 200, [{"name": "default", "status": "WORKING", "me": me}]
        if parts[0] == "files":
            data = self.files.get(parts[-1])
            return (200, data) if data else (404, {})
        if parts == ["contacts", "all"]:
            return 200, [{"id": p.jid, "number": p.lid, "pushname": p.name} for p in EVERYONE]
        if parts == ["contacts", "check-exists"]:
            person = next((p for p in EVERYONE if p.phone == query.get("phone")), None)
            return 200, {"numberExists": bool(person), "chatId": person.lid_jid if person else None}
        if parts == ["contacts"]:
            person = self._find(query.get("contactId", ""))
            return (200, {"id": person.jid, "pushname": person.name}) if person else (404, {})
        if len(parts) == 3 and parts[1] in ("lids", "contacts"):
            person = self._find(parts[2])
            if not person:
                return 404, {}
            return 200, {"lid": person.lid_jid, "pn": person.jid} if parts[1] == "lids" else {"id": person.jid}
        if parts[-1] == "groups":
            return 200, [self._group(GROUP), self._group(GROUP_WITHOUT_ADMIN_BOT)]
        if len(parts) >= 2 and parts[-2] == "groups":
            known = parts[-1] in (GROUP, GROUP_WITHOUT_ADMIN_BOT)
            return (200, self._group(parts[-1])) if known else (404, {})
        if len(parts) >= 2 and parts[-2] == "messages":
            message = self.messages.get(parts[-1])
            return (200, message) if message else (404, {})
        if parts[-1] == "messages":
            return 200, list(self.messages.values())
        return 404, {}

    @staticmethod
    def _find(any_id: str):
        digits = any_id.split("@")[0]
        return next((p for p in EVERYONE if digits in (p.phone, p.lid)), None)

    @staticmethod
    def _group(group_id: str) -> dict:
        admins = [GROUP_ADMIN] + ([BOT] if group_id == GROUP else [])
        people = [{"id": {"_serialized": p.jid}, "isAdmin": p in admins, "isSuperAdmin": False} for p in EVERYONE if p is not BANNED]
        name = "Test Group" if group_id == GROUP else "Group Where The Bot Is Not Admin"
        return {"id": {"_serialized": group_id}, "name": name, "groupMetadata": {"subject": name, "participants": people}}
