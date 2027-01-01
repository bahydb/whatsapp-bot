"""The buttons Start, Stop, Restart and Reconnect of the dashboard: they do what they say, and a refusal is not called a success."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.auth import require_auth
from app.core.config import WAHA_WEBHOOK_URL
from app.main import app
from app.whatsapp import client as whatsapp_client


class Waha:
    """Answers every request in the same way, and writes them down."""

    def __init__(self):
        self.status, self.asked, self.config, self.saves, self.answer = 201, [], {}, True, None

    def __call__(self, request):
        self.asked.append(f"{request.method} {request.url.path}")
        if self.status is None:
            raise httpx.ConnectError("nobody is there")
        if request.method == "PUT" and self.saves:
            self.config = json.loads(request.content)["config"]
        if request.method == "GET":
            return httpx.Response(200, json={"name": "default", "status": "WORKING", "config": self.config})
        if self.answer is not None:
            return httpx.Response(self.status, text=self.answer)
        return httpx.Response(self.status, json={"message": "Session is locked"} if self.status >= 400 else {})


@pytest.fixture
def waha(monkeypatch):
    waha = Waha()
    monkeypatch.setattr(whatsapp_client, "_http_client", httpx.AsyncClient(transport=httpx.MockTransport(waha)))
    app.dependency_overrides[require_auth] = lambda: "admin"
    yield waha
    app.dependency_overrides.clear()


def press(address):
    return TestClient(app).post(f"/api/waha/{address}")


@pytest.mark.parametrize("action", ["start", "stop", "restart"])
def test_start_stop_restart(waha, action):
    assert press(f"session/{action}").status_code == 200
    assert waha.asked == [f"POST /api/sessions/default/{action}"]

    waha.status = 422
    answer = press(f"session/{action}")
    assert (answer.status_code, answer.json()["detail"]) == (502, "WAHA refused: Session is locked")
    waha.answer = "<html>Bad Gateway</html>"  # from a web server in front of WAHA
    answer = press(f"session/{action}")
    assert (answer.status_code, answer.json()["detail"]) == (502, "WAHA refused: 422")
    waha.answer = '["not a dictionary"]'
    assert press(f"session/{action}").json()["detail"] == "WAHA refused: 422"

    waha.status = None
    assert press(f"session/{action}").status_code == 502


def test_reconnect_uses_the_address_that_waha_can_reach(waha):
    """Not the address in the browser: in Docker, WAHA cannot reach that one."""
    waha.config = {"proxy": {"server": "my-proxy:3128"}, "webhooks": [{"url": "http://an-old-address/webhook"}]}
    answer = press("sync-webhook")
    assert answer.json() == {"success": True, "webhook_url": WAHA_WEBHOOK_URL}
    assert [hook["url"] for hook in waha.config["webhooks"]] == [WAHA_WEBHOOK_URL]
    assert waha.config["proxy"] == {"server": "my-proxy:3128"}  # what else is set in WAHA stays

    waha.saves, waha.config = False, {}
    answer = press("sync-webhook")
    assert answer.status_code == 502 and "did not save our address" in answer.json()["detail"]
