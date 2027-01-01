"""Creating Gemini clients, single-pass text calls with retries and key failover, and key checks."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Optional, Tuple

from app.core.lazy import LazyModule
from app.database import get_setting
from app.features.transcription.audio import (
    QuotaExhaustedError,
    RateLimitExceededError,
    TranscriptionError,
)
from app.features.transcription.dialect import extract_transcript_from_response
from app.features.transcription.keys import get_gemini_api_key, get_key_pool
from app.features.transcription.limits import get_rate_limiter, using_key
from app.features.transcription.models import _build_model_candidates, _record_model_cooldown

if TYPE_CHECKING:
    from google import genai

logger = logging.getLogger("transcription.gemini")
genai = LazyModule("google.genai")
genai_types = LazyModule("google.genai.types")

DEFAULT_MODEL = "gemini-3-flash-preview"
# Free keys allow only 20 requests a day on DEFAULT_MODEL. Summaries start with the lighter
# model instead, so they do not use up what '-اكتبها' needs.
SUMMARY_MODEL = "gemini-3.1-flash-lite-preview"
# Seconds to wait before each round of attempts. Google's overloads often pass within half a minute.
RETRY_PAUSES = (0.0, 4.0, 20.0)


def summary_model() -> str:
    return get_setting("summary_model", SUMMARY_MODEL) or SUMMARY_MODEL


def fast_config(timeout_seconds: float = 25.0, **kwargs):
    """Settings for single-pass calls: no long reasoning, and moving on from a stuck reply."""
    return genai_types.GenerateContentConfig(
        temperature=0.0,
        thinking_config=genai_types.ThinkingConfig(thinking_level="low"),
        http_options=genai_types.HttpOptions(timeout=int(timeout_seconds * 1000)),
        **kwargs,
    )


def create_gemini_client(api_key: Optional[str] = None) -> genai.Client:
    """Creates a new Gemini client with fast-fail HTTP retries so fallback models never stall."""
    key = api_key or get_gemini_api_key()
    if not key:
        raise TranscriptionError("Gemini API key is not configured. Please add your key on the dashboard (Features > Voice to text).")
    try:
        http_opts = genai_types.HttpOptions(
            api_version="v1beta",
            timeout=35000,
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        )
        return genai.Client(api_key=key, http_options=http_opts)
    except Exception:
        return genai.Client(api_key=key)


async def generate_text(client, limiter, model: str, contents: Any, config) -> str:
    """
    One Gemini answer from the first model that can give it. If every model is busy or
    overloaded, pauses and goes through them again instead of failing at once.
    """
    last_error: Optional[Exception] = None
    quota_error: Optional[QuotaExhaustedError] = None
    for round_no, pause in enumerate(RETRY_PAUSES):
        await asyncio.sleep(pause)
        candidates = _build_model_candidates(model)
        # A brief overload of the best model is worth one quick retry before using a weaker one.
        for index, candidate in enumerate([candidates[0], *candidates]):
            quick_try = index == 0

            async def _call(m: str = candidate):
                return await client.aio.models.generate_content(model=m, contents=contents, config=config)

            try:
                resp = await limiter.execute_with_retry(
                    _call, max_retries=0, gemini_model=candidate, wait_for_model=round_no > 0
                )
                text = extract_transcript_from_response(resp)
                if text:
                    return text
                last_error = TranscriptionError(f"{candidate} returned an empty answer")
            except Exception as e:
                logger.warning("%s failed (%s); trying again.", candidate, str(e)[:200])
                last_error = e
                if isinstance(e, QuotaExhaustedError):
                    quota_error = e
                if quick_try and "503" in str(e):
                    await asyncio.sleep(1.5)
                else:
                    _record_model_cooldown(candidate, e)
    # A used-up quota decides, even if a later model failed differently: another key may still work.
    raise quota_error or last_error or TranscriptionError("No Gemini model is available")


async def with_key_failover(run: Callable[[Any, Any], Awaitable[Any]]) -> Any:
    """Calls run(client, limiter), moving to the next API key when one is out of quota."""
    pool = get_key_pool()
    fallback_key = get_gemini_api_key()
    attempts = max(1, len(pool.keys))
    for attempt in range(1, attempts + 1):
        key = pool.get_active_key() or fallback_key
        client = create_gemini_client(key)
        try:
            with using_key(key):
                return await run(client, get_rate_limiter())
        except (QuotaExhaustedError, RateLimitExceededError) as e:
            pool.mark_key_exhausted(key, duration_seconds=3600.0, reason=str(e))
            if attempt == attempts:
                logger.error("All Gemini API keys in pool exhausted.")
                raise
            logger.warning("Gemini key out of quota; switching to key %s/%s.", attempt + 1, attempts)


async def test_gemini_connection(
    api_key: Optional[str] = None,
    test_model_id: Optional[str] = None,
) -> Tuple[bool, str]:
    """Makes a tiny test call to Gemini to verify the API key and model."""
    key = (api_key or "").strip() or get_gemini_api_key()
    if not key:
        return False, "لم يتم العثور على مفتاح API. يرجى إدخال المفتاح أولاً."

    configured_model = get_setting("gemini_merge_model", DEFAULT_MODEL) or DEFAULT_MODEL
    model = test_model_id or configured_model
    limiter = get_rate_limiter()

    try:
        client = create_gemini_client(key)

        async def _ping():
            return await client.aio.models.generate_content(
                model=model,
                contents="ping",
                config=genai_types.GenerateContentConfig(max_output_tokens=5, temperature=0.0),
            )

        with using_key(key):
            resp = await limiter.execute_with_retry(_ping, max_retries=1, gemini_model=model, wait_for_model=True)
        if resp and resp.text:
            return True, f"الاتصال ناجح! تم التحقق من مفتاح API والنموذج ({model}) بنجاح."
        return True, "تم التحقق من الاتصال بنجاح."
    except QuotaExhaustedError:
        return False, "تم استهلاك الحد اليومي/الشهري للمفتاح (Quota Exceeded)."
    except RateLimitExceededError:
        return False, "تم تجاوز حد الطلبات في الدقيقة (Rate Limit 429)."
    except Exception as e:
        err = str(e)
        logger.warning("Gemini connection test failed: %s", err)
        if "API_KEY_INVALID" in err or "api key not valid" in err.lower() or "400" in err:
            return False, "مفتاح API غير صالح. يرجى التأكد من نسخه بشكل صحيح."
        if "not found" in err.lower() or "404" in err:
            return False, f"النموذج ({model}) غير موجود أو غير متاح لهذا المفتاح."
        return False, f"فشل الاتصال: {err}"
