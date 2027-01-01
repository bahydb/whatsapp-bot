"""
Keeps yt-dlp up to date. When YouTube changes something, only a new version can download again,
so the bot updates it by itself after such an error (at most every six hours).
"""

import logging
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict

from app.core.locks import COOKIE_OPS_LOCK_PATH, CrossProcessFileLock
from app.database import get_setting, set_setting
from app.features.downloads.youtube_health import is_outdated_error

logger = logging.getLogger("downloads")

HOURS_BETWEEN_UPDATES = 6


def get_installed_ytdlp_version() -> str:
    try:
        from yt_dlp.version import __version__
    except Exception:
        return "not_installed"
    return __version__


def _clear_ytdlp_cache() -> None:
    """Removes what yt-dlp remembers about the old YouTube player."""
    shutil.rmtree(Path.home() / ".cache" / "yt-dlp", ignore_errors=True)


def _restart_workers() -> bool:
    """Asks gunicorn to restart its workers one by one, so that they load the new version."""
    try:
        parent = os.getppid()
        if os.name == "nt" or parent <= 1 or "gunicorn" not in Path(f"/proc/{parent}/comm").read_text().lower():
            return False
        os.kill(parent, signal.SIGHUP)
    except OSError as e:
        logger.debug("Could not restart the workers: %s", e)
        return False
    logger.info("The workers restart to use the new yt-dlp")
    return True


def _python(*arguments: str, seconds: int) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *arguments], capture_output=True, text=True, timeout=seconds)


def update_without_lock(error: str = "", force: bool = False) -> Dict[str, Any]:
    """Like auto_update_ytdlp_if_needed, for callers that already hold the lock."""
    old = get_installed_ytdlp_version()
    if not force:
        if not is_outdated_error(error):
            return {"updated": False, "skipped": "not_extractor_error", "version": old}
        last = get_setting("youtube_last_ytdlp_update_ts", "") or ""
        if last.isdigit() and time.time() - int(last) < HOURS_BETWEEN_UPDATES * 3600:
            return {"updated": False, "skipped": "cooldown", "version": old}

    set_setting("youtube_last_ytdlp_update_ts", str(int(time.time())))
    logger.info("Updating yt-dlp, now %s", old)
    try:
        pip = _python("-m", "pip", "install", "--upgrade", "--quiet", "yt-dlp", seconds=120)
        _clear_ytdlp_cache()
        check = _python("-c", "import yt_dlp; print(yt_dlp.version.__version__)", seconds=15)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("Could not update yt-dlp: %s", e)
        return {"updated": False, "old_version": old, "new_version": old, "message": str(e)}

    new = (check.returncode == 0 and check.stdout.strip()) or old
    worked = pip.returncode == 0
    upgraded = worked and new != old
    if upgraded:
        message = f"yt-dlp updated cleanly ({old} -> {new})"
    elif worked:
        message = f"yt-dlp is already up to date ({new})"
    else:
        message = f"yt-dlp upgrade failed: {(pip.stderr or pip.stdout or '').strip()[:200]}"
    return {
        "updated": worked, "upgraded": upgraded, "old_version": old, "new_version": new,
        "reloaded": upgraded and _restart_workers(), "message": message,
    }


def auto_update_ytdlp_if_needed(error: str = "", force: bool = False) -> Dict[str, Any]:
    """Updates yt-dlp when this error means that it is too old. force=True: always."""
    with CrossProcessFileLock(COOKIE_OPS_LOCK_PATH):
        return update_without_lock(error, force)
