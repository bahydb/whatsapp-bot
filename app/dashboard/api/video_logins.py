"""The YouTube and Instagram logins (cookies) that the downloads use, and updating yt-dlp."""

import asyncio
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.core.auth import require_auth
from app.database import get_setting
from app.features.downloads import instagram_login, youtube_cookies, youtube_login
from app.features.downloads.youtube_browser import get_browser_status
from app.features.downloads.ytdlp_update import auto_update_ytdlp_if_needed, get_installed_ytdlp_version

router = APIRouter(prefix="/api/settings", tags=["video logins"], dependencies=[Depends(require_auth)])


def describe_video_logins() -> Dict[str, Any]:
    """The cookies themselves are secret and are never sent to the browser."""
    return {
        "has_youtube_cookies": bool((get_setting("youtube_cookies", "") or "").strip()),
        "youtube_cookie_status": get_setting("youtube_cookie_status", "missing"),
        "youtube_last_refresh_at": get_setting("youtube_last_refresh_at", ""),
        "youtube_last_export_at": get_setting("youtube_last_export_at", ""),
        "youtube_consecutive_failures": int(get_setting("youtube_consecutive_failures", "0") or 0),
        "youtube_last_error": get_setting("youtube_last_error", "") or "",
        "youtube_browser": get_browser_status(),
        "ytdlp_version": get_installed_ytdlp_version(),
        **instagram_login.describe_login(),
    }


async def _read_cookies(file: UploadFile) -> str:
    text = (await file.read()).decode("utf-8", errors="replace").strip()
    if not any(line.strip() and not line.startswith("# ") for line in text.splitlines()):
        raise HTTPException(400, "This file has no cookies in it")
    return text


@router.post("/upload-cookies")
async def upload_youtube_cookies(file: UploadFile = File(...)):
    if not youtube_cookies.save_youtube_cookies(await _read_cookies(file), force=True):
        raise HTTPException(400, "These are not valid YouTube cookies")
    return {"message": "Cookies uploaded successfully", "has_youtube_cookies": True}


@router.post("/clear-cookies")
def clear_youtube_cookies():
    youtube_cookies.clear_youtube_cookies()
    return {"message": "YouTube cookies cleared successfully", "has_youtube_cookies": False}


@router.post("/refresh-youtube-cookies")
async def refresh_youtube_cookies():
    return await asyncio.to_thread(youtube_login.refresh_youtube_cookies)


class InstagramLogin(BaseModel):
    login: str  # the value of the cookie "sessionid", or a whole cookies.txt


# The answer {"status": …} is one of the words in features/downloads/instagram_login.py. The page has a text for each.
@router.post("/instagram/log-in")
def log_in_to_instagram(new: InstagramLogin):
    return {"status": instagram_login.log_in(new.login)}


@router.post("/instagram/check")
def check_instagram_login():
    return {"status": instagram_login.refresh_instagram_cookies()}


@router.post("/instagram/log-out")
def log_out_of_instagram():
    instagram_login.log_out()
    return {"status": "guest"}


@router.post("/update-ytdlp")
async def update_ytdlp():
    return await asyncio.to_thread(auto_update_ytdlp_if_needed, force=True)
