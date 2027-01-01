"""The WhatsApp connection: is it working, scan the QR code, start, stop and restart it."""

import base64
from typing import Any, Awaitable, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse

from app import whatsapp
from app.core.auth import require_auth
from app.core.config import WAHA_SESSION, WAHA_WEBHOOK_URL
from app.dashboard.page import page_version
from app.database import get_setting

router = APIRouter(prefix="/api/waha", tags=["waha"], dependencies=[Depends(require_auth)])


def _session_name() -> str:
    return get_setting("waha_session", WAHA_SESSION) or WAHA_SESSION


async def _ask_waha(work: Awaitable) -> Any:
    """Waits for the answer of WAHA. A refusal becomes an error, so the page does not call it a success."""
    try:
        answer = await work
    except (httpx.HTTPError, ConnectionError) as e:
        raise HTTPException(502, f"WAHA does not answer: {e}") from e
    if answer and answer["status_code"] >= 400:
        reason = answer["data"].get("message") if isinstance(answer["data"], dict) else ""
        raise HTTPException(502, f"WAHA refused: {reason or answer['status_code']}")
    return answer


@router.get("/status")
async def get_whatsapp_status() -> Dict[str, Any]:
    found = await whatsapp.get_sessions()
    session = found.get("target_session") or {}
    me = session.get("me") or {}
    return {
        "online": found["online"],
        "status": (session.get("status") or found["status"]).upper(),
        "session_name": session.get("name") or _session_name(),
        "phone": str(me.get("id") or "").split("@")[0],
        "push_name": me.get("pushName") or "",
        "engine": (session.get("engine") or {}).get("engine", "WEBJS"),
        "page_version": page_version(),  # an open page loads itself again after an update
    }


@router.get("/qr")
async def get_qr_picture(session: Optional[str] = None) -> Response:
    qr = await whatsapp.get_qr_code(session or _session_name())
    if qr.get("image_bytes"):
        return Response(
            qr["image_bytes"], media_type=qr.get("content_type", "image/png"), headers={"Cache-Control": "no-store"}
        )
    error = qr.get("error", "QR code is not currently available")
    return JSONResponse({"success": False, "status": "STOPPED", "error": error}, status_code=qr.get("status_code", 400))


@router.get("/qr-data")
async def get_qr_data(session: Optional[str] = None) -> Dict[str, Any]:
    """The QR code as a "data:" address, which the page can put straight into a picture."""
    status = (await whatsapp.get_sessions())["status"]
    if status == "WORKING":
        return {"success": True, "status": status, "message": "WhatsApp is already connected and authenticated."}
    qr = await whatsapp.get_qr_code(session or _session_name())
    if qr.get("image_bytes"):
        picture = base64.b64encode(qr["image_bytes"]).decode("ascii")
        address = f"data:{qr.get('content_type', 'image/png')};base64,{picture}"
        return {"success": True, "status": "SCAN_QR_CODE", "data_url": address}
    error = qr.get("error", "QR code is not available. Please ensure session is running.")
    return {"success": False, "status": status, "error": error}


@router.post("/session/start")
async def start_session():
    return await _ask_waha(whatsapp.start_session(_session_name()))


@router.post("/session/stop")
async def stop_session():
    return await _ask_waha(whatsapp.stop_session(_session_name()))


@router.post("/session/restart")
async def restart_session():
    return await _ask_waha(whatsapp.restart_session(_session_name()))


@router.post("/sync-webhook")
async def sync_webhook():
    """Tells WAHA again where to send new messages, like the bot does when it starts."""
    await _ask_waha(whatsapp.connect_webhook(WAHA_WEBHOOK_URL, _session_name(), always=True))
    return {"success": True, "webhook_url": WAHA_WEBHOOK_URL}
