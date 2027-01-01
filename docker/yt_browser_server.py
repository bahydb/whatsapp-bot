"""
Minimal internal HTTP control plane for the dedicated `yt-browser` container.
Exposes Chromium/Xvfb/x11vnc lifecycle + static noVNC assets to the `bot` service.
"""

import mimetypes
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.features.downloads.browser_cookies import refresh_and_export_cookies_from_profile
from app.features.downloads.youtube_browser import (
    NOVNC_ROOT,
    forget_login,
    get_browser_capabilities,
    is_live_login_active,
    reap_expired_live_session,
    start_live_login,
    stop_live_login,
)

app = FastAPI(title="WAHA YouTube Browser Microservice", version="1.0.0")


class RefreshRequest(BaseModel):
    wait_seconds: float = 7.0


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/capabilities")
def capabilities():
    return get_browser_capabilities()


@app.get("/status")
def status():
    reap_expired_live_session()
    return {"active": is_live_login_active(), **get_browser_capabilities()}


@app.post("/start")
def start():
    try:
        return start_live_login()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/stop")
def stop():
    return stop_live_login()


@app.post("/refresh")
def refresh(req: RefreshRequest):
    return refresh_and_export_cookies_from_profile(wait_seconds=req.wait_seconds)


@app.post("/forget")
def forget():
    forget_login()
    return {"ok": True}


@app.get("/novnc/{asset_path:path}")
def novnc_asset(asset_path: str):
    clean_rel = (asset_path or "vnc.html").lstrip("/")
    if not clean_rel or ".." in Path(clean_rel).parts:
        raise HTTPException(status_code=400, detail="Invalid asset path")

    root_resolved = NOVNC_ROOT.resolve()
    target = (root_resolved / clean_rel).resolve()
    if not target.is_relative_to(root_resolved):
        raise HTTPException(status_code=403, detail="Access denied")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")

    suffix = target.suffix.lower()
    media_type = "application/javascript" if suffix in (".js", ".mjs") else (mimetypes.guess_type(str(target))[0] or None)
    return FileResponse(str(target), media_type=media_type)
