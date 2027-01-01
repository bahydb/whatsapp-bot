"""
Lets your own website tell you in WhatsApp that a customer wrote a new support ticket.

The website calls POST /api/notify/new-ticket and sends the secret from .env (TICKET_NOTIFY_SECRET)
in the header "X-Notify-Secret". Without that secret in .env the address is switched off.
"""

import logging
import secrets
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request

from app import whatsapp
from app.core.auth import require_auth
from app.core.config import DEFAULT_ADMIN_PHONE, DEFAULT_TICKET_ALERT_MESSAGE, get_secret
from app.core.phones import get_command_allowed_numbers_list, normalize_phone
from app.dashboard.api.settings_table import read_setting
from app.database import get_setting

logger = logging.getLogger("ticket_alerts")

router = APIRouter(tags=["ticket alerts"])

TICKET_ALERT_MESSAGE = DEFAULT_TICKET_ALERT_MESSAGE


def _people_to_tell() -> List[str]:
    """Returns the numbers from the dashboard. When there are none: the owner."""
    owner = normalize_phone(get_setting("admin_phone_number", DEFAULT_ADMIN_PHONE) or "")
    return get_command_allowed_numbers_list(read_setting("ticket_alert_numbers")) or [owner][: bool(owner)]


async def _tell(people: List[str]) -> Dict[str, List[Any]]:
    sent, failed = [], []
    for phone in people:
        try:
            answer = await whatsapp.send_text(f"{phone}@c.us", TICKET_ALERT_MESSAGE)
        except Exception as e:
            logger.error("Could not send the ticket alert to %s: %s", phone, e)
            answer = {"error": str(e)}
        if answer.get("status_code") in (200, 201):
            sent.append(phone)
        else:
            failed.append({"number": phone, "error": answer})
    return {"sent": sent, "failed": failed}


@router.post("/api/notify/new-ticket")
async def notify_new_ticket(request: Request):
    secret = get_secret("TICKET_NOTIFY_SECRET")
    given = request.headers.get("X-Notify-Secret", "").strip()
    if not secret or not secrets.compare_digest(given.encode(), secret.encode()):
        raise HTTPException(401, "Unauthorized")

    people = _people_to_tell()
    if not read_setting("ticket_alerts_enabled") or not people:
        reason = "no_recipients" if read_setting("ticket_alerts_enabled") else "ticket_alerts_disabled"
        return {"status": "skipped", "reason": reason, "sent": [], "failed": []}
    result = await _tell(people)
    if not result["sent"]:
        raise HTTPException(502, f"All ticket alerts failed: {result['failed']}")
    return {"status": "sent", "recipients": people, **result}


@router.post("/api/settings/test-ticket-alert", dependencies=[Depends(require_auth)])
async def test_ticket_alert():
    people = _people_to_tell()
    if not people:
        raise HTTPException(400, "No ticket alert phone numbers configured.")
    result = await _tell(people)
    if not result["sent"]:
        raise HTTPException(502, f"Failed to send test alert: {result['failed']}")
    return {"message": f"Test ticket alert sent to {len(result['sent'])} number(s)", "recipients": people, **result}
