"""The three listening passes (A, B and C) and fallback tracking when a recording is unclear."""

from __future__ import annotations

import contextvars
import logging
import re
from typing import TYPE_CHECKING, Any, List, Optional

from app.core.lazy import LazyModule
from app.features.transcription.audio import QuotaExhaustedError
from app.features.transcription.dialect import extract_transcript_from_response, is_suspicious_transcript
from app.features.transcription.limits import GeminiRateLimiter
from app.features.transcription.models import _build_model_candidates, _record_model_cooldown
from app.features.transcription.prompts import (
    BASELINE_SYSTEM_INSTRUCTION,
    HIJAZI_DIALECT_SYSTEM_INSTRUCTION,
    PASS_A_USER_PROMPT,
    PASS_C_SYSTEM_INSTRUCTION,
    PASS_C_USER_PROMPT,
)

if TYPE_CHECKING:
    from google import genai

logger = logging.getLogger("transcription.listeners")
genai_types = LazyModule("google.genai.types")

BEST_EFFORT_CANDIDATES: contextvars.ContextVar[Optional[List[str]]] = contextvars.ContextVar(
    "best_effort_candidates", default=None
)


def record_best_effort_candidate(raw: Optional[str]) -> None:
    """Stores any non-empty output so the handler still has a guess if later steps fail."""
    candidates = BEST_EFFORT_CANDIDATES.get()
    if candidates is not None and isinstance(raw, str) and raw.strip():
        candidates.append(raw.strip())


def select_best_effort_candidate(candidates: Optional[List[str]] = None) -> str:
    """Picks the last usable candidate even if earlier checks marked it unclear or tag-only."""
    if candidates is None:
        candidates = BEST_EFFORT_CANDIDATES.get()
    if not candidates:
        return ""
    cleaned = [c.strip() for c in candidates if isinstance(c, str) and c.strip()]
    if not cleaned:
        return ""
    non_tag = [c for c in cleaned if not _is_empty_or_tag_only(c)]
    if non_tag:
        clean_ok = [c for c in non_tag if not is_suspicious_transcript(c)]
        pool = clean_ok if clean_ok else non_tag
        return pool[-1]
    return cleaned[-1].strip("[]() ").strip()


def _is_empty_or_tag_only(text: str) -> bool:
    """True if the transcript is empty or only a bracketed sound tag like '[صوت صفير]'."""
    if not text or not text.strip():
        return True
    stripped = text.strip()
    return bool(re.match(r"^\[.*\]$", stripped) or re.match(r"^\(.*\)$", stripped))


async def _generate_with_instruction(
    client: genai.Client,
    model: str,
    contents: List[Any],
    system_instruction: str,
    instruction_before_prompt: bool = False,
) -> Any:
    """Calls Gemini with a system instruction, falling back to inline instructions if unsupported."""
    try:
        return await client.aio.models.generate_content(
            model=model,
            contents=contents,
            config=genai_types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.0,
            ),
        )
    except Exception as exc:
        if "developer instruction is not enabled" in str(exc).lower():
            fallback = (
                [contents[0], system_instruction, *contents[1:]]
                if instruction_before_prompt and len(contents) > 1
                else [*contents, system_instruction]
            )
            return await client.aio.models.generate_content(model=model, contents=fallback)
        raise


async def _run_pass(
    client: genai.Client,
    model_id: str,
    limiter: GeminiRateLimiter,
    *,
    name: str,
    short_name: str,
    system_instruction: str,
    contents: List[Any],
    retry_contents: List[Any],
    instruction_before_prompt: bool = False,
) -> str:
    """Runs one listening pass across model candidates, retrying once on an empty or tag-only reply."""
    last_error = quota_error = None
    for cand_model in _build_model_candidates(model_id):
        try:
            logger.info("%s attempting transcription with: %s...", name, cand_model)
            resp = await limiter.execute_with_retry(
                _generate_with_instruction,
                client,
                cand_model,
                contents,
                system_instruction,
                instruction_before_prompt,
                max_retries=0,
                gemini_model=cand_model,
            )
            raw = extract_transcript_from_response(resp)
            record_best_effort_candidate(raw)
            if _is_empty_or_tag_only(raw):
                logger.warning("%s on %s returned empty/tag output (%r); retrying once...", short_name, cand_model, raw)
                resp_retry = await limiter.execute_with_retry(
                    _generate_with_instruction,
                    client,
                    cand_model,
                    retry_contents,
                    system_instruction,
                    instruction_before_prompt,
                    max_retries=0,
                    gemini_model=cand_model,
                )
                raw = extract_transcript_from_response(resp_retry)
                record_best_effort_candidate(raw)
            if raw and not _is_empty_or_tag_only(raw):
                return raw
        except Exception as e:
            _record_model_cooldown(cand_model, e)
            logger.warning("%s model %s failed (%s), falling back...", short_name, cand_model, e)
            last_error = e
            if isinstance(e, QuotaExhaustedError):
                quota_error = e

    if last_error:
        raise quota_error or last_error  # a used-up quota decides: another key may still work
    return ""


async def _run_pass_a(
    client: genai.Client,
    uploaded_file: Any,
    model_id: str,
    limiter: GeminiRateLimiter,
) -> str:
    """Pass A: bilingual baseline verbatim pass."""
    retry_prompt = (
        f"{PASS_A_USER_PROMPT}\n"
        "IMPORTANT: Do NOT output bracketed tags like [صوت صفير]. Transcribe the spoken words verbatim."
    )
    return await _run_pass(
        client,
        model_id,
        limiter,
        name="Pass A (Baseline)",
        short_name="Pass A",
        system_instruction=BASELINE_SYSTEM_INSTRUCTION,
        contents=[uploaded_file, PASS_A_USER_PROMPT],
        retry_contents=[uploaded_file, retry_prompt],
        instruction_before_prompt=True,
    )


async def _run_pass_b(
    client: genai.Client,
    uploaded_file: Any,
    model_id: str,
    limiter: GeminiRateLimiter,
    dialect_vocab: List[str],
) -> str:
    """Pass B: Saudi/Hijazi dialect pass using the starter and custom word list."""
    vocab_text = ", ".join(dialect_vocab[:70])
    instruction = (
        f"{HIJAZI_DIALECT_SYSTEM_INSTRUCTION}\n\n"
        "Reference dialect lexicon (preserve authentic colloquial terms, DO NOT normalize to Fusha):\n"
        f"{vocab_text}"
    )
    return await _run_pass(
        client,
        model_id,
        limiter,
        name="Pass B (Hijazi/Saudi Dialect)",
        short_name="Pass B",
        system_instruction=instruction,
        contents=[uploaded_file],
        retry_contents=[uploaded_file, "Transcribe the exact spoken words verbatim. Never output bracketed sound tags."],
    )


async def _run_pass_c(
    client: genai.Client,
    uploaded_file: Any,
    model_id: str,
    limiter: GeminiRateLimiter,
) -> str:
    """Pass C: acoustic-phonetic verbatim pass focusing on boundaries, vocatives and loanwords."""
    retry_prompt = (
        f"{PASS_C_USER_PROMPT}\n"
        "IMPORTANT: Never output bracketed tags. Transcribe every spoken Arabic or English word."
    )
    return await _run_pass(
        client,
        model_id,
        limiter,
        name="Pass C (Verbatim Acoustic)",
        short_name="Pass C",
        system_instruction=PASS_C_SYSTEM_INSTRUCTION,
        contents=[uploaded_file, PASS_C_USER_PROMPT],
        retry_contents=[uploaded_file, retry_prompt],
        instruction_before_prompt=True,
    )
