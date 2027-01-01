"""Audio clean-up, length checks, pause detection and cutting long recordings into pieces."""

import os
import re
import shutil
import logging
import subprocess
from typing import List, Tuple, Optional

logger = logging.getLogger("transcription.audio")


class TranscriptionError(Exception):
    """Base exception for transcription errors."""
    pass


class RateLimitExceededError(TranscriptionError):
    """Raised when rate limit is exceeded after retries."""
    pass


class QuotaExhaustedError(TranscriptionError):
    """Raised when daily or account quota is exhausted."""
    pass


class AudioProcessingError(TranscriptionError):
    """Raised when ffmpeg or audio parsing fails."""
    pass


def get_audio_duration_seconds(file_path: str) -> float:
    """
    Uses ffprobe to extract the exact duration of an audio file in seconds.
    """
    if not file_path or not os.path.exists(file_path):
        return 0.0

    ffprobe = shutil.which("ffprobe") or "ffprobe"
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=15)
        out = res.stdout.strip()
        if out:
            return float(out)
    except Exception as e:
        logger.warning(f"ffprobe duration check failed for {file_path}: {e}")
    return 0.0


def preprocess_audio(input_path: str, output_path: str, fast: bool = False) -> bool:
    """
    Converts audio into 16 kHz mono MP3 (128 kbps) with a 3-stage speech enhancement filter chain:
    - highpass=f=80: removes low-frequency mic rumble and wind noise below 80 Hz
    - afftdn=nf=-25: applies FFT spectral denoising for background noise
    - loudnorm=I=-16:TP=-1.5:LRA=11: normalizes quiet or distant voice notes
    Preserves Arabic consonant formants, pharyngeal fricatives, and unvoiced plosives.
    fast=True uses one light filter and a smaller file, for long recordings.
    """
    from app.core.heavy import low_priority
    # Long recordings need more than the 30 seconds that suit a voice note.
    timeout = max(30.0, get_audio_duration_seconds(input_path) * 0.2)
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    filter_chains = [
        "highpass=f=80,afftdn=nf=-25,loudnorm=I=-16:TP=-1.5:LRA=11",
        "highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=11",
        None,
    ]
    if fast:
        filter_chains = ["highpass=f=80,dynaudnorm", None]
    for af_filter in filter_chains:
        cmd = [
            ffmpeg,
            "-y",
            "-i", input_path,
            "-vn",
            "-ar", "16000",
            "-ac", "1",
        ]
        if af_filter:
            cmd.extend(["-af", af_filter])
        cmd.extend([
            "-c:a", "libmp3lame",
            "-b:a", "48k" if fast else "128k",
            output_path,
        ])
        try:
            subprocess.run(low_priority(cmd), capture_output=True, text=True, check=True, timeout=timeout)
            if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
                return True
        except Exception as e:
            logger.warning(f"ffmpeg audio preprocessing with filter={af_filter!r} failed ({e}), trying fallback...")

    logger.error(f"All ffmpeg audio preprocessing attempts failed for {input_path}")
    return False


def detect_silence_split_points(
    audio_path: str,
    min_silence_duration: float = 0.4,
    silence_db: float = -30.0
) -> List[Tuple[float, float]]:
    """
    Runs ffmpeg silencedetect to detect pauses in speech.
    Returns a list of (start_seconds, end_seconds) silence intervals.
    """
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    cmd = [
        ffmpeg,
        "-i", audio_path,
        "-af", f"silencedetect=noise={silence_db}dB:d={min_silence_duration}",
        "-f", "null",
        "-"
    ]
    silence_ranges: List[Tuple[float, float]] = []
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        output = res.stderr

        current_start: Optional[float] = None
        for line in output.splitlines():
            if "silence_start:" in line:
                m = re.search(r"silence_start:\s*([0-9.]+)", line)
                if m:
                    current_start = float(m.group(1))
            elif "silence_end:" in line and current_start is not None:
                m = re.search(r"silence_end:\s*([0-9.]+)", line)
                if m:
                    end_val = float(m.group(1))
                    silence_ranges.append((current_start, end_val))
                    current_start = None
    except Exception as e:
        logger.warning(f"ffmpeg silencedetect failed: {e}")

    return silence_ranges


def split_audio_into_chunks(
    audio_path: str,
    temp_dir: str,
    target_chunk_sec: float = 55.0,
    max_chunk_sec: float = 60.0
) -> List[str]:
    """
    Splits audio into sequential chunks at silence boundaries when possible (for notes > 60s).
    Falls back to hard cuts at target_chunk_sec if no silence is found.
    Returns ordered list of chunk file paths.
    """
    duration = get_audio_duration_seconds(audio_path)
    if duration <= max_chunk_sec:
        return [audio_path]

    silences = detect_silence_split_points(audio_path)
    split_points: List[float] = [0.0]

    current_pos = 0.0
    while current_pos + target_chunk_sec < duration:
        target_split = current_pos + target_chunk_sec
        window_start = max(current_pos + 15.0, target_split - 15.0)
        window_end = min(duration, current_pos + max_chunk_sec)

        # Look for a silence interval that overlaps with [window_start, window_end]
        chosen_split = None
        for s_start, s_end in silences:
            mid = (s_start + s_end) / 2.0
            if window_start <= mid <= window_end:
                chosen_split = mid
                break

        if chosen_split is None:
            # Fallback: hard cut at target_split
            chosen_split = target_split

        split_points.append(chosen_split)
        current_pos = chosen_split

    if split_points[-1] < duration:
        split_points.append(duration)

    # Produce audio slices with ffmpeg
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    chunks: List[str] = []

    for i in range(len(split_points) - 1):
        start_t = split_points[i]
        end_t = split_points[i + 1]
        chunk_path = os.path.join(temp_dir, f"chunk_{i:03d}.mp3")

        cmd = [
            ffmpeg,
            "-y",
            "-ss", f"{start_t:.3f}",
            "-to", f"{end_t:.3f}",
            "-i", audio_path,
            "-ar", "16000",
            "-ac", "1",
            "-c:a", "libmp3lame",
            "-b:a", "128k",
            chunk_path
        ]
        try:
            subprocess.run(cmd, capture_output=True, check=True, timeout=30)
            if os.path.exists(chunk_path) and os.path.getsize(chunk_path) > 0:
                chunks.append(chunk_path)
        except Exception as e:
            logger.error(f"Failed to generate chunk {i}: {e}")

    return chunks if chunks else [audio_path]
