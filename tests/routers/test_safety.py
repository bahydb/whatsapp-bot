"""What strangers on the internet must not be able to do."""

import json
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import whatsapp
from app.core.config import ASSETS_DIR
from app.dashboard.api import login, whatsapp_session
from app.database import db_session, get_setting, set_setting
from app.main import app
from app.whatsapp.session import EVENTS

NEIGHBOUR = ("172.20.0.5", 50000)  # like the WAHA container
STRANGER = ("203.0.113.9", 50000)
EVENT = {"event": "message", "payload": {"from": "15550001111@c.us", "body": "-help"}}


class TestWebhook(unittest.TestCase):
    def setUp(self):
        super().setUp()
        patcher = patch("app.messages.webhook.process_incoming_message", new=AsyncMock())
        self.handled = patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, client, body=None, **headers):
        headers = {name.replace("_", "-"): value for name, value in headers.items()}
        return TestClient(app, client=client).post("/webhook", content=body or json.dumps(EVENT), headers=headers)

    def test_signature_is_the_one_from_the_waha_documentation(self):
        set_setting("webhook_key", "my-secret-key")
        body = b'{"event":"message","session":"default","engine":"WEBJS"}'
        self.assertEqual(whatsapp.sign(body), (
            "208f8a55dde9e05519e898b10b89bf0d0b3b0fdf11fdbf09b6b90476301b98d8"
            "097c462b2b17a6ce93b6b47a136cf2e78a33a63f6752c2c1631777076153fa89"
        ))

    def test_strangers_are_refused(self):
        self.assertEqual(self.post(STRANGER).status_code, 403)
        self.assertEqual(self.post(STRANGER, x_webhook_hmac="0" * 128).status_code, 403)
        self.handled.assert_not_called()

    def test_strangers_behind_a_tunnel_are_refused(self):
        for header in ("cf_connecting_ip", "x_forwarded_for", "x_real_ip"):
            self.assertEqual(self.post(NEIGHBOUR, **{header: "203.0.113.9"}).status_code, 403, header)
        self.handled.assert_not_called()

    def test_waha_in_the_same_network_is_accepted_until_it_signs(self):
        self.assertEqual(self.post(NEIGHBOUR).status_code, 200)
        self.handled.assert_called_once_with(EVENT)
        set_setting("webhook_is_signed", "1")
        self.assertEqual(self.post(NEIGHBOUR).status_code, 403)

    def test_signed_messages_are_accepted_from_everywhere(self):
        body = json.dumps(EVENT).encode()
        for client in (NEIGHBOUR, STRANGER):
            self.assertEqual(self.post(client, body, x_webhook_hmac=whatsapp.sign(body)).status_code, 200)
        self.assertEqual(self.post(STRANGER, body + b" ", x_webhook_hmac=whatsapp.sign(body)).status_code, 403)


class TestConnectingTheWebhook(unittest.IsolatedAsyncioTestCase):
    """WAHA restarts WhatsApp after every change, so the bot may only change something when it has to."""

    URL = "http://bot:8080/webhook"

    async def connect(self, webhook, shows_key=True, refuses=False, is_new=False, instead=None):
        self.webhooks, self.changes, self.started = [webhook] if webhook else [], 0, None

        def waha(request):
            if is_new and self.started is None and (request.method, request.url.path) != ("POST", "/api/sessions"):
                return httpx.Response(404, json={"message": "Session not found"})
            if request.method in ("PUT", "POST"):
                self.changes += 1
                if refuses:
                    return httpx.Response(500, json={"message": "Internal server error"})
                body = json.loads(request.content)
                self.webhooks, self.started = body["config"]["webhooks"], body.get("start", False)
            shown = self.webhooks if shows_key else [{**hook, "hmac": instead} for hook in self.webhooks]
            return httpx.Response(200, json={"name": "default", "config": {"webhooks": shown}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(waha)) as client:
            with patch("app.whatsapp.get_http_client", return_value=client):
                return await (whatsapp.start_session() if is_new == "button" else whatsapp.connect_webhook(self.URL))

    async def test_first_time_and_second_time(self):
        await self.connect(None)
        self.assertEqual((self.changes, get_setting("webhook_is_signed")), (1, "1"))
        self.assertEqual(self.webhooks[0]["hmac"], {"key": get_setting("webhook_key")})
        await self.connect(self.webhooks[0])
        self.assertEqual((self.changes, get_setting("webhook_is_signed")), (0, "1"))

    async def test_an_old_webhook_without_a_key_is_replaced(self):
        await self.connect({"url": self.URL, "events": EVENTS})
        self.assertEqual((self.changes, get_setting("webhook_is_signed")), (1, "1"))

    async def test_waha_that_hides_the_key_is_not_changed_again_and_again(self):
        for instead in (None, {"key": "****"}):
            set_setting("webhook_key_sent", "")
            await self.connect(None, shows_key=False, instead=instead)
            self.assertEqual((self.changes, get_setting("webhook_is_signed")), (1, "0"))
            await self.connect(self.webhooks[0], shows_key=False, instead=instead)
            self.assertEqual((self.changes, get_setting("webhook_is_signed")), (0, "0"))

    async def test_another_key_is_replaced(self):
        """For example after an older copy of the database was put back."""
        await self.connect(None)
        await self.connect({**self.webhooks[0], "hmac": {"key": "0123456789abcdef" * 4}})
        self.assertEqual((self.changes, get_setting("webhook_is_signed")), (1, "1"))
        self.assertEqual(self.webhooks[0]["hmac"], {"key": get_setting("webhook_key")})

    async def test_waha_that_refused_the_key_is_asked_again_later(self):
        ours_without_key = {"url": self.URL, "events": EVENTS}
        await self.connect(ours_without_key, refuses=True)  # messages still arrive, so this is not a failure
        self.assertEqual((self.changes, get_setting("webhook_is_signed")), (1, "0"))
        await self.connect(ours_without_key)
        self.assertEqual((self.changes, get_setting("webhook_is_signed")), (1, "1"))

    async def test_a_brand_new_waha_gets_a_session(self):
        """Otherwise the QR code, which links the phone, would never appear after a fresh installation."""
        await self.connect(None, is_new=True)
        self.assertEqual((self.changes, self.started, get_setting("webhook_is_signed")), (1, True, "1"))

    async def test_the_start_button_makes_a_missing_session(self):
        answer = await self.connect(None, is_new="button")
        self.assertEqual((answer["status_code"], self.changes, self.started), (200, 1, True))

    async def test_the_start_button_says_when_waha_goes_away(self):
        """WAHA knows no session, and then it stops answering: the page needs a reason, not a crash."""
        def waha(request):
            if request.method == "PUT":
                raise httpx.ReadTimeout("WAHA is too slow")
            return httpx.Response(404, json={"message": "Session not found"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(waha)) as client:
            with patch("app.whatsapp.get_http_client", return_value=client), self.assertRaises(HTTPException) as problem:
                await whatsapp_session.start_session()
        self.assertEqual((problem.exception.status_code, problem.exception.detail), (502, "WAHA refused: WAHA is too slow"))

    async def test_an_answer_that_is_not_from_waha_is_a_clear_problem(self):
        """For example the page of a web server that stands in front of WAHA."""
        for page in ("<html>Bad gateway</html>", "[]", '{"config": "?"}'):
            pages = httpx.MockTransport(lambda request, page=page: httpx.Response(200, text=page))
            async with httpx.AsyncClient(transport=pages) as client:
                with patch("app.whatsapp.get_http_client", return_value=client), self.assertRaises(ConnectionError):
                    await whatsapp.connect_webhook(self.URL)


class TestDashboard(unittest.TestCase):
    def test_stored_files_need_a_login(self):
        name = "test_private_file.txt"
        file = Path(ASSETS_DIR) / name
        file.write_text("private", encoding="utf-8")
        self.addCleanup(file.unlink)
        client = TestClient(app)
        self.assertEqual(client.get(f"/assets/{name}").status_code, 401)
        with patch("app.dashboard.page.get_session_user", return_value="admin"):
            self.assertEqual(client.get(f"/assets/{name}").text, "private")

    def test_status_shows_nothing_private(self):
        session = {"name": "default", "status": "WORKING", "me": {"id": "15550001111@c.us", "pushName": "Name"}}
        found = {"online": True, "status": "WORKING", "target_session": session, "sessions": [session], "me": session["me"]}
        with patch("app.whatsapp.get_sessions", new=AsyncMock(return_value=found)):
            answer = TestClient(app).get("/api/status")
        self.assertEqual(answer.json()["waha"], {"online": True, "status": "WORKING"})
        self.assertNotIn("15550001111", answer.text)

    def test_no_list_of_all_addresses(self):
        for address in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(TestClient(app).get(address).status_code, 404, address)

    def test_guessing_the_password_is_stopped(self):
        client = TestClient(app, client=STRANGER)
        guess = {"username": "admin", "password": "wrong"}
        with patch("app.dashboard.api.login.verify_password", return_value=False):
            answers = [client.post("/api/login", json=guess).status_code for _ in range(12)]
        self.assertEqual(answers, [401] * 10 + [429] * 2)
        with db_session() as conn:  # in the database, so that all workers know about it
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM wrong_logins").fetchone()[0], 10)
        with patch("app.dashboard.api.login.verify_password", return_value=True):
            other, right = TestClient(app, client=("198.51.100.7", 50000)), {**guess, "username": get_setting("admin_username")}
            self.assertEqual(other.post("/api/login", json=right).status_code, 200)
            self.assertEqual(client.post("/api/login", json=right).status_code, 429)
            with patch("app.dashboard.api.login.time.time", return_value=time.time() + login.WAIT_SECONDS + 1):
                self.assertEqual(client.post("/api/login", json=right).status_code, 200)


if __name__ == "__main__":
    unittest.main()
