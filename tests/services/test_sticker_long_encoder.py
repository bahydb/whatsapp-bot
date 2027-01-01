import asyncio
import io
import struct
import unittest
from unittest.mock import patch, AsyncMock

from PIL import Image

from app.features.stickers.limits import (
    DEFAULT_MAX_BYTES,
    DEFAULT_MAX_SECONDS,
)
from app.features.stickers.limits import get_animated_sticker_max_bytes, get_animated_sticker_max_duration
from app.features.stickers.animated import make_animated_sticker
from app.features.stickers.handler import handle_sticker_command
from app.features.stickers.media_info import get_webp_duration_seconds


def _make_fake_animated_webp(size_bytes: int = 836_342) -> bytes:
    """Create a valid minimal animated WebP byte blob of requested size for testing."""
    vp8x_payload = bytearray(10)
    vp8x_payload[0] = 0x02 | 0x10
    vp8x_payload[4:7] = (255).to_bytes(3, "little")
    vp8x_payload[7:10] = (255).to_bytes(3, "little")

    chunks = bytearray()
    chunks.extend(b"VP8X" + struct.pack("<I", 10) + vp8x_payload)
    anim_payload = b"\x00\x00\x00\x00\x00\x00"
    chunks.extend(b"ANIM" + struct.pack("<I", len(anim_payload)) + anim_payload)
    remaining = max(20, size_bytes - 12 - len(chunks) - 8)
    if remaining % 2:
        remaining += 1
    chunks.extend(b"ANMF" + struct.pack("<I", remaining) + (b"\x00" * remaining))
    riff_size = 4 + len(chunks)
    return b"RIFF" + struct.pack("<I", riff_size) + b"WEBP" + bytes(chunks)


class TestStickerLongEncoder(unittest.TestCase):
    def test_default_limits_reflect_whatsapp_probed_ceilings(self):
        with patch("app.features.stickers.limits.get_setting", return_value=""):
            self.assertEqual(get_animated_sticker_max_duration(), DEFAULT_MAX_SECONDS)
            self.assertEqual(get_animated_sticker_max_bytes(), DEFAULT_MAX_BYTES)
            self.assertEqual(DEFAULT_MAX_SECONDS, 60.0)
            self.assertEqual(DEFAULT_MAX_BYTES, 980_000)

    def test_length_first_downscales_resolution_before_cutting_duration(self):
        """A 20s video too large at 512px must try smaller resolutions (448..192) at 20s BEFORE cutting duration."""
        calls = []

        def fake_subprocess_run(cmd, capture_output=False, text=False, timeout=None):
            out_path = cmd[-1]
            vf_arg = cmd[cmd.index("-vf") + 1]
            scale_size = 512
            for sz in ("448", "384", "320", "256", "192"):
                if f"scale={sz}:{sz}" in vf_arg:
                    scale_size = int(sz)
                    break
            dur_limit = float(cmd[cmd.index("-t") + 1]) if "-t" in cmd else None
            calls.append((scale_size, dur_limit))

            fake_size = 1_400_000 if scale_size > 256 else 420_000
            with open(out_path, "wb") as f:
                f.write(_make_fake_animated_webp(fake_size))

            class Res:
                returncode = 0
                stderr = ""

            return Res()

        with patch("app.features.stickers.animated.shutil.which", return_value="/usr/bin/ffmpeg"), \
             patch("app.features.stickers.animated.get_video_duration_seconds", return_value=20.0), \
             patch("app.features.stickers.animated.get_media_dimensions", return_value=(720, 1280)), \
             patch("app.features.stickers.animated.subprocess.run", side_effect=fake_subprocess_run), \
             patch("app.features.stickers.animated.inject_whatsapp_metadata", side_effect=lambda b, *a, **k: b), \
             patch("app.features.stickers.animated.get_setting", return_value="1"), \
             patch("app.features.stickers.limits.get_setting", return_value=""):
            webp_bytes, err, info = make_animated_sticker(b"\x00" * 1024, ext=".mp4", pack_name="p", author="My Bot")

        self.assertIsNone(err)
        self.assertIsNotNone(webp_bytes)
        self.assertFalse(info["was_trimmed"])
        self.assertEqual(info["used_duration"], 20.0)
        self.assertEqual(info["original_duration"], 20.0)
        self.assertTrue(any(s == 256 and d == 20.0 for s, d in calls))
        self.assertFalse(any(d is not None and d < 20.0 for _, d in calls))

    def test_28s_video_starts_at_256px_without_wasting_slow_512_passes(self):
        """A 28s video should start at 256px@10fps directly and keep full 28.0s."""
        calls = []

        def fake_subprocess_run(cmd, capture_output=False, text=False, timeout=None):
            out_path = cmd[-1]
            vf_arg = cmd[cmd.index("-vf") + 1]
            scale_size = 512
            for sz in ("448", "384", "320", "256", "192"):
                if f"scale={sz}:{sz}" in vf_arg:
                    scale_size = int(sz)
                    break
            dur_limit = float(cmd[cmd.index("-t") + 1]) if "-t" in cmd else None
            calls.append((scale_size, dur_limit, len(calls)))
            # First pass at 256px@10fps slightly over 980KB (like real 28s video ~1146KB), second pass ~829KB fits
            fake_size = 1_146_000 if len(calls) == 1 else 829_000
            with open(out_path, "wb") as f:
                f.write(_make_fake_animated_webp(fake_size))

            class Res:
                returncode = 0
                stderr = ""

            return Res()

        with patch("app.features.stickers.animated.shutil.which", return_value="/usr/bin/ffmpeg"), \
             patch("app.features.stickers.animated.get_video_duration_seconds", return_value=28.0), \
             patch("app.features.stickers.animated.get_media_dimensions", return_value=(608, 480)), \
             patch("app.features.stickers.animated.subprocess.run", side_effect=fake_subprocess_run), \
             patch("app.features.stickers.animated.inject_whatsapp_metadata", side_effect=lambda b, *a, **k: b), \
             patch("app.features.stickers.animated.get_setting", return_value="1"), \
             patch("app.features.stickers.limits.get_setting", return_value=""):
            webp_bytes, err, info = make_animated_sticker(b"\x00" * 1024, ext=".mp4", pack_name="", author="My Bot")

        self.assertIsNone(err)
        self.assertFalse(info["was_trimmed"])
        self.assertEqual(info["used_duration"], 28.0)
        self.assertEqual([c[0] for c in calls], [256, 256])
        self.assertTrue(all(s < 384 for s, _, _ in calls))

    def test_28s_simple_video_with_headroom_upgrades_resolution(self):
        """When first 256px pass is <= 50% of 980 KB, upgrade once to 384px if it also fits."""
        calls = []

        def fake_subprocess_run(cmd, capture_output=False, text=False, timeout=None):
            out_path = cmd[-1]
            vf_arg = cmd[cmd.index("-vf") + 1]
            scale_size = 512
            for sz in ("448", "384", "320", "256", "192"):
                if f"scale={sz}:{sz}" in vf_arg:
                    scale_size = int(sz)
                    break
            calls.append(scale_size)
            fake_size = 300_000 if scale_size == 256 else 650_000
            with open(out_path, "wb") as f:
                f.write(_make_fake_animated_webp(fake_size))

            class Res:
                returncode = 0
                stderr = ""

            return Res()

        with patch("app.features.stickers.animated.shutil.which", return_value="/usr/bin/ffmpeg"), \
             patch("app.features.stickers.animated.get_video_duration_seconds", return_value=28.0), \
             patch("app.features.stickers.animated.get_media_dimensions", return_value=(608, 480)), \
             patch("app.features.stickers.animated.subprocess.run", side_effect=fake_subprocess_run), \
             patch("app.features.stickers.animated.inject_whatsapp_metadata", side_effect=lambda b, *a, **k: b), \
             patch("app.features.stickers.animated.get_setting", return_value="1"), \
             patch("app.features.stickers.limits.get_setting", return_value=""):
            webp_bytes, err, info = make_animated_sticker(b"\x00" * 1024, ext=".mp4", pack_name="", author="My Bot")

        self.assertIsNone(err)
        self.assertFalse(info["was_trimmed"])
        self.assertEqual(calls, [256, 384])
        self.assertLessEqual(info["size_bytes"], 700_000)

    def test_never_goes_below_256px_and_trims_proportionally_at_256px(self):
        """A 60s clip exceeding 980 KB even at 256px@6fps must NEVER go below 256px and trims proportionally (~46s)."""
        calls = []

        def fake_subprocess_run(cmd, capture_output=False, text=False, timeout=None):
            out_path = cmd[-1]
            vf_arg = cmd[cmd.index("-vf") + 1]
            scale_size = 512
            for sz in ("448", "384", "320", "256", "192", "160", "128"):
                if f"scale={sz}:{sz}" in vf_arg:
                    scale_size = int(sz)
                    break
            dur_limit = float(cmd[cmd.index("-t") + 1]) if "-t" in cmd else 60.0
            calls.append((scale_size, dur_limit))
            # 1200 KB at 60s -> proportional scale ~20 KB/s => ~46s is ~920 KB (< 980 KB)
            fake_size = int(round((dur_limit / 60.0) * 1_200_000))
            with open(out_path, "wb") as f:
                f.write(_make_fake_animated_webp(fake_size))

            class Res:
                returncode = 0
                stderr = ""

            return Res()

        with patch("app.features.stickers.animated.shutil.which", return_value="/usr/bin/ffmpeg"), \
             patch("app.features.stickers.animated.get_video_duration_seconds", return_value=60.0), \
             patch("app.features.stickers.animated.get_media_dimensions", return_value=(576, 1024)), \
             patch("app.features.stickers.animated.subprocess.run", side_effect=fake_subprocess_run), \
             patch("app.features.stickers.animated.inject_whatsapp_metadata", side_effect=lambda b, *a, **k: b), \
             patch("app.features.stickers.animated.get_setting", return_value="1"), \
             patch("app.features.stickers.limits.get_setting", return_value=""):
            webp_bytes, err, info = make_animated_sticker(b"\x00" * 1024, ext=".mp4", pack_name="", author="My Bot")

        self.assertIsNone(err)
        self.assertTrue(all(s >= 256 for s, _ in calls), f"Scale dropped below 256px: {calls}")
        self.assertTrue(info["was_trimmed"])
        self.assertGreaterEqual(info["used_duration"], 44.0)
        self.assertLessEqual(info["size_bytes"], 980_000)

    def test_existing_long_836kb_animated_sticker_passes_through_without_reencode(self):
        """An existing valid 836 KB animated sticker (< 980 KB & <= 30s) must keep full duration & pass through."""
        big_sticker = _make_fake_animated_webp(836_342)
        sent_stickers = []

        async def fake_send_sticker(chat_id, file_bytes, sticker_audio=None, **kwargs):
            sent_stickers.append({"chat_id": chat_id, "size": len(file_bytes), "sticker_audio": sticker_audio})
            return {"status_code": 200}

        payload = {
            "id": "msg_sticker_test",
            "chatId": "966500000104@c.us",
            "from": "966500000104@c.us",
            "body": "ستكرها",
            "hasMedia": True,
            "media": {"mimetype": "image/webp", "url": "http://localhost/fake.webp"},
        }

        with patch("app.whatsapp.send_sticker", side_effect=fake_send_sticker), \
             patch("app.whatsapp.fetch_message_media_from_waha", new=AsyncMock(return_value=(big_sticker, "image/webp"))), \
             patch("app.features.stickers.handler.is_animated_webp", return_value=True), \
             patch("app.features.stickers.handler.get_webp_duration_seconds", return_value=6.74), \
             patch("app.features.stickers.handler.check_min_frame_duration", return_value=True), \
             patch("app.features.stickers.handler.make_animated_sticker") as mock_reencode, \
             patch("app.features.stickers.handler.inject_whatsapp_metadata", return_value=big_sticker), \
             patch("app.features.stickers.handler.get_setting", return_value=""), \
             patch("app.features.stickers.limits.get_setting", return_value=""):
            result = asyncio.run(handle_sticker_command(payload, "966500000104@c.us", "msg_sticker_test", is_group=False))

        self.assertTrue(result)
        self.assertEqual(len(sent_stickers), 1)
        self.assertEqual(sent_stickers[0]["size"], 836_342)
        mock_reencode.assert_not_called()

    def test_a_transparent_gif_stays_transparent(self):
        frames = [Image.new("RGBA", (480, 288), (0, 0, 0, 0)) for _ in range(2)]
        for frame, left in zip(frames, (100, 200)):
            frame.paste("red", (left, 50, left + 200, 240))
        file = io.BytesIO()
        frames[0].save(file, "GIF", save_all=True, append_images=frames[1:], duration=300, loop=0, disposal=2)

        sticker, problem, _ = make_animated_sticker(file.getvalue(), ext=".gif", sticker_blur_enabled=True)

        self.assertIsNone(problem)
        with Image.open(io.BytesIO(sticker)) as picture:
            seen = picture.convert("RGBA")
        self.assertEqual((seen.size, seen.getpixel((5, 5))[3], seen.getpixel((250, 256))[3]), ((512, 512), 0, 255))

    def test_a_moving_sticker_keeps_its_speed(self):
        """The new sticker must be as long as the old one, also when some frames are shown longer than others."""
        for durations in ([200] * 4, [600, 100, 100, 100]):
            frames = [Image.new("RGB", (256, 256), color) for color in ("red", "green", "blue", "white")]
            file = io.BytesIO()
            frames[0].save(file, "WEBP", save_all=True, append_images=frames[1:], duration=durations, loop=0)

            sticker, problem, _ = make_animated_sticker(file.getvalue(), ext=".webp", sticker_blur_enabled=False)

            self.assertIsNone(problem)
            self.assertAlmostEqual(get_webp_duration_seconds(sticker), sum(durations) / 1000, delta=0.1)
