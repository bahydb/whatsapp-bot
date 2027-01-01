"""Whole-message tests for custom commands: match types, permissions, order, Arabic variants, and answer types."""

import base64
import os
import re
import sqlite3
import uuid
from pathlib import Path

import pytest

from app.core.config import ASSETS_DIR
from tests.flows.harness import (
    BANNED, BOT, DM, GROUP_ADMIN, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND, as_json,
)


@pytest.fixture
def add_asset():
    """Creates a temporary asset file on disk and in media_files, and deletes it after the test."""
    created: list[Path] = []

    def _make(filename: str, mimetype: str, data: bytes) -> int:
        disk_name = f"_flow_test_{uuid.uuid4().hex}_{filename}"
        path = ASSETS_DIR / disk_name
        path.write_bytes(data)
        created.append(path)
        conn = sqlite3.connect(os.environ["BOT_DB_PATH"])
        try:
            with conn:
                return conn.execute(
                    "INSERT INTO media_files (filename, original_name, mimetype, size_bytes) VALUES (?, ?, ?, ?)",
                    (disk_name, filename, mimetype, len(data)),
                ).lastrowid
        finally:
            conn.close()

    yield _make
    for path in created:
        path.unlink(missing_ok=True)


def test_exact_contains_and_startswith_matching(bot):
    bot.add_command(triggers="hello", match_type="exact", response_text="hi")
    bot.add_command(triggers="sleeping", match_type="exact", response_text="nope", is_active=0)
    bot.add_command(triggers="cat, وجدي", match_type="contains", response_text="found")
    bot.add_command(triggers="price, 67", match_type="startswith", response_text="ok")

    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    assert bot.say("hello", sender=MEMBER) == ["hi"]
    assert bot.say("hello", sender=MEMBER, chat=DM) == ["hi"]
    assert bot.say("hello world", sender=MEMBER) == []
    assert bot.say("-sleeping", sender=OWNER) == []
    assert bot.send("-hello", sender=MEMBER, media=b"img-bytes") == []

    assert bot.say("my cat is here", sender=MEMBER) == ["found"]
    assert bot.say("category", sender=MEMBER) == []
    assert bot.say("اهلا وجدي كيفك", sender=MEMBER) == ["found"]
    assert bot.say("هذا خبر وجديد", sender=MEMBER) == []

    assert bot.say("price list", sender=MEMBER) == ["ok"]
    assert bot.say("the price list", sender=MEMBER) == []
    assert bot.say("67 riyals", sender=MEMBER) == ["ok"]
    assert bot.say("678 riyals", sender=MEMBER) == []


def test_bot_mention_and_every_message_match_types(bot):
    bot.add_command(triggers="check", match_type="bot_mention", response_text="checked")
    bot.add_command(triggers="(bot mention)", match_type="bot_mention", response_text="yes?")
    assert bot.say("check", sender=MEMBER) == []
    assert bot.say("check", sender=MEMBER, mentions=(BOT,)) == ["checked"]
    assert bot.say("check", sender=MEMBER, reply_to=BOT) == ["checked"]
    assert bot.say("@bot check", sender=MEMBER) == ["checked"]
    assert bot.say("@البوت", sender=MEMBER) == ["yes?"]

    bot.add_command(triggers="*", match_type="every_message", response_text="unrestricted")
    assert bot.say("anything", sender=MEMBER) == []
    bot.add_command(triggers="*", match_type="every_message", response_text="watched", allowed_numbers=MEMBER.phone)
    bot.add_command(triggers="hi", match_type="exact", response_text="specific")
    assert bot.say("random chat", sender=MEMBER) == ["watched"]
    assert bot.say("random chat", sender=OTHER_MEMBER) == []
    assert bot.say("random chat", sender=OWNER) == []
    assert bot.say("hi", sender=MEMBER) == ["specific"]


def test_admin_only_allowed_numbers_and_reply_in_groups_gate(bot):
    bot.ban(BANNED)
    bot.add_command(triggers="secret", response_text="top secret", admin_only=1)
    assert bot.say("-secret", sender=OWNER) == ["top secret"]
    assert bot.say("-secret", sender=OWNER, use_lid=True) == ["top secret"]
    assert bot.say("-secret", sender=RIGHT_HAND) == ["top secret"]
    for sender in (GROUP_ADMIN, MEMBER, BANNED):
        assert bot.say("-secret", sender=sender) == []

    local_member = "0" + MEMBER.phone[3:]
    bot.add_command(triggers="vip", response_text="vip only", allowed_numbers=f"{local_member}, {BANNED.phone}")
    assert bot.say("-vip", sender=MEMBER) == ["vip only"]
    for sender in (OWNER, RIGHT_HAND, BANNED):
        assert bot.say("-vip", sender=sender) == []

    bot.add_command(triggers="hello", response_text="hi")
    bot.add_command(triggers="ping", match_type="bot_mention", response_text="pong")
    bot.set(reply_in_groups="0")
    assert bot.say("-hello", sender=MEMBER) == [] and bot.say("-hello", sender=GROUP_ADMIN) == []
    assert bot.say("-hello", sender=OWNER) == ["hi"] and bot.say("-hello", sender=RIGHT_HAND) == ["hi"]
    assert bot.say("hello", sender=MEMBER, chat=DM) == ["hi"]
    assert bot.say("ping", sender=MEMBER, mentions=(BOT,)) == ["pong"]


def test_order_when_several_commands_match_and_arabic_spelling_variants(bot):
    bot.add_command(triggers="go", match_type="contains", response_text="contains")
    bot.add_command(triggers="go", match_type="startswith", response_text="startswith")
    bot.add_command(triggers="go", match_type="exact", response_text="exact")
    bot.add_command(triggers="go", match_type="bot_mention", response_text="mention")
    assert bot.say("go", sender=MEMBER, mentions=(BOT,)) == ["mention"]
    assert bot.say("go", sender=MEMBER) == ["exact"]
    assert bot.say("go now", sender=MEMBER) == ["startswith"]
    assert bot.say("let us go now", sender=MEMBER) == ["contains"]

    bot.add_command(triggers="rank", match_type="exact", response_text="public")
    bot.add_command(triggers="rank", match_type="exact", response_text="admin", admin_only=1)
    bot.add_command(triggers="rank", match_type="exact", response_text="vip", allowed_numbers=OWNER.phone)
    assert bot.say("rank", sender=OWNER) == ["vip"]
    assert bot.say("rank", sender=RIGHT_HAND) == ["admin"]
    assert bot.say("rank", sender=MEMBER) == ["public"]

    bot.add_command(triggers="أهلاً، مدرسة، سلوى", match_type="exact", response_text="هلا")
    for text in ("اهلا", "إهلا", "آهلا", "أَهْلاً", "اهـــلا", "مدرسه", "سلوى", "سلوي"):
        assert bot.say(text, sender=MEMBER) == ["هلا"], text


def test_text_media_countdown_and_copy_command_answers(bot, add_asset):
    bot.add_command(triggers="greet", match_type="startswith", response_text="cmd={command} raw={input}", reply_to_message=0)
    sent = bot.send("greet everyone", sender=MEMBER)[0]["body"]
    assert sent["text"] == "cmd=greet raw=greet everyone" and "reply_to" not in sent

    bot.add_command(triggers="roll", response_text="one\n---\ntwo")
    assert bot.say("roll", sender=MEMBER)[0] in ("one", "two")

    bot.add_command(triggers="poke", response_text="hey {mention}", target_quoted=1)
    poked = bot.send("-poke", sender=MEMBER, reply_to=OTHER_MEMBER)[0]["body"]
    assert f"@{OTHER_MEMBER.phone}" in poked["text"] and OTHER_MEMBER.jid in poked["mentions"]

    stk_id = add_asset("fun.webp", "image/webp", b"FAKEWEBP")
    img_id = add_asset("pic.jpg", "image/jpeg", b"FAKEJPG")
    vid_id = add_asset("clip.mp4", "video/mp4", b"FAKEMP4")
    doc_id = add_asset("guide.pdf", "application/pdf", b"FAKEPDF")
    bot.add_command(triggers="stk", response_type="sticker", media_id=stk_id)
    bot.add_command(triggers="stktxt", response_type="sticker", response_text="fallback text")
    bot.add_command(triggers="pic", response_type="image", media_id=img_id, response_text="nice photo")
    bot.add_command(triggers="vid", response_type="image", media_id=vid_id, response_text="watch this")  # "picture or video"
    bot.add_command(triggers="doc", response_type="document", media_id=doc_id, response_text="read this")

    stk_sent = bot.send("-stk", sender=MEMBER)[0]
    assert stk_sent["path"].endswith("/sendSticker") and base64.b64decode(stk_sent["body"]["file"]["data"]) == b"FAKEWEBP"
    assert bot.say("-stktxt", sender=MEMBER) == ["fallback text"]
    img_sent = bot.send("-pic", sender=MEMBER)[0]
    assert img_sent["path"].endswith("/sendImage") and img_sent["body"]["caption"] == "nice photo"
    vid_sent = bot.send("-vid", sender=MEMBER)[0]
    assert vid_sent["path"].endswith("/sendVideo") and vid_sent["body"]["caption"] == "watch this"
    doc_sent = bot.send("-doc", sender=MEMBER)[0]
    assert doc_sent["path"].endswith("/sendFile") and doc_sent["body"]["caption"] == "read this"

    bot.add_command(triggers="cd_future", response_type="countdown", response_text="2099-12-31T20:00:00 | العيد")
    bot.add_command(triggers="cd_past", response_type="countdown", response_text="2020-01-01T00:00:00 | قديم")
    bot.add_command(triggers="cd_week", response_type="countdown", response_text=as_json({"mode": "weekly", "day_of_week": "friday", "time": "12:00", "title": "الجمعة"}))
    bot.add_command(triggers="cd_bad", response_type="countdown", response_text="not-a-date")
    bot.add_command(triggers="echo1", response_type="copy_command", response_text=as_json({"position": "middle", "prefix": "Hi", "suffix": "!", "wrap_style": "parentheses", "use_space": True}))
    bot.add_command(triggers="echo2", response_type="copy_command", response_text="You said {command}")

    future_reply = bot.say("-cd_future", sender=MEMBER)[0]
    assert future_reply.startswith("العيد\n") and re.search("يوم|أيام", future_reply)
    assert "حان موعد" in bot.say("-cd_past", sender=MEMBER)[0]
    assert bot.say("-cd_week", sender=MEMBER)[0].startswith("الجمعة\n")
    assert "غير صالح" in bot.say("-cd_bad", sender=MEMBER)[0]
    assert bot.say("-echo1", sender=MEMBER) == ["Hi (echo1) !"]
    assert bot.say("-echo2", sender=MEMBER) == ["You said echo2"]
