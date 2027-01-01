"""Speed limits and retries for Gemini calls, tracked per API key and shared across workers."""

import asyncio
import contextvars
import hashlib
import logging
import random
import time
from contextlib import contextmanager
from typing import Any, Dict, Optional, Tuple

from app.database import get_setting
from app.features.transcription.audio import QuotaExhaustedError, RateLimitExceededError, TranscriptionError
from app.features.transcription.keys import GLOBAL_KEY_POOL
from app.features.transcription.quota import (
    MemoryBudgetStore, SqliteBudgetStore, current_lane, in_thread, parse_model_limit,
)

logger = logging.getLogger("transcription.limits")

# A per-minute limit clears within a minute. A longer wait means the daily limit is used up.
MAX_MODEL_WAIT_SECONDS = 65.0
_KEY_IN_USE: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("gemini_key_in_use", default=None)


@contextmanager
def using_key(key: Optional[str]):
    """Names the API key behind the enclosed calls, because Google's model limits are per key."""
    token = _KEY_IN_USE.set(key)
    try:
        yield
    finally:
        _KEY_IN_USE.reset(token)


def _key_name() -> str:
    """A short fingerprint of the API key in use (never the key itself)."""
    key = _KEY_IN_USE.get() or GLOBAL_KEY_POOL.get_active_key() or ""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _limit_name(model: str) -> str:
    return f"{_key_name()}:{model}" if model else ""


class ModelBusyError(TranscriptionError):
    """Raised when one model is at its own per-minute limit, so the caller can use another."""

    def __init__(self, model: str, wait_seconds: float) -> None:
        super().__init__(f"Model {model} is at its request limit for {wait_seconds:.0f}s")
        self.wait_seconds = wait_seconds


class GeminiRateLimiter:
    """
    Sliding-window rate limiter shared by transcription, summaries, caption translation and key checks.
    With shared=True the window is kept in SQLite so every worker process respects the same limit.
    """

    def __init__(self, default_rpm: int = 15, shared: bool = False) -> None:
        self._rpm: int = max(1, min(15, default_rpm))
        self._local_store = MemoryBudgetStore()
        self._store = SqliteBudgetStore() if shared else self._local_store
        self._queue_length: int = 0
        self._total_requests: int = 0
        self._last_error: Optional[str] = None
        self._last_error_time: Optional[float] = None
        self._used_up_until: Dict[str, float] = {}  # API key -> when its quota may be back

    @property
    def rpm(self) -> int:
        return self._rpm

    def update_rpm(self, new_rpm: int) -> None:
        self._rpm = max(1, min(15, int(new_rpm)))
        logger.info("GeminiRateLimiter: RPM updated to %s", self._rpm)

    def get_stats(self) -> Dict[str, Any]:
        try:
            recent_count = self._store.recent_count()
        except Exception as e:
            logger.warning("Shared Gemini budget unavailable for stats: %s", e)
            recent_count = self._local_store.recent_count()
        return {
            "max_rpm": self._rpm,
            "requests_this_minute": recent_count,
            "queue_length": self._queue_length,
            "total_requests": self._total_requests,
            "last_error": self._last_error,
            "last_error_time": self._last_error_time,
            "is_quota_exhausted": self._is_used_up(),
        }

    def record_error(self, err_msg: str) -> None:
        self._last_error = err_msg
        self._last_error_time = time.time()

    def _is_used_up(self) -> bool:
        return time.time() < self._used_up_until.get(_key_name(), 0)

    def set_quota_exhausted(self, duration_seconds: float = 3600.0) -> None:
        self._used_up_until[_key_name()] = time.time() + duration_seconds
        self.record_error("Gemini API daily/monthly quota exhausted")

    async def _reserve(self, model: str, waited: float) -> Tuple[float, bool]:
        args = (self._rpm, current_lane(), _limit_name(model), waited)
        if self._store is self._local_store:
            return self._local_store.reserve(*args)
        try:
            return await in_thread(self._store.reserve, *args)
        except Exception as e:
            logger.warning("Shared Gemini budget unavailable (%s); limiting this process only.", e)
            return self._local_store.reserve(*args)

    def model_busy(self, model: str) -> bool:
        """True while the model is at its own limit or cooling down."""
        try:
            return self._store.model_busy(_limit_name(model))
        except Exception:
            return False

    async def acquire(self, model: str = "", wait_for_model: bool = False) -> None:
        """Waits for a request slot. Raises ModelBusyError or QuotaExhaustedError if a model is blocked."""
        self._queue_length += 1
        started = time.monotonic()
        try:
            while True:
                wait, by_model = await self._reserve(model, time.monotonic() - started)
                if wait <= 0:
                    self._total_requests += 1
                    return
                if by_model and wait > MAX_MODEL_WAIT_SECONDS:
                    raise QuotaExhaustedError(
                        f"The daily limit of {model} is used up for another {wait / 3600:.1f}h"
                    )
                if by_model and not wait_for_model:
                    raise ModelBusyError(model, wait)
                # Wake up regularly: another process may have changed the budget.
                await asyncio.sleep(min(wait, 5.0))
        finally:
            self._queue_length = max(0, self._queue_length - 1)

    async def _learn_from_error(self, model: str, err: str) -> None:
        """Remembers a model's own per-minute or daily limit from Google's 429 reply."""
        if not model or "429" not in err:
            return
        rpm, delay = parse_model_limit(err)
        if rpm is None and delay is None:
            return
        try:
            await in_thread(self._store.learn, _limit_name(model), rpm, 5.0 if delay is None else delay)
        except Exception as e:
            logger.warning("Could not store the limit of %s: %s", model, e)

    async def execute_with_retry(
        self, func, *args, max_retries: int = 3, gemini_model: str = "",
        wait_for_model: bool = False, counted: bool = True, **kwargs,
    ):
        """
        Runs a Gemini call under the rate limiter, retrying 429 and transient 5xx errors with backoff.
        counted=False is for calls outside the generate quota, such as file uploads.
        """
        if self._is_used_up():
            raise QuotaExhaustedError("Gemini API quota is currently exhausted. Please try again later.")

        attempt = 0
        backoff_base = 2.0

        while attempt <= max_retries:
            if counted:
                await self.acquire(gemini_model, wait_for_model)

            try:
                if asyncio.iscoroutinefunction(func):
                    return await func(*args, **kwargs)
                return await asyncio.to_thread(func, *args, **kwargs)
            except Exception as e:
                await self._learn_from_error(gemini_model, str(e))
                err_str = str(e).lower()
                status_code = getattr(e, "code", None) or getattr(e, "status_code", None)

                is_rpm_limit = any(s in err_str for s in ("requests per minute", "perminute", "per_minute"))
                is_per_model_quota = "permodel" in err_str or "model:" in err_str

                if not is_rpm_limit and any(s in err_str for s in ("quota exceeded", "free_tier", "billing")):
                    if not is_per_model_quota:
                        self.set_quota_exhausted()
                    raise QuotaExhaustedError(f"Gemini API free tier quota exceeded: {e}") from e

                is_rate_limit = is_rpm_limit or status_code == 429 or any(
                    s in err_str for s in ("429", "resource_exhausted", "rate limit")
                )
                is_server_error = status_code in (500, 502, 503, 504) or any(
                    s in err_str for s in ("500", "502", "503", "504", "internal error", "service unavailable")
                )

                attempt += 1
                if attempt > max_retries or (not is_rate_limit and not is_server_error):
                    self.record_error(str(e))
                    raise

                delay = backoff_base * (2 ** (attempt - 1)) + random.uniform(0.5, 1.5)
                logger.warning("Gemini API transient error (%s). Retrying %s/%s in %.2fs...", e, attempt, max_retries, delay)
                await asyncio.sleep(delay)

        raise RateLimitExceededError("Gemini API call failed after maximum retries.")


GLOBAL_RATE_LIMITER = GeminiRateLimiter(default_rpm=15, shared=True)


def get_rate_limiter() -> GeminiRateLimiter:
    """Returns the shared rate limiter, synced with the latest RPM setting."""
    try:
        configured_rpm = int(get_setting("gemini_max_rpm", "15") or 15)
        if configured_rpm != GLOBAL_RATE_LIMITER.rpm:
            GLOBAL_RATE_LIMITER.update_rpm(configured_rpm)
    except Exception:
        pass
    return GLOBAL_RATE_LIMITER
