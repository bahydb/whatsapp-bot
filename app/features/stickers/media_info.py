"""Finds out what kind of picture or video a file is: does it move, how long, how big."""

import io
import logging
import shutil
import subprocess
from typing import List, Optional, Tuple

from PIL import Image

from app.features.stickers.limits import MIN_FRAME_DURATION_MS
from app.features.stickers.webp import read_blocks

logger = logging.getLogger("stickers")

VIDEO_ENDINGS = (".gif", ".mp4", ".mov", ".3gp", ".webm", ".avi", ".mkv")


def is_video_or_gif(mimetype: str, filename: Optional[str] = None) -> bool:
    kind = (mimetype or "").lower()
    return "gif" in kind or "video" in kind or (filename or "").lower().endswith(VIDEO_ENDINGS)


def is_animated_webp(data: bytes) -> bool:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP" or len(data) < 21:
        return False
    if (data[12:16] == b"VP8X" and data[20] & 0x02) or b"ANIM" in data:
        return True
    try:
        with Image.open(io.BytesIO(data)) as picture:
            return getattr(picture, "n_frames", 1) > 1
    except Exception:
        return False


def is_full_size(webp: bytes) -> bool:
    """Is one side of the sticker 512 pixels long, as WhatsApp wants it?"""
    try:
        with Image.open(io.BytesIO(webp)) as picture:
            return max(picture.size) >= 512
    except Exception:
        return True


def _frame_durations(webp: bytes) -> List[int]:
    """Returns how long each frame of a moving sticker is shown, in milliseconds."""
    return [
        int.from_bytes(content[12:15], "little")
        for name, content in read_blocks(webp) if name == b"ANMF" and len(content) >= 15
    ]


def check_min_frame_duration(webp: bytes, min_ms: int = MIN_FRAME_DURATION_MS) -> bool:
    """Is every frame shown long enough for all phones?"""
    return all(duration >= min_ms for duration in _frame_durations(webp))


def get_webp_duration_seconds(webp: bytes) -> float:
    return sum(_frame_durations(webp)) / 1000


def _ffprobe(path: str, *question: str) -> str:
    """Asks ffprobe something about a file. Returns "" when it does not know."""
    command = [shutil.which("ffprobe") or "ffprobe", "-v", "error", *question, path]
    try:
        return subprocess.run(command, capture_output=True, text=True, check=True, timeout=15).stdout.strip()
    except Exception as e:
        logger.warning("ffprobe could not read the file: %s", e)
        return ""


def get_video_duration_seconds(path: str) -> float:
    try:
        return float(_ffprobe(path, "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1"))
    except ValueError:
        return 0.0


def get_media_dimensions(path: str) -> Tuple[int, int]:
    """Returns (width, height), or (0, 0) when unknown."""
    answer = _ffprobe(path, "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0")
    try:
        width, height = answer.split("x")[:2]
        return int(width), int(height)
    except ValueError:
        return 0, 0


def has_audio_stream(path: str) -> bool:
    return "audio" in _ffprobe(path, "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0")
