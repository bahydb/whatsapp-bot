"""The address that WAHA calls for every new message."""

import hmac
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app import whatsapp
from app.core.visitors import address_of, is_neighbour
from app.database import get_setting
from app.messages.router import process_incoming_message

logger = logging.getLogger("messages")
router = APIRouter()


def _is_from_waha(request: Request, body: bytes) -> bool:
    """Without this check, anybody on the internet could send commands in the name of the owner."""
    signature = request.headers.get("x-webhook-hmac")
    if signature:
        return hmac.compare_digest(signature.encode(), whatsapp.sign(body).encode())
    return get_setting("webhook_is_signed") != "1" and is_neighbour(request)


@router.post("/webhook")
async def handle_webhook(request: Request, background_tasks: BackgroundTasks):
    if not _is_from_waha(request, await request.body()):
        logger.warning("Refused a message that did not come from our WAHA (%s)", address_of(request))
        raise HTTPException(403, "Only WAHA may send messages")
    if get_setting("bot_enabled", "1") != "1":
        return {"status": "ok", "bot_enabled": False}
    try:
        event = await request.json()
    except ValueError:
        return {"status": "ok", "error": "invalid json"}
    # Answer WAHA at once and do the work afterwards, otherwise WAHA sends the message again.
    background_tasks.add_task(process_incoming_message, event)
    return {"status": "ok", "bot_enabled": True}
