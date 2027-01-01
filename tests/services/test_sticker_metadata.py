import io
import json
import pytest
from unittest.mock import patch
from PIL import Image

from app.features.stickers.metadata import build_whatsapp_exif, inject_whatsapp_metadata
from app.features.stickers.handler import handle_sticker_command
from app.database import set_setting


class TestStickerMetadata:

    def test_build_whatsapp_exif_custom(self):
        exif_bytes = build_whatsapp_exif("MyPack", "MyAuthor")
        assert exif_bytes[:4] == b"II*\x00"
        assert b"AW" in exif_bytes[:22]
        payload = json.loads(exif_bytes[22:].decode("utf-8"))
        assert payload["sticker-pack-name"] == "MyPack"
        assert payload["sticker-pack-publisher"] == "MyAuthor"
        assert payload["sticker-pack-id"].startswith("com.mypack.")
        assert payload["emojis"] == ["🤖"]

    def test_build_whatsapp_exif_empty_uses_invisible_space(self):
        # Empty string should result in \u200B to ensure WhatsApp Mobile client doesn't fall back
        exif_bytes = build_whatsapp_exif("", "  ")
        payload = json.loads(exif_bytes[22:].decode("utf-8"))
        assert payload["sticker-pack-name"] == "\u200B"
        assert payload["sticker-pack-publisher"] == "\u200B"
        assert payload["sticker-pack-id"].startswith("com.sticker.")

    def test_inject_metadata_strips_prior_and_applies_new(self):
        # Create a sample WebP in memory
        im = Image.new("RGBA", (128, 128), (255, 0, 0, 255))
        buf = io.BytesIO()
        im.save(buf, format="WEBP")
        raw_webp = buf.getvalue()

        # Step 1: Inject original details
        tagged_orig = inject_whatsapp_metadata(raw_webp, "OriginalPack123", "OriginalAuthor456")
        assert b"OriginalPack123" in tagged_orig
        assert b"OriginalAuthor456" in tagged_orig

        # Step 2: Steal details with empty setting (blank)
        stolen_blank = inject_whatsapp_metadata(tagged_orig, "", "")
        assert b"OriginalPack123" not in stolen_blank
        assert b"OriginalAuthor456" not in stolen_blank
        assert "\u200B".encode("utf-8") in stolen_blank

        # Step 3: Steal details with custom branding
        stolen_custom = inject_whatsapp_metadata(stolen_blank, "new pack", "new author")
        assert "\u200B".encode("utf-8") not in stolen_custom
        assert b"new pack" in stolen_custom
        assert b"new author" in stolen_custom

    @pytest.mark.anyio
    async def test_handle_sticker_command_steals_existing_sticker_metadata(self):
        # Create sample sticker
        im = Image.new("RGBA", (512, 512), (0, 100, 200, 255))
        buf = io.BytesIO()
        im.save(buf, format="WEBP")
        orig_sticker = inject_whatsapp_metadata(buf.getvalue(), "OldStickerPack", "OldAuthor")
        assert b"OldStickerPack" in orig_sticker

        # Set DB to blank
        set_setting("sticker_pack_name", "")
        set_setting("sticker_pack_author", "")

        msg_payload = {
            "id": "msg_cmd_1",
            "body": "ستكرها",
            "replyTo": {
                "id": "quoted_sticker_msg",
                "type": "sticker",
                "mimetype": "image/webp"
            }
        }

        sent_stickers = []

        async def fake_send_sticker(chat_id, file_bytes, **kwargs):
            sent_stickers.append(file_bytes)
            return {"status_code": 200}

        async def fake_fetch(chat_id, msg_id, session):
            return orig_sticker, "image/webp"

        with patch("app.whatsapp.send_sticker", side_effect=fake_send_sticker), \
             patch("app.whatsapp.fetch_message_media_from_waha", side_effect=fake_fetch):
            handled = await handle_sticker_command(
                msg_payload=msg_payload,
                chat_id="test_chat@g.us",
                message_id="msg_cmd_1"
            )
            assert handled is True
            assert len(sent_stickers) == 1
            sent_bytes = sent_stickers[0]
            assert b"OldStickerPack" not in sent_bytes
            assert "\u200B".encode("utf-8") in sent_bytes
