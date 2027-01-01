"""Whole-message tests for -transcribe / -اكتبها and -summarize / -لخصها."""

import pytest

from tests.flows.harness import (
    BANNED, DM, GROUP, GROUP_ADMIN, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND,
)

LONG_EN = ("This is a long message that should be summarised because it has more than "
           "fifteen words in total and enough characters.")
LONG_AR = ("هذه رسالة طويلة تحتوي على كلمات كثيرة جدا لكي يتم تلخيصها من قبل البوت "
           "بسهولة وبدون أي مشكلة على الاطلاق")


def texts(sent: list) -> str:
    return "\n".join(m["body"]["text"] for m in sent if m["path"].endswith("sendText"))


@pytest.fixture(autouse=True)
def no_api_key(monkeypatch):
    """The bot must behave as if no Gemini key was ever configured."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def quoted_media_reply(bot, command: str, *, sender=MEMBER, quoted_type="ptt",
                       mimetype="audio/ogg; codecs=opus") -> list:
    """Sends `command` as a reply to someone else's photo/voice note."""
    event = bot.message(command, sender=sender, chat=GROUP, reply_to=OTHER_MEMBER, reply_text="")
    quoted = event["payload"]["_data"]["quotedMsg"]
    quoted_id = quoted["id"]["_serialized"]
    filename = f"{quoted_id}.bin"
    bot.whatsapp.add_media(quoted_id, b"OggS" + b"\x00" * 300, mimetype, filename)
    quoted.update(type=quoted_type, media={
        "url": f"http://localhost:3000/api/files/default/{filename}", "mimetype": mimetype,
    })
    before = len(bot.whatsapp.sent)
    bot.play(event)
    return bot.whatsapp.sent[before:]


# ---------------------------------------------------------------- -transcribe / -اكتبها

def test_transcribe_without_reply_explains_in_the_language_of_the_command(bot):
    assert "Please reply to a voice note" in texts(bot.send("-transcribe", sender=MEMBER))
    assert "يرجى الرد" in texts(bot.send("-اكتبها", sender=MEMBER))


def test_transcribe_on_a_text_message_is_refused(bot):
    assert "not an audio" in texts(bot.send("-transcribe", sender=MEMBER, reply_to=OTHER_MEMBER, reply_text="hi"))
    assert "ليست مقطعاً صوتياً" in texts(bot.send("-اكتبها", sender=MEMBER, reply_to=OTHER_MEMBER, reply_text="hi"))


def test_transcribe_voice_note_reply_without_api_key_says_key_is_missing(bot):
    sent_en = quoted_media_reply(bot, "-transcribe", sender=MEMBER, quoted_type="ptt")
    assert "Gemini API key is not configured" in texts(sent_en)

    sent_ar = quoted_media_reply(bot, "-اكتبها", sender=GROUP_ADMIN, quoted_type="audio",
                                 mimetype="audio/mpeg")
    assert "مفتاح Gemini" in texts(sent_ar)


def test_transcribe_without_reply_auto_detects_recent_voice_note(bot):
    voice_id = f"false_{GROUP}_3AVOICE_{OTHER_MEMBER.jid}"
    bot.whatsapp.add_media(voice_id, b"OggS" + b"\x00" * 300, "audio/ogg; codecs=opus", f"{voice_id}.ogg")
    bot.whatsapp.messages[voice_id]["type"] = "ptt"

    sent = bot.send("-transcribe", sender=MEMBER)
    assert "Gemini API key is not configured" in texts(sent)


def test_transcribe_works_for_member_and_right_hand_and_ignores_banned(bot):
    assert bot.say("-transcribe", sender=RIGHT_HAND, reply_to=OTHER_MEMBER, reply_text="hi") != []
    assert bot.say("-اكتبها", sender=GROUP_ADMIN, reply_to=OTHER_MEMBER, reply_text="hi") != []
    bot.ban(BANNED)
    assert bot.say("-transcribe", sender=BANNED) == []


def test_transcribe_needs_a_dash_in_groups_but_not_in_private_chat(bot):
    for word in ("transcribe", "اكتبها", "text"):
        assert bot.say(word, sender=MEMBER, chat=GROUP) == [], word
    for word in ("-transcribe", "transcribe", "-اكتبها", "اكتبها", "-text"):
        assert bot.say(word, sender=MEMBER, chat=DM) != [], word


def test_transcribe_on_a_photo_says_it_is_not_audio(bot):
    sent = quoted_media_reply(bot, "-transcribe", sender=MEMBER, quoted_type="image", mimetype="image/jpeg")
    assert "not an audio" in texts(sent)


def test_transcribe_attached_image_says_it_is_not_audio(bot):
    sent = bot.send("-transcribe", sender=MEMBER, media=b"\xff\xd8\xff" + b"\x00" * 300, mimetype="image/jpeg")
    assert "not an audio" in texts(sent)


def test_transcribe_as_caption_on_an_audio_message_reaches_the_audio(bot):
    sent = bot.send("-transcribe", sender=MEMBER, media=b"OggS" + b"\x00" * 300, mimetype="audio/ogg")
    assert "Gemini API key is not configured" in texts(sent)


def test_transcribe_admin_only_setting_ignores_non_admins(bot):
    bot.set(transcription_admin_only="1")
    for person in (MEMBER, OTHER_MEMBER, GROUP_ADMIN):
        assert bot.say("-transcribe", sender=person) == [], person
        assert bot.say("-اكتبها", sender=person) == [], person
    assert bot.say("-transcribe", sender=OWNER) != []
    assert bot.say("-اكتبها", sender=RIGHT_HAND) != []


# ---------------------------------------------------------------- -summarize / -لخصها

def test_summarize_without_reply_explains_in_the_language_of_the_command(bot):
    assert "Please reply to a text" in texts(bot.send("-summarize", sender=MEMBER))
    assert "يرجى الرد" in texts(bot.send("-لخصها", sender=MEMBER))


def test_summarize_on_a_short_text_is_refused(bot):
    assert "too short" in texts(bot.send("-summarize", sender=MEMBER, reply_to=OTHER_MEMBER, reply_text="ok"))
    assert "قصيرة" in texts(bot.send("-لخصها", sender=MEMBER, reply_to=OTHER_MEMBER, reply_text="تمام"))


def test_summarize_long_text_without_api_key_says_key_is_missing(bot):
    assert "Gemini API key is not configured" in texts(
        bot.send("-summarize", sender=MEMBER, reply_to=OTHER_MEMBER, reply_text=LONG_EN))
    assert "مفتاح Gemini" in texts(
        bot.send("-لخصها", sender=GROUP_ADMIN, reply_to=OTHER_MEMBER, reply_text=LONG_AR))


def test_summarize_on_a_sticker_caption_is_unsupported(bot):
    sticker = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 100
    assert "cannot be summarized" in texts(
        bot.send("-summarize", sender=MEMBER, media=sticker, mimetype="image/webp", kind="sticker"))
    assert "لا يمكن تلخيص" in texts(
        bot.send("-لخصها", sender=MEMBER, media=sticker, mimetype="image/webp", kind="sticker"))


def test_summarize_on_a_photo_reply_without_api_key_asks_for_the_key(bot):
    sent = quoted_media_reply(bot, "-summarize", sender=MEMBER, quoted_type="image", mimetype="image/jpeg")
    assert "Gemini API key is not configured" in texts(sent)


def test_summarize_needs_a_dash_in_groups_but_not_in_private_chat(bot):
    for word in ("summarize", "لخصها"):
        assert bot.say(word, sender=MEMBER, chat=GROUP) == [], word
    for word in ("-summarize", "summarize", "-لخصها", "لخصها"):
        assert bot.say(word, sender=MEMBER, chat=DM) != [], word


def test_summarize_admin_only_setting_ignores_non_admins(bot):
    bot.set(summary_admin_only="1")
    for person in (MEMBER, OTHER_MEMBER, GROUP_ADMIN):
        assert bot.say("-summarize", sender=person) == [], person
        assert bot.say("-لخصها", sender=person) == [], person
    assert bot.say("-summarize", sender=OWNER) != []
    assert bot.say("-لخصها", sender=RIGHT_HAND) != []
