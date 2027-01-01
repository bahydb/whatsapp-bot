"""The WhatsApp connection itself: is it online, start, stop, restart, QR code, and our own address (webhook)."""

import hashlib
import hmac
import logging
import re
from typing import Any, Dict

from app import whatsapp
from app.core.config import WAHA_SESSION, WAHA_WEBHOOK_URL
from app.database import get_setting, set_settings
from app.whatsapp.client import answer_of, api_url, get_headers
from app.whatsapp.incoming import as_dict

logger = logging.getLogger("whatsapp")

# The events WhatsApp must report to us: new messages, and the bot being added to or removed from groups.
EVENTS = [
    "message", "group.join", "group.leave",
    "group.v2.join", "group.v2.leave", "group.v2.participants", "group.v2.update",
]


async def get_sessions() -> Dict[str, Any]:
    """Returns whether WAHA is running and which number is connected."""
    try:
        resp = await whatsapp.get_http_client().get(api_url("sessions"), headers=get_headers(), timeout=5.0)
        if resp.status_code != 200:
            return {"online": False, "status": "FAILED", "error": f"WAHA returned HTTP {resp.status_code}"}
        sessions = resp.json()
        ours = None
        if isinstance(sessions, list) and sessions:
            ours = next((s for s in sessions if s.get("name") == WAHA_SESSION), sessions[0])
        return {
            "online": True,
            "sessions": sessions,
            "target_session": ours,
            "status": ours.get("status", "STOPPED") if ours else "STOPPED",
            "me": ours.get("me") if ours else None,
        }
    except Exception as e:
        logger.warning("WAHA does not answer: %s", e)
        return {"online": False, "status": "STOPPED", "error": str(e)}


async def _change(session_name: str, action: str, body: Any = None) -> Dict[str, Any]:
    url = api_url(f"sessions/{session_name}/{action}")
    return answer_of(await whatsapp.get_http_client().post(url, headers=get_headers(), json=body))


async def start_session(session_name: str = WAHA_SESSION) -> Dict[str, Any]:
    answer = await _change(session_name, "start", {"name": session_name})
    if answer["status_code"] == 404:  # WAHA is brand-new, or somebody deleted the session
        answer = await configure_waha_webhook(WAHA_WEBHOOK_URL, session_name)
    return answer


async def stop_session(session_name: str = WAHA_SESSION) -> Dict[str, Any]:
    return await _change(session_name, "stop")


async def restart_session(session_name: str = WAHA_SESSION) -> Dict[str, Any]:
    return await _change(session_name, "restart")


async def get_qr_code(session_name: str = WAHA_SESSION) -> Dict[str, Any]:
    """Returns the picture of the QR code to scan with the phone."""
    try:
        resp = await whatsapp.get_http_client().get(
            api_url(f"{session_name}/auth/qr"), headers={"Accept": "image/png", **get_headers()}
        )
        if resp.status_code == 200 and resp.content:
            return {
                "success": True,
                "status": "SCAN_QR_CODE",
                "image_bytes": resp.content,
                "content_type": resp.headers.get("content-type", "image/png"),
            }
        return {"success": False, "status_code": resp.status_code, "error": resp.text or f"HTTP {resp.status_code}"}
    except Exception as e:
        logger.warning("Could not get the QR code: %s", e)
        return {"success": False, "error": str(e)}


def sign(body: bytes) -> str:
    """The signature WAHA puts on every message (header X-Webhook-Hmac). Only WAHA and the bot know the key."""
    return hmac.new(get_setting("webhook_key", "").encode(), body, hashlib.sha512).hexdigest()


async def _read_config(session_name: str) -> Dict[str, Any]:
    url = api_url(f"sessions/{session_name}")
    answer = answer_of(await whatsapp.get_http_client().get(url, headers=get_headers(), timeout=5.0))
    return as_dict(as_dict(answer["data"]).get("config")) if answer["status_code"] == 200 else {}


async def _current_webhook(session_name: str) -> Dict[str, Any]:
    hooks = (await _read_config(session_name)).get("webhooks") or []
    return hooks[0] if len(hooks) == 1 else {}


async def connect_webhook(webhook_url: str, session_name: str = WAHA_SESSION, always: bool = False) -> None:
    """
    Makes sure that WAHA sends new messages to this bot, and signs them. Raises ConnectionError if it does not.
    Changes WAHA only when it is necessary (or always), because every change restarts the WhatsApp session.
    """
    key, sent = get_setting("webhook_key"), get_setting("webhook_key_sent", "")

    def key_in(webhook: Dict[str, Any]) -> str:
        return str((webhook.get("hmac") or {}).get("key") or "")

    found = await _current_webhook(session_name)
    is_ours = found.get("url") == webhook_url and set(found.get("events") or []) == set(EVENTS)
    # A WAHA that hides the key gets it only once. A different real key is from another database, and is replaced.
    has_key = key_in(found) == key or (sent == key and not re.fullmatch("[0-9a-f]{64}", key_in(found)))
    if always or not is_ours or not has_key:
        answer = await whatsapp.configure_waha_webhook(webhook_url, session_name)
        found = await _current_webhook(session_name)
        if found.get("url") != webhook_url:
            raise ConnectionError(f"WAHA did not save our address (it answered {answer['status_code']})")
        sent = key if answer["status_code"] < 400 else ""  # refused: we try again the next time
    # From now on, messages without a signature are refused. But only if WAHA really has the key.
    set_settings({"webhook_key_sent": sent, "webhook_is_signed": "1" if key_in(found) == key else "0"})


async def configure_waha_webhook(webhook_url: str, session_name: str = WAHA_SESSION) -> Dict[str, Any]:
    """
    Tells WAHA where to send new messages: to this bot. WhatsApp statuses and channels are not needed.
    A brand-new WAHA has no session yet: then it gets one, and a moment later the QR code can be scanned.
    """
    webhook = {"url": webhook_url, "events": EVENTS, "hmac": {"key": get_setting("webhook_key")}}
    ours = {"webhooks": [webhook], "ignore": {"status": True, "channels": True}}
    try:
        config = {**await _read_config(session_name), **ours}  # WAHA forgets everything that is not in here
        body = {"name": session_name, "config": config}
        client, headers = whatsapp.get_http_client(), get_headers()
        answer = answer_of(await client.put(api_url(f"sessions/{session_name}"), headers=headers, json=body))
        if answer["status_code"] == 404:
            answer = answer_of(await client.post(api_url("sessions"), headers=headers, json={**body, "start": True}))
        return answer
    except Exception as e:
        logger.error("Could not set the webhook: %s", e)
        return {"status_code": 500, "data": {"message": str(e)}}
