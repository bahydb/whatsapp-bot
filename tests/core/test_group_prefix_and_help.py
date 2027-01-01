import unittest
import asyncio
from unittest.mock import patch, AsyncMock

from app.features.stickers.command import is_sticker_trigger
from app.features.downloads.common import extract_single_valid_video_url
from app.features.custom_commands.matching import find_matching_command
from app.messages.router import process_incoming_message


class TestGroupPrefixAndHelp(unittest.TestCase):
    def test_sticker_trigger_group_vs_dm(self):
        # In groups: requires leading '-'
        self.assertTrue(is_sticker_trigger("-ستكرها", is_group=True))
        self.assertTrue(is_sticker_trigger("- ستكرها", is_group=True))
        self.assertTrue(is_sticker_trigger("\u200e-ستكرها", is_group=True))
        self.assertTrue(is_sticker_trigger("\u200f-ستكرها", is_group=True))
        self.assertTrue(is_sticker_trigger("–ستكرها", is_group=True))
        self.assertTrue(is_sticker_trigger("—ستكرها", is_group=True))
        self.assertTrue(is_sticker_trigger("ـستكرها", is_group=True))
        self.assertFalse(is_sticker_trigger("ستكرها", is_group=True))
        self.assertFalse(is_sticker_trigger("-ستكر", is_group=True))
        self.assertFalse(is_sticker_trigger("ستكر", is_group=True))

        # In DMs: works with or without '-'
        self.assertTrue(is_sticker_trigger("ستكرها", is_group=False))
        self.assertTrue(is_sticker_trigger("-ستكرها", is_group=False))
        self.assertTrue(is_sticker_trigger("\u200e-ستكرها", is_group=False))
        self.assertTrue(is_sticker_trigger("–ستكرها", is_group=False))
        self.assertFalse(is_sticker_trigger("ستكر", is_group=False))
        self.assertFalse(is_sticker_trigger("-ستكر", is_group=False))

    def test_video_download_group_vs_dm(self):
        yt_url = "https://www.youtube.com/shorts/abcdef12345"

        # Works whether link is after command, before command, or on newline:
        self.assertEqual(extract_single_valid_video_url(f"-حملها {yt_url}", is_group=True), yt_url)
        self.assertEqual(extract_single_valid_video_url(f"- حملها {yt_url}", is_group=True), yt_url)
        self.assertEqual(extract_single_valid_video_url(f"{yt_url} -حملها", is_group=True), yt_url)
        self.assertEqual(extract_single_valid_video_url(f"{yt_url}\n-حملها", is_group=True), yt_url)
        self.assertIsNone(extract_single_valid_video_url(f"{yt_url} حملها", is_group=True))
        self.assertIsNone(extract_single_valid_video_url(f"{yt_url}\nحملها", is_group=True))
        self.assertIsNone(extract_single_valid_video_url(f"حملها {yt_url}", is_group=True))

        # In DMs: works with or without '-'
        self.assertEqual(extract_single_valid_video_url(f"حملها {yt_url}", is_group=False), yt_url)
        self.assertEqual(extract_single_valid_video_url(f"-حملها {yt_url}", is_group=False), yt_url)
        self.assertEqual(extract_single_valid_video_url(f"{yt_url} حملها", is_group=False), yt_url)
        self.assertEqual(extract_single_valid_video_url(f"{yt_url}\nحملها", is_group=False), yt_url)

        # Deleted Arabic variant must NOT work, while English '-download' / '-dl' works properly:
        self.assertIsNone(extract_single_valid_video_url(f"-نزلها {yt_url}", is_group=True))
        self.assertIsNone(extract_single_valid_video_url(f"نزلها {yt_url}", is_group=False))
        self.assertEqual(extract_single_valid_video_url(f"-download {yt_url}", is_group=True), yt_url)
        self.assertEqual(extract_single_valid_video_url(f"download {yt_url}", is_group=False), yt_url)
        self.assertIsNone(extract_single_valid_video_url(f"download {yt_url}", is_group=True))

    def test_video_download_takes_first_valid_link_and_ignores_rest(self):
        yt_url = "https://www.youtube.com/shorts/abcdef12345"
        ig_url = "https://www.instagram.com/reel/C1234567890/"
        x_url = "https://x.com/username/status/9876543210"
        other_url = "https://example.com/not-supported"

        # Multiple links in message: first supported link is selected
        msg1 = f"-حملها {yt_url} {ig_url} {x_url}"
        self.assertEqual(extract_single_valid_video_url(msg1, is_group=True), yt_url)

        # Other unsupported link first: ignores it and picks first valid supported link
        msg2 = f"-حملها {other_url} {ig_url} {yt_url}"
        self.assertEqual(extract_single_valid_video_url(msg2, is_group=True), ig_url)

        # X/Twitter link first:
        msg3 = f"حملها {x_url} {yt_url}"
        self.assertEqual(extract_single_valid_video_url(msg3, is_group=False), x_url)

    def test_video_download_from_quoted_message(self):
        yt_url = "https://www.youtube.com/shorts/abcdef12345"
        ig_url = "https://www.instagram.com/reel/C1234567890/"

        # Reply with -حملها (no link in command body), link is in quoted message
        extracted = extract_single_valid_video_url(
            text="-حملها",
            is_group=True,
            quoted_text=f"Check this out: {ig_url} super cool"
        )
        self.assertEqual(extracted, ig_url)

        # Reply in DM with حملها (without dash)
        extracted_dm = extract_single_valid_video_url(
            text="حملها",
            is_group=False,
            quoted_text=f"Short video: {yt_url}"
        )
        self.assertEqual(extracted_dm, yt_url)

        # Quoted message has multiple links: takes first valid link
        extracted_multi = extract_single_valid_video_url(
            text="-حملها",
            is_group=True,
            quoted_text=f"Links: https://google.com {yt_url} {ig_url}"
        )
        self.assertEqual(extracted_multi, yt_url)

        # Quoted message has no valid links: returns None
        self.assertIsNone(extract_single_valid_video_url(
            text="-حملها",
            is_group=True,
            quoted_text="Hello, here is https://wikipedia.org"
        ))

    def test_custom_commands_work_with_and_without_dash_in_groups(self):
        mock_commands = [
            {"id": 1, "triggers": "ping", "match_type": "exact", "response_type": "text", "response_text": "pong", "is_active": 1},
            {"id": 2, "triggers": "67", "match_type": "exact", "response_type": "text", "response_text": "six-seven", "is_active": 1},
        ]

        # In groups or DMs: ping and -ping both match
        m1 = find_matching_command("ping", mock_commands)
        self.assertIsNotNone(m1)
        self.assertEqual(m1["id"], 1)

        m2 = find_matching_command("-ping", mock_commands)
        self.assertIsNotNone(m2)
        self.assertEqual(m2["id"], 1)

        # 67 and -67 both match
        m3 = find_matching_command("67", mock_commands)
        self.assertIsNotNone(m3)
        self.assertEqual(m3["id"], 2)

        m4 = find_matching_command("-67", mock_commands)
        self.assertIsNotNone(m4)
        self.assertEqual(m4["id"], 2)

    def test_help_command_webhook_routing(self):
        sent_messages = []

        async def mock_send_text(chat_id, text, **kwargs):
            sent_messages.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        with patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):

            # 1. Group: 'help' without '-' must be ignored
            sent_messages.clear()
            payload_grp_no_dash = {
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "m1",
                    "chatId": "group1@g.us",
                    "from": "group1@g.us",
                    "author": "user1@c.us",
                    "body": "help",
                    "fromMe": False,
                    "hasMedia": False,
                }
            }
            asyncio.run(process_incoming_message(payload_grp_no_dash))
            self.assertEqual(len(sent_messages), 0)

            # 2. Group: '-help' with '-' must reply with English menu
            sent_messages.clear()
            payload_grp_dash = {
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "m2",
                    "chatId": "group1@g.us",
                    "from": "group1@g.us",
                    "author": "user1@c.us",
                    "body": "-help",
                    "fromMe": False,
                    "hasMedia": False,
                }
            }
            asyncio.run(process_incoming_message(payload_grp_dash))
            self.assertEqual(len(sent_messages), 1)
            self.assertIn("Bot Commands Menu", sent_messages[0]["text"])
            self.assertIn("Sticker Maker", sent_messages[0]["text"])
            self.assertIn("ص", sent_messages[0]["text"])
            self.assertIn("ح", sent_messages[0]["text"])
            self.assertIn("auto-translated", sent_messages[0]["text"])
            self.assertNotIn("Wordle", sent_messages[0]["text"])
            self.assertNotIn("Bot Mention", sent_messages[0]["text"])
            self.assertNotIn("@all", sent_messages[0]["text"])
            self.assertNotIn("-add", sent_messages[0]["text"])
            self.assertIn("TikTok", sent_messages[0]["text"])
            self.assertIn("no watermark", sent_messages[0]["text"])
            self.assertIn("bot owner can ban you", sent_messages[0]["text"])
            self.assertIn("without the owner's knowledge", sent_messages[0]["text"])
            self.assertIn("-احذفها", sent_messages[0]["text"])
            self.assertIn("-اطرد", sent_messages[0]["text"])
            self.assertIn("leading `-` prefix", sent_messages[0]["text"])

            # 3. Group: '-المساعدة' with '-' must reply with Arabic menu
            sent_messages.clear()
            payload_grp_ar = {
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "m3",
                    "chatId": "group1@g.us",
                    "from": "group1@g.us",
                    "author": "user1@c.us",
                    "body": "-المساعدة",
                    "fromMe": False,
                    "hasMedia": False,
                }
            }
            asyncio.run(process_incoming_message(payload_grp_ar))
            self.assertEqual(len(sent_messages), 1)
            self.assertIn("قائمة أوامر البوت", sent_messages[0]["text"])
            self.assertIn("صانع الملصقات", sent_messages[0]["text"])
            self.assertIn("ص", sent_messages[0]["text"])
            self.assertIn("ح", sent_messages[0]["text"])
            self.assertIn("للإنجليزية", sent_messages[0]["text"])
            self.assertNotIn("Wordle", sent_messages[0]["text"])
            self.assertIn("تيك توك", sent_messages[0]["text"])
            self.assertNotIn("منشن البوت", sent_messages[0]["text"])
            self.assertNotIn("@all", sent_messages[0]["text"])
            self.assertNotIn("@الكل", sent_messages[0]["text"])
            self.assertNotIn("-add", sent_messages[0]["text"])
            self.assertIn("-احذفها", sent_messages[0]["text"])
            self.assertIn("-اطرد", sent_messages[0]["text"])
            self.assertIn("البادئة `-`", sent_messages[0]["text"])
            self.assertIn("يمكن لمالك البوت حظرك", sent_messages[0]["text"])
            self.assertIn("بدون علمه", sent_messages[0]["text"])

            # 4. DM: 'help' without '-' works
            sent_messages.clear()
            payload_dm = {
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "m4",
                    "chatId": "user1@c.us",
                    "from": "user1@c.us",
                    "body": "help",
                    "fromMe": False,
                    "hasMedia": False,
                }
            }
            asyncio.run(process_incoming_message(payload_dm))
            self.assertEqual(len(sent_messages), 1)
            self.assertIn("Bot Commands Menu", sent_messages[0]["text"])

            # 5. DM: 'المساعدة' without '-' works
            sent_messages.clear()
            payload_dm_ar = {
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "m5",
                    "chatId": "user1@c.us",
                    "from": "user1@c.us",
                    "body": "المساعدة",
                    "fromMe": False,
                    "hasMedia": False,
                }
            }
            asyncio.run(process_incoming_message(payload_dm_ar))
            self.assertEqual(len(sent_messages), 1)
            self.assertIn("قائمة أوامر البوت", sent_messages[0]["text"])

    def test_quoted_static_sticker_stealing(self):
        import base64
        import io
        from PIL import Image
        from app.features.stickers.handler import handle_sticker_command

        im = Image.new("RGBA", (200, 200), (255, 0, 0, 255))
        buf = io.BytesIO()
        im.save(buf, format="WEBP")
        webp_bytes = buf.getvalue()
        b64_sticker = base64.b64encode(webp_bytes).decode("ascii")

        payload = {
            "id": "cmd_msg_1",
            "body": "-ستكرها",
            "fromMe": False,
            "hasMedia": False,
            "chatId": "group1@g.us",
            "replyTo": {
                "id": "3EB01234",
                "participant": "other_user@c.us"
            },
            "_data": {
                "quotedStanzaID": "3EB01234",
                "quotedParticipant": "other_user@c.us",
                "quotedMsg": {
                    "type": "sticker",
                    "mimetype": "image/webp",
                    "body": b64_sticker,
                    "isAnimated": False
                }
            }
        }

        sent_stickers = []
        async def mock_send_sticker(chat_id, file_bytes, mimetype, session_name, reply_to):
            sent_stickers.append({
                "chat_id": chat_id,
                "file_bytes": file_bytes,
                "mimetype": mimetype,
                "reply_to": reply_to
            })
            return {"status_code": 200}

        with patch("app.whatsapp.send_sticker", side_effect=mock_send_sticker):
            res = asyncio.run(handle_sticker_command(
                msg_payload=payload,
                chat_id="group1@g.us",
                message_id="cmd_msg_1"
            ))
            self.assertTrue(res)
            self.assertEqual(len(sent_stickers), 1)
            sent = sent_stickers[0]
            self.assertEqual(sent["chat_id"], "group1@g.us")
            self.assertEqual(sent["reply_to"], "cmd_msg_1")
            self.assertEqual(sent["mimetype"], "image/webp")
            self.assertTrue(sent["file_bytes"].startswith(b"RIFF"))

    def test_quoted_animated_sticker_stealing(self):
        import base64
        import io
        from PIL import Image
        from app.features.stickers.handler import handle_sticker_command
        from app.features.stickers.media_info import is_animated_webp

        frames = [Image.new("RGBA", (200, 200), (c, 100, 100, 255)) for c in (50, 150)]
        buf = io.BytesIO()
        frames[0].save(buf, format="WEBP", save_all=True, append_images=frames[1:], duration=100, loop=0)
        anim_webp = buf.getvalue()
        b64_anim = base64.b64encode(anim_webp).decode("ascii")

        payload = {
            "id": "cmd_msg_2",
            "body": "ستكرها",
            "fromMe": False,
            "hasMedia": False,
            "chatId": "dm_user@c.us",
            "replyTo": {
                "id": "3EB05678",
                "participant": "friend@c.us",
                "body": b64_anim,
                "hasMedia": True
            },
            "_data": {
                "quotedMsg": {
                    "type": "sticker",
                    "mimetype": "image/webp",
                    "isAnimated": True,
                    "body": b64_anim
                }
            }
        }

        sent_stickers = []
        async def mock_send_sticker(chat_id, file_bytes, mimetype, session_name, reply_to):
            sent_stickers.append({
                "chat_id": chat_id,
                "file_bytes": file_bytes,
                "mimetype": mimetype,
                "reply_to": reply_to
            })
            return {"status_code": 200}

        with patch("app.whatsapp.send_sticker", side_effect=mock_send_sticker):
            res = asyncio.run(handle_sticker_command(
                msg_payload=payload,
                chat_id="dm_user@c.us",
                message_id="cmd_msg_2"
            ))
            self.assertTrue(res)
            self.assertEqual(len(sent_stickers), 1)
            sent = sent_stickers[0]
            self.assertEqual(sent["chat_id"], "dm_user@c.us")
            self.assertEqual(sent["reply_to"], "cmd_msg_2")
            self.assertTrue(is_animated_webp(sent["file_bytes"]))

    def test_group_sticker_works_when_reply_in_groups_is_zero(self):
        import base64
        import io
        from PIL import Image

        im = Image.new("RGBA", (200, 200), (0, 255, 0, 255))
        buf = io.BytesIO()
        im.save(buf, format="WEBP")
        b64_sticker = base64.b64encode(buf.getvalue()).decode("ascii")

        sent_stickers = []
        async def mock_send_sticker(chat_id, file_bytes, mimetype, session_name, reply_to):
            sent_stickers.append({"chat_id": chat_id, "reply_to": reply_to})
            return {"status_code": 200}

        payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_grp_sticker",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "user99@c.us",
                "body": "-ستكرها",
                "fromMe": False,
                "hasMedia": False,
                "_data": {
                    "quotedMsg": {
                        "type": "sticker",
                        "mimetype": "image/webp",
                        "body": b64_sticker
                    }
                }
            }
        }

        with patch("app.whatsapp.send_sticker", side_effect=mock_send_sticker), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "0" if k == "reply_in_groups" else ("1" if k == "bot_enabled" else d)):
            asyncio.run(process_incoming_message(payload))
            self.assertEqual(len(sent_stickers), 1)
            self.assertEqual(sent_stickers[0]["reply_to"], "msg_grp_sticker")

    def test_format_copy_command_positions_and_spaces(self):
        import json
        from app.features.custom_commands.answers import format_copy_command

        # 1. Middle position (default), with space (default)
        cfg_middle_space = json.dumps({
            "position": "middle",
            "prefix": "bbbbb",
            "suffix": "bbb",
            "use_space": True,
            "wrap_style": "none"
        })
        self.assertEqual(format_copy_command(cfg_middle_space, "aaaa"), "bbbbb aaaa bbb")

        # 2. Middle position without space, with parentheses wrapping: bbbbb(aaaa)bbb
        cfg_middle_no_space_paren = json.dumps({
            "position": "middle",
            "prefix": "bbbbb",
            "suffix": "bbb",
            "use_space": False,
            "wrap_style": "parentheses"
        })
        self.assertEqual(format_copy_command(cfg_middle_no_space_paren, "aaaa"), "bbbbb(aaaa)bbb")

        # 3. Middle position without space and no wrap
        cfg_middle_no_space = json.dumps({
            "position": "middle",
            "prefix": "bbbbb",
            "suffix": "bbb",
            "use_space": False,
            "wrap_style": "none"
        })
        self.assertEqual(format_copy_command(cfg_middle_no_space, "aaaa"), "bbbbbaaaabbb")

        # 4. Start position: command at start, suffix after
        cfg_start_space = json.dumps({
            "position": "start",
            "suffix": "bbb",
            "use_space": True,
            "wrap_style": "none"
        })
        self.assertEqual(format_copy_command(cfg_start_space, "aaaa"), "aaaa bbb")

        cfg_start_no_space = json.dumps({
            "position": "start",
            "suffix": "bbb",
            "use_space": False,
            "wrap_style": "parentheses"
        })
        self.assertEqual(format_copy_command(cfg_start_no_space, "aaaa"), "(aaaa)bbb")

        # 5. End position: prefix before, command at end
        cfg_end_space = json.dumps({
            "position": "end",
            "prefix": "bbbbb",
            "use_space": True,
            "wrap_style": "none"
        })
        self.assertEqual(format_copy_command(cfg_end_space, "aaaa"), "bbbbb aaaa")

        cfg_end_no_space = json.dumps({
            "position": "end",
            "prefix": "bbbbb",
            "use_space": False,
            "wrap_style": "brackets"
        })
        self.assertEqual(format_copy_command(cfg_end_no_space, "aaaa"), "bbbbb[aaaa]")

        # 6. Various wrap styles
        for wrap_val, expected in [
            ("parentheses", "(aaaa)"),
            ("brackets", "[aaaa]"),
            ("curly", "{aaaa}"),
            ("quotes", '"aaaa"'),
        ]:
            cfg_wrap = json.dumps({"position": "middle", "wrap_style": wrap_val})
            self.assertEqual(format_copy_command(cfg_wrap, "aaaa"), expected)

        # 7. Fallback template with {command} / {input}
        self.assertEqual(format_copy_command("Prefix {command} suffix", "test123"), "Prefix test123 suffix")
        self.assertEqual(format_copy_command("echo {input}", "hello"), "echo hello")

    def test_copy_command_via_webhook(self):
        import json
        sent_texts = []
        async def mock_send_text(chat_id, text, session_name=None, reply_to=None, mentions=None):
            sent_texts.append({"chat_id": chat_id, "text": text, "reply_to": reply_to})
            return {"status_code": 200}

        fake_command = {
            "id": 88,
            "triggers": "aaaa",
            "match_type": "exact",
            "response_type": "copy_command",
            "response_text": json.dumps({
                "position": "middle",
                "prefix": "bbbbb",
                "suffix": "bbb",
                "use_space": True,
                "wrap_style": "none"
            }),
            "is_active": 1,
            "reply_to_message": 1,
            "admin_only": 0,
            "target_quoted": 0
        }

        # 1. DM test
        dm_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_copy_1",
                "chatId": "user1@c.us",
                "from": "user1@c.us",
                "body": "aaaa",
                "fromMe": False,
                "hasMedia": False
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.features.custom_commands.handler.get_active_commands", return_value=[fake_command]), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):
            asyncio.run(process_incoming_message(dm_payload))
            self.assertEqual(len(sent_texts), 1)
            self.assertEqual(sent_texts[0]["text"], "bbbbb aaaa bbb")

        sent_texts.clear()

        # 2. Group test with dash prefix: -aaaa -> copies clean command 'aaaa'
        grp_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_copy_2",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "user2@c.us",
                "body": "-aaaa",
                "fromMe": False,
                "hasMedia": False
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.features.custom_commands.handler.get_active_commands", return_value=[fake_command]), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):
            asyncio.run(process_incoming_message(grp_payload))
            self.assertEqual(len(sent_texts), 1)
            self.assertEqual(sent_texts[0]["text"], "bbbbb aaaa bbb")

        sent_texts.clear()

        # 3. Message contains extra words (e.g. "cccccc aaaa") with match_type='contains':
        # Copies only the command name 'aaaa', NOT 'cccccc aaaa'
        contains_command = dict(fake_command, match_type="contains", response_text=json.dumps({
            "position": "middle",
            "prefix": "bbbbb",
            "suffix": "",
            "use_space": False,
            "wrap_style": "parentheses"
        }))
        contains_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_copy_3",
                "chatId": "user3@c.us",
                "from": "user3@c.us",
                "body": "cccccc aaaa",
                "fromMe": False,
                "hasMedia": False
            }
        }
        with patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.features.custom_commands.handler.get_active_commands", return_value=[contains_command]), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):
            asyncio.run(process_incoming_message(contains_payload))
            self.assertEqual(len(sent_texts), 1)
            self.assertEqual(sent_texts[0]["text"], "bbbbb(aaaa)")

        sent_texts.clear()

        # 4. Message with parentheses "(cccccc aaaa)"
        paren_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_copy_4",
                "chatId": "user4@c.us",
                "from": "user4@c.us",
                "body": "(cccccc aaaa)",
                "fromMe": False,
                "hasMedia": False
            }
        }
        with patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.features.custom_commands.handler.get_active_commands", return_value=[contains_command]), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):
            asyncio.run(process_incoming_message(paren_payload))
            self.assertEqual(len(sent_texts), 1)
            self.assertEqual(sent_texts[0]["text"], "bbbbb(aaaa)")

    def test_extract_quoted_message_id_from_api_files_url(self):
        from app.whatsapp import extract_quoted_message_id

        # Simulating media URL with serialized ID
        payload = {
            "replyTo": {
                "media": {
                    "url": "http://localhost:3000/api/files/default/false_120363000000000102@g.us_3A5DD7703DDCFA08C37C_100000000000003@lid.jpeg"
                }
            }
        }
        extracted = extract_quoted_message_id(payload)
        self.assertEqual(extracted, "false_120363000000000102@g.us_3A5DD7703DDCFA08C37C_100000000000003@lid")

    def test_admin_saveit_in_groups_and_dms(self):
        saveit_calls = []
        async def mock_handle_saveit(msg_payload, chat_id, message_id, session_name=None, **kwargs):
            saveit_calls.append({"chat_id": chat_id, "message_id": message_id})
            return True

        admin_ident = {"phone": "966500000104", "lid": "100000000000003@lid"}
        non_admin_ident = {"phone": "966500000000", "lid": "999999999@lid"}

        # 1. Admin sends "Saveit" in a group WITHOUT dash: a normal word
        grp_payload_no_dash = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_saveit_1",
                "chatId": "120363000000000102@g.us",
                "from": "120363000000000102@g.us",
                "author": "100000000000003@lid",
                "body": "Saveit",
                "fromMe": False,
                "hasMedia": False
            }
        }

        with patch("app.features.media_storage.handler.handle_saveit_command", side_effect=mock_handle_saveit), \
             patch("app.whatsapp.resolve_sender_identity", return_value=admin_ident), \
             patch("app.whatsapp.get_admin_identity", return_value=admin_ident), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):
            asyncio.run(process_incoming_message(grp_payload_no_dash))
            self.assertEqual(saveit_calls, [])

        saveit_calls.clear()

        # 2. Admin sends "-saveit" in a group WITH dash
        grp_payload_dash = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_saveit_2",
                "chatId": "120363000000000102@g.us",
                "from": "120363000000000102@g.us",
                "author": "966500000104@c.us",
                "body": "-saveit",
                "fromMe": False,
                "hasMedia": False
            }
        }

        with patch("app.features.media_storage.handler.handle_saveit_command", side_effect=mock_handle_saveit), \
             patch("app.whatsapp.resolve_sender_identity", return_value=admin_ident), \
             patch("app.whatsapp.get_admin_identity", return_value=admin_ident), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):
            asyncio.run(process_incoming_message(grp_payload_dash))
            self.assertEqual(len(saveit_calls), 1)
            self.assertEqual(saveit_calls[0]["message_id"], "msg_saveit_2")

        saveit_calls.clear()

        # 3. Non-admin sends "saveit" in a group -> rejected / not called
        with patch("app.features.media_storage.handler.handle_saveit_command", side_effect=mock_handle_saveit), \
             patch("app.whatsapp.resolve_sender_identity", return_value=non_admin_ident), \
             patch("app.whatsapp.get_admin_identity", return_value=admin_ident), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):
            grp_payload_no_dash["payload"]["author"] = "999999999@lid"
            asyncio.run(process_incoming_message(grp_payload_no_dash))
            self.assertEqual(len(saveit_calls), 0)

    def test_delete_message_command_ahdhifha(self):
        deleted_calls = []
        sent_texts = []

        async def mock_delete_msg(chat_id, message_id, session_name=None):
            deleted_calls.append({"chat_id": chat_id, "message_id": message_id})
            return {"status_code": 200}

        async def mock_send_text(chat_id, text, session_name=None, reply_to=None, mentions=None):
            sent_texts.append({"chat_id": chat_id, "text": text, "reply_to": reply_to})
            return {"status_code": 200}

        bot_ident = {"id": "966500000101@c.us", "phone": "966500000101", "lid": "100000000000004@lid", "push_name": "My Bot"}
        admin_ident = {"phone": "966500000104", "lid": "100000000000003"}
        member_ident = {"phone": "966500000226", "lid": None}
        grp_admin_ident = {"phone": "966500000106", "lid": None}

        # Case 1: Any ordinary member replies '-احذفها' to a bot message -> deletes bot message (and trigger msg if bot is group admin)
        payload_bot_msg = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "false_group1@g.us_TRIGBOT_966500000226@c.us",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000226@c.us",
                "body": "-احذفها",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "3EB0BOTMSG123",
                    "participant": "100000000000004@lid"
                }
            }
        }
        with patch("app.whatsapp.delete_message", side_effect=mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=admin_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=member_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_bot_msg))
            self.assertEqual(len(deleted_calls), 2)
            self.assertEqual(deleted_calls[0]["message_id"], "true_group1@g.us_3EB0BOTMSG123_100000000000004@lid")
            self.assertEqual(deleted_calls[1]["message_id"], "false_group1@g.us_TRIGBOT_966500000226@c.us")
            self.assertEqual(len(sent_texts), 0)

        # Case 2: Ordinary non-admin member replies '-احذفها' to another user's message -> ignored
        deleted_calls.clear()
        sent_texts.clear()
        payload_other_msg = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "false_group1@g.us_TRIGUSER_966500000226@c.us",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000226@c.us",
                "body": "-احذفها",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "3AUSERMSG999",
                    "participant": "966500000206@c.us"
                }
            }
        }
        with patch("app.whatsapp.delete_message", side_effect=mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=admin_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=member_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_other_msg))
            self.assertEqual(len(deleted_calls), 0)
            self.assertEqual(len(sent_texts), 0)

        # Case 3: Group admin replies '-احذفها' to another user's message when bot IS group admin -> deletes both silently
        deleted_calls.clear()
        sent_texts.clear()
        with patch("app.whatsapp.delete_message", side_effect=mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=admin_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=grp_admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": True})):
            asyncio.run(process_incoming_message(payload_other_msg))
            self.assertEqual(len(deleted_calls), 2)
            self.assertEqual(deleted_calls[0]["message_id"], "false_group1@g.us_3AUSERMSG999_966500000206@c.us")
            self.assertEqual(deleted_calls[1]["message_id"], "false_group1@g.us_TRIGUSER_966500000226@c.us")
            self.assertEqual(len(sent_texts), 0)

        # Case 4: Bot owner / group admin replies '-احذفها' to another user's message when bot is NOT group admin -> replies 'the bot is not an admin'
        deleted_calls.clear()
        sent_texts.clear()
        with patch("app.whatsapp.delete_message", side_effect=mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=admin_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_other_msg))
            self.assertEqual(len(deleted_calls), 0)
            self.assertEqual(len(sent_texts), 1)
            self.assertEqual(sent_texts[0]["text"], "the bot is not an admin")

    def test_deleted_command_variants_rejected(self):
        from app.features.moderation.delete import is_delete_message_trigger
        from app.features.transcription.command import is_transcribe_trigger

        # 1. -احذفه deleted
        self.assertTrue(is_delete_message_trigger("-احذفها", is_group=True))
        self.assertFalse(is_delete_message_trigger("-احذفه", is_group=True))
        self.assertFalse(is_delete_message_trigger("احذفه", is_group=False))

        # 2. -نزلها deleted (-download re-enabled for English support)
        yt = "https://youtube.com/shorts/abc12345"
        self.assertIsNone(extract_single_valid_video_url(f"-نزلها {yt}", is_group=True))
        self.assertIsNone(extract_single_valid_video_url(f"نزلها {yt}", is_group=False))
        self.assertEqual(extract_single_valid_video_url(f"-download {yt}", is_group=True), yt)
        self.assertEqual(extract_single_valid_video_url(f"download {yt}", is_group=False), yt)

        # 3. -فرغها / -فرغ / -تفريغ deleted (-transcribe re-enabled for English support)
        self.assertTrue(is_transcribe_trigger("-transcribe", is_group=True))
        self.assertFalse(is_transcribe_trigger("-فرغها", is_group=True))
        self.assertFalse(is_transcribe_trigger("-فرغ", is_group=True))
        self.assertFalse(is_transcribe_trigger("-تفريغ", is_group=True))
        self.assertTrue(is_transcribe_trigger("transcribe", is_group=False))
        self.assertFalse(is_transcribe_trigger("فرغها", is_group=False))
        self.assertTrue(is_transcribe_trigger("-اكتبها", is_group=True))
        self.assertTrue(is_transcribe_trigger("اكتبها", is_group=False))


if __name__ == "__main__":
    unittest.main()

