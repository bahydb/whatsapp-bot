import unittest
import io
from PIL import Image, ImageDraw
from app.features.stickers.photo import make_static_sticker, is_cutout_sticker
from app.features.stickers.animated import make_animated_sticker
from app.features.stickers.limits import SAFE_STICKER_BYTES

class TestSmartFillSticker(unittest.TestCase):
    def test_cutout_detector(self):
        # 1. Opaque photo
        opaque_img = Image.new("RGB", (400, 800), (255, 100, 50))
        self.assertFalse(is_cutout_sticker(opaque_img))

        # 2. Transparent cutout circle
        cutout_img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        draw = ImageDraw.Draw(cutout_img)
        draw.ellipse((50, 50, 350, 350), fill=(255, 0, 0, 255))
        self.assertTrue(is_cutout_sticker(cutout_img))

    def test_square_photo_smart_fill(self):
        img = Image.new("RGB", (600, 600), (120, 180, 240))
        bio = io.BytesIO()
        img.save(bio, format="JPEG")
        raw_bytes = bio.getvalue()

        sticker_bytes = make_static_sticker(raw_bytes, "TestPack", "TestAuthor")
        self.assertIsNotNone(sticker_bytes)
        self.assertLessEqual(len(sticker_bytes), SAFE_STICKER_BYTES)

        with Image.open(io.BytesIO(sticker_bytes)) as out_im:
            self.assertEqual(out_im.size, (512, 512))

    def test_portrait_photo_smart_fill(self):
        # Non-square portrait photo (e.g. 350x700)
        img = Image.new("RGB", (350, 700), (200, 80, 40))
        bio = io.BytesIO()
        img.save(bio, format="JPEG")
        raw_bytes = bio.getvalue()

        sticker_bytes = make_static_sticker(raw_bytes, "TestPack", "TestAuthor", sticker_blur_enabled=True)
        self.assertIsNotNone(sticker_bytes)
        self.assertLessEqual(len(sticker_bytes), SAFE_STICKER_BYTES)

        with Image.open(io.BytesIO(sticker_bytes)) as out_im:
            self.assertEqual(out_im.size, (512, 512))
            # Border corners should be filled with blurred background, not empty
            corner = out_im.getpixel((5, 5))
            # Corner should be non-black, matching the dimmed color
            if isinstance(corner, tuple) and len(corner) >= 3:
                self.assertGreater(corner[0], 0)

    def test_landscape_photo_smart_fill(self):
        # Non-square landscape photo (e.g. 800x400)
        img = Image.new("RGB", (800, 400), (40, 160, 220))
        bio = io.BytesIO()
        img.save(bio, format="JPEG")
        raw_bytes = bio.getvalue()

        sticker_bytes = make_static_sticker(raw_bytes, "TestPack", "TestAuthor", sticker_blur_enabled=True)
        self.assertIsNotNone(sticker_bytes)
        self.assertLessEqual(len(sticker_bytes), SAFE_STICKER_BYTES)

        with Image.open(io.BytesIO(sticker_bytes)) as out_im:
            self.assertEqual(out_im.size, (512, 512))

    def test_transparent_cutout_preservation(self):
        # Transparent cutout must NOT have blurred background added
        cutout = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
        draw = ImageDraw.Draw(cutout)
        draw.ellipse((50, 50, 350, 350), fill=(255, 200, 0, 255))
        bio = io.BytesIO()
        cutout.save(bio, format="PNG")
        raw_bytes = bio.getvalue()

        sticker_bytes = make_static_sticker(raw_bytes, "TestPack", "TestAuthor")
        self.assertIsNotNone(sticker_bytes)
        self.assertLessEqual(len(sticker_bytes), SAFE_STICKER_BYTES)

        with Image.open(io.BytesIO(sticker_bytes)) as out_im:
            self.assertEqual(out_im.size, (512, 512))
            corner = out_im.convert("RGBA").getpixel((5, 5))
            self.assertEqual(corner[3], 0, "Cutout sticker must preserve 100% transparent corners")

    def test_blur_disabled_transparent_padding(self):
        # When sticker_blur_enabled is False, non-square photo should have transparent padding instead of blur
        img = Image.new("RGB", (350, 700), (200, 80, 40))
        bio = io.BytesIO()
        img.save(bio, format="JPEG")
        raw_bytes = bio.getvalue()

        sticker_bytes = make_static_sticker(raw_bytes, "TestPack", "TestAuthor", sticker_blur_enabled=False)
        self.assertIsNotNone(sticker_bytes)
        self.assertLessEqual(len(sticker_bytes), SAFE_STICKER_BYTES)

        with Image.open(io.BytesIO(sticker_bytes)) as out_im:
            self.assertEqual(out_im.size, (512, 512))
            corner = out_im.convert("RGBA").getpixel((5, 5))
            self.assertEqual(corner[3], 0, "When blur is disabled, corners must be transparent padding")

    def test_animated_sticker_blur_disabled(self):
        # Animated GIF with blur disabled
        frames = [Image.new("RGB", (300, 600), (c, 80, 160)) for c in [80, 120, 160]]
        bio = io.BytesIO()
        frames[0].save(bio, format="GIF", save_all=True, append_images=frames[1:], duration=200, loop=0)
        gif_bytes = bio.getvalue()

        sticker_bytes, err, info = make_animated_sticker(gif_bytes, ext=".gif", pack_name="TestPack", author="TestAuthor", sticker_blur_enabled=False)
        self.assertIsNotNone(sticker_bytes)
        self.assertIsNone(err)
        self.assertLessEqual(len(sticker_bytes), SAFE_STICKER_BYTES)

        with Image.open(io.BytesIO(sticker_bytes)) as out_im:
            self.assertEqual(out_im.size, (512, 512))

    def test_animated_sticker_smart_blur(self):
        # Animated GIF in portrait orientation
        frames = [Image.new("RGB", (300, 600), (c, 80, 160)) for c in [80, 120, 160]]
        bio = io.BytesIO()
        frames[0].save(bio, format="GIF", save_all=True, append_images=frames[1:], duration=200, loop=0)
        gif_bytes = bio.getvalue()

        sticker_bytes, err, info = make_animated_sticker(gif_bytes, ext=".gif", pack_name="TestPack", author="TestAuthor")
        self.assertIsNotNone(sticker_bytes)
        self.assertIsNone(err)
        self.assertLessEqual(len(sticker_bytes), SAFE_STICKER_BYTES)

        with Image.open(io.BytesIO(sticker_bytes)) as out_im:
            self.assertEqual(out_im.size, (512, 512))

    def test_oversized_animated_sticker_does_not_send_error_response(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        from app.features.stickers.handler import handle_sticker_command
        from app.features.stickers.limits import DEFAULT_MAX_BYTES

        sent_messages = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_messages.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        # Mock an oversized existing animated sticker exceeding the animated byte ceiling
        oversized_webp = b"RIFF" + b"\x00" * 4 + b"WEBPANIM" + b"\x00" * (DEFAULT_MAX_BYTES + 1000)

        with patch("app.whatsapp.extract_quoted_message_id", return_value="quoted_msg_123"), \
             patch("app.whatsapp.fetch_message_media_from_waha", new=AsyncMock(return_value=(oversized_webp, "image/webp"))), \
             patch("app.features.stickers.handler.is_animated_webp", return_value=True), \
             patch("app.features.stickers.handler.make_animated_sticker", return_value=(None, "Re-encode failed", None)), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text):

            payload = {
                "id": "msg_cmd_123",
                "chatId": "group@g.us",
                "body": "-ستكرها",
                "replyTo": {"id": "quoted_msg_123", "hasMedia": True}
            }

            result = asyncio.run(handle_sticker_command(payload, "group@g.us", "msg_cmd_123"))
            self.assertTrue(result)
            # Must NOT send the deleted "Animated sticker size exceeds 500 KB limit" error
            self.assertEqual(len(sent_messages), 0)

if __name__ == "__main__":
    unittest.main()
