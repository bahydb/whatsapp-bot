"""Ordered list of Gemini models to try and short cooldowns for models that just failed."""

import time
from typing import Dict, List, Optional

from app.features.transcription.limits import get_rate_limiter

STRONG_ARABIC_MODEL_CHAIN = [
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite-preview",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
]

_LEGACY_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-transcribe",
    "gemini-3.5-transcribe-live",
)

_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}


def _record_model_cooldown(model_name: str, err: Exception) -> None:
    """Puts a model on cooldown when it hits a per-model daily, per-minute or overload error."""
    err_str = str(err).lower()
    now = time.time()
    if "per day" in err_str or "perday" in err_str:
        _MODEL_COOLDOWN_UNTIL[model_name] = now + 1800.0
    elif "per minute" in err_str or "perminute" in err_str or "429" in err_str:
        _MODEL_COOLDOWN_UNTIL[model_name] = now + 55.0
    elif "503" in err_str or "unavailable" in err_str:
        _MODEL_COOLDOWN_UNTIL[model_name] = now + 120.0


def _build_model_candidates(model_id: Optional[str]) -> List[str]:
    """
    Builds the ordered fallback list starting with the configured model, skipping
    retired names and moving models that are busy or cooling down to the end.
    """
    configured = (model_id or "").strip()
    raw_candidates: List[str] = []
    if configured and configured not in _LEGACY_MODELS:
        raw_candidates.append(configured)
    for model in STRONG_ARABIC_MODEL_CHAIN:
        if model not in raw_candidates:
            raw_candidates.append(model)

    now = time.time()
    limiter = get_rate_limiter()
    busy = {
        model
        for model in raw_candidates
        if now < _MODEL_COOLDOWN_UNTIL.get(model, 0.0) or limiter.model_busy(model)
    }
    ready = [model for model in raw_candidates if model not in busy]
    cooling = [model for model in raw_candidates if model in busy]
    return ready + cooling
