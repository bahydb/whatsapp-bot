import asyncio
import contextlib
import io
import json
import unittest
from unittest.mock import AsyncMock, patch

from PIL import Image

import app.features.summaries.handler as summarizer
from app.bot_texts import BOT_MESSAGES_REGISTRY
from app.database import db_session, delete_setting, set_setting
from app.features.summaries import usage, writer
from app.features.summaries.content import Content, frame_times, load_image
from app.features.summaries.source import describe, download_media_file, find_target
from app.features.summaries.writer import AlreadyShortError, build_contents, format_summary, parse_summary, word_limit
from app.features.transcription import shared_cache
from app.features.transcription.audio import QuotaExhaustedError

LONG_TEXT = "اجتماع الفريق يوم الخميس الساعة الثامنة مساء في المكتب الرئيسي " * 4
CHAT = "123@g.us"


def quoted(kind="chat", body=LONG_TEXT, mid="false_123@g.us_ABC_5@c.us", **extra):
    return {
        "id": "false_123@g.us_CMD_9@c.us",
        "body": "-لخصها",
        "_data": {"quotedMsg": {"id": {"_serialized": mid}, "type": kind, "body": body, **extra}},
    }


class SummarizerCase(unittest.TestCase):
    def setUp(self):
        with db_session() as conn:
            for table in ("ai_cache", "summary_usage"):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
        for key in ("summary_admin_only", "summary_user_limit", "summary_max_media_seconds", "cmd_enabled_summarize"):
            delete_setting(key)

    def run_command(self, payload, times=1, summary="📝 ok", side_effect=None, **kwargs):
        """Runs the handler and returns (texts sent, the mocked summary writer)."""
        make = AsyncMock(return_value=summary, side_effect=side_effect)
        with patch.object(summarizer.whatsapp, "send_text", new_callable=AsyncMock) as send, \
             patch.object(summarizer.whatsapp, "send_typing", new_callable=AsyncMock), \
             patch.object(summarizer.whatsapp, "stop_typing", new_callable=AsyncMock), \
             patch.object(summarizer, "get_gemini_api_key", return_value="fake-key"), \
             patch.object(summarizer, "write_summary", make):
            async def go():
                for _ in range(times):
                    await summarizer.handle_summarize_command(
                        payload, CHAT, payload["id"], sender_id=kwargs.pop("sender_id", "966500000001"),
                        command_text=payload["body"], **kwargs
                    )
            asyncio.run(go())
        return [c.kwargs["text"] for c in send.call_args_list], make


class TestTrigger(SummarizerCase):
    def test_trigger_rules(self):
        self.assertTrue(summarizer.is_summarize_trigger("-لخصها", is_group=True))
        self.assertTrue(summarizer.is_summarize_trigger("-Summarize", is_group=True))
        self.assertTrue(summarizer.is_summarize_trigger("لخصها", is_group=False))
        self.assertFalse(summarizer.is_summarize_trigger("لخصها", is_group=True))
        self.assertFalse(summarizer.is_summarize_trigger("-لخصها لو سمحت", is_group=True))
        self.assertFalse(summarizer.is_summarize_trigger("-اكتبها", is_group=True))

    def test_disabled_command(self):
        set_setting("cmd_enabled_summarize", "0")
        self.assertFalse(summarizer.is_summarize_trigger("-لخصها", is_group=True))


class TestHandler(SummarizerCase):
    def test_repeat_uses_saved_summary(self):
        sent, make = self.run_command(quoted(), times=2)
        self.assertEqual(sent, ["📝 ok", "📝 ok"])
        self.assertEqual(make.call_count, 1)

    def test_same_message_seen_with_other_direction_prefix(self):
        self.run_command(quoted())
        _, make = self.run_command(quoted(mid="true_123@g.us_ABC_5@c.us"))
        make.assert_not_called()

    def test_languages_are_cached_separately(self):
        self.run_command(quoted())
        _, make = self.run_command({**quoted(), "body": "-summarize"}, sender_id="966500000002")
        self.assertEqual(make.call_args.args[1], "en")

    def test_short_text_needs_no_gemini_and_no_quota(self):
        sent, make = self.run_command(quoted(body="تمام نشوفك الساعة 8"))
        make.assert_not_called()
        self.assertIn("قصيرة", sent[0])
        self.assertEqual(usage.take("966500000001", 1, 10)[1], 0.0)

    def test_without_reply_and_unsupported(self):
        sent, _ = self.run_command({"id": "x", "body": "-summarize"})
        self.assertEqual(sent, [BOT_MESSAGES_REGISTRY["err_summary_no_target"].default_text_en])
        for kind in ("sticker", "document", "poll_creation"):
            sent, make = self.run_command(quoted(kind=kind, body=""))
            self.assertIn("لا يمكن تلخيص هذا النوع", sent[0])
            make.assert_not_called()

    def test_default_limit_is_one_every_ten_minutes(self):
        self.run_command(quoted())
        sent, make = self.run_command(quoted(mid="false_123@g.us_DEF_5@c.us"))
        self.assertIn("(1 كل 10 دقيقة)", sent[0])
        make.assert_not_called()

    def test_a_long_summary_from_before_the_word_limit_is_not_sent_again(self):
        shared_cache.put("summary_ar", quoted()["_data"]["quotedMsg"]["id"]["_serialized"], "📝 *الملخص*\n" + LONG_TEXT)
        self.assertEqual(self.run_command(quoted())[0], ["📝 ok"])

    def test_a_message_that_cannot_get_shorter_is_called_too_short(self):
        sent, _ = self.run_command(quoted(), side_effect=AlreadyShortError())
        self.assertEqual(sent, [BOT_MESSAGES_REGISTRY["err_summary_too_short"].default_text])
        self.assertIsNotNone(usage.take("966500000001", 1, 10)[0])  # it does not count towards the personal limit

    def test_personal_limit_and_admin_exemption(self):
        set_setting("summary_user_limit", "1")
        self.run_command(quoted())
        other = quoted(mid="false_123@g.us_DEF_5@c.us")
        sent, make = self.run_command(other)
        self.assertIn("وصلت إلى حد التلخيص (1 كل 10", sent[0])
        make.assert_not_called()
        sent, _ = self.run_command(other, is_admin=True)
        self.assertEqual(sent, ["📝 ok"])

    def test_failure_is_reported_refunded_and_can_be_retried(self):
        set_setting("summary_user_limit", "1")
        sent, _ = self.run_command(quoted(), side_effect=QuotaExhaustedError("secret detail"))
        self.assertEqual(sent, [BOT_MESSAGES_REGISTRY["err_summary_failed"].default_text])
        sent, _ = self.run_command(quoted())
        self.assertEqual(sent, ["📝 ok"])

    def test_admin_only(self):
        set_setting("summary_admin_only", "1")
        self.assertEqual(self.run_command(quoted())[0], [])
        self.assertEqual(self.run_command(quoted(), is_admin=True)[0], ["📝 ok"])

    def test_too_long_is_rejected_before_download(self):
        with patch.object(summarizer, "fetch_message", new_callable=AsyncMock) as fetch:
            sent, _ = self.run_command(quoted(kind="ptt", body="", duration="1900"))
        self.assertIn("الحد الأقصى للتلخيص هو 30 دقيقة", sent[0])
        fetch.assert_not_called()


class TestTurns(SummarizerCase):
    """Several people asking in overlapping moments."""

    def ask_together(self, requests):
        """requests: (chat, message id, sender). Returns the ordered log of what happened."""
        log = []
        running = {}
        joined = []
        real_join = summarizer.turns.join

        def join(chat):
            place = real_join(chat)
            joined.append(place)
            return place

        async def write(content, lang):
            chat = content.text.split()[0]
            running[chat] = running.get(chat, 0) + 1
            log.append(("start", chat, running[chat], sum(running.values())))
            await asyncio.sleep(0.5)
            running[chat] -= 1
            if "FAIL" in content.text:
                raise RuntimeError("boom")
            return f"summary of {content.text.split()[1]}"

        async def send(**kwargs):
            log.append(("sent", kwargs["chat_id"], kwargs["text"], kwargs["reply_to"]))

        async def go():
            jobs = []
            for i, (chat, mid, sender) in enumerate(requests):
                payload = quoted(body=f"{chat} {mid} " + LONG_TEXT, mid=f"false_{chat}_{mid}_5@c.us")
                jobs.append(asyncio.create_task(summarizer.handle_summarize_command(
                    payload, chat, f"cmd{i}", sender_id=sender, command_text="-لخصها")))
                # The next person asks only once this one is in line, so the order is certain.
                while len(joined) <= i:
                    await asyncio.sleep(0.005)
            await asyncio.gather(*jobs)

        with patch.object(summarizer.whatsapp, "send_text", side_effect=send), \
             patch.object(summarizer.whatsapp, "send_typing", new_callable=AsyncMock), \
             patch.object(summarizer.whatsapp, "stop_typing", new_callable=AsyncMock), \
             patch.object(summarizer, "get_gemini_api_key", return_value="fake-key"), \
             patch.object(summarizer.turns, "POLL_SECONDS", 0.02), \
             patch.object(summarizer.turns, "join", side_effect=join), \
             patch.object(summarizer, "write_summary", side_effect=write):
            asyncio.run(go())
        return log

    def setUp(self):
        super().setUp()
        with db_session() as conn:
            conn.execute("DROP TABLE IF EXISTS summary_queue")

    def test_same_group_waits_in_order_and_is_told(self):
        log = self.ask_together([("1@g.us", m, m) for m in ("AA", "BB", "CC")])
        self.assertEqual([e[2] for e in log if e[0] == "start"], [1, 1, 1])
        sent = [(text, reply) for kind, _, text, reply in log if kind == "sent"]
        waiting = {reply: text for text, reply in sent[:2]}  # these two can be sent in any order
        self.assertIn("سأبدأ بطلبك", waiting["cmd1"])
        self.assertIn("قبلك: 1", waiting["cmd1"])
        self.assertIn("قبلك: 2", waiting["cmd2"])
        self.assertEqual([t for t, _ in sent[2:]], ["summary of AA", "summary of BB", "summary of CC"])

    def test_other_groups_do_not_wait(self):
        log = self.ask_together([("1@g.us", "AA", "a"), ("2@g.us", "BB", "b")])
        self.assertEqual(max(e[3] for e in log if e[0] == "start"), 2)
        self.assertFalse([e for e in log if e[0] == "sent" and "سأبدأ" in e[2]])

    def test_next_one_starts_after_a_failure(self):
        log = self.ask_together([("1@g.us", "FAIL", "a"), ("1@g.us", "BB", "b")])
        self.assertIn("summary of BB", [e[2] for e in log if e[0] == "sent"])

    def test_same_message_is_summarized_once_and_second_person_keeps_their_turn(self):
        log = self.ask_together([("1@g.us", "AA", "a"), ("1@g.us", "AA", "b")])
        self.assertEqual(len([e for e in log if e[0] == "start"]), 1)
        self.assertEqual([e[2] for e in log if e[0] == "sent"].count("summary of AA"), 2)
        self.assertIsNotNone(usage.take("b", 1, 10)[0])

    def test_late_refresh_does_not_put_a_finished_request_back(self):
        finished = summarizer.turns.join("1@g.us")
        summarizer.turns.leave(finished)
        summarizer.turns.refresh(finished)
        self.assertEqual(summarizer.turns.ahead(summarizer.turns.join("1@g.us"), "1@g.us"), 0)

    def test_crashed_request_does_not_block_the_group(self):
        crashed = summarizer.turns.join("1@g.us")
        mine = summarizer.turns.join("1@g.us")
        self.assertEqual(summarizer.turns.ahead(mine, "1@g.us"), 1)
        with db_session() as conn:
            conn.execute("UPDATE summary_queue SET seen = seen - 60 WHERE id = ?", (crashed,))
        self.assertEqual(summarizer.turns.ahead(mine, "1@g.us"), 0)


class TestSource(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(describe({"_data": {"type": "document", "mimetype": "video/mp4"}}, "m").kind, "video")
        self.assertEqual(describe({"_data": {"type": "document", "mimetype": "application/pdf"}}, "m").kind, "unsupported")
        self.assertEqual(describe({"_data": {"type": "sticker", "mimetype": "image/webp"}}, "m").kind, "unsupported")
        self.assertEqual(describe({"_data": {"type": "ptt"}}, "m").kind, "audio")
        self.assertEqual(describe({"_data": {"type": "document", "mimetype": "application/ogg"}}, "m").kind, "audio")

    def test_thumbnail_is_not_text(self):
        target = find_target(quoted(kind="image", body="/9j/" + "A" * 500, caption="فاتورة", mimetype="image/jpeg"))
        self.assertEqual((target.kind, target.text), ("image", "فاتورة"))

    def test_own_media_caption_is_the_command(self):
        target = find_target({"id": "m1", "hasMedia": True, "type": "image", "caption": "-لخصها"})
        self.assertEqual((target.message_id, target.kind, target.text), ("m1", "image", ""))

    def test_download_only_contacts_waha(self):
        seen = []

        class Client:
            @contextlib.asynccontextmanager
            async def stream(self, method, url, **kwargs):
                seen.append(url)
                raise RuntimeError("stop")
                yield

        with patch("app.features.summaries.source.whatsapp.get_http_client", return_value=Client()):
            with self.assertRaises(RuntimeError):
                asyncio.run(download_media_file({"media": {"url": "http://169.254.169.254/latest?x=1"}}, "unused"))
        from app.core.config import WAHA_URL
        self.assertEqual(seen, [f"{WAHA_URL}/latest?x=1"])


class TestContentAndWriter(unittest.TestCase):
    def test_frame_times(self):
        self.assertEqual(len(frame_times(5)), 4)
        self.assertEqual(len(frame_times(1800)), 10)
        self.assertTrue(all(0 < t < 5 for t in frame_times(5)))

    def test_transparent_image_becomes_small_jpeg(self):
        import os, tempfile
        path = os.path.join(tempfile.mkdtemp(dir=os.environ["BOT_DATA_DIR"]), "a.png")
        Image.new("RGBA", (4000, 1000), (0, 0, 0, 0)).save(path)
        image = Image.open(io.BytesIO(load_image(path)))
        self.assertEqual((image.format, image.size), ("JPEG", (2048, 512)))
        self.assertGreater(image.getpixel((5, 5))[0], 250)

    def test_parse_and_format(self):
        raw = json.dumps({"understandable": True, "main": "**الموعد** الخميس", "points": ["• 250 ريال", "", "-5 درجات"]})
        main, points, ok = parse_summary(f"```json\n{raw}\n```")
        self.assertEqual((main, points, ok), ("الموعد الخميس", ["250 ريال", "-5 درجات"], True))
        self.assertEqual(format_summary(main, points, "ar", False), "📝 الموعد الخميس\n• 250 ريال\n• -5 درجات")
        self.assertEqual(format_summary("x", [], "en", True), "📝 x\n⚠️ Part of the recording could not be read.")
        with self.assertRaises(ValueError):
            parse_summary("Here is your summary")

    def test_silent_video_is_labelled(self):
        parts = build_contents(Content("video", images=[b"x"]))
        self.assertIn("Nobody speaks in this video.", parts)

    def test_every_error_message_has_both_languages(self):
        found = [d for k, d in BOT_MESSAGES_REGISTRY.items() if k.startswith("err_summary_")]
        self.assertEqual(len(found), 10)
        self.assertTrue(all(d.default_text and d.default_text_en for d in found))


class TestLength(unittest.TestCase):
    """A summary is much shorter than its message, whatever Gemini answers."""

    def write(self, content, *answers, lang="en"):
        """Gemini gives these answers (main, points) one after the other. Returns the summary and what Gemini was asked."""
        replies = [a if isinstance(a, Exception) else json.dumps({"understandable": True, "main": a[0], "points": a[1]})
                   for a in answers]
        with patch.object(writer, "generate_text", AsyncMock(side_effect=replies)) as ask, \
             patch.object(writer, "with_key_failover", lambda run: run(None, None)):
            return asyncio.run(writer.write_summary(content, lang)), ask.call_args_list

    def test_word_limit(self):
        def limit(words, kind="text", **more):
            return word_limit(Content(kind, text="word " * words, **more))

        self.assertEqual([limit(n) for n in (15, 20, 25, 75, 100, 150, 250, 5000)], [9, 12, 15, 15, 20, 30, 50, 50])
        self.assertTrue(all(limit(n) + 5 < n for n in range(15, 400)))
        self.assertEqual(word_limit(Content("audio", transcript="word " * 100)), 20)
        self.assertEqual(word_limit(Content("image", images=[b"x"])), 20)
        self.assertEqual(word_limit(Content("text", text="会" * 180)), 15)  # no spaces between the words
        self.assertEqual(word_limit(Content("audio", transcript="see you at eight")), 8)

    def test_gemini_is_told_the_limit(self):
        summary, asked = self.write(Content("text", text="word " * 100), ("Short and good.", []))
        self.assertEqual((summary, len(asked)), ("📝 Short and good.", 1))
        rules = asked[0].args[4].system_instruction
        self.assertIn("at most 20 words", rules)
        self.assertIn("points: leave this empty.", rules)  # a list is only for long messages
        rules = self.write(Content("text", text="word " * 250), ("Good.", []))[1][0].args[4].system_instruction
        self.assertIn("at most 50 words", rules)
        self.assertIn("2 to 4 of them", rules)

    def test_the_examples_keep_to_the_limit_themselves(self):
        for example in writer.EXAMPLES.values():
            message, answer = example.removeprefix("Message: ").split("\nmain: ")
            self.assertFalse(writer._too_long(answer, [], Content("text", text=message)))

    def test_an_answer_that_is_too_long_is_summarized_once_more(self):
        long_answer = ("one two three " * 10).strip()
        summary, asked = self.write(Content("text", text="word " * 100), (long_answer, ["a point"]), ("one two three", []))
        self.assertEqual((summary, len(asked)), ("📝 one two three", 2))
        self.assertIn(f"<MESSAGE>\n{long_answer}\na point\n</MESSAGE>", asked[1].args[3])

    def test_points_that_do_not_fit_are_left_out(self):
        points = ["four words are here"] * 4
        summary, asked = self.write(Content("audio", transcript="word " * 100), ("main " * 14, points), ("main " * 15, points))
        self.assertEqual((summary, len(asked)), ("📝 " + ("main " * 14).strip() + "\n• four words are here" * 2, 2))

    def test_a_shorter_whole_is_taken_even_when_its_first_sentence_is_longer(self):
        first, second = ("main", ["six words are in this point"] * 4), ("a longer main sentence with every fact", [])
        self.assertEqual(self.write(Content("text", text="word " * 80), first, second)[0], "📝 a longer main sentence with every fact")

    def test_a_summary_is_not_lost_when_making_it_shorter_fails(self):
        points = ["four words are here"] * 4
        summary, asked = self.write(Content("audio", transcript="word " * 100), ("main " * 14, points), QuotaExhaustedError("used up"))
        self.assertEqual((summary, len(asked)), ("📝 " + ("main " * 14).strip() + "\n• four words are here" * 2, 2))

    def test_the_second_step_also_moves_to_the_next_key(self):
        used, replies = [], [json.dumps({"understandable": True, "main": m, "points": []}) for m in ("main " * 40, "short")]

        async def failover(run):  # like with_key_failover: a used-up key is left, and the same step runs with the next one
            for key in ("key 1", "key 2"):
                with contextlib.suppress(QuotaExhaustedError):
                    return await run(key, None)

        async def generate(client, *rest):
            used.append(client)
            if used == ["key 1", "key 1"]:
                raise QuotaExhaustedError("used up")
            return replies.pop(0)

        with patch.object(writer, "generate_text", generate), patch.object(writer, "with_key_failover", failover):
            summary = asyncio.run(writer.write_summary(Content("text", text="word " * 100), "en"))
        self.assertEqual((summary, used), ("📝 short", ["key 1", "key 1", "key 2"]))

    def test_points_count_too_when_the_message_is_short(self):
        text = "a b c d e f g h i j k l m n o p q r s t"  # 39 letters
        answer = ("extraordinary", ["unbelievable", "internationally"])
        self.assertEqual(self.write(Content("text", text=text), answer, answer)[0], "📝 extraordinary\n• unbelievable")

    def test_never_longer_than_the_text(self):
        text = "a b c d e f g h i j k l m n o p"
        with self.assertRaises(AlreadyShortError):
            self.write(Content("text", text=text), ("something much longer " * 3, []), ("still quite a bit longer " * 3, []))
        spoken = Content("audio", transcript="see you at eight")  # nobody can read a voice message, so it still gets an answer
        self.assertEqual(self.write(spoken, ("They meet at eight.", []))[0], "📝 They meet at eight.")


class TestUsage(SummarizerCase):
    def test_window_and_refund(self):
        first, _ = usage.take("u", 2, 10)
        usage.take("u", 2, 10)
        ticket, wait = usage.take("u", 2, 10)
        self.assertIsNone(ticket)
        self.assertTrue(590 < wait <= 600)
        usage.refund(first)
        self.assertIsNotNone(usage.take("u", 2, 10)[0])
