"""
Turns each supported kind of message into what Gemini needs to summarize it.
To support another kind, write one extractor and add it to EXTRACTORS.
"""

import io
import asyncio
import logging
import subprocess
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Dict, List

from PIL import Image, ImageChops, ImageOps, ImageStat

from app.features.stickers.media_info import has_audio_stream
from app.features.summaries.source import Target
from app.features.transcription import shared_cache
from app.features.transcription.audio import AudioProcessingError, get_audio_duration_seconds
from app.features.transcription.history import get_cached_transcript
from app.features.transcription.pipeline import (
    LightStrategy,
    MediaTooLongError,
    MediaTooShortError,
    transcribe_media_file,
)
from app.core.heavy import low_priority, run_heavy

logger = logging.getLogger("summarizer.content")

IMAGE_MAX_SIDE = 2048
FRAME_MAX_SIDE = 1024
MIN_FRAMES, MAX_FRAMES = 4, 10


class UnreadableMediaError(Exception):
    pass


@dataclass
class Content:
    kind: str
    text: str = ""
    """What was written (text message or caption)."""
    transcript: str = ""
    images: List[bytes] = field(default_factory=list)
    incomplete: bool = False


def _to_jpeg(image: Image.Image, max_side: int) -> bytes:
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
    image = image.convert("RGB")
    image.thumbnail((max_side, max_side), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return out.getvalue()


def load_image(path: str) -> bytes:
    try:
        with Image.open(path) as image:
            return _to_jpeg(image, IMAGE_MAX_SIDE)
    except Exception as e:
        raise UnreadableMediaError(f"Cannot open image: {e}") from e


def frame_times(duration: float) -> List[float]:
    """Evenly spread moments, one per 20 seconds within MIN_FRAMES..MAX_FRAMES."""
    count = max(MIN_FRAMES, min(MAX_FRAMES, round(duration / 20)))
    return [duration * (i + 0.5) / count for i in range(count)]


def extract_frames(path: str, duration: float) -> List[bytes]:
    """Still pictures from a video, without near-identical ones."""
    frames: List[bytes] = []
    previous = None
    for moment in frame_times(duration):
        cmd = low_priority([
            "ffmpeg", "-v", "error", "-threads", "1", "-ss", f"{moment:.2f}", "-i", path,
            "-frames:v", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3",
            "-vf", f"scale='min({FRAME_MAX_SIDE},iw)':-2", "-",
        ])
        try:
            data = subprocess.run(cmd, capture_output=True, timeout=30).stdout
            image = Image.open(io.BytesIO(data)).convert("RGB")
        except Exception as e:
            logger.warning(f"No frame at {moment:.1f}s: {e}")
            continue
        small = image.convert("L").resize((64, 64))
        if previous is None or ImageStat.Stat(ImageChops.difference(small, previous)).rms[0] > 6:
            frames.append(_to_jpeg(image, FRAME_MAX_SIDE))
            previous = small
    return frames


async def _speech(target: Target, path: str, temp_dir: str, max_seconds: float) -> tuple[str, bool]:
    """The transcript, reusing one that either command already made, and whether parts are missing."""
    cached = get_cached_transcript(target.message_id) or shared_cache.get("transcript_light", target.message_id)
    if cached:
        logger.info("Reusing an existing transcript for the summary.")
        return cached, False
    result = await transcribe_media_file(path, temp_dir, LightStrategy(), max_seconds)
    if result.text and not result.failed_parts:
        shared_cache.put("transcript_light", target.message_id, result.text)
    return result.text, bool(result.failed_parts)


async def from_text(target: Target, path: str, temp_dir: str, max_seconds: float) -> Content:
    return Content("text", text=target.text)


async def from_image(target: Target, path: str, temp_dir: str, max_seconds: float) -> Content:
    return Content("image", text=target.text, images=[await run_heavy(load_image, path)])


async def from_audio(target: Target, path: str, temp_dir: str, max_seconds: float) -> Content:
    transcript, incomplete = await _speech(target, path, temp_dir, max_seconds)
    return Content("audio", text=target.text, transcript=transcript, incomplete=incomplete)


async def from_video(target: Target, path: str, temp_dir: str, max_seconds: float) -> Content:
    duration = await asyncio.to_thread(get_audio_duration_seconds, path)
    if duration <= 0:
        raise UnreadableMediaError("Cannot read the video")
    if duration > max_seconds:
        raise MediaTooLongError(duration, max_seconds)

    async def speech() -> tuple[str, bool]:
        if not await asyncio.to_thread(has_audio_stream, path):
            return "", False
        try:
            return await _speech(target, path, temp_dir, max_seconds)
        except (AudioProcessingError, MediaTooShortError):
            return "", False

    frames, spoken = await asyncio.gather(
        run_heavy(extract_frames, path, duration), speech(), return_exceptions=True
    )
    if isinstance(frames, BaseException):
        logger.warning(f"Frame extraction failed: {frames}")
        frames = []
    if isinstance(spoken, BaseException):
        # The pictures alone would silently miss everything that was said.
        raise spoken
    return Content("video", target.text, spoken[0], frames, spoken[1])


EXTRACTORS: Dict[str, Callable[[Target, str, str, float], Awaitable[Content]]] = {
    "text": from_text,
    "image": from_image,
    "audio": from_audio,
    "video": from_video,
}
