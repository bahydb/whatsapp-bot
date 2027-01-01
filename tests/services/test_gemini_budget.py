import asyncio
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.features.transcription.pipeline import FullAccuracyStrategy, LightStrategy, transcribe_media_file
from app.features.transcription import gemini, pipeline
from app.features.transcription.audio import QuotaExhaustedError
from app.features.transcription.keys import GeminiKeyPool
from app.features.transcription.limits import GeminiRateLimiter, ModelBusyError, using_key
from app.features.transcription.quota import (
    BULK_MAX_WAIT_SECONDS, LANE_BULK, LANE_INTERACTIVE, MemoryBudgetStore, current_lane, lane_allowance,
    parse_model_limit, seconds_until_slot,
)

RATE_ERROR = (
    "429 RESOURCE_EXHAUSTED. {'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier', "
    "'quotaValue': '2'}, {'retryDelay': '0s'}"
)

DAILY_ERROR = (
    "429 RESOURCE_EXHAUSTED. Quota exceeded, free_tier, model: m1 "
    "'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier', 'quotaValue': '20', 'retryDelay': '83161s'"
)


class TestRules(unittest.TestCase):
    def test_long_jobs_leave_five_requests_free(self):
        store = MemoryBudgetStore()
        granted = [store.reserve(15, LANE_BULK, "", 0)[0] == 0 for _ in range(12)]
        self.assertEqual(granted.count(True), 10)
        short = [store.reserve(15, LANE_INTERACTIVE, "", 0)[0] == 0 for _ in range(6)]
        self.assertEqual(short.count(True), 5)

    def test_long_jobs_never_starve(self):
        self.assertEqual(lane_allowance(15, LANE_BULK, BULK_MAX_WAIT_SECONDS), 15)
        self.assertEqual(lane_allowance(1, LANE_BULK, 0), 1)

    def test_wait_ends_when_enough_requests_expire(self):
        self.assertAlmostEqual(seconds_until_slot([100, 110, 120], 2, 130), 40.05, places=2)

    def test_reads_model_limit_only_from_per_minute_errors(self):
        self.assertEqual(parse_model_limit(RATE_ERROR), (2, 0.0))
        self.assertEqual(parse_model_limit("429 billing problem quotaValue: '20'"), (None, None))

    def test_used_up_daily_limit_rests_the_model_until_reset(self):
        error = "429 'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier', 'quotaValue': '20', 'retryDelay': '83161s'"
        self.assertEqual(parse_model_limit(error), (None, 83161.0))


class TestLimiter(unittest.TestCase):
    def test_learns_model_limit_and_moves_on(self):
        async def go():
            limiter = GeminiRateLimiter(15)
            fail = AsyncMock(side_effect=Exception(RATE_ERROR))
            with self.assertRaises(Exception):
                await limiter.execute_with_retry(fail, max_retries=0, gemini_model="m1")
            await limiter.acquire("m1")
            with self.assertRaises(ModelBusyError):
                await limiter.acquire("m1")
            await limiter.acquire("m2")
            self.assertTrue(limiter.model_busy("m1"))
            self.assertFalse(limiter.model_busy("m2"))
        asyncio.run(go())

    def test_used_up_daily_limit_fails_at_once_instead_of_waiting_for_hours(self):
        async def go():
            limiter = GeminiRateLimiter(15)
            with self.assertRaises(QuotaExhaustedError):
                await limiter.execute_with_retry(
                    AsyncMock(side_effect=Exception(DAILY_ERROR)), max_retries=0, gemini_model="m1")
            with self.assertRaises(QuotaExhaustedError):
                await asyncio.wait_for(limiter.acquire("m1", wait_for_model=True), 2)
        asyncio.run(go())

    def test_limit_of_one_key_does_not_block_another(self):
        async def go():
            limiter = GeminiRateLimiter(15)
            with using_key("key-one"):
                await limiter._learn_from_error("m1", DAILY_ERROR)
                self.assertTrue(limiter.model_busy("m1"))
            with using_key("key-two"):
                self.assertFalse(limiter.model_busy("m1"))
                await limiter.acquire("m1")
            self.assertNotIn("key-one", str(limiter._store._limits))
        asyncio.run(go())

    def test_uploads_are_not_counted(self):
        async def go():
            limiter = GeminiRateLimiter(1)
            for _ in range(3):
                await limiter.execute_with_retry(AsyncMock(return_value=1), counted=False)
            self.assertEqual(limiter.get_stats()["requests_this_minute"], 0)
        asyncio.run(go())

    def test_budget_is_shared_by_separate_processes(self):
        code = (
            "import sys;from app.features.transcription.quota import SqliteBudgetStore as S;"
            "s=S();print(sum(s.reserve(15,'interactive','m',0)[0]==0 for _ in range(10)))"
        )
        path = os.path.join(tempfile.mkdtemp(dir=os.environ["BOT_DATA_DIR"]), "budget.db")
        # Like the live bot: the database already exists. Creating it from several processes
        # at the same instant can fail with "database is locked".
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE ready (x)")
        conn.close()
        env = {**os.environ, "BOT_DB_PATH": path}
        workers = [subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, text=True) for _ in range(4)]
        granted = [int(w.communicate(timeout=50)[0].split()[-1]) for w in workers]
        self.assertEqual(sum(granted), 15)


class TestPipeline(unittest.TestCase):
    def run_pipeline(self, strategy, duration, transcribe, chunks=("a", "b", "c")):
        seconds = {"raw": duration}
        with patch("app.features.transcription.pipeline.get_audio_duration_seconds",
                   side_effect=lambda p: seconds.get(p, 100.0 if p in chunks else duration)), \
             patch("app.features.transcription.pipeline.preprocess_audio", return_value=True), \
             patch("app.features.transcription.pipeline.split_audio_into_chunks", return_value=list(chunks)), \
             patch("app.features.transcription.gemini.create_gemini_client", return_value=MagicMock()), \
             patch("app.features.transcription.handler.get_gemini_api_key", return_value="fake-key"), \
             patch.object(type(strategy), "transcribe", transcribe):
            return asyncio.run(transcribe_media_file("raw", tempfile.mkdtemp(dir=os.environ["BOT_DATA_DIR"]), strategy, 1800))

    def test_pieces_stay_in_order_in_the_bulk_lane(self):
        lanes = []

        async def transcribe(self, client, limiter, path, duration):
            lanes.append(current_lane())
            await asyncio.sleep({"a": 0.05, "b": 0.02, "c": 0}[path])
            return path.upper()
        result = self.run_pipeline(LightStrategy(), 600.0, transcribe)
        self.assertEqual(result.text, "A\n\nB\n\nC")
        self.assertEqual(set(lanes), {LANE_BULK})

    def test_one_failed_piece_is_reported_not_hidden(self):
        async def transcribe(self, client, limiter, path, duration):
            if path == "b":
                raise ValueError("boom")
            return path
        result = self.run_pipeline(LightStrategy(), 600.0, transcribe)
        self.assertEqual((result.text, result.failed_parts), ("a\n\nc", 1))

    def test_all_pieces_failing_is_an_error(self):
        async def transcribe(self, client, limiter, path, duration):
            raise ValueError("boom")
        with self.assertRaises(ValueError):
            self.run_pipeline(LightStrategy(), 600.0, transcribe)

    def test_full_strategy_keeps_its_settings(self):
        self.assertEqual((FullAccuracyStrategy().single_max_seconds, FullAccuracyStrategy().chunk_seconds), (60.0, 55.0))

    def test_only_long_recordings_are_heard_once(self):
        """Up to 10 minutes nothing changes. An hour the careful way would need about 260 requests."""
        full = FullAccuracyStrategy()
        self.assertIs(full.for_length(600.0), full)
        self.assertIsInstance(full.for_length(600.1), LightStrategy)
        light = LightStrategy()
        self.assertIs(light.for_length(3600.0), light)

        async def careful(self, client, limiter, path, duration):
            raise AssertionError("too many requests")

        async def once(self, client, limiter, path, duration):
            return path
        with patch.object(LightStrategy, "transcribe", once):
            self.assertEqual(self.run_pipeline(full, 1500.0, careful).text, "a\n\nb\n\nc")

    def test_only_bad_pieces_are_repeated(self):
        looks_wrong = LightStrategy._looks_wrong
        self.assertFalse(looks_wrong("نجتمع يوم الخميس الساعة الثامنة ونحول المبلغ قبل الثلاثاء", 6))
        self.assertTrue(looks_wrong("نعم " * 30, 100))
        self.assertTrue(looks_wrong("", 100))

    def test_light_pass_returns_empty_when_nobody_speaks(self):
        path = os.path.join(tempfile.mkdtemp(dir=os.environ["BOT_DATA_DIR"]), "a.mp3")
        open(path, "wb").write(b"x")
        with patch.object(pipeline, "generate_text", AsyncMock(return_value="NO_SPEECH")) as gen:
            self.assertEqual(asyncio.run(LightStrategy().transcribe(None, None, path, 30)), "")
        self.assertEqual(gen.call_count, 1)


class TestGenerateText(unittest.TestCase):
    def ask(self, *answers):
        """Asks with the given replies (exceptions are raised) and returns (text, models used)."""
        used = []
        replies = list(answers)

        async def generate(model, contents, config):
            used.append(model)
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return MagicMock(text=reply)

        client = MagicMock()
        client.aio.models.generate_content = generate
        with patch.object(gemini, "_build_model_candidates", return_value=["best", "backup"]), \
             patch.object(gemini, "_record_model_cooldown") as cooldown, \
             patch.object(gemini.asyncio, "sleep", AsyncMock()):
            text = asyncio.run(gemini.generate_text(client, GeminiRateLimiter(15), "best", "x", None))
        return text, used, cooldown.call_count

    def test_brief_overload_retries_the_best_model(self):
        self.assertEqual(self.ask(Exception("503 UNAVAILABLE"), "ok"), ("ok", ["best", "best"], 0))

    def test_moves_to_backup_then_goes_round_again(self):
        busy = [Exception("503 UNAVAILABLE")] * 3
        self.assertEqual(self.ask(*busy, "ok")[1], ["best", "best", "backup", "best"])

    def test_gives_up_with_the_last_error(self):
        with self.assertRaisesRegex(Exception, "503"):
            self.ask(*[Exception("503 UNAVAILABLE")] * 9)

    def test_switches_key_when_quota_is_used_up_and_backups_are_down(self):
        for error in (DAILY_ERROR, "429 Quota exceeded: free_tier"):  # for one model, or for the whole key
            with self.subTest(error):
                self._switches_key_after(error)

    def _switches_key_after(self, error):
        pool = GeminiKeyPool()
        pool.sync_from_settings("first-test-key-1,second-test-key-2")
        keys = []

        def client_for(key):
            async def generate(model, contents, config):
                keys.append(key)
                if key.startswith("second"):
                    return MagicMock(text="ok")
                raise Exception(error if model == "best" else "503 UNAVAILABLE")
            client = MagicMock()
            client.aio.models.generate_content = generate
            return client

        async def run(client, limiter):
            return await gemini.generate_text(client, limiter, "best", "x", None)

        with patch.object(gemini, "_build_model_candidates", return_value=["best", "backup"]), \
             patch.object(gemini, "_record_model_cooldown"), \
             patch.object(gemini, "get_key_pool", return_value=pool), \
             patch.object(gemini, "get_rate_limiter", return_value=GeminiRateLimiter(15)), \
             patch("app.features.transcription.gemini.create_gemini_client", side_effect=client_for), \
             patch.object(gemini.asyncio, "sleep", AsyncMock()):
            self.assertEqual(asyncio.run(gemini.with_key_failover(run)), "ok")
        self.assertEqual(keys[-1], "second-test-key-2")
