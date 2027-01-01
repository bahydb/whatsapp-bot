"""Shared by all sites: which links and words we accept, and making a video that WhatsApp can play."""

import os
import re
import json
import shutil
import logging
import subprocess
from typing import Optional, Tuple

from PIL import Image

from app.core.heavy import low_priority
from app.core.text import INVISIBLE_CHARS, normalize_text
from app.bot_texts import detect_command_language, get_command_words, is_command_enabled

logger = logging.getLogger("video_downloader.common")

MAX_VIDEO_BYTES = 50 * 1024 * 1024
MAX_WITHOUT_CONVERTING = 45 * 1024 * 1024

# A video that must be converted becomes at most 720p. That is what WhatsApp itself calls "HD", and it is faster.
HD_SIZE = (
    "scale='min(iw,if(gt(iw,ih),1280,720))':'min(ih,if(gt(iw,ih),720,1280))'"
    ":force_original_aspect_ratio=decrease:force_divisible_by=2"
)


def _was_written(path: str) -> bool:
    """Returns True when ffmpeg produced a file with real video data in it."""
    return os.path.exists(path) and os.path.getsize(path) > 1000


def get_residential_proxy_url(proxy_host: str = "127.0.0.1", proxy_port: int = 10800) -> Optional[str]:
    """
    Checks if a local SOCKS5 proxy (e.g. residential SSH tunnel on 127.0.0.1:10800
    or Cloudflare WARP on 127.0.0.1:40000) is genuinely alive by completing a
    SOCKS5 greeting handshake, preventing hangs on half-dead zombie sockets.
    """
    import socket

    candidate_ports = [proxy_port]
    if proxy_port == 10800:
        candidate_ports.append(40000)

    for port in candidate_ports:
        try:
            with socket.create_connection((proxy_host, port), timeout=0.8) as sock:
                sock.settimeout(0.8)
                sock.sendall(b"\x05\x01\x00")
                resp = sock.recv(2)
                if resp == b"\x05\x00":
                    return f"socks5h://{proxy_host}:{port}"
        except Exception:
            continue
    return None


# Instagram: a reel or post, the short link of its "share" button, or one story (not a whole collection of old ones).
INSTAGRAM_PATH = (
    r"^/share/((reels?|p|tv)/)?[\w-]+/?|/(reels?|p|tv)/[\w-]+/?|^/stories/(?!highlights/)[\w.]+/\d+/?"
)

# The sites we download from: (site, its address, what the link of ONE video looks like there).
VIDEO_LINKS = (
    ("youtube", "youtube.com", r"^/shorts/[\w-]+"),
    ("youtube", "youtu.be", r"^/shorts/[\w-]+"),
    ("instagram", "instagram.com", INSTAGRAM_PATH),
    ("instagram", "instagr.am", INSTAGRAM_PATH),
    ("x", "twitter.com", r"/status/\d+"),
    ("x", "x.com", r"/status/\d+"),
    ("tiktok", "vm.tiktok.com", r"^/\w+"),
    ("tiktok", "vt.tiktok.com", r"^/\w+"),
    ("tiktok", "tiktok.com", r"/(video|v|photo)/\d+(\.html)?|^/t/\w+"),
)


def read_video_link(url: str) -> Tuple[str, str]:
    """
    Returns (site, clean link) for the link of one video, and ("", "") for every other link.

    Only the address at the start of the link counts. Otherwise a link like
    "http://127.0.0.1/?youtube.com/shorts/x" would let anybody open pages inside our own server.
    Helper addresses like fxtwitter.com or ddinstagram.com work: we open that video on the real site.
    """
    parts = re.match(r"https?://([a-z0-9.-]+)(/[^?#]*)", url or "", re.IGNORECASE)
    for site, address, video_path in VIDEO_LINKS if parts else ():
        host, path = parts[1].lower(), parts[2]
        video = re.search(video_path, path, re.ASCII | re.IGNORECASE)
        if video and host.endswith(address):
            host = host if host.endswith("." + address) else address
            return site, f"https://{host}{path[:video.end()]}"
    return "", ""


def find_first_valid_video_url(text: str) -> Optional[str]:
    """Returns the first link in this text that leads to a video we can download."""
    links = re.findall(r"https?://[^\s<>\"'()]+", text or "", re.IGNORECASE)
    return next((link for _, link in map(read_video_link, links) if link), None)


def _match_video_trigger(text: str, is_group: bool = False) -> Optional[str]:
    """
    Returns the language of the command word in this text ("ar" or "en"), or None when there is none.
    The word may stand before or after the link. Groups need the "-" in front of it: "- حملها".
    """
    if not text or not is_command_enabled("video_downloader"):
        return None
    text = re.sub(r"(?<!\S)ـ+", "-", INVISIBLE_CHARS.sub("", text))  # some keyboards have this line next to the "-"
    words = "|".join(map(re.escape, sorted(get_command_words("video_downloader"), key=len, reverse=True)))
    dash = "-+ ?" if is_group else "(?:-+ ?)?"
    found = re.search(rf"(?<!\S){dash}({words})(?!\w)", normalize_text(text)) if words else None
    return detect_command_language(found[1]) if found else None


def detect_video_trigger_lang(text: str, is_group: bool = False) -> str:
    """Returns 'en' if triggered via an English download keyword, else 'ar'."""
    return _match_video_trigger(text, is_group=is_group) or "ar"


def extract_single_valid_video_url(
    text: str, is_group: bool = False, quoted_text: Optional[str] = None
) -> Optional[str]:
    """
    Returns the link to download, or None when this is not a download command.
    It is the first link of a site we know, in the message itself or else in the message it replies to.
    """
    if not _match_video_trigger(text, is_group=is_group):
        return None

    # 1. Search in the command text itself first (link in same message)
    found_url = find_first_valid_video_url(text)
    if found_url:
        return found_url

    # 2. Fall back to quoted/replied text
    if quoted_text:
        return find_first_valid_video_url(quoted_text)

    return None


def is_video_download_trigger(
    text: str, is_group: bool = False, quoted_text: Optional[str] = None
) -> bool:
    """
    Checks if text triggers the video download command:
    Returns True if a valid download trigger keyword is present AND a supported
    video URL exists in either the message text itself or in the quoted text.
    """
    return bool(extract_single_valid_video_url(text, is_group=is_group, quoted_text=quoted_text))


def _is_ready_for_whatsapp(video: str) -> bool:
    """WhatsApp plays MP4 files with H.264 pictures and AAC sound (or no sound). Is this video one of them?"""
    command = ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,pix_fmt", "-of", "json", video]
    try:
        found = subprocess.run(command, capture_output=True, text=True, timeout=10)
        parts = json.loads(found.stdout).get("streams", [])
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        logger.warning("Could not look into the video: %s", e)
        return False
    picture = next((part for part in parts if part.get("codec_type") == "video"), {})
    sound = next((part for part in parts if part.get("codec_type") == "audio"), {"codec_name": "aac"})
    kinds = (picture.get("codec_name"), picture.get("pix_fmt"), sound.get("codec_name"))
    return video.lower().endswith(".mp4") and kinds == ("h264", "yuv420p", "aac")


def _run_ffmpeg(video: str, result: str, *options: str, timeout: int) -> bool:
    """Writes the result with "the beginning first" (faststart), so WhatsApp can show it at once."""
    command = low_priority(["ffmpeg", "-y", "-i", video, *options, "-movflags", "+faststart", result])
    try:
        done = subprocess.run(command, capture_output=True, timeout=timeout)
        return done.returncode == 0 and _was_written(result)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("ffmpeg could not write the video: %s", e)
        return False


def video_seconds(path: str) -> float:
    """How long is this video? 0 when that cannot be found out."""
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]
    try:
        return float(subprocess.run(command, capture_output=True, text=True, timeout=10).stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        logger.warning("Could not find out how long the video is: %s", e)
        return 0.0


def make_jpeg(path: str) -> None:
    """Rewrites a picture as JPEG when it is something else, because WhatsApp does not show every kind."""
    with Image.open(path) as picture:
        converted = None if picture.format == "JPEG" else picture.convert("RGB")
    if converted:
        converted.save(path, "JPEG", quality=92)


def ensure_whatsapp_compatible_mp4(raw_file: str, output_dir: str) -> str:
    """Returns a video that WhatsApp can play. It is converted only when that is necessary, because that is slow."""
    if not raw_file or not _was_written(raw_file) or not shutil.which("ffmpeg"):
        return raw_file
    result = os.path.join(output_dir, "whatsapp_compatible.mp4")
    is_big = os.path.getsize(raw_file) > MAX_WITHOUT_CONVERTING
    if not is_big and _is_ready_for_whatsapp(raw_file):
        if _run_ffmpeg(raw_file, result, "-c", "copy", timeout=15):
            return result
    convert = (
        "-vf", HD_SIZE, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "main", "-preset", "veryfast",
        "-crf", "26" if is_big else "24", "-c:a", "aac", "-b:a", "128k", "-threads", "4",
    )  # fmt: skip
    return result if _run_ffmpeg(raw_file, result, *convert, timeout=90) else raw_file
