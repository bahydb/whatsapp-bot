"""
The live browser on the dashboard for logging in to YouTube.

The real browser runs on the server. noVNC shows its screen in the dashboard, and the websocket
below carries the picture, the mouse and the keyboard.
"""

import asyncio
import logging
import mimetypes
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket
from fastapi.responses import FileResponse

from app.core.auth import get_session_user, require_auth
from app.core.config import SESSION_COOKIE_NAME, YT_BROWSER_URL, YT_BROWSER_VNC_HOST, YT_BROWSER_VNC_PORT
from app.features.downloads import youtube_browser as browser
from app.features.downloads.youtube_login import finish_live_login

logger = logging.getLogger("youtube_browser")

router = APIRouter(prefix="/api/settings/youtube-browser", tags=["youtube browser"])
logged_in = [Depends(require_auth)]


@router.get("/status", dependencies=logged_in)
def get_status():
    return browser.get_browser_status()


@router.post("/start", dependencies=logged_in)
async def start():
    try:
        return await asyncio.to_thread(browser.start_live_login)
    except Exception as e:
        logger.error("Could not start the YouTube browser: %s", e)
        raise HTTPException(503, str(e)) from e


@router.post("/finish", dependencies=logged_in)
async def finish():
    """Closes the browser and keeps the login for the downloads."""
    try:
        return await asyncio.to_thread(finish_live_login)
    except Exception as e:
        logger.error("Could not finish the YouTube login: %s", e)
        raise HTTPException(500, str(e)) from e


@router.post("/stop", dependencies=logged_in)
async def stop():
    return await asyncio.to_thread(browser.stop_live_login)


@router.get("/novnc/{path:path}", dependencies=logged_in)
async def get_viewer_file(path: str):
    """Sends a file of the noVNC viewer: from this computer, or from the separate browser container."""
    path = path.lstrip("/") or "vnc.html"
    folder = browser.NOVNC_ROOT.resolve()
    file = (folder / path).resolve()
    if ".." in Path(path).parts or not file.is_relative_to(folder):
        raise HTTPException(400, "Invalid asset path")
    is_script = file.suffix.lower() in (".js", ".mjs")
    media_type = "application/javascript" if is_script else mimetypes.guess_type(path)[0]
    if file.is_file():
        return FileResponse(str(file), media_type=media_type)

    if YT_BROWSER_URL:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                answer = await client.get(f"{YT_BROWSER_URL}/novnc/{path}")
            if answer.status_code == 200:
                return Response(answer.content, media_type=media_type or answer.headers.get("content-type"))
        except httpx.HTTPError as e:
            logger.warning("The browser container did not send %s: %s", path, e)
    raise HTTPException(404, "Asset not found")


@router.websocket("/ws")
async def carry_screen(websocket: WebSocket):
    """Connects noVNC in the dashboard with the screen of the browser on the server."""
    if not get_session_user(websocket.cookies.get(SESSION_COOKIE_NAME)):
        await websocket.close(code=1008)
        return
    host, port = (YT_BROWSER_VNC_HOST, YT_BROWSER_VNC_PORT) if YT_BROWSER_URL else ("127.0.0.1", browser.LIVE_VNC_PORT)
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=3.0)
    except (OSError, asyncio.TimeoutError) as e:
        logger.warning("The screen of the YouTube browser is not available: %s", e)
        await websocket.close(code=1011)
        return
    protocols = websocket.headers.get("sec-websocket-protocol", "").lower().replace(" ", "").split(",")
    await websocket.accept(subprotocol="binary" if "binary" in protocols else None)

    async def to_browser() -> None:
        while True:
            writer.write(await websocket.receive_bytes())
            await writer.drain()

    async def to_dashboard() -> None:
        while chunk := await reader.read(65536):
            await websocket.send_bytes(chunk)

    tasks = [asyncio.create_task(to_browser()), asyncio.create_task(to_dashboard())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)  # one side closed the connection
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        writer.close()
        try:
            await websocket.close()
        except RuntimeError:
            pass  # the dashboard closed it already
