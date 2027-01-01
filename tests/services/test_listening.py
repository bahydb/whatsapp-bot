"""When some of the three listening passes fail."""

import asyncio

import pytest

from app.features.transcription import judge, listeners
from app.features.transcription.audio import QuotaExhaustedError

USED_UP, BUSY = QuotaExhaustedError("used up"), RuntimeError("503")


def listen(monkeypatch, *results):
    """Each pass gives this text or this error. Returns the final text."""
    def one_pass(result):
        async def run(*_):
            if isinstance(result, Exception):
                raise result
            return result
        return run

    async def ask_judge(*_, **__):
        return "what the judge heard"

    for name, result in zip("abc", results):
        monkeypatch.setattr(judge, f"_run_pass_{name}", one_pass(result))
    monkeypatch.setattr(judge, "_run_judge", ask_judge)
    return asyncio.run(judge._run_triple_mode(None, None, "model", None, [], "judge", True, 0.9))[5]


def test_two_failed_passes_do_not_agree_with_each_other(monkeypatch):
    assert listen(monkeypatch, "كلام غير صحيح تماما", BUSY, BUSY) == "what the judge heard"
    assert listen(monkeypatch, "كلام صحيح تماما", BUSY, "كلام صحيح تماما") == "كلام صحيح تماما"


def test_a_used_up_quota_is_not_taken_for_silence(monkeypatch):
    with pytest.raises(QuotaExhaustedError):
        listen(monkeypatch, "", BUSY, USED_UP)
    with pytest.raises(RuntimeError):
        listen(monkeypatch, BUSY, BUSY, BUSY)
    assert listen(monkeypatch, "", "", BUSY) == ""  # nobody heard anything


def test_a_used_up_quota_counts_more_than_a_model_that_is_gone(monkeypatch):
    answers = {"good": USED_UP, "gone": RuntimeError("404 not found")}

    class Limiter:
        async def execute_with_retry(self, *_, gemini_model, **__):
            raise answers[gemini_model]

    monkeypatch.setattr(listeners, "_build_model_candidates", lambda _: list(answers))
    monkeypatch.setattr(listeners, "_record_model_cooldown", lambda *_: None)
    with pytest.raises(QuotaExhaustedError):
        asyncio.run(listeners._run_pass(
            None, "good", Limiter(), name="A", short_name="A", system_instruction="", contents=[], retry_contents=[],
        ))
