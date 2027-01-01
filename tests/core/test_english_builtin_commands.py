import unittest
import asyncio
from unittest.mock import AsyncMock, patch

from app.bot_texts import (
    detect_command_language,
    get_bot_message_text,
)
from app.features.group_mentions.mention_all import read_announcement
from app.database import set_setting
from app.features.moderation.delete import is_delete_message_trigger
from app.features.moderation.kick import is_kick_command_trigger
from app.messages.router import process_incoming_message
from app.features.downloads.common import extract_single_valid_video_url, is_video_download_trigger
from app.features.stickers.command import parse_sticker_command
from app.features.transcription.handler import handle_transcribe_command
from app.features.transcription.command import is_transcribe_trigger


class TestEnglishBuiltinCommands(unittest.TestCase):
    def test_detect_command_language_and_bilingual_bot_message_lookup(self):
        self.assertEqual(detect_command_language("-sticker s r"), "en")
        self.assertEqual(detect_command_language("-download https://x.com/a/status/1"), "en")
        self.assertEqual(detect_command_language("-ستكرها ص"), "ar")

        # Even if DB has default Arabic text seeded, lang='en' returns clean English default
        set_setting("sticker_error_no_media", "⚠️ لم يتم العثور على صورة أو فيديو لتحويله إلى ملصق. أرسل الصورة واكتب 'ستكرها' كتعليق، أو قم بالرد على الصورة بكلمة 'ستكرها'.")
        en_msg = get_bot_message_text("err_sticker_no_media", lang="en")
        ar_msg = get_bot_message_text("err_sticker_no_media", lang="ar")
        self.assertIn("-sticker", en_msg)
        self.assertNotIn("ستكرها", en_msg)
        self.assertIn("ستكرها", ar_msg)

    def test_english_sticker_triggers_and_flags(self):
        p1 = parse_sticker_command("-sticker", is_group=True)
        self.assertIsNotNone(p1)
        self.assertEqual(p1.trigger, "sticker")
        self.assertFalse(p1.want_sound)
        self.assertFalse(p1.want_rights)

        p2 = parse_sticker_command('-s s r "MyPack"', is_group=True)
        self.assertIsNotNone(p2)
        self.assertEqual(p2.trigger, "s")
        self.assertTrue(p2.want_sound)
        self.assertTrue(p2.want_rights)
        self.assertEqual(p2.custom_rights, "MyPack")
        self.assertEqual(detect_command_language('-s s r "MyPack"'), "en")

        p3 = parse_sticker_command("sticker sound rights", is_group=False)
        self.assertIsNotNone(p3)
        self.assertTrue(p3.want_sound)
        self.assertTrue(p3.want_rights)

        # Groups strictly require '-'
        self.assertIsNone(parse_sticker_command("sticker s", is_group=True))

    def test_english_video_downloader_triggers(self):
        tt = "https://vm.tiktok.com/ZM6abc123"
        self.assertTrue(is_video_download_trigger(f"-download {tt}", is_group=True))
        self.assertTrue(is_video_download_trigger(f"-dl {tt}", is_group=True))
        self.assertEqual(extract_single_valid_video_url(f"{tt} -download", is_group=True), tt)
        # Normal English group sentence mentioning "download" without dash must NOT trigger
        self.assertFalse(is_video_download_trigger(f"you can download this from {tt}", is_group=True))
        # In DMs works with or without '-'
        self.assertTrue(is_video_download_trigger(f"download {tt}", is_group=False))

    def test_english_delete_kick_and_mention_all(self):
        # Delete: exact command works for message delete; '-delete listname' does NOT steal mention-list delete
        self.assertTrue(is_delete_message_trigger("-delete", is_group=True))
        self.assertTrue(is_delete_message_trigger("-del", is_group=True))
        self.assertFalse(is_delete_message_trigger("delete", is_group=True))
        self.assertTrue(is_delete_message_trigger("delete", is_group=False))
        self.assertFalse(is_delete_message_trigger("-delete mylist", is_group=True))

        # Kick
        self.assertTrue(is_kick_command_trigger("-kick @user1", is_group=True))
        self.assertTrue(is_kick_command_trigger("-kick", is_group=True))
        self.assertFalse(is_kick_command_trigger("kick @user1", is_group=True))

        # Mention all
        self.assertEqual(read_announcement("-all check this out"), "check this out")
        self.assertEqual(read_announcement("-mention all hello team"), "hello team")
        self.assertEqual(read_announcement("-everyone meeting at 5"), "meeting at 5")
        self.assertIsNone(read_announcement("-@all"))
        self.assertIsNone(read_announcement("-allow someone"))

    def test_english_transcribe_header_and_unclear_reply(self):
        self.assertTrue(is_transcribe_trigger("-transcribe", is_group=True))
        self.assertTrue(is_transcribe_trigger("-text", is_group=True))
        self.assertFalse(is_transcribe_trigger("transcribe", is_group=True))
        self.assertTrue(is_transcribe_trigger("transcribe", is_group=False))

        import app.whatsapp as waha
        sent = []

        async def mock_send_text(chat_id, text, session_name="default", reply_to=None, **kwargs):
            sent.append(text)
            return {"status_code": 200}

        with patch.object(waha, "send_text", side_effect=mock_send_text), \
             patch.object(waha, "send_typing", new=AsyncMock()), \
             patch.object(waha, "stop_typing", new=AsyncMock()), \
             patch("app.features.transcription.handler.get_gemini_api_key", return_value="k"), \
             patch("app.features.transcription.gemini.get_gemini_api_key", return_value="k"), \
             patch("app.whatsapp.extract_inline_base64_media", return_value=None), \
             patch("app.whatsapp.download_media", new=AsyncMock(return_value=b"OggS" + b"\x00" * 400)), \
             patch("app.features.transcription.pipeline.preprocess_audio", return_value="/tmp/f.ogg"), \
             patch("app.features.transcription.pipeline.get_audio_duration_seconds", return_value=3.0), \
             patch("app.features.transcription.pipeline.transcribe_audio_chunk", new=AsyncMock(return_value="Hello team")):
            payload = {
                "id": "m_en_tx",
                "chatId": "966500000000@c.us",
                "from": "966500000000@c.us",
                "body": "-transcribe",
                "replyTo": {
                    "id": "aud_en_1",
                    "hasMedia": True,
                    "type": "ptt",
                    "media": {"mimetype": "audio/ogg", "url": "http://localhost/aud.ogg"},
                },
            }
            asyncio.run(handle_transcribe_command(payload, "966500000000@c.us", "m_en_tx", session_name="default", command_text="-transcribe"))

        self.assertEqual(len(sent), 1)
        self.assertIn("📝 *Voice Transcript:*", sent[0])

    def test_english_commands_help_routing(self):
        import app.whatsapp as waha
        sent = []

        async def mock_send_text(chat_id, text, **kwargs):
            sent.append(text)
            return {"status_code": 200}

        with patch.object(waha, "send_text", side_effect=mock_send_text), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):
            asyncio.run(process_incoming_message({
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "m_cmds",
                    "chatId": "966500000000@c.us",
                    "from": "966500000000@c.us",
                    "body": "commands",
                    "fromMe": False,
                    "hasMedia": False,
                },
            }))
        self.assertEqual(len(sent), 1)
        self.assertIn("Bot Commands Menu", sent[0])
