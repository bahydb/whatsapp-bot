"""yt-dlp: the program that knows how to download from most video sites. Every site file starts it here."""

import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from app.features.downloads.common import ensure_whatsapp_compatible_mp4

_opening = threading.Lock()
VIDEO_ENDINGS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}


class QuietLogger:
    """Keeps yt-dlp from writing its own messages into our log."""

    def debug(self, message: str) -> None:
        pass

    info = warning = error = debug


def open_ytdlp(options: Dict[str, Any]):
    """
    Returns yt-dlp for a "with". The lock is for its plugins: it loads them the first time, and when two
    downloads do that at the same moment, a plugin can be missing until the bot starts again.
    """
    import yt_dlp  # needs a second to load, so only when somebody downloads something

    with _opening:
        return yt_dlp.YoutubeDL(options)


def add_deno_to_path() -> None:
    """yt-dlp needs the program "deno" for YouTube. Its installer puts it in the home folder."""
    folder = str(Path.home() / ".deno" / "bin")
    if os.path.isdir(folder) and folder not in os.environ.get("PATH", ""):
        os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"


def find_video(folder: str) -> Optional[str]:
    """Returns the finished video in this folder."""
    videos = sorted(file for file in Path(folder).iterdir() if file.is_file() and file.suffix.lower() in VIDEO_ENDINGS)
    return str(videos[0]) if videos else None


def run(url: str, folder: str, **options: Any) -> Optional[str]:
    """
    Downloads one video into the folder and makes it playable in WhatsApp.
    The options are those of yt-dlp; empty ones are left out. Raises an exception when it fails.
    """
    settings = {
        "outtmpl": os.path.join(folder, "raw_video.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "merge_output_format": "mp4",
        "socket_timeout": 25,
        **{name: value for name, value in options.items() if value},
    }
    with open_ytdlp(settings) as program:
        program.download([url])
    video = find_video(folder)
    return ensure_whatsapp_compatible_mp4(video, folder) if video else None
