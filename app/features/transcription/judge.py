"""Combines the listening passes and asks a judge model to pick the best transcript for one chunk."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import TYPE_CHECKING, Any, List, Optional, Tuple

from app.database import get_setting
from app.features.transcription.audio import QuotaExhaustedError, get_audio_duration_seconds
from app.features.transcription.dialect import (
    calculate_text_similarity,
    extract_transcript_from_response,
    get_dialect_vocab_list,
    is_arabic_script,
    is_suspicious_transcript,
)
from app.features.transcription.history import record_transcription_event
from app.features.transcription.limits import GeminiRateLimiter
from app.features.transcription.listeners import (
    _generate_with_instruction,
    _is_empty_or_tag_only,
    _run_pass_a,
    _run_pass_b,
    _run_pass_c,
    record_best_effort_candidate,
)
from app.features.transcription.models import _build_model_candidates, _record_model_cooldown
from app.features.transcription.prompts import JUDGE_SYSTEM_INSTRUCTION, JUDGE_USER_PROMPT_TEMPLATE

if TYPE_CHECKING:
    from google import genai

logger = logging.getLogger("transcription.judge")
_PREFIX_RE = re.compile(r"^(final\s*transcript|transcript|التفريغ النهائي|التفريغ)[:\s]*", re.IGNORECASE)


def _select_best_high_agreement_transcript(
    pass_a: str, pass_b: Optional[str], pass_c: Optional[str] = None
) -> str:
    """Picks the candidate with the strongest consensus, rejecting known phonetic hallucinations."""
    raw_cands = [c.strip() for c in (pass_a, pass_b, pass_c) if c and c.strip()]
    if not raw_cands:
        return ""
    if len(raw_cands) == 1:
        return raw_cands[0]

    clean_cands = [c for c in raw_cands if not is_suspicious_transcript(c)]
    pool = clean_cands if clean_cands else raw_cands
    if len(pool) == 1:
        return pool[0]

    best_cand, best_score = pool[0], -1.0
    for i, cand in enumerate(pool):
        sims = [calculate_text_similarity(cand, other) for j, other in enumerate(pool) if i != j]
        avg_sim = sum(sims) / len(sims) if sims else 1.0
        # Slight tie-breaker for fuller punctuation/length when normalized text matches.
        score = round(avg_sim, 4) + (len(cand) * 0.00001)
        if score > best_score:
            best_score, best_cand = score, cand
    return best_cand


async def _run_judge(
    client: genai.Client,
    uploaded_file: Any,
    pass_a: str,
    pass_b: str,
    judge_model: str,
    limiter: GeminiRateLimiter,
    use_audio: bool,
    pass_c: Optional[str] = None,
) -> str:
    """Asks the judge model to compare the candidate transcripts (and audio when enabled)."""
    consensus_cand = _select_best_high_agreement_transcript(pass_a, pass_b, pass_c)
    cand_c_block = f"Candidate Transcript C (Verbatim Acoustic Pass):\n{pass_c}\n\n" if pass_c else ""
    consensus_block = (
        f"Majority Agreement Reference (highest pairwise consensus among passes):\n{consensus_cand}\n\n"
        if pass_c and consensus_cand
        else ""
    )
    judge_prompt = JUDGE_USER_PROMPT_TEMPLATE.format(
        pass_a=pass_a, pass_b=pass_b, cand_c_block=cand_c_block, consensus_block=consensus_block
    )
    contents = [uploaded_file, judge_prompt] if use_audio else [judge_prompt]
    for jm in _build_model_candidates(judge_model):
        try:
            logger.info("Judge pass attempting arbitration with %s (use_audio=%s)...", jm, use_audio)
            resp = await limiter.execute_with_retry(
                _generate_with_instruction, client, jm, contents, JUDGE_SYSTEM_INSTRUCTION,
                max_retries=0, gemini_model=jm,
            )
            raw = extract_transcript_from_response(resp)
            record_best_effort_candidate(raw)
            if raw:
                clean = _PREFIX_RE.sub("", raw).strip(" \"'")
                if clean and not _is_empty_or_tag_only(clean):
                    return clean
        except Exception as e:
            _record_model_cooldown(jm, e)
            logger.warning("Judge pass via %s failed (%s), trying next candidate...", jm, e)

    return _select_best_high_agreement_transcript(pass_a, pass_b, pass_c)


async def _arbitrate_dual(
    client: genai.Client, uploaded_file: Any, pass_a: str, pass_b: str,
    judge_model: str, limiter: GeminiRateLimiter, use_audio: bool, sim_threshold: float,
) -> Tuple[float, str, str]:
    """Compares two passes and either accepts their consensus or invokes the judge."""
    similarity = calculate_text_similarity(pass_a, pass_b)
    if similarity >= sim_threshold:
        return similarity, "skipped_high_agreement", _select_best_high_agreement_transcript(pass_a, pass_b)
    final_text = await _run_judge(client, uploaded_file, pass_a, pass_b, judge_model, limiter, use_audio=use_audio)
    return similarity, ("judged_with_audio" if use_audio else "judged_text_only"), final_text


def _raise_when_nothing_worked(*results: Any) -> None:
    """Every pass failed, or a used-up quota kept the others from hearing something: another key may still work."""
    errors = [r for r in results if isinstance(r, Exception)]
    quota_error = next((e for e in errors if isinstance(e, QuotaExhaustedError)), None)
    has_text = any(isinstance(r, str) and r for r in results)
    if not has_text and (quota_error or len(errors) == len(results)):
        raise quota_error or errors[0]


async def _run_triple_mode(
    client: genai.Client, uploaded_file: Any, model_id: str, limiter: GeminiRateLimiter,
    dialect_vocab: List[str], judge_model: str, use_audio: bool, sim_threshold: float,
) -> Tuple[str, str, str, float, str, str, bool]:
    res_a, res_b, res_c = await asyncio.gather(
        _run_pass_a(client, uploaded_file, model_id, limiter),
        _run_pass_b(client, uploaded_file, model_id, limiter, dialect_vocab),
        _run_pass_c(client, uploaded_file, model_id, limiter),
        return_exceptions=True,
    )
    exceptions = [r for r in (res_a, res_b, res_c) if isinstance(r, Exception)]
    pass_a = "" if isinstance(res_a, Exception) else (res_a or "")
    pass_b = "" if isinstance(res_b, Exception) else (res_b or "")
    pass_c = "" if isinstance(res_c, Exception) else (res_c or "")
    _raise_when_nothing_worked(res_a, res_b, res_c)
    if exceptions:
        logger.warning("Triple-pass partial failure (%s/3 failed); continuing with surviving passes.", len(exceptions))

    is_ar = any(is_arabic_script(p) for p in (pass_a, pass_b, pass_c) if p)
    sim_ab = calculate_text_similarity(pass_a, pass_b)
    sim_ac = calculate_text_similarity(pass_a, pass_c)
    sim_bc = calculate_text_similarity(pass_b, pass_c)
    similarity = min(sim_ab, sim_ac, sim_bc)
    logger.info("Triple-pass similarities: A-B=%.3f, A-C=%.3f, B-C=%.3f (min=%.3f)", sim_ab, sim_ac, sim_bc, similarity)

    if not is_ar and similarity >= sim_threshold:
        final_text = _select_best_high_agreement_transcript(pass_a, pass_b, pass_c)
        return pass_a, pass_b, pass_c, similarity, "skipped_non_arabic", final_text, is_ar

    judged_text = await _run_judge(
        client, uploaded_file, pass_a, pass_b, judge_model, limiter, use_audio=use_audio, pass_c=pass_c
    )
    # Guard: if 2 of 3 passes strongly agree (>= 0.92) without hallucinations, prefer their consensus over an outlier.
    pairs = ((sim_ab, pass_a, pass_b), (sim_ac, pass_a, pass_c), (sim_bc, pass_b, pass_c))
    max_pair_sim = max(sim if one and other else 0.0 for sim, one, other in pairs)  # two failed passes do not agree
    consensus_best = _select_best_high_agreement_transcript(pass_a, pass_b, pass_c)
    if (
        max_pair_sim >= 0.92
        and consensus_best
        and not is_suspicious_transcript(consensus_best)
        and calculate_text_similarity(judged_text, consensus_best) < 0.88
    ):
        logger.info("Triple-pass 2-of-3 consensus guard triggered (max_pair_sim=%.3f); preferring consensus.", max_pair_sim)
        final_text = consensus_best
    else:
        final_text = judged_text
    action = "judged_triple_with_audio" if use_audio else "judged_triple_text_only"
    logger.info("Triple-pass judged via %s (%s).", judge_model, action)
    return pass_a, pass_b, pass_c, similarity, action, final_text, is_ar


async def transcribe_audio_chunk(
    client: genai.Client, file_path: str, model_id: str, limiter: GeminiRateLimiter, duration: Optional[float] = None
) -> str:
    """Transcribes one audio chunk with the configured multi-pass mode and records the run in history."""
    started = time.time()
    file_dur = duration if duration is not None else get_audio_duration_seconds(file_path)

    dual_mode = get_setting("transcribe_dual_mode", "triple") or "triple"
    judge_model = get_setting("transcribe_judge_model", "gemini-3-flash-preview") or "gemini-3-flash-preview"
    if judge_model == "gemini-3.5-flash-lite":
        judge_model = "gemini-3-flash-preview"
    judge_audio_enabled = get_setting("transcribe_judge_audio_enabled", "1") == "1"
    judge_max_sec = float(get_setting("transcribe_judge_max_audio_sec", "90") or 90)
    sim_threshold = float(get_setting("transcribe_similarity_threshold", "0.90") or 0.90)
    use_audio = judge_audio_enabled and (file_dur <= judge_max_sec)
    dialect_vocab = get_dialect_vocab_list()

    uploaded_file = await limiter.execute_with_retry(client.aio.files.upload, file=file_path, counted=False)
    pass_a, pass_b, pass_c = "", None, None
    similarity, judge_action, final_text, is_ar = None, "single_pass", "", False

    try:
        if dual_mode == "triple":
            pass_a, pass_b, pass_c, similarity, judge_action, final_text, is_ar = await _run_triple_mode(
                client, uploaded_file, model_id, limiter, dialect_vocab, judge_model, use_audio, sim_threshold
            )
        elif dual_mode == "dual-arabic-only":
            pass_a = await _run_pass_a(client, uploaded_file, model_id, limiter)
            is_ar = is_arabic_script(pass_a)
            if not is_ar:
                final_text, judge_action = pass_a, "skipped_non_arabic"
                logger.info("Dual-pass (dual-arabic-only): English/non-Arabic detected. Returned Pass A directly.")
            else:
                pass_b = await _run_pass_b(client, uploaded_file, model_id, limiter, dialect_vocab)
                similarity, judge_action, final_text = await _arbitrate_dual(
                    client, uploaded_file, pass_a, pass_b, judge_model, limiter, use_audio, sim_threshold
                )
        elif dual_mode == "dual-always":
            res_a, res_b = await asyncio.gather(
                _run_pass_a(client, uploaded_file, model_id, limiter),
                _run_pass_b(client, uploaded_file, model_id, limiter, dialect_vocab),
                return_exceptions=True,
            )
            pass_a = "" if isinstance(res_a, Exception) else (res_a or "")
            pass_b = "" if isinstance(res_b, Exception) else (res_b or "")
            _raise_when_nothing_worked(res_a, res_b)
            is_ar = is_arabic_script(pass_a) or is_arabic_script(pass_b)
            similarity, judge_action, final_text = await _arbitrate_dual(
                client, uploaded_file, pass_a, pass_b, judge_model, limiter, use_audio, sim_threshold
            )
        else:
            pass_a = await _run_pass_a(client, uploaded_file, model_id, limiter)
            final_text, is_ar = pass_a, is_arabic_script(pass_a)

        final_text = final_text.strip()
        record_transcription_event(
            duration=file_dur, mode=dual_mode, is_arabic=is_ar, pass_a=pass_a, pass_b=pass_b,
            similarity=similarity, judge_action=judge_action,
            judge_model=judge_model if judge_action.startswith("judged") else None,
            final_transcript=final_text, latency=time.time() - started, pass_c=pass_c,
        )
        return final_text
    finally:
        try:
            if uploaded_file and hasattr(uploaded_file, "name"):
                await client.aio.files.delete(name=uploaded_file.name)
        except Exception as e:
            logger.debug("Failed to delete uploaded Gemini file %s: %s", uploaded_file.name, e)
