import unittest
import asyncio
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.features.custom_commands.matching import find_matching_command
from app.main import app
from app.core.auth import require_auth
from app.messages.router import process_incoming_message


class TestEveryMessageCommand(unittest.TestCase):
    def setUp(self):
        super().setUp()
        app.dependency_overrides[require_auth] = lambda: "admin"
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        super().tearDown()

    def test_api_validation_requires_allowed_numbers_and_allows_empty_triggers(self):
        # 1. Creating every_message WITHOUT allowed_numbers must fail (400)
        res_fail = self.client.post("/api/commands", json={
            "triggers": "",
            "match_type": "every_message",
            "response_type": "text",
            "response_text": "Auto reply!",
            "is_active": 1,
            "allowed_numbers": "",
        })
        self.assertEqual(res_fail.status_code, 400)

        # 2. Creating every_message WITH allowed_numbers and empty triggers succeeds
        res_ok = self.client.post("/api/commands", json={
            "triggers": "",
            "match_type": "every_message",
            "response_type": "text",
            "response_text": "Auto reply!",
            "is_active": 1,
            "allowed_numbers": "966500000201",
        })
        self.assertEqual(res_ok.status_code, 200)
        cmd_id = res_ok.json()["id"]

        # 3. Updating to clear allowed_numbers must also fail (400)
        res_put_fail = self.client.put(f"/api/commands/{cmd_id}", json={
            "triggers": "",
            "match_type": "every_message",
            "response_type": "text",
            "response_text": "Auto reply!",
            "is_active": 1,
            "allowed_numbers": "   ",
        })
        self.assertEqual(res_put_fail.status_code, 400)

    def test_matcher_precedence_and_allowed_numbers_filtering(self):
        cmds = [
            {
                "id": 10,
                "triggers": "",
                "match_type": "every_message",
                "response_type": "text",
                "response_text": "Every message response",
                "is_active": 1,
                "allowed_numbers": "966500000201",
            },
            {
                "id": 20,
                "triggers": "ping",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "pong",
                "is_active": 1,
                "allowed_numbers": "",
            },
        ]

        # Normal command matches first even for allowed user
        matched_exact = find_matching_command("ping", cmds, sender_ids=["966500000201@c.us"])
        self.assertEqual(matched_exact["id"], 20)

        # Random text from allowed user matches every_message
        matched_every = find_matching_command("hello there!", cmds, sender_ids=["966500000201@c.us"])
        self.assertIsNotNone(matched_every)
        self.assertEqual(matched_every["id"], 10)

        # Punctuation-only text from allowed user also matches every_message
        matched_punct = find_matching_command("???", cmds, sender_ids=["966500000201@c.us"])
        self.assertIsNotNone(matched_punct)
        self.assertEqual(matched_punct["id"], 10)

        # Random text from non-allowed user does NOT match
        matched_other = find_matching_command("hello there!", cmds, sender_ids=["966500000234@c.us"])
        self.assertIsNone(matched_other)

        # Safety check: if allowed_numbers was ever empty directly in DB, never fire globally
        unsafe_cmds = [{"id": 99, "triggers": "", "match_type": "every_message", "is_active": 1, "allowed_numbers": ""}]
        self.assertIsNone(find_matching_command("anything", unsafe_cmds, sender_ids=["966500000201@c.us"]))

    def test_webhook_every_message_text_only_and_yields_to_builtin(self):
        # Create every_message command in isolated DB
        self.client.post("/api/commands", json={
            "triggers": "",
            "match_type": "every_message",
            "response_type": "text",
            "response_text": "Got every msg!",
            "is_active": 1,
            "reply_to_message": 1,
            "allowed_numbers": "966500000227",
        })

        sent = []

        async def mock_send_text(chat_id, text, **kwargs):
            sent.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        with patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.features.custom_commands.handler.get_setting", side_effect=lambda k, d="": "1" if k in ("bot_enabled", "reply_in_groups") else d):

            # 1. Text message from allowed number -> triggers every_message
            sent.clear()
            asyncio.run(process_incoming_message({
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "em1",
                    "chatId": "966500000227@c.us",
                    "from": "966500000227@c.us",
                    "body": "random chat text",
                    "fromMe": False,
                    "hasMedia": False,
                },
            }))
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["text"], "Got every msg!")

            # 2. Pure image/media with no text from allowed number -> does NOT trigger every_message
            sent.clear()
            asyncio.run(process_incoming_message({
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "em2",
                    "chatId": "966500000227@c.us",
                    "from": "966500000227@c.us",
                    "body": "",
                    "fromMe": False,
                    "hasMedia": True,
                },
            }))
            self.assertEqual(len(sent), 0)

            # 3. Non-allowed number -> does NOT trigger
            sent.clear()
            asyncio.run(process_incoming_message({
                "event": "message",
                "session": "default",
                "payload": {
                    "id": "em3",
                    "chatId": "966500000232@c.us",
                    "from": "966500000232@c.us",
                    "body": "hi bot",
                    "fromMe": False,
                    "hasMedia": False,
                },
            }))
            self.assertEqual(len(sent), 0)
