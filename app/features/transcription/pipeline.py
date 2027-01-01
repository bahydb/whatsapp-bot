"""
The speech-to-text pipeline behind both '-اكتبها' and '-لخصها'.

    clean audio -> split at pauses -> transcribe pieces in parallel -> combine

The steps are fixed; a TranscriptionStrategy decides how thorough they are.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, List

from app.core.heavy import run_heavy
from app.core.lazy import LazyModule
from app.database import get_setting
from app.features.transcription.audio import (
    AudioProcessingError, QuotaExhaustedError, RateLimitExceededError, TranscriptionError,
    get_audio_duration_seconds, preprocess_audio, split_audio_into_chunks,
)
from app.features.transcription.dialect import is_suspicious_transcript
from app.features.transcription.gemini import (
    DEFAULT_MODEL, fast_config, generate_text, summary_model, with_key_failover,
)
from app.features.transcription.judge import transcribe_audio_chunk
from app.features.transcription.limits import GeminiRateLimiter
from app.features.transcription.listeners import record_best_effort_candidate
from app.features.transcription.models import _build_model_candidates
from app.features.transcription.prompts import (
    LIGHT_TRANSCRIBE_PROMPT_TEMPLATE, MERGE_SYSTEM_INSTRUCTION, MERGE_USER_PROMPT_PREFIX,
)
from app.features.transcription.quota import LANE_BULK, LANE_INTERACTIVE, gemini_lane

if TYPE_CHECKING:
    from google import genai

logger = logging.getLogger("transcription.pipeline")
genai_types = LazyModule("google.genai.types")

MIN_AUDIO_SECONDS = 0.3
NO_SPEECH = "NO_SPEECH"
LONG_RECORDING_SECONDS = 600.0


class MediaTooLongError(TranscriptionError):
    def __init__(self, duration: float, limit: float) -> None:
        super().__init__(f"Media is {duration:.0f}s long, the limit is {limit:.0f}s")
        self.duration = duration
        self.limit = limit


class MediaTooShortError(TranscriptionError):
    pass


@dataclass
class Transcript:
    text: str
    duration: float
    failed_parts: int = 0


def _model_setting(key: str) -> str:
    value = get_setting(key, DEFAULT_MODEL) or DEFAULT_MODEL
    return DEFAULT_MODEL if value == "gemini-3.5-flash-lite" else value


async def merge_transcription_chunks(
    client: genai.Client, chunk_transcripts: List[str], merge_model_id: str, limiter: GeminiRateLimiter
) -> str:
    """Joins multiple chunk transcripts into one continuous verbatim text."""
    filtered = [t.strip() for t in chunk_transcripts if t.strip()]
    if not filtered:
        return ""
    if len(filtered) == 1:
        return filtered[0]

    prompt = MERGE_USER_PROMPT_PREFIX + "\n\n--- CHUNK BREAK ---\n\n".join(filtered)
    for model in _build_model_candidates(merge_model_id):
        try:
            async def _call_merge(m: str = model):
                return await client.aio.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(
                        system_instruction=MERGE_SYSTEM_INSTRUCTION, temperature=0.0
                    ),
                )

            resp = await limiter.execute_with_retry(_call_merge, max_retries=1, gemini_model=model)
            if resp and resp.text and resp.text.strip():
                return resp.text.strip()
        except Exception as e:
            logger.warning("Chunk merging via %s failed (%s), trying next candidate...", model, e)

    return "\n\n".join(filtered)


class TranscriptionStrategy(ABC):
    """How thoroughly the pipeline works."""

    fast_cleanup = False

    def for_length(self, seconds: float) -> TranscriptionStrategy:
        """The strategy for a recording of this length."""
        return self

    @property
    @abstractmethod
    def single_max_seconds(self) -> float:
        """Audio up to this length is sent in one piece."""

    @property
    @abstractmethod
    def chunk_seconds(self) -> float:
        """Target length of each piece of longer audio."""

    @property
    def max_concurrency(self) -> int:
        return int(get_setting("transcribe_max_concurrency", "3") or 3)

    @abstractmethod
    async def transcribe(self, client, limiter, path: str, duration: float) -> str:
        """Text of one piece. An empty string means nothing was said."""

    @abstractmethod
    async def combine(self, client, limiter, parts: List[str]) -> str:
        """Joins the pieces, in order, into one text."""


class FullAccuracyStrategy(TranscriptionStrategy):
    """'-اكتبها': several passes per piece plus a judge, then a verbatim merge."""

    def for_length(self, seconds):
        # An hour would need about 260 requests this way. A free key has 20 a day for its best model.
        return LightStrategy() if seconds > LONG_RECORDING_SECONDS else self

    @property
    def single_max_seconds(self) -> float:
        return float(get_setting("transcribe_single_max_seconds", "60") or 60)

    @property
    def chunk_seconds(self) -> float:
        return float(get_setting("transcribe_chunk_seconds", "55") or 55)

    async def transcribe(self, client, limiter, path, duration):
        return await transcribe_audio_chunk(
            client, path, _model_setting("gemini_transcribe_model"), limiter, duration=duration
        )

    async def combine(self, client, limiter, parts):
        return await merge_transcription_chunks(client, parts, _model_setting("gemini_merge_model"), limiter)


class LightStrategy(TranscriptionStrategy):
    """'-لخصها' and long recordings: one pass over long pieces. Only a piece that looks wrong is repeated."""

    fast_cleanup = True
    single_max_seconds = 215.0
    chunk_seconds = 200.0
    PROMPT = LIGHT_TRANSCRIBE_PROMPT_TEMPLATE.format(no_speech=NO_SPEECH)

    async def transcribe(self, client, limiter, path, duration):
        with open(path, "rb") as f:
            audio = genai_types.Part.from_bytes(data=f.read(), mime_type="audio/mpeg")
        config = fast_config(20.0 + duration * 0.25)
        text = ""
        for prompt in (self.PROMPT, self.PROMPT + " Listen again carefully: a first attempt was unusable."):
            text = await generate_text(client, limiter, summary_model(), [audio, prompt], config)
            if NO_SPEECH in text and len(text) < 40:
                return ""
            if not self._looks_wrong(text, duration):
                break
        return text

    @staticmethod
    def _looks_wrong(text: str, duration: float) -> bool:
        words = text.split()
        if is_suspicious_transcript(text, duration):
            return True
        # Nobody speaks faster than about 6 words a second; more means the model is looping.
        if duration and len(words) > max(40, duration * 6):
            return True
        return bool(re.search(r"(\b\S+(?:\s+\S+){0,5})(?:\s+\1){7,}", text))

    async def combine(self, client, limiter, parts):
        # The summary request reads the parts in order, so a separate merge call adds nothing.
        return "\n\n".join(parts)


async def transcribe_media_file(
    raw_path: str, temp_dir: str, strategy: TranscriptionStrategy, max_seconds: float
) -> Transcript:
    """Turns an audio or video file into text using the given strategy."""
    clean_path = os.path.join(temp_dir, "processed.mp3")

    # Checked before the expensive clean-up. 0 means the container does not state its length.
    stated = await asyncio.to_thread(get_audio_duration_seconds, raw_path)
    if stated > max_seconds:
        raise MediaTooLongError(stated, max_seconds)
    strategy = strategy.for_length(stated)
    options = {"fast": True} if strategy.fast_cleanup else {}
    if not await run_heavy(preprocess_audio, raw_path, clean_path, **options):
        raise AudioProcessingError("ffmpeg could not read the audio")

    duration = await asyncio.to_thread(get_audio_duration_seconds, clean_path)
    if duration > max_seconds:
        raise MediaTooLongError(duration, max_seconds)
    if duration < MIN_AUDIO_SECONDS:
        raise MediaTooShortError("Audio is empty")
    strategy = strategy.for_length(duration)

    if duration <= strategy.single_max_seconds:
        chunks = [clean_path]
    else:
        size = strategy.chunk_seconds
        chunks = await run_heavy(
            split_audio_into_chunks, clean_path, temp_dir, target_chunk_sec=size, max_chunk_sec=size + 5.0
        )
    logger.info("Transcribing %.1fs in %s piece(s) with %s.", duration, len(chunks), type(strategy).__name__)

    async def run(client, limiter) -> Transcript:
        if len(chunks) == 1:
            with gemini_lane(LANE_INTERACTIVE):
                return Transcript(await strategy.transcribe(client, limiter, chunks[0], duration), duration)

        gate = asyncio.Semaphore(strategy.max_concurrency)

        async def one(path: str) -> str:
            async with gate:
                seconds = await asyncio.to_thread(get_audio_duration_seconds, path)
                started = time.monotonic()
                text = await strategy.transcribe(client, limiter, path, seconds)
                logger.info("%s (%.0fs) done in %.1fs.", os.path.basename(path), seconds, time.monotonic() - started)
                if text and str(text).strip():
                    record_best_effort_candidate(str(text))
                return text or ""

        with gemini_lane(LANE_BULK):
            results = await asyncio.gather(*(one(p) for p in chunks), return_exceptions=True)
            for res in results:
                if isinstance(res, (QuotaExhaustedError, RateLimitExceededError)):
                    raise res
            failures = [res for res in results if isinstance(res, BaseException)]
            for err in failures:
                logger.warning("Chunk transcription failed (%s); keeping surviving chunks.", err)
            if len(failures) == len(results):
                raise failures[0]
            parts = [res for res in results if isinstance(res, str) and res.strip()]
            if not parts:
                return Transcript("", duration, len(failures))
            try:
                text = await strategy.combine(client, limiter, parts)
            except (QuotaExhaustedError, RateLimitExceededError):
                raise
            except Exception as e:
                logger.warning("Chunk merge failed (%s); joining the pieces as they are.", e)
                text = " ".join(parts)
                record_best_effort_candidate(text)
            return Transcript(text, duration, len(failures))

    return await with_key_failover(run)
