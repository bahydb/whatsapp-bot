"""Recent transcription runs kept in memory for the dashboard, plus a short-lived transcript cache."""

import time
import random
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

from app.features.transcription import shared_cache

logger = logging.getLogger("transcription.history")

TRANSCRIPT_TTL_SECONDS = shared_cache.TTL_SECONDS

_TRANSCRIPTION_HISTORY: List[Dict[str, Any]] = []
_TRANSCRIPTION_CACHE: Dict[str, Tuple[float, str]] = {}


def record_transcription_event(
    duration: float,
    mode: str,
    is_arabic: bool,
    pass_a: str,
    pass_b: Optional[str],
    similarity: Optional[float],
    judge_action: str,
    judge_model: Optional[str],
    final_transcript: str,
    latency: float,
    pass_c: Optional[str] = None
):
    global _TRANSCRIPTION_HISTORY
    entry = {
        "id": f"tx_{int(time.time() * 1000)}_{random.randint(100, 999)}",
        "timestamp": time.time(),
        "formatted_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "duration": round(duration, 1),
        "mode": mode,
        "is_arabic": is_arabic,
        "pass_a": pass_a,
        "pass_b": pass_b,
        "pass_c": pass_c,
        "similarity": round(similarity, 3) if similarity is not None else None,
        "judge_action": judge_action,
        "judge_model": judge_model,
        "final_transcript": final_transcript,
        "latency_seconds": round(latency, 2)
    }
    _TRANSCRIPTION_HISTORY.append(entry)
    if len(_TRANSCRIPTION_HISTORY) > 50:
        _TRANSCRIPTION_HISTORY = _TRANSCRIPTION_HISTORY[-50:]


def get_transcription_history() -> List[Dict[str, Any]]:
    return list(reversed(_TRANSCRIPTION_HISTORY))


def get_cached_transcript(target_id: str) -> Optional[str]:
    """Retrieves a full-accuracy transcript made by any worker process within the 2-hour TTL."""
    if not target_id:
        return None
    entry = _TRANSCRIPTION_CACHE.get(target_id)
    if entry:
        ts, text = entry
        if time.time() - ts < TRANSCRIPT_TTL_SECONDS:
            return text
        _TRANSCRIPTION_CACHE.pop(target_id, None)
    return shared_cache.get("transcript", target_id, TRANSCRIPT_TTL_SECONDS)


def set_cached_transcript(target_id: str, text: str):
    """Caches a transcript for 2 hours, for this and every other worker process."""
    if target_id and text:
        _TRANSCRIPTION_CACHE[target_id] = (time.time(), text)
        shared_cache.put("transcript", target_id, text)
