import io
import json
import re
import shutil
import subprocess
import tempfile
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image

from app.database import get_setting, set_setting
from app.features.stickers import add_our_name
from app.features.stickers.handler import handle_sticker_command
from app.features.stickers.animated import make_animated_sticker
from app.features.stickers.command import is_sticker_trigger, parse_sticker_command
from app.features.stickers.metadata import inject_whatsapp_metadata


def _extract_exif_json(webp_bytes: bytes) -> dict:
    idx = webp_bytes.find(b"EXIF")
    assert idx != -1
    chunk_len = int.from_bytes(webp_bytes[idx + 4 : idx + 8], "little")
    exif_payload = webp_bytes[idx + 8 : idx + 8 + chunk_len]
    return json.loads(exif_payload[22:].decode("utf-8"))


class TestStickerCommandFlagsAndDefaults:
    def test_parse_flags_variants(self):
        assert vars(parse_sticker_command("-ستكرها", is_group=True)) == {
            "trigger": "ستكرها",
            "want_sound": False,
            "want_rights": False,
            "want_cutout": False,
            "custom_rights": None,
        }
        assert parse_sticker_command("-ستكرها ص", is_group=True).want_sound is True
        assert vars(parse_sticker_command("-ستكرها ح", is_group=True)) == {
            "trigger": "ستكرها",
            "want_sound": False,
            "want_rights": True,
            "want_cutout": False,
            "custom_rights": None,
        }
        assert vars(parse_sticker_command('-ستكرها ح "hello"', is_group=True)) == {
            "trigger": "ستكرها",
            "want_sound": False,
            "want_rights": True,
            "want_cutout": False,
            "custom_rights": "hello",
        }
        assert vars(parse_sticker_command("-ستكرها ص ح “my pack”", is_group=False)) == {
            "trigger": "ستكرها",
            "want_sound": True,
            "want_rights": True,
            "want_cutout": False,
            "custom_rights": "my pack",
        }
        assert vars(parse_sticker_command("-ستكرها ح «My Bot» ص", is_group=True)) == {
            "trigger": "ستكرها",
            "want_sound": True,
            "want_rights": True,
            "want_cutout": False,
            "custom_rights": "My Bot",
        }
        assert is_sticker_trigger("-ستكرها ص ح", is_group=True) is True
        assert is_sticker_trigger("ستكرها ص", is_group=True) is False
        assert is_sticker_trigger("-ستكرها hello", is_group=True) is False

    def test_custom_dashboard_flag_tokens(self):
        orig_sound = get_setting("sticker_sound_flag", "ص")
        orig_rights = get_setting("sticker_rights_flag", "ح")
        try:
            set_setting("sticker_sound_flag", "سوند")
            set_setting("sticker_rights_flag", "حق")
            parsed = parse_sticker_command('-ستكرها سوند حق "custom"', is_group=True)
            assert vars(parsed) == {
                "trigger": "ستكرها",
                "want_sound": True,
                "want_rights": True,
                "want_cutout": False,
                "custom_rights": "custom",
            }
        finally:
            set_setting("sticker_sound_flag", orig_sound or "ص")
            set_setting("sticker_rights_flag", orig_rights or "ح")

    def test_a_new_bot_has_no_author_and_the_owner_can_set_one(self):
        assert (get_setting("sticker_pack_author") or "") == (get_setting("sticker_pack_name") or "") == ""
        set_setting("sticker_pack_author", "My Bot")
        picture = io.BytesIO()
        Image.new("RGB", (64, 64), "red").save(picture, "WEBP")
        payload = json.loads(re.search(rb"\{.*\}", add_our_name(picture.getvalue())).group(0))
        assert payload["sticker-pack-publisher"] == "My Bot"
        assert payload["sticker-pack-name"] == "\u200B"


class TestSoundStickersAndRights:
    def _make_test_mp4(self, with_audio: bool = True) -> bytes:
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            out_path = tf.name
        if with_audio:
            cmd = [
                "ffmpeg", "-y",
                "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=2",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", out_path,
            ]
        else:
            cmd = [
                "ffmpeg", "-y",
                "-f", "lavfi", "-i", "color=c=red:s=320x240:d=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-an", out_path,
            ]
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert proc.returncode == 0
        with open(out_path, "rb") as f:
            data = f.read()
        import os
        os.remove(out_path)
        return data

    @pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
    def test_make_animated_sound_sticker_extracts_opus_and_hash(self):
        mp4_bytes = self._make_test_mp4(with_audio=True)
        sticker_bytes, err, info = make_animated_sticker(
            mp4_bytes, ext=".mp4", pack_name="", author="My Bot", want_sound=True
        )
        assert err is None
        assert sticker_bytes is not None
        assert info["has_audio"] is True
        assert info["audio_ogg"].startswith(b"OggS")
        meta = _extract_exif_json(sticker_bytes)
        assert meta["sticker-pack-publisher"] == "My Bot"
        assert meta["sticker-pack-name"] == "\u200B"
        assert meta["sound-sha256"] == info["sound_sha256"]

    @pytest.mark.anyio
    async def test_handle_sticker_command_rights_and_no_audio_fallback(self):
        set_setting("sticker_pack_author", "My Bot")
        im = Image.new("RGBA", (256, 256), (10, 200, 100, 255))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        png_bytes = buf.getvalue()

        sent_stickers = []
        sent_texts = []

        async def fake_send_sticker(**kwargs):
            sent_stickers.append(kwargs)
            return {"status_code": 200}

        async def fake_send_text(**kwargs):
            sent_texts.append(kwargs)
            return {"status_code": 200}

        msg_payload = {
            "id": "m1",
            "body": "-ستكرها ص ح",
            "_data": {"notifyName": "Haidar"},
            "replyTo": {"id": "m0", "type": "image", "mimetype": "image/png"},
        }
        with patch("app.whatsapp.send_sticker", side_effect=fake_send_sticker), \
             patch("app.whatsapp.send_text", side_effect=fake_send_text), \
             patch("app.whatsapp.fetch_message_media_from_waha", new=AsyncMock(return_value=(png_bytes, "image/png"))):
            handled = await handle_sticker_command(
                msg_payload=msg_payload,
                chat_id="12345@g.us",
                message_id="m1",
                command_text="-ستكرها ص ح",
                is_group=True,
            )

        assert handled is True
        assert len(sent_stickers) == 1
        meta = _extract_exif_json(sent_stickers[0]["file_bytes"])
        assert meta["sticker-pack-name"] == "Haidar"
        assert meta["sticker-pack-publisher"] == "My Bot"
        assert len(sent_texts) == 1
        assert "لا يوجد صوت" in sent_texts[0]["text"]


class TestExistingSoundStickerReplies:
    def _make_small_anim_webp(self, sound_sha256: str = None) -> bytes:
        frames = [Image.new("RGBA", (240, 240), (c, 80, 180, 255)) for c in (40, 160)]
        buf = io.BytesIO()
        frames[0].save(buf, format="WEBP", save_all=True, append_images=frames[1:], duration=100, loop=0)
        return inject_whatsapp_metadata(buf.getvalue(), "OrigPack", "OrigAuthor", sound_sha256=sound_sha256)

    @pytest.mark.anyio
    async def test_reply_sound_flag_on_sound_sticker_fetches_audio_from_waha_and_preserves_frames(self):
        set_setting("sticker_pack_author", "My Bot")
        orig_sha = "SpP+8d9dl6LakIV1B3jaxz9ncpHmFe059gDXfNrwwo0="
        anim_webp = self._make_small_anim_webp(sound_sha256=orig_sha)
        ogg_bytes = b"OggS_fake_opus_audio_stream"
        fake_meta = {"mediaKey": "abc", "directPath": "/v/t62.7114-24/x.enc", "duration": 4, "mimetype": "audio/ogg; codecs=opus"}

        sent_stickers = []
        sent_texts = []

        async def fake_send_sticker(**kwargs):
            sent_stickers.append(kwargs)
            return {"status_code": 201}

        async def fake_send_text(**kwargs):
            sent_texts.append(kwargs)
            return {"status_code": 201}

        # replyTo lacks stickerAudio (real WhatsApp quotedMsg behavior)
        msg_payload = {
            "id": "cmd_1",
            "body": "-ستكرها ص",
            "_data": {"notifyName": "Saad", "quotedStanzaID": "AC451A09"},
            "replyTo": {
                "id": "false_123@g.us_AC451A09_111@lid",
                "media": {"url": "http://localhost:3000/api/files/default/x.webp", "mimetype": "image/webp"},
            },
        }
        with patch("app.whatsapp.send_sticker", side_effect=fake_send_sticker), \
             patch("app.whatsapp.send_text", side_effect=fake_send_text), \
             patch("app.whatsapp.download_media", new=AsyncMock(return_value=anim_webp)), \
             patch("app.whatsapp.fetch_message_sticker_audio_from_waha", new=AsyncMock(return_value=fake_meta)), \
             patch("app.features.stickers.handler.decrypt_whatsapp_sticker_audio", return_value=(ogg_bytes, orig_sha)):
            handled = await handle_sticker_command(
                msg_payload=msg_payload,
                chat_id="123@g.us",
                message_id="cmd_1",
                command_text="-ستكرها ص",
                is_group=True,
            )

        assert handled is True
        assert len(sent_stickers) == 1
        assert len(sent_texts) == 0
        call = sent_stickers[0]
        assert call["sticker_audio"]["mimetype"] == "audio/ogg; codecs=opus"
        assert call["sticker_audio"]["duration"] == 4
        with Image.open(io.BytesIO(call["file_bytes"])) as out_im:
            assert out_im.size == (240, 240)
        meta = _extract_exif_json(call["file_bytes"])
        assert meta["sticker-pack-name"] == "\u200B"
        assert meta["sticker-pack-publisher"] == "My Bot"
        assert meta["sound-sha256"] == orig_sha

    @pytest.mark.anyio
    async def test_reply_sound_and_rights_flags_on_sound_sticker(self):
        set_setting("sticker_pack_author", "My Bot")
        orig_sha = "SpP+8d9dl6LakIV1B3jaxz9ncpHmFe059gDXfNrwwo0="
        anim_webp = self._make_small_anim_webp(sound_sha256=orig_sha)
        ogg_bytes = b"OggS_fake_opus_audio_stream"
        fake_meta = {"mediaKey": "abc", "directPath": "/v/x.enc", "duration": 3, "mimetype": "audio/ogg; codecs=opus"}
        sent_stickers = []

        async def fake_send_sticker(**kwargs):
            sent_stickers.append(kwargs)
            return {"status_code": 201}

        msg_payload = {
            "id": "cmd_2",
            "body": '-ستكرها ص ح "custom"',
            "_data": {"notifyName": "Saad"},
            "replyTo": {"id": "m_orig"},
        }
        with patch("app.whatsapp.send_sticker", side_effect=fake_send_sticker), \
             patch("app.whatsapp.fetch_message_media_from_waha", new=AsyncMock(return_value=(anim_webp, "image/webp"))), \
             patch("app.whatsapp.fetch_message_sticker_audio_from_waha", new=AsyncMock(return_value=fake_meta)), \
             patch("app.features.stickers.handler.decrypt_whatsapp_sticker_audio", return_value=(ogg_bytes, orig_sha)):
            await handle_sticker_command(
                msg_payload=msg_payload,
                chat_id="123@g.us",
                message_id="cmd_2",
                command_text='-ستكرها ص ح "custom"',
                is_group=True,
            )

        assert len(sent_stickers) == 1
        meta = _extract_exif_json(sent_stickers[0]["file_bytes"])
        assert meta["sticker-pack-name"] == "custom"
        assert meta["sticker-pack-publisher"] == "My Bot"
        assert meta["sound-sha256"] == orig_sha
        assert "sticker_audio" in sent_stickers[0]

    @pytest.mark.anyio
    async def test_reply_without_sound_flag_strips_audio_and_updates_rights(self):
        set_setting("sticker_pack_author", "My Bot")
        orig_sha = "SpP+8d9dl6LakIV1B3jaxz9ncpHmFe059gDXfNrwwo0="
        anim_webp = self._make_small_anim_webp(sound_sha256=orig_sha)
        sent_stickers = []
        sent_texts = []

        async def fake_send_sticker(**kwargs):
            sent_stickers.append(kwargs)
            return {"status_code": 201}

        async def fake_send_text(**kwargs):
            sent_texts.append(kwargs)
            return {"status_code": 201}

        for cmd_text, exp_name in [("-ستكرها", "\u200B"), ("-ستكرها ح", "Nasser")]:
            sent_stickers.clear()
            sent_texts.clear()
            msg_payload = {"id": "cmd_3", "body": cmd_text, "_data": {"notifyName": "Nasser"}, "replyTo": {"id": "m_orig"}}
            with patch("app.whatsapp.send_sticker", side_effect=fake_send_sticker), \
                 patch("app.whatsapp.send_text", side_effect=fake_send_text), \
                 patch("app.whatsapp.fetch_message_media_from_waha", new=AsyncMock(return_value=(anim_webp, "image/webp"))):
                await handle_sticker_command(
                    msg_payload=msg_payload,
                    chat_id="123@g.us",
                    message_id="cmd_3",
                    command_text=cmd_text,
                    is_group=True,
                )
            assert len(sent_stickers) == 1
            assert len(sent_texts) == 0
            assert "sticker_audio" not in sent_stickers[0]
            meta = _extract_exif_json(sent_stickers[0]["file_bytes"])
            assert "sound-sha256" not in meta
            assert meta["sticker-pack-name"] == exp_name
            assert meta["sticker-pack-publisher"] == "My Bot"

    @pytest.mark.anyio
    async def test_reply_sound_flag_on_silent_vs_expired_sound_sticker(self):
        sent_stickers = []
        sent_texts = []

        async def fake_send_sticker(**kwargs):
            sent_stickers.append(kwargs)
            return {"status_code": 201}

        async def fake_send_text(**kwargs):
            sent_texts.append(kwargs)
            return {"status_code": 201}

        # Case A: genuinely silent animated sticker + ص
        silent_webp = self._make_small_anim_webp(sound_sha256=None)
        msg_payload = {"id": "cmd_4", "body": "-ستكرها ص", "replyTo": {"id": "m_silent"}}
        with patch("app.whatsapp.send_sticker", side_effect=fake_send_sticker), \
             patch("app.whatsapp.send_text", side_effect=fake_send_text), \
             patch("app.whatsapp.fetch_message_media_from_waha", new=AsyncMock(return_value=(silent_webp, "image/webp"))), \
             patch("app.whatsapp.fetch_message_sticker_audio_from_waha", new=AsyncMock(return_value=None)):
            await handle_sticker_command(
                msg_payload=msg_payload,
                chat_id="123@g.us",
                message_id="cmd_4",
                command_text="-ستكرها ص",
                is_group=True,
            )
        assert len(sent_stickers) == 1
        assert "sticker_audio" not in sent_stickers[0]
        assert len(sent_texts) == 1 and "لا يوجد صوت" in sent_texts[0]["text"]

        # Case B: sound sticker whose CDN audio expired / could not be decrypted + ص
        sent_stickers.clear()
        sent_texts.clear()
        sound_webp = self._make_small_anim_webp(sound_sha256="DeadAudioHash123=")
        with patch("app.whatsapp.send_sticker", side_effect=fake_send_sticker), \
             patch("app.whatsapp.send_text", side_effect=fake_send_text), \
             patch("app.whatsapp.fetch_message_media_from_waha", new=AsyncMock(return_value=(sound_webp, "image/webp"))), \
             patch("app.whatsapp.fetch_message_sticker_audio_from_waha", new=AsyncMock(return_value=None)):
            await handle_sticker_command(
                msg_payload=msg_payload,
                chat_id="123@g.us",
                message_id="cmd_4",
                command_text="-ستكرها ص",
                is_group=True,
            )
        assert len(sent_stickers) == 1
        assert "sticker_audio" not in sent_stickers[0]
        assert len(sent_texts) == 1 and "تعذر استرجاع صوت" in sent_texts[0]["text"]

