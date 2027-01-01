import os
import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient

from app.main import app
from app.core.auth import require_auth
from app.database import get_setting, set_setting
from app.dashboard.api.ticket_alerts import TICKET_ALERT_MESSAGE


class TestTicketAlerts(unittest.TestCase):
    def setUp(self):
        self.orig_secret = os.environ.get("TICKET_NOTIFY_SECRET")
        self.orig_enabled = get_setting("ticket_alerts_enabled", "1")
        self.orig_numbers = get_setting("ticket_alert_numbers", "")
        self.orig_admin = get_setting("admin_phone_number", "966500000104")
        os.environ["TICKET_NOTIFY_SECRET"] = "test_ticket_secret_123"
        app.dependency_overrides[require_auth] = lambda: "test_admin"
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        if self.orig_secret is None:
            os.environ.pop("TICKET_NOTIFY_SECRET", None)
        else:
            os.environ["TICKET_NOTIFY_SECRET"] = self.orig_secret
        set_setting("ticket_alerts_enabled", self.orig_enabled)
        set_setting("ticket_alert_numbers", self.orig_numbers)
        set_setting("admin_phone_number", self.orig_admin)

    def test_notify_new_ticket_requires_valid_secret(self):
        res_missing = self.client.post("/api/notify/new-ticket", json={})
        self.assertEqual(res_missing.status_code, 401)

        res_wrong = self.client.post(
            "/api/notify/new-ticket",
            headers={"X-Notify-Secret": "wrong_secret"},
            json={},
        )
        self.assertEqual(res_wrong.status_code, 401)

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    def test_notify_new_ticket_sends_to_cleaned_configured_numbers(self, mock_send):
        mock_send.return_value = {"status_code": 201, "data": {"id": "m1"}}
        # Include invisible U+202C bidi mark matching production DB dirty paste
        set_setting("ticket_alerts_enabled", "1")
        set_setting("ticket_alert_numbers", "966500000105\u202c\n0500000103")

        res = self.client.post(
            "/api/notify/new-ticket",
            headers={"X-Notify-Secret": "test_ticket_secret_123"},
            json={},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["status"], "sent")
        self.assertEqual(body["sent"], ["966500000105", "966500000103"])
        self.assertEqual(mock_send.await_count, 2)
        sent_chats = [call.args[0] for call in mock_send.await_args_list]
        self.assertEqual(sent_chats, ["966500000105@c.us", "966500000103@c.us"])
        for call in mock_send.await_args_list:
            self.assertEqual(call.args[1], TICKET_ALERT_MESSAGE)

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    def test_notify_new_ticket_falls_back_to_admin_when_empty(self, mock_send):
        mock_send.return_value = {"status_code": 201, "data": {"id": "m2"}}
        set_setting("ticket_alerts_enabled", "1")
        set_setting("ticket_alert_numbers", "")
        set_setting("admin_phone_number", "966500000104")

        res = self.client.post(
            "/api/notify/new-ticket",
            headers={"X-Notify-Secret": "test_ticket_secret_123"},
            json={},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["sent"], ["966500000104"])
        mock_send.assert_awaited_once_with("966500000104@c.us", TICKET_ALERT_MESSAGE)

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    def test_notify_new_ticket_skips_when_disabled(self, mock_send):
        set_setting("ticket_alerts_enabled", "0")
        set_setting("ticket_alert_numbers", "966500000105\n966500000103")

        res = self.client.post(
            "/api/notify/new-ticket",
            headers={"X-Notify-Secret": "test_ticket_secret_123"},
            json={},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "skipped")
        mock_send.assert_not_called()

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    def test_settings_update_sanitizes_and_test_endpoint_sends(self, mock_send):
        mock_send.return_value = {"status_code": 201, "data": {"id": "m3"}}
        save_res = self.client.post(
            "/api/settings",
            json={
                "ticket_alerts_enabled": True,
                "ticket_alert_numbers": "966500000105\u202c, 0500000103",
            },
        )
        self.assertEqual(save_res.status_code, 200)
        self.assertEqual(save_res.json()["ticket_alert_numbers"], "966500000105\n966500000103")

        test_res = self.client.post("/api/settings/test-ticket-alert")
        self.assertEqual(test_res.status_code, 200)
        self.assertEqual(test_res.json()["sent"], ["966500000105", "966500000103"])
