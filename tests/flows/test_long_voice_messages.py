"""Whole-message tests for the longest voice message that -اكتبها / -transcribe accepts, and for missing parts."""

import pytest

from app.features.transcription import handler
from app.features.transcription.pipeline import MediaTooLongError, Transcript
from tests.flows.test_voice_and_summary import quoted_media_reply, texts


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setattr(handler, "get_gemini_api_key", lambda: "fake-key")


@pytest.mark.parametrize("limit, length, command, answer", [
    (300, 725, "-اكتبها", "⚠️ المقطع الصوتي طويل جداً (12 دقيقة و5 ثوانٍ).\nالحد الأقصى المسموح به حالياً هو 5 دقائق."),
    (1200, 1260, "-اكتبها", "⚠️ المقطع الصوتي طويل جداً (21 دقيقة).\nالحد الأقصى المسموح به حالياً هو 20 دقيقة."),
    (3600, 4000, "-transcribe", "⚠️ Audio clip is too long (66 min 40 s).\nCurrent maximum allowed duration is 60 min."),
])
def test_the_limit_from_the_dashboard(bot, monkeypatch, limit, length, command, answer):
    bot.set(transcribe_max_audio_seconds=str(limit))

    async def too_long(path, folder, strategy, most):
        assert most == limit
        raise MediaTooLongError(length, most)

    monkeypatch.setattr(handler, "transcribe_media_file", too_long)
    assert texts(quoted_media_reply(bot, command)) == answer


def test_a_missing_part_is_told_and_not_remembered(bot, monkeypatch):
    results = [Transcript("one three", 1500, failed_parts=1), Transcript("one two three", 1500)]
    remembered = []

    async def transcribe(*_):
        return results.pop(0)

    monkeypatch.setattr(handler, "transcribe_media_file", transcribe)
    monkeypatch.setattr(handler, "get_cached_transcript", lambda _: None)
    monkeypatch.setattr(handler, "set_cached_transcript", lambda _, text: remembered.append(text))
    first = texts(quoted_media_reply(bot, "-transcribe"))
    assert "one three" in first and "the text is not complete" in first
    assert remembered == []
    second = texts(quoted_media_reply(bot, "-transcribe"))
    assert "one two three" in second and "not complete" not in second
    assert remembered == ["one two three"]
