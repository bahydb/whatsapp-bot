"""The connection to WAHA, the program that speaks WhatsApp for us (it runs next to the bot)."""

from typing import Any, Dict, Optional

import httpx

from app.core.config import WAHA_API_KEY, WAHA_URL

_http_client: Optional[httpx.AsyncClient] = None


def get_http_client() -> httpx.AsyncClient:
    """Returns the one set of connections that every request shares."""
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            limits=httpx.Limits(max_keepalive_connections=60, max_connections=250, keepalive_expiry=120.0),
            timeout=httpx.Timeout(30.0, connect=3.0),
        )
    return _http_client


async def close_http_client() -> None:
    global _http_client
    if _http_client is not None and not _http_client.is_closed:
        await _http_client.aclose()
        _http_client = None


def get_headers() -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if WAHA_API_KEY:
        headers["X-Api-Key"] = WAHA_API_KEY
    return headers


def api_url(path: str) -> str:
    """api_url("sendText") -> "http://127.0.0.1:3000/api/sendText" """
    return f"{WAHA_URL}/api/{path}"


def is_ok(resp) -> bool:
    return resp.status_code in (200, 201)


def answer_of(resp) -> Dict[str, Any]:
    """What the sending functions return to the features."""
    try:
        data = resp.json() if resp.content else {}
    except ValueError:  # a page of text, for example from a web server in front of WAHA
        data = {}
    return {"status_code": resp.status_code, "data": data}
