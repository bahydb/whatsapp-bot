"""
Cleans the text of an X (Twitter) post and, when it is neither Arabic nor English,
asks Gemini to translate it into English for the WhatsApp video caption.
"""

import html
import logging
import re
from typing import Optional

logger = logging.getLogger("video_downloader.twitter")

_TCO_URL_RE = re.compile(r"https?://t\.co/\S+", re.IGNORECASE)
_PERSIAN_URDU_CHARS = set("پچژگکییھہۓںڈڑٹڤ")


def clean_tweet_caption(raw_text: Optional[str]) -> Optional[str]:
    """Cleans tweet body text by decoding HTML entities and removing t.co links."""
    if not raw_text or not isinstance(raw_text, str):
        return None
    text = html.unescape(raw_text)
    text = _TCO_URL_RE.sub("", text)
    lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in text.splitlines()]
    cleaned = "\n".join(ln for ln in lines if ln).strip()
    return cleaned or None


def is_pure_arabic_text(text: str) -> bool:
    """Returns True when alphabetic content is strictly Arabic script (excluding Persian/Urdu)."""
    has_arabic = False
    for ch in text:
        if not ch.isalpha():
            continue
        if ch in _PERSIAN_URDU_CHARS:
            return False
        if "\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" or "\u08A0" <= ch <= "\u08FF":
            has_arabic = True
        else:
            return False
    return has_arabic


async def prepare_twitter_caption(raw_text: Optional[str]) -> Optional[str]:
    """
    Prepares tweet text for WhatsApp video caption:
    - Strips t.co links and HTML entities.
    - Returns Arabic and English captions verbatim.
    - Translates any other language to English-only using Gemini (fails open to original on error).
    """
    cleaned = clean_tweet_caption(raw_text)
    if not cleaned:
        return None

    alpha_chars = [ch for ch in cleaned if ch.isalpha()]
    if not alpha_chars or is_pure_arabic_text(cleaned):
        return cleaned

    try:
        from google.genai import types
        from app.database import get_setting
        from app.features.transcription.gemini import create_gemini_client
        from app.features.transcription.keys import get_key_pool
        from app.features.transcription.limits import get_rate_limiter
        from app.features.transcription.models import _build_model_candidates, _record_model_cooldown

        preferred_model = get_setting("twitter_translate_model", "gemini-3-flash-preview") or "gemini-3-flash-preview"
        if preferred_model == "gemini-2.5-flash":
            preferred_model = "gemini-3-flash-preview"
        candidates = _build_model_candidates(preferred_model)

        active_key = get_key_pool().get_active_key() or (get_setting("gemini_api_key", "") or "").strip() or None
        client = create_gemini_client(active_key) if active_key else create_gemini_client()
        limiter = get_rate_limiter()
        prompt = (
            "You are checking the language of a social media video caption.\n"
            "If the text is already written in English or Arabic (or a mix of English and Arabic), "
            "output ONLY the exact token: KEEP_ORIGINAL\n"
            "If the text is in ANY other language (including Spanish, French, Portuguese, German, "
            "Turkish, Persian, Urdu, Japanese, Korean, Chinese, Russian, Indonesian, etc.), "
            "translate it accurately into natural English and output ONLY the English translation "
            "with no quotes, no commentary, and no original text.\n\n"
            f"Text:\n{cleaned}"
        )

        last_err: Optional[Exception] = None
        for cand_model in candidates:
            try:
                def _call(m: str = cand_model) -> str:
                    resp = client.models.generate_content(
                        model=m,
                        contents=prompt,
                        config=types.GenerateContentConfig(temperature=0.0),
                    )
                    return (resp.text or "").strip()

                result = await limiter.execute_with_retry(_call, max_retries=0, gemini_model=cand_model)
                if not result or result.upper().startswith("KEEP_ORIGINAL"):
                    return cleaned
                return result
            except Exception as exc:
                _record_model_cooldown(cand_model, exc)
                logger.warning(f"Twitter translation model {cand_model} failed ({exc}), trying next candidate...")
                last_err = exc

        logger.error(f"Twitter caption language check/translation failed across all models {candidates} (keeping original): {last_err}")
        return cleaned
    except Exception as e:
        logger.error(f"Twitter caption language check/translation setup failed (keeping original): {e}")
        return cleaned
