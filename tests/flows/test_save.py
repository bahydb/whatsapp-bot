"""Whole-message tests for saving media into the dashboard library (saveit, save, حفظ)."""

import io
import os
import sqlite3

import pytest
from PIL import Image

from app.core.config import ASSETS_DIR
from tests.flows.harness import (
    BANNED, DM, GROUP, GROUP_ADMIN, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND,
)


def image_bytes(fmt="JPEG", size=(80, 60)):
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 40, 40)).save(buf, format=fmt)
    return buf.getvalue()


def static_sticker_bytes():
    buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (255, 0, 0, 255)).save(buf, format="WEBP", lossless=True)
    return buf.getvalue()


@pytest.fixture
def saved_media(bot):
    """Rows in media_files saved during the test; deletes their asset files after it."""
    def rows():
        conn = sqlite3.connect(os.environ["BOT_DB_PATH"])
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM media_files ORDER BY id")]
        finally:
            conn.close()

    yield rows
    for row in rows():
        (ASSETS_DIR / row["filename"]).unlink(missing_ok=True)


def reply_with_media(bot, command, data, mimetype, *, sender=OWNER, quoted=MEMBER, chat=GROUP):
    """Replies to a message that had media, registering the quoted message in fake WAHA."""
    event = bot.message(command, sender=sender, chat=chat, reply_to=quoted, reply_text="old media")
    quoted_id = event["payload"]["_data"]["quotedMsg"]["id"]["_serialized"]
    event["payload"]["_data"]["quotedMsg"].update(type=mimetype.split("/")[0], mimetype=mimetype)
    bot.whatsapp.add_media(quoted_id, data, mimetype, f"{quoted_id}.bin")
    before = len(bot.whatsapp.sent)
    bot.play(event)
    return [m["body"].get("text") for m in bot.whatsapp.sent[before:] if m["path"].endswith("sendText")]


def test_owner_saveit_on_photo_saves_jpeg_and_confirms(bot, saved_media):
    photo = image_bytes()
    answer = bot.say("-saveit", sender=OWNER, media=photo, mimetype="image/jpeg")
    assert len(answer) == 1 and "Saved to Media Library" in answer[0]
    rows = saved_media()
    assert len(rows) == 1
    row = rows[0]
    assert row["mimetype"] == "image/jpeg" and row["filename"].endswith(".jpg")
    assert row["original_name"].startswith("photo_") and row["original_name"] in answer[0]
    assert row["size_bytes"] == len(photo)
    assert (ASSETS_DIR / row["filename"]).read_bytes() == photo


@pytest.mark.parametrize("command,sender,chat,fmt,mime,confirmation", [
    ("- save", RIGHT_HAND, GROUP, "PNG", "image/png", "Saved to Media Library"),
    ("-save", OWNER, DM, "JPEG", "image/jpeg", "Saved to Media Library"),
    ("saveit", RIGHT_HAND, DM, "PNG", "image/png", "Saved to Media Library"),
    ("– حفظ", OWNER, GROUP, "JPEG", "image/jpeg", "تم الحفظ بنجاح"),
    ("-حفظ", RIGHT_HAND, GROUP, "PNG", "image/png", "تم الحفظ بنجاح"),
])
def test_save_words_and_formats_work_in_groups_and_private_chat(
        bot, saved_media, command, sender, chat, fmt, mime, confirmation):
    data = image_bytes(fmt)
    answer = bot.say(command, sender=sender, chat=chat, media=data, mimetype=mime)
    assert len(answer) == 1 and confirmation in answer[0]
    rows = saved_media()
    assert len(rows) == 1
    extension = ".jpg" if mime == "image/jpeg" else ".png"
    assert rows[0]["mimetype"] == mime and rows[0]["filename"].endswith(extension)
    assert (ASSETS_DIR / rows[0]["filename"]).read_bytes() == data


def test_saveit_on_a_replied_photo_downloads_it_from_whatsapp(bot, saved_media):
    photo = image_bytes("PNG")
    answer = reply_with_media(bot, "-saveit", photo, "image/png")
    assert len(answer) == 1 and "Saved to Media Library" in answer[0]
    row = saved_media()[0]
    assert row["mimetype"] == "image/png" and row["size_bytes"] == len(photo)
    assert "photo_" in answer[0] and "Image" in answer[0]


def test_only_owner_and_right_hand_can_save(bot, saved_media):
    photo = image_bytes()
    for sender in (GROUP_ADMIN, MEMBER, OTHER_MEMBER, BANNED):
        assert bot.say("-saveit", sender=sender, media=photo, mimetype="image/jpeg") == [], sender
    assert saved_media() == []
    assert bot.say("-saveit", sender=OWNER, use_lid=True, media=photo, mimetype="image/jpeg") != []
    assert len(saved_media()) == 1


def test_save_without_media_explains_the_problem_in_the_command_language(bot, saved_media):
    english = bot.say("-save", sender=OWNER)
    assert len(english) == 1 and "No media found to save" in english[0]
    arabic = bot.say("-حفظ", sender=RIGHT_HAND)
    assert len(arabic) == 1 and "لم يتم العثور على وسائط" in arabic[0]
    assert saved_media() == []


def test_media_without_the_save_word_is_not_saved(bot, saved_media):
    assert bot.say("look at this", sender=OWNER, media=image_bytes(), mimetype="image/jpeg") == []
    assert saved_media() == []


def test_static_sticker_is_converted_to_a_png_photo(bot, saved_media):
    sticker = static_sticker_bytes()
    english = bot.say("-saveit", sender=OWNER, media=sticker, mimetype="image/webp")
    assert len(english) == 1 and "Image (Static Sticker)" in english[0]
    arabic = bot.say("-حفظ", sender=RIGHT_HAND, media=sticker, mimetype="image/webp")
    assert len(arabic) == 1 and "صورة (ملصق ثابت)" in arabic[0]
    rows = saved_media()
    assert len(rows) == 2
    for row in rows:
        assert row["mimetype"] == "image/png" and row["filename"].endswith(".png")
        assert row["original_name"].startswith("sticker_photo_")
        assert (ASSETS_DIR / row["filename"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_video_is_saved_as_mp4(bot, saved_media):
    video = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 300
    answer = bot.say("-save", sender=OWNER, media=video, mimetype="video/mp4")
    assert len(answer) == 1 and "Video" in answer[0] and "video_" in answer[0]
    row = saved_media()[0]
    assert row["mimetype"] == "video/mp4" and row["filename"].endswith(".mp4")
    assert row["original_name"].startswith("video_") and row["size_bytes"] == len(video)


def test_voice_note_is_saved_as_audio_not_as_a_png_photo(bot, saved_media):
    voice = b"OggS\x00\x02" + b"\x00" * 80
    answer = bot.say("-saveit", sender=OWNER, media=voice, mimetype="audio/ogg; codecs=opus")
    assert len(answer) == 1
    rows = saved_media()
    assert len(rows) == 1
    assert rows[0]["mimetype"].startswith("audio/"), rows[0]
    assert rows[0]["filename"].endswith((".ogg", ".opus", ".oga")), rows[0]


def test_save_it_confirmation_text_and_silence_switches(bot, saved_media):
    photo = image_bytes()
    bot.set(msg_text_sys_saveit_success="Saved custom {name} as {type} ({size})")
    custom = bot.say("-saveit", sender=OWNER, media=photo, mimetype="image/jpeg")
    assert len(custom) == 1 and custom[0].startswith("Saved custom photo_") and " as Image (" in custom[0]
    bot.set(msg_silent_sys_saveit_success="1")
    assert bot.say("-save", sender=RIGHT_HAND, media=photo, mimetype="image/jpeg") == []
    assert len(saved_media()) == 2


def test_pdf_document_is_saved_as_a_document_not_as_a_png_photo(bot, saved_media):
    pdf = b"%PDF-1.4\n" + b"0" * 200
    answer = bot.say("-saveit", sender=OWNER, media=pdf, mimetype="application/pdf", kind="document")
    assert len(answer) == 1
    rows = saved_media()
    assert len(rows) == 1
    assert rows[0]["mimetype"] == "application/pdf", rows[0]
    assert rows[0]["filename"].endswith(".pdf"), rows[0]
    assert (ASSETS_DIR / rows[0]["filename"]).read_bytes() == pdf


def test_gif_is_saved_as_gif_or_converted_to_a_real_mp4(bot, saved_media):
    gif = image_bytes("GIF")
    assert gif.startswith(b"GIF8")
    answer = bot.say("-saveit", sender=RIGHT_HAND, media=gif, mimetype="image/gif")
    assert len(answer) == 1
    row = saved_media()[0]
    stored = (ASSETS_DIR / row["filename"]).read_bytes()
    saved_as_gif = row["mimetype"] == "image/gif" and row["filename"].endswith(".gif") and stored.startswith(b"GIF8")
    converted_mp4 = row["mimetype"] == "video/mp4" and row["filename"].endswith(".mp4") and b"ftyp" in stored[:32]
    assert saved_as_gif or converted_mp4, row


def test_more_words_after_the_save_word(bot, saved_media):
    photo = image_bytes()
    assert "تم الحفظ بنجاح" in bot.say("-حفظ الصورة", sender=OWNER, media=photo, mimetype="image/jpeg")[0]
    assert "Saved to Media Library" in reply_with_media(bot, "-save this one", photo, "image/jpeg")[0]
    assert len(saved_media()) == 2


def test_a_sentence_that_starts_with_the_save_word_is_not_a_command(bot):
    """"حفظ الله الجميع" is a common blessing. In groups only "-حفظ" is the command."""
    bot.add_command(triggers="الجميع, date", match_type="contains", response_text="matched")
    for text in ("حفظ الله الجميع", "save the date"):
        for sender in (MEMBER, OWNER):
            assert bot.say(text, sender=sender, chat=GROUP) == ["matched"], (text, sender)
    assert "No media found" in bot.say("-save the date", sender=OWNER, chat=GROUP)[0]
    assert "No media found" in bot.say("save the date", sender=OWNER, chat=DM)[0]


def test_members_can_have_a_custom_command_with_the_save_word(bot):
    bot.add_command(triggers="save", match_type="exact", response_text="Ask an admin")
    assert bot.say("save", sender=MEMBER) == ["Ask an admin"]
    assert bot.say("-save", sender=MEMBER) == []
