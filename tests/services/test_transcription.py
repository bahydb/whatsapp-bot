import os
import unittest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from app.features.transcription.gemini import test_gemini_connection as check_gemini_connection
from app.features.transcription.keys import get_gemini_api_key
from app.features.transcription.limits import GeminiRateLimiter
from app.features.transcription.audio import QuotaExhaustedError
from app.features.transcription.command import is_transcribe_trigger, split_message_for_whatsapp
import tempfile
from app.database import set_setting, init_db

class TestTranscriptionService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.test_db_path = os.path.join(cls.temp_dir.name, "test_bot.db")
        os.environ["BOT_DB_PATH"] = cls.test_db_path
        init_db()

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("BOT_DB_PATH", None)
        try:
            cls.temp_dir.cleanup()
        except Exception:
            pass

    def test_command_trigger_matching(self):
        """Tests command trigger parsing in groups vs DMs, with Arabic variants and whitespace."""
        # In groups: requires leading dash
        self.assertTrue(is_transcribe_trigger("-اكتبها", is_group=True))
        self.assertTrue(is_transcribe_trigger(" -اكتبها ", is_group=True))
        self.assertTrue(is_transcribe_trigger("-إكتبها", is_group=True))
        self.assertTrue(is_transcribe_trigger("-أكتبها", is_group=True))
        self.assertTrue(is_transcribe_trigger("-اكتبها!", is_group=True))
        self.assertTrue(is_transcribe_trigger("-اكتبها؟", is_group=True))
        self.assertFalse(is_transcribe_trigger("اكتبها", is_group=True))
        self.assertFalse(is_transcribe_trigger("اكتبها من فضلك", is_group=True))
        self.assertFalse(is_transcribe_trigger("-حملها", is_group=True))

        # In DMs: works with or without dash
        self.assertTrue(is_transcribe_trigger("اكتبها", is_group=False))
        self.assertTrue(is_transcribe_trigger("-اكتبها", is_group=False))
        self.assertTrue(is_transcribe_trigger("إكتبها", is_group=False))
        self.assertTrue(is_transcribe_trigger("أكتبها", is_group=False))
        self.assertFalse(is_transcribe_trigger("غير ذلك", is_group=False))

    def test_message_splitting_for_whatsapp(self):
        """Tests that long transcripts are cleanly split under WhatsApp's message limit."""
        short_text = "هذا نص تجريبي قصير لتفريغ الصوت."
        chunks = split_message_for_whatsapp(short_text, max_chars=100)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0], short_text)

        # Long text with multiple paragraphs
        p1 = "الفقرة الأولى " * 20
        p2 = "الفقرة الثانية " * 20
        full_text = f"{p1}\n{p2}"
        split_chunks = split_message_for_whatsapp(full_text, max_chars=len(p1) + 10)
        self.assertGreater(len(split_chunks), 1)
        for c in split_chunks:
            self.assertLessEqual(len(c), len(p1) + 10)

    def test_rate_limiter_sliding_window_and_live_rpm(self):
        """Tests that the rate limiter enforces sliding window and allows hot-reloading RPM."""
        async def _run_test():
            limiter = GeminiRateLimiter(default_rpm=3)
            self.assertEqual(limiter.rpm, 3)

            # 3 immediate acquires should succeed
            await limiter.acquire()
            await limiter.acquire()
            await limiter.acquire()

            stats = limiter.get_stats()
            self.assertEqual(stats["requests_this_minute"], 3)
            self.assertEqual(stats["total_requests"], 3)

            # Hot-reload RPM to 5
            limiter.update_rpm(5)
            self.assertEqual(limiter.rpm, 5)

            # Now 2 more immediate acquires should succeed without sleeping
            await limiter.acquire()
            await limiter.acquire()
            self.assertEqual(limiter.get_stats()["requests_this_minute"], 5)

        asyncio.run(_run_test())

    def test_rate_limiter_retry_and_quota_exhaustion(self):
        """Tests retry logic for transient errors and quota exhaustion detection."""
        async def _run_test():
            limiter = GeminiRateLimiter(default_rpm=15)

            # Test quota exhaustion
            call_count = 0
            async def _failing_quota():
                nonlocal call_count
                call_count += 1
                raise Exception("Quota exceeded for quota metric 'GenerateContent'")

            with self.assertRaises(QuotaExhaustedError):
                await limiter.execute_with_retry(_failing_quota, max_retries=2)

            self.assertTrue(limiter.get_stats()["is_quota_exhausted"])

            # Subsequent call fails immediately without calling func
            with self.assertRaises(QuotaExhaustedError):
                await limiter.execute_with_retry(lambda: "ok")

        asyncio.run(_run_test())

    def test_gemini_api_key_resolution(self):
        """Tests that UI setting overrides env variable for GEMINI_API_KEY."""
        with patch.dict(os.environ, {"GEMINI_API_KEY": "env_secret_key_123"}):
            # When DB setting is empty, falls back to env
            set_setting("gemini_api_key", "")
            self.assertEqual(get_gemini_api_key(), "env_secret_key_123")

            # When DB setting is set, it overrides env
            set_setting("gemini_api_key", "db_custom_key_456")
            self.assertEqual(get_gemini_api_key(), "db_custom_key_456")

            # Clean up
            set_setting("gemini_api_key", "")

    def test_connection_test_with_mock(self):
        """Tests test_gemini_connection helper with mocked Gemini client."""
        async def _run_test():
            # Test when key is empty
            with patch("app.features.transcription.gemini.get_gemini_api_key", return_value=None):
                success, msg = await check_gemini_connection(api_key="")
                self.assertFalse(success)
                self.assertIn("مفتاح API", msg)

            # Test successful mocked connection
            with patch("app.features.transcription.gemini.create_gemini_client") as mock_create:
                mock_client = MagicMock()
                mock_response = MagicMock()
                mock_response.text = "pong"
                mock_client.aio.models.generate_content = AsyncMock(return_value=mock_response)
                mock_create.return_value = mock_client

                success, msg = await check_gemini_connection(api_key="AIzaSyValidTestKey123")
                self.assertTrue(success)
                self.assertIn("ناجح", msg)

        asyncio.run(_run_test())

    def test_handle_transcribe_not_reply(self):
        """Tests that user receives a friendly Arabic hint when command is sent without quoting a message."""
        async def _run_test():
            from app.features.transcription.handler import handle_transcribe_command
            with patch("app.whatsapp.send_text", new_callable=AsyncMock) as mock_send:
                payload = {"body": "-اكتبها"}
                handled = await handle_transcribe_command(payload, "123@c.us", "msg_001")
                self.assertTrue(handled)
                mock_send.assert_called_once()
                args, kwargs = mock_send.call_args
                self.assertIn("Quote/Reply", kwargs["text"])

        asyncio.run(_run_test())

    def test_handle_transcribe_not_audio(self):
        """Tests that user receives a hint when replying to a text/photo message instead of audio."""
        async def _run_test():
            from app.features.transcription.handler import handle_transcribe_command
            with patch("app.whatsapp.send_text", new_callable=AsyncMock) as mock_send:
                payload = {
                    "body": "-اكتبها",
                    "replyTo": {
                        "id": "quoted_text_msg",
                        "type": "chat",
                        "body": "Hello world"
                    }
                }
                handled = await handle_transcribe_command(payload, "123@c.us", "msg_001")
                self.assertTrue(handled)
                mock_send.assert_called_once()
                args, kwargs = mock_send.call_args
                self.assertIn("ليست مقطعاً صوتياً", kwargs["text"])

        asyncio.run(_run_test())

    def test_handle_transcribe_missing_key(self):
        """Tests that user receives a hint when Gemini API key is not configured."""
        async def _run_test():
            from app.features.transcription.handler import handle_transcribe_command
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
                set_setting("gemini_api_key", "")
                with patch("app.whatsapp.send_text", new_callable=AsyncMock) as mock_send:
                    payload = {
                        "body": "-اكتبها",
                        "replyTo": {
                            "id": "quoted_audio_msg",
                            "type": "ptt",
                            "hasMedia": True,
                            "mimetype": "audio/ogg; codecs=opus"
                        }
                    }
                    handled = await handle_transcribe_command(payload, "123@c.us", "msg_001")
                    self.assertTrue(handled)
                    mock_send.assert_called_once()
                    args, kwargs = mock_send.call_args
                    self.assertIn("Gemini API", kwargs["text"])

        asyncio.run(_run_test())

    def test_extract_quoted_message_id_media_url(self):
        """Tests that app.whatsapp.extract_quoted_message_id parses serialized message ID from media URLs without os NameError."""
        from app.whatsapp import extract_quoted_message_id
        payload = {
            "replyTo": {
                "media": {
                    "url": "http://localhost:3000/api/files/default/false_120363000000000102@g.us_3A5DD7703DDCFA08C37C_100000000000003@lid.ogg"
                }
            }
        }
        qid = extract_quoted_message_id(payload)
        self.assertEqual(qid, "false_120363000000000102@g.us_3A5DD7703DDCFA08C37C_100000000000003@lid")

    def test_handle_transcribe_with_quoted_media_url(self):
        """Tests that handle_transcribe_command extracts quoted ID from media URL without crashing and processes audio."""
        async def _run_test():
            from app.features.transcription.handler import handle_transcribe_command
            set_setting("gemini_api_key", "AIzaSyTestKeyForQuotedUrl123")
            payload = {
                "body": "-اكتبها",
                "chatId": "120363000000000102@g.us",
                "id": "msg_cmd_1",
                "replyTo": {
                    "type": "ptt",
                    "hasMedia": True,
                    "media": {
                        "url": "http://localhost:3000/api/files/default/false_120363000000000102@g.us_3A5DD7703DDCFA08C37C_100000000000003@lid.ogg"
                    }
                }
            }
            with patch("app.whatsapp.download_media", new_callable=AsyncMock) as mock_dl, \
                 patch("app.features.transcription.pipeline.preprocess_audio", return_value="dummy.ogg"), \
                 patch("app.features.transcription.pipeline.get_audio_duration_seconds", return_value=5.0), \
                 patch("app.features.transcription.pipeline.transcribe_audio_chunk", new_callable=AsyncMock) as mock_chunk, \
                 patch("app.whatsapp.send_text", new_callable=AsyncMock) as mock_send, \
                 patch("app.whatsapp.send_typing", new_callable=AsyncMock):
                mock_dl.return_value = b"fake_ogg_bytes_over_100_len" + b"0" * 120
                mock_chunk.return_value = "مرحبا هذا نص صوتي مفرغ"
                handled = await handle_transcribe_command(payload, "120363000000000102@g.us", "msg_cmd_1")
                self.assertTrue(handled)
                mock_chunk.assert_called_once()
                mock_send.assert_called()
                # Verify that the reply_to in waha.send_text used the extracted quoted ID
                send_kwargs = mock_send.call_args[1]
                self.assertEqual(send_kwargs.get("reply_to"), "false_120363000000000102@g.us_3A5DD7703DDCFA08C37C_100000000000003@lid")

        asyncio.run(_run_test())

    def test_gemini_key_pool_failover(self):
        """Tests that GeminiKeyPool rotates to next key upon quota exhaustion."""
        from app.features.transcription.keys import GeminiKeyPool
        pool = GeminiKeyPool()
        pool.sync_from_settings("KEY_ALPHA_123456789\nKEY_BETA_987654321")
        self.assertEqual(len(pool.keys), 2)
        self.assertEqual(pool.get_active_key(), "KEY_ALPHA_123456789")

        # Mark first key exhausted
        pool.mark_key_exhausted("KEY_ALPHA_123456789", duration_seconds=3600, reason="Quota reached")
        # Should autonomously switch to second key
        self.assertEqual(pool.get_active_key(), "KEY_BETA_987654321")

        # Check pool status
        status = pool.get_pool_status()
        self.assertEqual(len(status), 2)
        self.assertEqual(status[0]["status"], "exhausted")
        self.assertEqual(status[1]["status"], "active")

    def test_synonym_triggers(self):
        """Tests that deleted Arabic synonym triggers (-فرغها) are rejected while -اكتبها and English -transcribe/-text are accepted."""
        self.assertFalse(is_transcribe_trigger("-فرغها", is_group=True))
        self.assertFalse(is_transcribe_trigger("فرغها", is_group=False))
        self.assertTrue(is_transcribe_trigger("-transcribe", is_group=True))
        self.assertTrue(is_transcribe_trigger("transcribe", is_group=False))
        self.assertTrue(is_transcribe_trigger("-text", is_group=True))
        self.assertTrue(is_transcribe_trigger("-اكتبها", is_group=True))
        self.assertTrue(is_transcribe_trigger("اكتبها", is_group=False))

    def test_model_candidate_fallback(self):
        """Tests that transcribe_audio_chunk falls back to secondary model if first model errors."""
        async def _run_test():
            from app.features.transcription.judge import transcribe_audio_chunk
            from app.features.transcription.limits import GeminiRateLimiter
            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            mock_uploaded.name = "files/test_audio"
            mock_client.aio.files.upload = AsyncMock(return_value=mock_uploaded)
            mock_client.aio.files.delete = AsyncMock(return_value=None)

            call_count = 0
            async def _mock_generate(model, contents, **kwargs):
                nonlocal call_count
                call_count += 1
                if model == "failing-primary-model":
                    raise Exception("503 Model unavailable")
                # Fallback model succeeds
                resp = MagicMock()
                resp.text = "مرحباً بكم هذا تفريغ تجريبي"
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_generate)
            limiter = GeminiRateLimiter(default_rpm=15)

            result = await transcribe_audio_chunk(
                client=mock_client,
                file_path="/tmp/fake.mp3",
                model_id="failing-primary-model",
                limiter=limiter
            )
            self.assertEqual(result, "مرحباً بكم هذا تفريغ تجريبي")
            self.assertGreater(call_count, 1)

        asyncio.run(_run_test())

    def test_arabic_script_detector(self):
        """Tests language script detection for dual-arabic-only fast-path."""
        from app.features.transcription.dialect import is_arabic_script
        self.assertTrue(is_arabic_script("دحين ايش تبغى يا غالي"))
        self.assertTrue(is_arabic_script("تمام I will send it دحين"))
        self.assertFalse(is_arabic_script("Hello, how are you doing today?"))
        self.assertFalse(is_arabic_script("1234567890 !?"))

    def test_text_similarity_and_arabic_normalization(self):
        """Tests Arabic normalization and sequence similarity."""
        from app.features.transcription.dialect import calculate_text_similarity
        sim = calculate_text_similarity("يعطيك العافية، وشلونك؟", "يعطيك العافيه وشلونك.")
        self.assertEqual(sim, 1.0)

        sim_diff = calculate_text_similarity("دحين ايش تبغى", "الان ماذا تريد")
        self.assertLess(sim_diff, 0.70)

    def test_dual_pass_fast_path_non_arabic(self):
        """Tests that dual-arabic-only bypasses Pass B and Judge when English is transcribed, and passes PASS_A_USER_PROMPT."""
        async def _run():
            from app.features.transcription.judge import transcribe_audio_chunk
            from app.features.transcription.limits import GeminiRateLimiter
            from app.features.transcription.history import get_transcription_history
            from app.features.transcription.prompts import PASS_A_USER_PROMPT, BASELINE_SYSTEM_INSTRUCTION
            from app.database import set_setting
            set_setting("transcribe_dual_mode", "dual-arabic-only")

            self.assertIn("ENGLISH SPEECH & ACCENT FIDELITY", BASELINE_SYSTEM_INSTRUCTION)
            self.assertIn("homophones", BASELINE_SYSTEM_INSTRUCTION)
            self.assertIn("contractions", PASS_A_USER_PROMPT)

            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            mock_uploaded.name = "files/test_audio"
            mock_client.aio.files.upload = AsyncMock(return_value=mock_uploaded)
            mock_client.aio.files.delete = AsyncMock(return_value=None)

            call_count = 0
            captured_contents = None
            async def _mock_gen(model, contents, **kwargs):
                nonlocal call_count, captured_contents
                call_count += 1
                captured_contents = contents
                resp = MagicMock()
                resp.text = "Hello this is a test audio message in English."
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)

            res = await transcribe_audio_chunk(mock_client, "/tmp/fake.mp3", "gemini-3.5-flash-lite", limiter)
            self.assertEqual(res, "Hello this is a test audio message in English.")
            self.assertEqual(call_count, 1)
            self.assertEqual(captured_contents, [mock_uploaded, PASS_A_USER_PROMPT])

            history = get_transcription_history()
            self.assertGreater(len(history), 0)
            self.assertEqual(history[0]["judge_action"], "skipped_non_arabic")

        asyncio.run(_run())

    def test_dual_pass_high_agreement_skips_judge(self):
        """Tests that high agreement between Pass A and Pass B skips the judge call."""
        async def _run():
            from app.features.transcription.judge import transcribe_audio_chunk
            from app.features.transcription.limits import GeminiRateLimiter
            from app.features.transcription.history import get_transcription_history
            from app.database import set_setting
            set_setting("transcribe_dual_mode", "dual-arabic-only")
            set_setting("transcribe_similarity_threshold", "0.90")

            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            mock_uploaded.name = "files/test_audio"
            mock_client.aio.files.upload = AsyncMock(return_value=mock_uploaded)
            mock_client.aio.files.delete = AsyncMock(return_value=None)

            call_count = 0
            async def _mock_gen(model, contents, **kwargs):
                nonlocal call_count
                call_count += 1
                resp = MagicMock()
                if call_count == 1:
                    resp.text = "يعطيك العافية وش مسوي يا غالي."
                else:
                    resp.text = "يعطيك العافية، وش مسوي يا غالي؟"
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)

            res = await transcribe_audio_chunk(mock_client, "/tmp/fake.mp3", "gemini-3.5-flash-lite", limiter)
            self.assertIn("يعطيك", res)
            self.assertEqual(call_count, 2)

            history = get_transcription_history()
            self.assertEqual(history[0]["judge_action"], "skipped_high_agreement")

        asyncio.run(_run())

    def test_dual_pass_discrepancy_invokes_judge(self):
        """Tests that discrepancy between Pass A and Pass B calls the Judge with audio."""
        async def _run():
            from app.features.transcription.judge import transcribe_audio_chunk
            from app.features.transcription.limits import GeminiRateLimiter
            from app.features.transcription.history import get_transcription_history
            from app.database import set_setting
            set_setting("transcribe_dual_mode", "dual-arabic-only")
            set_setting("transcribe_similarity_threshold", "0.90")
            set_setting("transcribe_judge_audio_enabled", "1")
            set_setting("transcribe_judge_max_audio_sec", "45")

            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            mock_uploaded.name = "files/test_audio"
            mock_client.aio.files.upload = AsyncMock(return_value=mock_uploaded)
            mock_client.aio.files.delete = AsyncMock(return_value=None)

            call_count = 0
            async def _mock_gen(model, contents, **kwargs):
                nonlocal call_count
                call_count += 1
                resp = MagicMock()
                if call_count == 1:
                    resp.text = "الآن ماذا تريد يا فتى"
                elif call_count == 2:
                    resp.text = "دحين ايش تبغى يا واد"
                else:
                    resp.text = "دحين ايش تبغى يا واد؟"
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)

            res = await transcribe_audio_chunk(mock_client, "/tmp/fake.mp3", "gemini-3.5-flash-lite", limiter, duration=20.0)
            self.assertEqual(res, "دحين ايش تبغى يا واد؟")
            self.assertEqual(call_count, 3)

            history = get_transcription_history()
            self.assertEqual(history[0]["judge_action"], "judged_with_audio")

        asyncio.run(_run())

    def test_judge_arbitration_saudi_phonetic(self):
        """Tests that judge pass correctly resolves Saudi phonetic shifts and rejects gibberish."""
        async def _run():
            from app.features.transcription.judge import transcribe_audio_chunk
            from app.features.transcription.limits import GeminiRateLimiter
            from app.features.transcription.history import get_transcription_history
            from app.database import set_setting
            set_setting("transcribe_dual_mode", "dual-arabic-only")
            set_setting("transcribe_similarity_threshold", "0.90")
            set_setting("transcribe_judge_audio_enabled", "1")
            set_setting("transcribe_judge_max_audio_sec", "45")

            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            mock_uploaded.name = "files/test_audio"
            mock_client.aio.files.upload = AsyncMock(return_value=mock_uploaded)
            mock_client.aio.files.delete = AsyncMock(return_value=None)

            call_count = 0
            async def _mock_gen(model, contents, **kwargs):
                nonlocal call_count
                call_count += 1
                resp = MagicMock()
                if call_count == 1:
                    # Pass A (baseline)
                    resp.text = "يالله إن شاء الله تقعين أمطاره. يالله بالخير."
                elif call_count == 2:
                    # Pass B (divergent)
                    resp.text = "قلونا تقعينا مطاره؟ يلا بالخير"
                else:
                    # Judge synthesizes correct words
                    resp.text = "يقولون متوقعين أمطار يالله بالخير"
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)

            res = await transcribe_audio_chunk(mock_client, "/tmp/fake.mp3", "gemini-3.5-flash-lite", limiter, duration=5.1)
            self.assertEqual(res, "يقولون متوقعين أمطار يالله بالخير")
            self.assertEqual(call_count, 3)

            history = get_transcription_history()
            self.assertEqual(history[0]["final_transcript"], "يقولون متوقعين أمطار يالله بالخير")
            self.assertEqual(history[0]["judge_action"], "judged_with_audio")

        asyncio.run(_run())

    def test_single_pass_english_no_translation(self):
        """Tests that when dual mode is off, English audio is transcribed as verbatim English without translation."""
        async def _run():
            from app.features.transcription.judge import transcribe_audio_chunk
            from app.features.transcription.limits import GeminiRateLimiter
            from app.features.transcription.history import get_transcription_history
            from app.database import set_setting
            set_setting("transcribe_dual_mode", "off")

            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            mock_uploaded.name = "files/test_audio"
            mock_client.aio.files.upload = AsyncMock(return_value=mock_uploaded)
            mock_client.aio.files.delete = AsyncMock(return_value=None)

            captured_sys_inst = None
            async def _mock_gen(model, contents, config=None, **kwargs):
                nonlocal captured_sys_inst
                if config and hasattr(config, "system_instruction"):
                    captured_sys_inst = config.system_instruction
                resp = MagicMock()
                resp.text = "Good morning, this is an English voice recording."
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)

            res = await transcribe_audio_chunk(mock_client, "/tmp/fake.mp3", "gemini-3.5-flash-lite", limiter)
            self.assertEqual(res, "Good morning, this is an English voice recording.")
            self.assertIsNotNone(captured_sys_inst)
            self.assertIn("NEVER TRANSLATE", captured_sys_inst)
            self.assertIn("English for English", captured_sys_inst)

            history = get_transcription_history()
            self.assertEqual(history[0]["judge_action"], "single_pass")
            self.assertEqual(history[0]["final_transcript"], "Good morning, this is an English voice recording.")

        asyncio.run(_run())

    def test_single_pass_arabic_no_translation(self):
        """Tests that when dual mode is off, Arabic audio is transcribed as verbatim Arabic."""
        async def _run():
            from app.features.transcription.judge import transcribe_audio_chunk
            from app.features.transcription.limits import GeminiRateLimiter
            from app.features.transcription.history import get_transcription_history
            from app.database import set_setting
            set_setting("transcribe_dual_mode", "off")

            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            mock_uploaded.name = "files/test_audio"
            mock_client.aio.files.upload = AsyncMock(return_value=mock_uploaded)
            mock_client.aio.files.delete = AsyncMock(return_value=None)

            async def _mock_gen(model, contents, **kwargs):
                resp = MagicMock()
                resp.text = "السلام عليكم ورحمة الله، كيف الحال يا طيب؟"
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)

            res = await transcribe_audio_chunk(mock_client, "/tmp/fake.mp3", "gemini-3.5-flash-lite", limiter)
            self.assertEqual(res, "السلام عليكم ورحمة الله، كيف الحال يا طيب؟")

            history = get_transcription_history()
            self.assertEqual(history[0]["judge_action"], "single_pass")

        asyncio.run(_run())

    def test_high_agreement_rejects_hallucinations_and_no_at_cfg(self):
        """Tests that _select_best_high_agreement_transcript rejects known hallucinations like 'شاهر' or 'صاهر' in favor of 'ساهر'."""
        from app.features.transcription.judge import _select_best_high_agreement_transcript
        from app.features.transcription.listeners import _run_pass_b
        from app.features.transcription.limits import GeminiRateLimiter

        pass_a = "ساهر المثبت هناك تحته في ساهر ثاني عنكبوت."
        pass_b_hallucinated = "شاهر المسبت هناك تحته في شهر ثاني عنكبوت."
        chosen = _select_best_high_agreement_transcript(pass_a, pass_b_hallucinated)
        self.assertEqual(chosen, pass_a)

        pass_b_sad = "صاهر المثبت هناك تحته في صاهر ثاني عنكبوت."
        chosen_sad = _select_best_high_agreement_transcript(pass_a, pass_b_sad)
        self.assertEqual(chosen_sad, pass_a)

        # Verify _run_pass_b never passes audio_transcription_config
        async def _test_pass_b():
            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            captured_config = None
            async def _mock_gen(model, contents, config=None, **kwargs):
                nonlocal captured_config
                captured_config = config
                resp = MagicMock()
                resp.text = "ساهر المثبت"
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)
            await _run_pass_b(mock_client, mock_uploaded, "gemini-3.5-flash-lite", limiter, ["ساهر"])
            self.assertIsNotNone(captured_config)
            self.assertIsNone(getattr(captured_config, "audio_transcription_config", None))

        asyncio.run(_test_pass_b())

    def test_triple_pass_max_accuracy_and_fallback_order(self):
        """Tests 3-pass ('triple') mode with audio-assisted Judge and verifies flash-lite is never in fallback chain."""
        async def _run():
            from app.features.transcription.judge import transcribe_audio_chunk
            from app.features.transcription.limits import GeminiRateLimiter
            from app.features.transcription.history import get_transcription_history
            from app.features.transcription.models import _build_model_candidates, _MODEL_COOLDOWN_UNTIL
            from app.database import set_setting

            _MODEL_COOLDOWN_UNTIL.clear()
            # Verify fallback order upgrades gemini-3.5-flash-lite and never includes it
            cands = _build_model_candidates("gemini-3.5-flash-lite")
            self.assertEqual(cands[0], "gemini-3-flash-preview")
            self.assertNotIn("gemini-3.5-flash-lite", cands)
            self.assertIn("gemini-3.8-flash", cands)
            self.assertIn("gemini-3.5-flash", cands)

            set_setting("transcribe_dual_mode", "triple")
            set_setting("transcribe_judge_model", "gemini-3-flash-preview")
            set_setting("transcribe_judge_audio_enabled", "1")
            set_setting("transcribe_judge_max_audio_sec", "90")

            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            mock_uploaded.name = "files/test_audio_triple"
            mock_client.aio.files.upload = AsyncMock(return_value=mock_uploaded)
            mock_client.aio.files.delete = AsyncMock(return_value=None)

            call_count = 0
            models_used = []
            async def _mock_gen(model, contents, **kwargs):
                nonlocal call_count
                call_count += 1
                models_used.append(model)
                resp = MagicMock()
                if call_count == 1:
                    resp.text = "المهم يخلصلا أنت وهو البرزنتيشن يقفل اليوم حق المشروع لا تنسونا."
                elif call_count == 2:
                    resp.text = "المهم يا عيال انتبهوا، البرزنتيشن يقفل اليوم حق المشروع لا تنسون."
                elif call_count == 3:
                    resp.text = "المهم يا عيال انتبهوا البرزنتيشن يقفل اليوم حق المشروع لا تنسون."
                else:
                    # Judge call (4th call) receives all 3 candidates + audio
                    prompt_str = " ".join(str(c) for c in contents)
                    self.assertIn("Candidate Transcript C", prompt_str)
                    resp.text = "المهم يا عيال انتبهوا، البرزنتيشن يقفل اليوم حق المشروع لا تنسون."
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)

            res = await transcribe_audio_chunk(
                mock_client,
                "/tmp/fake_triple.mp3",
                "gemini-3-flash-preview",
                limiter,
                duration=5.8,
            )
            self.assertEqual(res, "المهم يا عيال انتبهوا، البرزنتيشن يقفل اليوم حق المشروع لا تنسون.")
            self.assertEqual(call_count, 4)
            self.assertTrue(all(m == "gemini-3-flash-preview" for m in models_used))

            history = get_transcription_history()
            self.assertEqual(history[0]["mode"], "triple")
            self.assertEqual(history[0]["judge_action"], "judged_triple_with_audio")
            self.assertIsNotNone(history[0]["pass_c"])

        asyncio.run(_run())

    def test_pass_retries_on_bracketed_sound_tag(self):
        """Tests that _run_pass_a retries immediately if model outputs a bracketed tag like '[صوت صفير]'."""
        async def _run():
            from app.features.transcription.listeners import _run_pass_a
            from app.features.transcription.limits import GeminiRateLimiter

            mock_client = MagicMock()
            mock_uploaded = MagicMock()
            call_count = 0

            async def _mock_gen(model, contents, **kwargs):
                nonlocal call_count
                call_count += 1
                resp = MagicMock()
                if call_count == 1:
                    resp.text = "[صوت صفير]"
                else:
                    resp.text = "صوت صفير البلبل هيج قلبي الثمل"
                return resp

            mock_client.aio.models.generate_content = AsyncMock(side_effect=_mock_gen)
            limiter = GeminiRateLimiter(default_rpm=15)
            out = await _run_pass_a(mock_client, mock_uploaded, "gemini-3-flash-preview", limiter)
            self.assertEqual(out, "صوت صفير البلبل هيج قلبي الثمل")
            self.assertEqual(call_count, 2)

        asyncio.run(_run())

    def test_unclear_audio_sends_best_effort_plus_warning_and_never_fails(self):
        """When audio is unclear (empty/suspicious final output or mid-pipeline error), send best-effort + warning."""
        from app.features.transcription.handler import handle_transcribe_command
        from app.features.transcription.listeners import record_best_effort_candidate
        import app.whatsapp as waha

        async def _run_case(mode: str):
            sent_texts = []

            async def mock_send_text(chat_id, text, session_name="default", reply_to=None, **kwargs):
                sent_texts.append(text)
                return {"status_code": 200}

            async def mock_chunk(client, audio_path, model, limiter, duration=0.0):
                if mode == "suspicious":
                    record_best_effort_candidate("احتمال قال موعدنا بكرة")
                    return ""
                elif mode == "exception_after_capture":
                    record_best_effort_candidate("نص غير واضح جزئياً")
                    raise RuntimeError("Judge pass failed unexpectedly")
                else:
                    return ""

            payload = {
                "id": f"m_{mode}",
                "chatId": "966500000000@c.us",
                "from": "966500000000@c.us",
                "body": "اكتبها",
                "replyTo": {
                    "id": f"aud_{mode}",
                    "hasMedia": True,
                    "type": "ptt",
                    "media": {"mimetype": "audio/ogg", "url": "http://localhost/audio.ogg"},
                },
            }

            with patch.object(waha, "send_text", side_effect=mock_send_text), \
                 patch.object(waha, "send_typing", new=AsyncMock()), \
                 patch.object(waha, "stop_typing", new=AsyncMock()), \
                 patch("app.features.transcription.handler.get_gemini_api_key", return_value="fake-key"), \
                 patch("app.features.transcription.gemini.get_gemini_api_key", return_value="fake-key"), \
                 patch("app.whatsapp.extract_inline_base64_media", return_value=None), \
                 patch("app.whatsapp.download_media", new=AsyncMock(return_value=b"OggS" + b"\x00" * 500)), \
                 patch("app.features.transcription.pipeline.preprocess_audio", return_value="/tmp/fake.ogg"), \
                 patch("app.features.transcription.pipeline.get_audio_duration_seconds", return_value=4.2), \
                 patch("app.features.transcription.pipeline.transcribe_audio_chunk", side_effect=mock_chunk):
                res = await handle_transcribe_command(payload, "966500000000@c.us", f"m_{mode}", session_name="default")
            self.assertTrue(res)
            return sent_texts

        s1 = asyncio.run(_run_case("suspicious"))
        self.assertEqual(len(s1), 2)
        self.assertIn("احتمال قال موعدنا بكرة", s1[0])
        self.assertIn("الصوت غير واضح", s1[1])

        s2 = asyncio.run(_run_case("exception_after_capture"))
        self.assertEqual(len(s2), 2)
        self.assertIn("نص غير واضح جزئياً", s2[0])
        self.assertIn("الصوت غير واضح", s2[1])

        s3 = asyncio.run(_run_case("totally_empty"))
        self.assertEqual(len(s3), 1)
        self.assertIn("الصوت غير واضح", s3[0])


if __name__ == "__main__":
    unittest.main()
