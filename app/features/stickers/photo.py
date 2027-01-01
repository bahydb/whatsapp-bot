"""Makes a normal (not moving) sticker from a photo."""

import io
from typing import Optional

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from app.database import get_setting
from app.features.stickers.limits import SAFE_STICKER_BYTES
from app.features.stickers.metadata import inject_whatsapp_metadata

SIZE = 512
LANCZOS = Image.Resampling.LANCZOS


def is_cutout_sticker(picture: Image.Image) -> bool:
    """Is the background transparent? Then the sticker must not get a blurred background."""
    if picture.mode not in ("RGBA", "LA") or 0 in picture.size:
        return False
    alpha = picture.getchannel("A")
    if alpha.getextrema()[0] >= 250:
        return False
    right, bottom = picture.width - 1, picture.height - 1
    clear_corners = sum(alpha.getpixel(corner) < 30 for corner in ((0, 0), (right, 0), (0, bottom), (right, bottom)))
    clear_share = sum(alpha.histogram()[:64]) / (picture.width * picture.height)
    return clear_corners >= 2 or clear_share > 0.15


def fills_the_sticker(webp: bytes) -> bool:
    """Is this sticker already 512x512 pixels, without a wide empty border?"""
    try:
        with Image.open(io.BytesIO(webp)) as picture:
            width, height = picture.size
            left, top, right, bottom = picture.convert("RGBA").getbbox() or (0, 0, width, height)
    except Exception:
        return True
    return (width, height) == (SIZE, SIZE) and width - (right - left) <= 30 and height - (bottom - top) <= 30


def _scaled(picture: Image.Image, scale: float, method=LANCZOS) -> Image.Image:
    return picture.resize((max(1, round(picture.width * scale)), max(1, round(picture.height * scale))), method)


def _crop_empty_border(picture: Image.Image) -> Image.Image:
    box = picture.getbbox()
    if box and box[2] - box[0] > 10 and box[3] - box[1] > 10:
        return picture.crop(box)
    return picture


def _on_transparent(picture: Image.Image) -> Image.Image:
    picture = _scaled(picture, SIZE / max(picture.size))
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    # Copied as it is: using the picture as its own mask would darken soft edges.
    canvas.paste(picture, ((SIZE - picture.width) // 2, (SIZE - picture.height) // 2))
    return canvas


def _on_blurred_copy(picture: Image.Image) -> Image.Image:
    """Fills the empty sides of a tall or wide photo with a dark, blurred copy of itself."""
    back = _scaled(picture, SIZE / min(picture.size), Image.Resampling.BILINEAR)
    left, top = (back.width - SIZE) // 2, (back.height - SIZE) // 2
    back = back.crop((left, top, left + SIZE, top + SIZE)).filter(ImageFilter.GaussianBlur(radius=22))
    canvas = ImageEnhance.Brightness(back.convert("RGB")).enhance(0.72).convert("RGBA")
    front = _scaled(picture, SIZE / max(picture.size))
    canvas.paste(front, ((SIZE - front.width) // 2, (SIZE - front.height) // 2), front)
    return canvas


def _save_small_enough(canvas: Image.Image) -> bytes:
    # Method 6 looks the same but needs about 6 seconds instead of 0.1 for a transparent sticker.
    for quality in (95, 90, 85, 80, 75, 65, 55, 45, 35):
        file = io.BytesIO()
        canvas.save(file, format="WEBP", quality=quality, method=4)
        if file.tell() <= SAFE_STICKER_BYTES:
            break
    return file.getvalue()


def make_static_sticker(
    image_bytes: bytes, pack_name: str = "", author: str = "", sticker_blur_enabled: Optional[bool] = None
) -> bytes:
    """Returns the finished sticker: 512x512 pixels, small enough, with our name inside."""
    with Image.open(io.BytesIO(image_bytes)) as photo:
        picture = ImageOps.exif_transpose(photo).convert("RGBA")
    if sticker_blur_enabled is None:
        sticker_blur_enabled = get_setting("sticker_blur_enabled", "1") == "1"

    if is_cutout_sticker(picture):
        canvas = _on_transparent(_crop_empty_border(picture))
    elif abs(picture.width - picture.height) <= 4:
        canvas = picture.resize((SIZE, SIZE), LANCZOS)
    elif sticker_blur_enabled:
        canvas = _on_blurred_copy(picture)
    else:
        canvas = _on_transparent(picture)
    return inject_whatsapp_metadata(_save_small_enough(canvas), pack_name, author)
