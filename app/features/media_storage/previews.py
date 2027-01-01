"""Small copies of the pictures in the library. The dashboard shows them, so that it need not load full-size photos."""

import logging
from pathlib import Path
from typing import Optional
from uuid import uuid4

from PIL import Image, ImageOps

from app.core.config import ASSETS_DIR

logger = logging.getLogger("media_storage")

PREVIEWS_DIR = ASSETS_DIR / "previews"
SIZE = (320, 320)


def preview_path(filename: str) -> Path:
    return PREVIEWS_DIR / f"{filename}.webp"


def get_preview(filename: str) -> Optional[Path]:
    """Returns the small copy, and makes it the first time. None when there is no such picture."""
    original, preview = ASSETS_DIR / filename, preview_path(filename)
    if Path(filename).name != filename or not original.is_file():
        return None
    if not preview.exists():
        half_done = preview.with_suffix(f".{uuid4().hex}.part")  # somebody else may make the same one right now
        try:
            PREVIEWS_DIR.mkdir(exist_ok=True)
            with Image.open(original) as picture:
                picture.draft("RGB", SIZE)  # photos are read faster in a smaller size
                small = ImageOps.exif_transpose(picture)
                small.thumbnail(SIZE)
                small.convert("RGBA" if small.has_transparency_data else "RGB").save(half_done, "WEBP", quality=80)
            half_done.rename(preview)
        except Exception as e:  # not a picture, or a broken one
            half_done.unlink(missing_ok=True)
            if preview.exists():  # the other one was faster, and Windows does not put a file over it
                return preview
            logger.info("No preview for %s: %s", filename, e)
            return None
    return preview
