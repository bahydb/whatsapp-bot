"""How long and how big a sticker may be. The limits for animated stickers can be changed on the dashboard."""

from app.database import get_setting

SAFE_STICKER_BYTES = 485 * 1024  # WhatsApp refuses normal stickers above 500 KB
MIN_FRAME_DURATION_MS = 8  # faster animations do not play on iPhones
DEFAULT_MAX_SECONDS = 60
DEFAULT_MAX_BYTES = 980_000


def _number_setting(name: str, default: float, lowest: float, highest: float) -> float:
    try:
        return max(lowest, min(highest, float(get_setting(name) or default)))
    except ValueError:
        return default


def get_animated_sticker_max_duration() -> float:
    return _number_setting("sticker_max_duration", DEFAULT_MAX_SECONDS, 3.0, 60.0)


def get_animated_sticker_max_bytes() -> int:
    return int(_number_setting("sticker_max_bytes", DEFAULT_MAX_BYTES, 100_000, 1_500_000))
