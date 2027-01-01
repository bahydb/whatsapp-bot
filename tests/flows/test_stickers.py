"""Whole-message tests for the sticker maker (-sticker, -s, -ستكرها, -لصقها)."""

import base64
import io
import json
import struct

import pytest
from PIL import Image, ImageDraw

from tests.flows.harness import (
    BANNED, DM, GROUP, GROUP_ADMIN, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND,
)


def make_photo(size=(200, 120), color=(40, 120, 200), fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


def make_drawing() -> bytes:
    """A red circle on plain white so background removal uses its fast drawing path."""
    img = Image.new("RGB", (200, 200), (255, 255, 255))
    ImageDraw.Draw(img).ellipse((40, 40, 160, 160), fill=(220, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_webp(animated: bool = False) -> bytes:
    buf = io.BytesIO()
    f1 = Image.new("RGBA", (512, 512), (200, 50, 50, 255))
    if animated:
        f2 = Image.new("RGBA", (512, 512), (50, 50, 200, 255))
        f1.save(buf, format="WEBP", save_all=True, append_images=[f2], duration=100, loop=0)
    else:
        f1.save(buf, format="WEBP", lossless=True)
    return buf.getvalue()


def read_webp_exif(raw: bytes) -> dict:
    pos = 12
    while pos + 8 <= len(raw):
        fourcc = raw[pos:pos + 4]
        size = struct.unpack("<I", raw[pos + 4:pos + 8])[0]
        data = raw[pos + 8:pos + 8 + size]
        if fourcc == b"EXIF":
            payload = data[22:] if len(data) > 22 else data
            brace = payload.find(b"{")
            if brace != -1:
                return json.loads(payload[brace:].decode("utf-8"))
        pos += 8 + size + (size % 2)
    return {}


def extract_sticker(sent: list) -> tuple[Image.Image, dict]:
    stickers = [m for m in sent if m["path"].endswith("sendSticker")]
    assert len(stickers) == 1, f"expected 1 sticker, got {len(stickers)}: {sent}"
    raw = base64.b64decode(stickers[0]["body"]["file"]["data"])
    assert raw.startswith(b"RIFF") and raw[8:12] == b"WEBP"
    return Image.open(io.BytesIO(raw)).convert("RGBA"), read_webp_exif(raw)


def texts_in(sent: list) -> list[str]:
    return [m["body"]["text"] for m in sent if m["path"].endswith("sendText")]


def reply_to_media(bot, command, data, mimetype, *, sender=MEMBER, quoted=OTHER_MEMBER) -> list:
    event = bot.message(command, sender=sender, chat=GROUP, reply_to=quoted, reply_text="media")
    quoted_id = event["payload"]["_data"]["quotedMsg"]["id"]["_serialized"]
    bot.whatsapp.add_media(quoted_id, data, mimetype, f"{quoted_id}.bin")
    before = len(bot.whatsapp.sent)
    bot.play(event)
    return bot.whatsapp.sent[before:]


@pytest.mark.parametrize("sender,command", [
    (OWNER, "-sticker"), (RIGHT_HAND, "-s"), (GROUP_ADMIN, "-ستكرها"), (MEMBER, "-لصقها"),
])
def test_photo_caption_creates_512_webp_sticker_for_allowed_roles(bot, sender, command):
    bot.set(sticker_pack_author="My Bot")
    img, exif = extract_sticker(bot.send(command, sender=sender, media=make_photo(), mimetype="image/jpeg"))
    assert img.size == (512, 512) and exif["sticker-pack-publisher"] == "My Bot"


def test_banned_sender_cannot_make_stickers(bot):
    bot.ban(BANNED)
    assert bot.send("-sticker", sender=BANNED, media=make_photo(), mimetype="image/jpeg") == []


def test_group_requires_dash_and_private_chat_works_without_dash(bot):
    photo = make_photo()
    for word in ("sticker", "s", "ستكرها", "لصقها"):
        assert bot.send(word, sender=MEMBER, chat=GROUP, media=photo, mimetype="image/jpeg") == []
    for word in ("sticker", "s", "ستكرها", "-sticker"):
        img, _ = extract_sticker(bot.send(word, sender=MEMBER, chat=DM, media=photo, mimetype="image/jpeg"))
        assert img.size == (512, 512)


def test_reply_to_photo_and_existing_sticker_converts_quoted_media(bot):
    img, _ = extract_sticker(reply_to_media(bot, "-sticker", make_photo(fmt="PNG"), "image/png"))
    assert img.size == (512, 512)
    img2, exif2 = extract_sticker(reply_to_media(bot, '-s r "Fresh"', make_webp(), "image/webp"))
    assert img2.size == (512, 512) and exif2["sticker-pack-name"] == "Fresh"
    img3, _ = extract_sticker(reply_to_media(bot, "-sticker", make_photo((1024, 768), fmt="WEBP"), "image/webp"))
    assert img3.size == (512, 512)


def test_rights_letter_sets_sender_name_or_custom_credit_in_exif(bot):
    photo = make_photo()
    for cmd, sender, expected in [
        ("-sticker r", MEMBER, MEMBER.name),
        ("-ستكرها ح", OWNER, OWNER.name),
        ('-sticker r "My Pack"', MEMBER, "My Pack"),
        ("-ستكرها ح «حقوقي»", MEMBER, "حقوقي"),
    ]:
        _, exif = extract_sticker(bot.send(cmd, sender=sender, media=photo, mimetype="image/jpeg"))
        assert exif["sticker-pack-name"] == expected


def test_sound_letter_on_silent_photo_sends_sticker_and_notice(bot):
    photo = make_photo()
    sent_en = bot.send('-sticker s r "Combo"', sender=MEMBER, media=photo, mimetype="image/jpeg")
    _, exif = extract_sticker(sent_en)
    assert exif["sticker-pack-name"] == "Combo"
    assert any("no audio" in t.lower() for t in texts_in(sent_en))

    sent_ar = bot.send("-ستكرها ص", sender=MEMBER, media=photo, mimetype="image/jpeg")
    extract_sticker(sent_ar)
    assert any("لا يوجد صوت" in t for t in texts_in(sent_ar))


def test_cutout_letter_removes_plain_background_and_warns_on_animated(bot):
    img, _ = extract_sticker(bot.send("-sticker p", sender=MEMBER, media=make_drawing(), mimetype="image/png"))
    assert img.size == (512, 512) and img.getpixel((0, 0))[3] == 0 and img.getpixel((256, 256))[3] > 200

    anim = make_webp(animated=True)
    sent_en = bot.send("-sticker p", sender=MEMBER, media=anim, mimetype="image/webp")
    extract_sticker(sent_en)
    assert any("only works on photos" in t.lower() for t in texts_in(sent_en))

    sent_ar = bot.send("-ستكرها ش", sender=MEMBER, media=anim, mimetype="image/webp")
    extract_sticker(sent_ar)
    assert any("الصور والملصقات الثابتة فقط" in t for t in texts_in(sent_ar))


def test_blur_setting_controls_rectangular_photo_padding(bot):
    wide = make_photo(size=(240, 100))
    bot.set(sticker_blur_enabled="1")
    blurred, _ = extract_sticker(bot.send("-sticker", sender=MEMBER, media=wide, mimetype="image/jpeg"))
    assert blurred.getpixel((0, 0))[3] == 255
    bot.set(sticker_blur_enabled="0")
    clear, _ = extract_sticker(bot.send("-sticker", sender=MEMBER, media=wide, mimetype="image/jpeg"))
    assert clear.getpixel((0, 0))[3] == 0


def test_wrong_input_no_media_corrupt_bytes_and_invalid_flags(bot):
    assert any("No image, video, or sticker found" in t for t in bot.say("-sticker", sender=MEMBER))
    assert any("لم يتم العثور على صورة" in t for t in bot.say("-ستكرها", sender=MEMBER))

    sent_bad = bot.send("-sticker", sender=MEMBER, media=b"not an image" * 1000, mimetype="image/jpeg")
    assert not [m for m in sent_bad if m["path"].endswith("sendSticker")]
    assert any("failed to convert" in t.lower() for t in texts_in(sent_bad))

    photo = make_photo()
    for wrong in ("-sticker extra", "-s hello", "-ستكرها كلمة", '-sticker "no flag"', '-sticker r "a" "b"'):
        assert bot.send(wrong, sender=MEMBER, media=photo, mimetype="image/jpeg") == [], wrong
