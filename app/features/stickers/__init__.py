"""
Stickers: turns photos, videos, GIFs and other stickers into a WhatsApp sticker.

- command.py      understands "-sticker s r p" and the Arabic words and letters
- handler.py      answers the command, step by step
- photo.py        normal stickers
- animated.py     moving stickers
- sound.py        stickers with sound
- background.py   cuts the background away (background_worker.py does the work in its own process)
- metadata.py     the name written inside a sticker
- media_info.py, webp.py, limits.py   small helpers
"""

from app.core.config import DEFAULT_STICKER_PACK_AUTHOR
from app.database import get_setting
from app.features.stickers.metadata import has_whatsapp_metadata, inject_whatsapp_metadata


def add_our_name(webp: bytes) -> bytes:
    """Writes the pack name from the dashboard into a sticker that has no name yet."""
    if has_whatsapp_metadata(webp):
        return webp
    author = get_setting("sticker_pack_author", DEFAULT_STICKER_PACK_AUTHOR) or ""
    return inject_whatsapp_metadata(webp, get_setting("sticker_pack_name", "") or "", author)


from app.features.stickers.handler import answer  # noqa: E402  (the handler needs add_our_name)

__all__ = ["add_our_name", "answer"]
