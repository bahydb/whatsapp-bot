"""
Makes a moving sticker from a video, a GIF or another moving sticker.

WhatsApp accepts only small files. So we try good quality first and then smaller and smaller
versions until one fits. Only when even the smallest one is too big, the end is cut off.
"""

import io
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageSequence

from app.database import get_setting
from app.features.stickers.limits import get_animated_sticker_max_bytes, get_animated_sticker_max_duration
from app.features.stickers.media_info import (
    get_media_dimensions,
    get_video_duration_seconds,
    get_webp_duration_seconds,
)
from app.features.stickers.metadata import inject_whatsapp_metadata
from app.features.stickers.photo import is_cutout_sticker
from app.features.stickers.sound import extract_sticker_audio_ogg, sound_hash

logger = logging.getLogger("stickers")


@dataclass(frozen=True)
class Quality:
    size: int  # width and height in pixels
    fps: int  # pictures per second
    quality: int
    compression: int = 4


# From the best picture to the smallest file.
QUALITIES = (
    Quality(512, 14, 55),
    Quality(512, 12, 45),
    Quality(448, 12, 45),
    Quality(384, 12, 42),
    Quality(320, 10, 40),
    Quality(256, 10, 38),
    Quality(256, 8, 32, 5),
    Quality(256, 6, 28, 5),
)


@dataclass
class Source:
    """The video we make a sticker from."""

    ffmpeg_input: List[str]
    seconds: float
    width: int = 0
    height: int = 0
    is_cutout: bool = False


def _first_quality(seconds: float) -> int:
    """Long videos never fit in the best quality: start further down the list to save time."""
    if seconds <= 8:
        return 0
    if seconds <= 14:
        return 3
    return 4 if seconds <= 21 else 5


def open_sticker(data: bytes, folder: str) -> Source:
    """ffmpeg cannot read moving stickers, so every frame is saved as a picture first."""
    with Image.open(io.BytesIO(data)) as sticker:
        frames = getattr(sticker, "n_frames", 1)
        seconds = get_webp_duration_seconds(data) or frames * 0.1
        source = Source(
            ["-framerate", f"{min(60, frames / seconds):.3f}", "-i", os.path.join(folder, "frame_%05d.png")],
            seconds,
            *sticker.size,
            is_cutout_sticker(sticker),
        )
        for number, frame in enumerate(ImageSequence.Iterator(sticker)):
            frame.convert("RGBA").save(os.path.join(folder, f"frame_{number:05d}.png"))
    return source


def _open_video(path: str) -> Source:
    source = Source(["-i", path], get_video_duration_seconds(path), *get_media_dimensions(path))
    if path.endswith(".gif"):
        try:
            with Image.open(path) as gif:
                source.is_cutout = is_cutout_sticker(gif.convert("RGBA"))
        except Exception as e:
            logger.debug("Could not check if the GIF is transparent: %s", e)
    return source


def _picture_filter(source: Source, quality: Quality, blur: bool) -> str:
    """Tells ffmpeg how to make every frame square."""
    size, fps = quality.size, quality.fps
    if source.is_cutout or not blur:
        return (
            f"fps={fps},scale={size}:{size}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={size}:{size}:(ow-iw)/2:(oh-ih)/2:color=0x00000000,format=rgba"
        )
    if source.width and source.height and abs(source.width - source.height) <= 4:
        return f"fps={fps},scale={size}:{size}:flags=lanczos,format=rgba"
    strength = "12:6" if size >= 384 else "6:3"
    return (
        "split=2[bg][fg];"
        f"[bg]scale={size}:{size}:force_original_aspect_ratio=increase,crop={size}:{size},"
        f"boxblur={strength},eq=brightness=-0.08[blurred];"
        f"[fg]scale={size}:{size}:force_original_aspect_ratio=decrease[sharp];"
        f"[blurred][sharp]overlay=(W-w)/2:(H-h)/2,fps={fps},format=rgba"
    )


def _encode(source: Source, quality: Quality, seconds: float, blur: bool, target: str) -> Optional[bytes]:
    """Makes one version of the sticker."""
    command = [
        shutil.which("ffmpeg") or "ffmpeg", "-y", *source.ffmpeg_input, "-t", f"{seconds:.2f}",
        "-vf", _picture_filter(source, quality, blur),
        "-c:v", "libwebp", "-lossless", "0", "-compression_level", str(quality.compression),
        "-q:v", str(quality.quality), "-loop", "0", "-an", "-fps_mode", "passthrough", "-threads", "4", target,
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=45)
        if result.returncode != 0:
            logger.error("ffmpeg could not make the sticker: %s", result.stderr)
            return None
        with open(target, "rb") as file:
            data = file.read()
    except (OSError, subprocess.SubprocessError) as e:
        logger.error("ffmpeg could not make the sticker: %s", e)
        return None
    logger.info("Sticker with %s for %.1fs: %.0f KB", quality, seconds, len(data) / 1024)
    return data


def _make_it_fit(
    encode: Callable[[Quality, float], Optional[bytes]], seconds: float, longest_side: int, limit: int
) -> Tuple[Optional[bytes], float]:
    """Tries smaller and smaller versions. Returns the best one and how many seconds it shows."""
    qualities = [q for q in QUALITIES if not (0 < longest_side <= 384 and q.size >= 448)]  # never enlarge small ones
    first = position = next(i for i, q in enumerate(qualities) if QUALITIES.index(q) >= _first_quality(seconds))
    best: Optional[bytes] = None

    while position < len(qualities):
        data = encode(qualities[position], seconds)
        if not data:
            position += 1
            continue
        if best is None or len(data) < len(best):
            best = data
        if len(data) <= limit:
            if position == first > 0 and len(data) <= limit / 2:  # a lot of room left: try a sharper one
                sharper = encode(qualities[max(0, first - 2)], seconds)
                if sharper and len(sharper) <= limit:
                    best = sharper
            return best, seconds
        much_too_big = len(data) > 1.8 * limit and position + 2 < len(qualities)
        position += 2 if much_too_big else 1

    # Even the smallest version is too big: cut the end off.
    shown = seconds
    guess = round(seconds * (limit / len(best)) * 0.94 if best else seconds * 0.75, 1)
    guess = max(3.0, min(round(seconds - 0.5, 1), guess))
    for shorter in dict.fromkeys((guess, round(guess * 0.82, 1), round(guess * 0.62, 1), min(seconds, 4.0))):
        data = encode(QUALITIES[-1], shorter) if 3.0 <= shorter < seconds else None
        if data and (best is None or len(data) < len(best)):
            best, shown = data, shorter
        if data and len(data) <= limit:
            break
    return best, shown


def make_animated_sticker(
    media_bytes: bytes,
    ext: str = ".mp4",
    pack_name: str = "",
    author: str = "",
    sticker_blur_enabled: Optional[bool] = None,
    want_sound: bool = False,
) -> Tuple[Optional[bytes], Optional[str], Dict[str, Any]]:
    """Returns (the sticker or None, the reason if it failed, details such as the seconds cut off)."""
    if sticker_blur_enabled is None:
        sticker_blur_enabled = get_setting("sticker_blur_enabled", "1") == "1"

    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, f"input{ext.lower()}")
        with open(path, "wb") as file:
            file.write(media_bytes)

        is_sticker = ext.lower() == ".webp" or media_bytes[:4] == b"RIFF"
        try:
            source = open_sticker(media_bytes, folder) if is_sticker else _open_video(path)
        except Exception as e:
            logger.error("Could not read the frames of the sticker: %s", e)
            source = _open_video(path)

        longest = get_animated_sticker_max_duration()
        total = source.seconds if source.seconds > 0 else min(10.0, longest)
        target = os.path.join(folder, "output.webp")
        sticker, shown = _make_it_fit(
            lambda quality, seconds: _encode(source, quality, seconds, sticker_blur_enabled, target),
            min(total, longest), max(source.width, source.height), get_animated_sticker_max_bytes(),
        )
        if not sticker:
            return None, "Conversion failed", {}
        ogg = extract_sticker_audio_ogg(path, shown) if want_sound and not is_sticker else None

    sound_sha256 = sound_hash(ogg) if ogg else None
    sticker = inject_whatsapp_metadata(sticker, pack_name, author, sound_sha256=sound_sha256)
    cut = max(0.0, round(total - shown, 1))
    return sticker, None, {
        "original_duration": round(total, 1),
        "used_duration": round(shown, 1),
        "cut_duration": cut,
        "was_trimmed": cut >= 0.5,
        "size_bytes": len(sticker),
        "has_audio": bool(ogg),
        "audio_ogg": ogg,
        "sound_sha256": sound_sha256,
    }
