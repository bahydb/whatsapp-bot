import unittest
from unittest.mock import patch, AsyncMock, MagicMock
from app import whatsapp
from app.features.downloads.common import ensure_whatsapp_compatible_mp4

class TestVideoService(unittest.IsolatedAsyncioTestCase):
    @patch("app.whatsapp.get_http_client")
    @patch("app.whatsapp.normalize_chat_id", new_callable=AsyncMock)
    async def test_send_video_success(self, mock_norm, mock_client_getter):
        mock_norm.return_value = "12345@c.us"
        mock_client = AsyncMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.content = b'{"status": "ok"}'
        mock_resp.json.return_value = {"status": "ok"}
        mock_client.post.return_value = mock_resp
        mock_client_getter.return_value = mock_client

        res = await whatsapp.send_video("12345@c.us", b"dummy_bytes", filename="video.mp4")
        self.assertEqual(res["status_code"], 201)
        self.assertEqual(res["data"], {"status": "ok"})
        mock_client.post.assert_called_once()
        self.assertIn("/api/sendVideo", mock_client.post.call_args[0][0])

    @patch("app.whatsapp.get_http_client")
    @patch("app.whatsapp.normalize_chat_id", new_callable=AsyncMock)
    async def test_send_video_does_not_fallback_to_sendfile(self, mock_norm, mock_client_getter):
        mock_norm.return_value = "12345@c.us"
        mock_client = AsyncMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.content = b'{"error": "failed"}'
        mock_resp.text = '{"error": "failed"}'
        mock_resp.json.return_value = {"error": "failed"}
        mock_client.post.return_value = mock_resp
        mock_client_getter.return_value = mock_client

        res = await whatsapp.send_video("12345@c.us", b"dummy_bytes", filename="video.mp4")
        self.assertEqual(res["status_code"], 500)
        # Strictly only 1 call to /api/sendVideo, NEVER falling back to /api/sendFile (which would send documents)
        self.assertEqual(mock_client.post.call_count, 1)
        self.assertIn("/api/sendVideo", mock_client.post.call_args[0][0])

    def test_ensure_whatsapp_compatible_nonexistent(self):
        res = ensure_whatsapp_compatible_mp4("non_existent_file.mp4", "/tmp")
        self.assertEqual(res, "non_existent_file.mp4")

    def test_platform_url_recognition(self):
        from app.features.downloads.common import read_video_link

        # YouTube Shorts
        self.assertTrue(read_video_link("https://youtube.com/shorts/pfRxprBRQjI?si=abc")[0])
        self.assertTrue(read_video_link("https://www.youtube.com/shorts/xyz123")[0])

        # Instagram Reels
        self.assertTrue(read_video_link("https://www.instagram.com/reel/C-PZt1kIl-7/")[0])
        self.assertTrue(read_video_link("https://instagram.com/reels/12345/")[0])

        # Twitter / X
        self.assertTrue(read_video_link("https://x.com/user/status/1234567890")[0])
        self.assertTrue(read_video_link("https://twitter.com/user/status/1234567890")[0])

        # Unsupported
        self.assertEqual(read_video_link("https://youtube.com/watch?v=12345"), ("", ""))
        self.assertEqual(read_video_link("https://facebook.com/watch?v=123"), ("", ""))

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.features.downloads.handler._download", return_value=([], None))
    async def test_admin_error_messages_platform_specific(self, mock_worker, mock_send_text):
        from app.features.downloads.handler import handle_video_download_command

        # 1. Instagram download failure must NOT mention YouTube cookies
        await handle_video_download_command(
            text="حملها https://www.instagram.com/reel/C-PZt1kIl-7/",
            chat_id="admin@c.us",
            message_id="msg_1",
            is_admin=True
        )
        self.assertTrue(mock_send_text.called)
        sent_msg = mock_send_text.call_args[1]["text"]
        self.assertIn("إنستغرام", sent_msg)
        self.assertNotIn("يوتيوب", sent_msg)

        mock_send_text.reset_mock()

        # 2. YouTube download failure mentions YouTube cookies
        await handle_video_download_command(
            text="حملها https://youtube.com/shorts/pfRxprBRQjI",
            chat_id="admin@c.us",
            message_id="msg_2",
            is_admin=True
        )
        self.assertTrue(mock_send_text.called)
        sent_msg_yt = mock_send_text.call_args[1]["text"]
        self.assertIn("يوتيوب", sent_msg_yt)
        self.assertNotIn("إنستغرام", sent_msg_yt)

    def test_video_download_link_positions(self):
        from app.features.downloads.common import extract_single_valid_video_url, is_video_download_trigger

        reel_url = "https://www.instagram.com/reel/C-PZt1kIl-7/"
        clean_reel = "https://www.instagram.com/reel/C-PZt1kIl-7/"
        shorts_url = "https://youtube.com/shorts/pfRxprBRQjI"

        test_cases = [
            # 1. URL before command with dash
            (f"{reel_url} -حملها", True, clean_reel),
            # 2. URL before command on newline with dash
            (f"{reel_url}\n-حملها", True, clean_reel),
            # 3. Command with dash before URL
            (f"-حملها {reel_url}", True, clean_reel),
            # 4. Command with dash on newline before URL
            (f"-حملها\n{reel_url}", True, clean_reel),
            # 5. URL before command without dash
            (f"{reel_url} حملها", True, None),
            # 6. URL before command on newline without dash
            (f"{reel_url}\nحملها", True, None),
            # 7. Command without dash before URL
            (f"حملها {reel_url}", True, None),
            # 8. Command without dash on newline before URL
            (f"حملها\n{reel_url}", True, None),
            # 9. Additional text around link and command
            (f"شوف هذا الريلز {reel_url} تكفى حملها", True, None),
            (f"شوف هذا الريلز {reel_url} تكفى - حملها", True, clean_reel),
            (f"-حملها شوف {shorts_url} يا بطل", True, shorts_url),
            # 10. Direct messages without dash
            (f"{reel_url} حملها", False, clean_reel),
            (f"حملها {reel_url}", False, clean_reel),
        ]

        for text_input, is_group, expected_url in test_cases:
            with self.subTest(text=text_input, is_group=is_group):
                self.assertEqual(is_video_download_trigger(text_input, is_group=is_group), expected_url is not None)
                extracted = extract_single_valid_video_url(text_input, is_group=is_group)
                self.assertEqual(extracted, expected_url)

    def test_dm_requires_command_no_auto_download(self):
        from app.features.downloads.common import extract_single_valid_video_url, is_video_download_trigger

        shorts_url = "https://youtube.com/shorts/Eiaw9pn_lC0?si=test123"
        reel_url = "https://www.instagram.com/reel/C5xyz123/"

        # Bare links in DM without the command must not trigger download
        for bare_text in [shorts_url, reel_url, f"{reel_url}\nديمممم"]:
            with self.subTest(bare_text=bare_text):
                self.assertFalse(is_video_download_trigger(bare_text, is_group=False))
                self.assertIsNone(extract_single_valid_video_url(bare_text, is_group=False))

        # Replying to a Shorts DM with the command triggers once for the command
        self.assertTrue(is_video_download_trigger("حملها", is_group=False, quoted_text=shorts_url))
        self.assertEqual(
            extract_single_valid_video_url("حملها", is_group=False, quoted_text=shorts_url),
            "https://youtube.com/shorts/Eiaw9pn_lC0",
        )

    @patch("app.features.downloads.handler.handle_video_download_command", new_callable=AsyncMock)
    async def test_webhook_group_video_download_link_first(self, mock_handle_video):
        from app.messages.router import process_incoming_message
        mock_handle_video.return_value = True

        # Group message where link is first:
        payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_vid_1",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000000@c.us",
                "body": "https://www.instagram.com/reel/C-PZt1kIl-7/ -حملها",
                "fromMe": False,
                "hasMedia": False
            }
        }
        await process_incoming_message(payload)
        self.assertTrue(mock_handle_video.called)
        call_kwargs = mock_handle_video.call_args[1]
        self.assertIn("https://www.instagram.com/reel/C-PZt1kIl-7/ -حملها", call_kwargs["text"])
        self.assertTrue(call_kwargs["is_group"])
