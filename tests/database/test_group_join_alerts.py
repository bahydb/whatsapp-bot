import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from app.main import app
from app.database import (
    init_db, set_setting, db_session, is_group_alerted,
    seed_known_groups
)

class TestGroupJoinAlerts(unittest.TestCase):
    def setUp(self):
        init_db()
        set_setting("admin_phone_number", "966500000104")
        set_setting("groups_read_for", "966500000101")  # the bot knows its older groups, so an unknown one is new
        set_setting("waha_session", "default")
        set_setting("group_alert_template", "🚨 *تنبيه: تمت إضافة البوت إلى مجموعة جديدة!*\n\n📌 *اسم المجموعة:* {group_name}\n🆔 *المعرف:* {group_id}\n👤 *تمت الإضافة بواسطة:* {added_by}")
        # Clear persistent group alerts table between tests
        with db_session() as conn:
            conn.execute("DELETE FROM group_alerts")
        self.client = TestClient(app, client=("127.0.0.1", 50000))

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_bot_identity", new_callable=AsyncMock)
    def test_group_v2_participants_bot_added(self, mock_bot_identity, mock_send):
        mock_bot_identity.return_value = {
            "phone": "966500000101",
            "lid": "100000000000004@lid",
            "jid": "966500000101@c.us"
        }
        mock_send.return_value = {"id": "true_msg_id", "status_code": 200}

        payload = {
            "event": "group.v2.participants",
            "session": "default",
            "payload": {
                "group": {
                    "id": "120363045678901234@g.us",
                    "subject": "قروب تجريبي رهيب"
                },
                "participants": [
                    {"id": "100000000000004@lid", "phone": "966500000101"}
                ],
                "action": "add",
                "author": "966500000208@c.us"
            }
        }

        response = self.client.post("/webhook", json=payload)
        self.assertEqual(response.status_code, 200)

        # Check that mock_send was called to admin
        mock_send.assert_called_once()
        kwargs = mock_send.call_args.kwargs
        self.assertEqual(kwargs.get("chat_id"), "966500000104@c.us")
        alert_body = kwargs.get("text", "")
        self.assertIn("قروب تجريبي رهيب", alert_body)
        self.assertIn("120363045678901234@g.us", alert_body)
        self.assertIn("966500000208", alert_body)

        # Verify recorded in DB
        self.assertTrue(is_group_alerted("120363045678901234@g.us"))

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_bot_identity", new_callable=AsyncMock)
    def test_group_v2_join_event(self, mock_bot_identity, mock_send):
        mock_bot_identity.return_value = {"phone": "966500000101", "jid": "966500000101@c.us"}
        mock_send.return_value = {"id": "true_msg_id", "status_code": 200}

        payload = {
            "event": "group.v2.join",
            "session": "default",
            "payload": {
                "group": {
                    "id": "120363999999999999@g.us",
                    "subject": "قروب الأصدقاء"
                },
                "author": "966500000229@c.us"
            }
        }

        response = self.client.post("/webhook", json=payload)
        self.assertEqual(response.status_code, 200)

        mock_send.assert_called_once()
        kwargs = mock_send.call_args.kwargs
        self.assertEqual(kwargs.get("chat_id"), "966500000104@c.us")
        alert_body = kwargs.get("text", "")
        self.assertIn("قروب الأصدقاء", alert_body)
        self.assertIn("966500000229", alert_body)

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_bot_identity", new_callable=AsyncMock)
    def test_message_safety_net_in_new_group_only_once(self, mock_bot_identity, mock_send):
        mock_bot_identity.return_value = {"phone": "966500000101", "jid": "966500000101@c.us"}
        mock_send.return_value = {"id": "true_msg_id", "status_code": 200}

        # Regular message arriving in a group never seen before
        payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_abc123",
                "from": "120363777777777777@g.us",
                "body": "مرحبا بالجميع",
                "fromMe": False,
                "participant": "966500000223@c.us",
                "_data": {
                    "chat": {
                        "name": "قروب جديد"
                    }
                }
            }
        }

        # First message triggers safety net
        response = self.client.post("/webhook", json=payload)
        self.assertEqual(response.status_code, 200)

        mock_send.assert_called_once()
        kwargs = mock_send.call_args.kwargs
        self.assertEqual(kwargs.get("chat_id"), "966500000104@c.us")
        self.assertIn("قروب جديد", kwargs.get("text", ""))

        # Second message in the same group must NOT trigger another alert
        payload2 = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_def456",
                "from": "120363777777777777@g.us",
                "body": "رسالة ثانية من عضو آخر",
                "fromMe": False,
                "participant": "966500000206@c.us",
            }
        }
        response2 = self.client.post("/webhook", json=payload2)
        self.assertEqual(response2.status_code, 200)

        # Still only 1 call!
        self.assertEqual(mock_send.call_count, 1)

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_bot_identity", new_callable=AsyncMock)
    def test_deduplication_prevents_multi_worker_spam(self, mock_bot_identity, mock_send):
        mock_bot_identity.return_value = {"phone": "966500000101", "jid": "966500000101@c.us"}
        mock_send.return_value = {"id": "true_msg_id", "status_code": 200}

        payload = {
            "event": "group.v2.join",
            "session": "default",
            "payload": {
                "group": {"id": "120363111111111111@g.us", "subject": "قروب الفعاليات"},
                "author": "966500000207@c.us"
            }
        }

        # First trigger
        res1 = self.client.post("/webhook", json=payload)
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(mock_send.call_count, 1)

        # Immediate second trigger for same group (simulating another worker receiving the event)
        res2 = self.client.post("/webhook", json=payload)
        self.assertEqual(res2.status_code, 200)
        # Should still be 1 because database claim prevented duplicate alert
        self.assertEqual(mock_send.call_count, 1)

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_bot_identity", new_callable=AsyncMock)
    def test_pre_seeded_groups_never_trigger_alerts(self, mock_bot_identity, mock_send):
        mock_bot_identity.return_value = {"phone": "966500000101", "jid": "966500000101@c.us"}
        mock_send.return_value = {"id": "true_msg_id", "status_code": 200}

        # Seed an existing group into the database
        seed_known_groups([("120363000000000103@g.us", "قروب قديم موجود مسبقاً")])
        self.assertTrue(is_group_alerted("120363000000000103@g.us"))

        # Message arrives in this pre-existing group
        payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_seeded_001",
                "from": "120363000000000103@g.us",
                "body": "صباح الخير",
                "fromMe": False,
                "participant": "966500000000@c.us",
            }
        }

        response = self.client.post("/webhook", json=payload)
        self.assertEqual(response.status_code, 200)

        # mock_send should NOT be called at all for pre-seeded groups
        mock_send.assert_not_called()

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_bot_identity", new_callable=AsyncMock)
    def test_bot_removed_and_readded_alerts_again(self, mock_bot_identity, mock_send):
        mock_bot_identity.return_value = {
            "phone": "966500000101",
            "lid": "100000000000004@lid",
            "jid": "966500000101@c.us"
        }
        mock_send.return_value = {"id": "true_msg_id", "status_code": 200}

        add_payload = {
            "event": "group.v2.join",
            "session": "default",
            "payload": {
                "group": {"id": "120363555555555555@g.us", "subject": "قروب التحدي"},
                "author": "966500000207@c.us"
            }
        }

        # 1. First add
        res1 = self.client.post("/webhook", json=add_payload)
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(mock_send.call_count, 1)

        # 2. Bot leaves / removed from group
        leave_payload = {
            "event": "group.v2.participants",
            "session": "default",
            "payload": {
                "group": {"id": "120363555555555555@g.us"},
                "action": "remove",
                "participants": [{"id": "966500000101@c.us"}]
            }
        }
        res2 = self.client.post("/webhook", json=leave_payload)
        self.assertEqual(res2.status_code, 200)
        self.assertFalse(is_group_alerted("120363555555555555@g.us"))

        # 3. Bot added again later
        res3 = self.client.post("/webhook", json=add_payload)
        self.assertEqual(res3.status_code, 200)
        # Should now be 2 alerts total (one for each addition)
        self.assertEqual(mock_send.call_count, 2)

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_bot_identity", new_callable=AsyncMock)
    def test_other_member_join_or_leave_never_triggers_alert(self, mock_bot_identity, mock_send):
        mock_bot_identity.return_value = {
            "phone": "966500000101",
            "lid": "100000000000004@lid",
            "jid": "966500000101@c.us"
        }
        mock_send.return_value = {"id": "true_msg_id", "status_code": 200}

        # Seed the group as active
        seed_known_groups([("120363000000000101@g.us", "The Ghee Zone")])
        self.assertTrue(is_group_alerted("120363000000000101@g.us"))

        # 1. Another member leaves / is kicked via 'group.leave'
        other_leave_payload = {
            "event": "group.leave",
            "session": "default",
            "me": {"id": "966500000101@c.us", "lid": "100000000000004@lid"},
            "payload": {
                "id": {"participant": "100000000000002@lid"},
                "chatId": "120363000000000101@g.us",
                "type": "remove",
                "recipientIds": ["100000000000002@lid"]
            }
        }
        res_leave = self.client.post("/webhook", json=other_leave_payload)
        self.assertEqual(res_leave.status_code, 200)
        # Group MUST still be marked active (bot did NOT leave!)
        self.assertTrue(is_group_alerted("120363000000000101@g.us"))

        # 2. Another member joins via 'group.join'
        other_join_payload = {
            "event": "group.join",
            "session": "default",
            "me": {"id": "966500000101@c.us", "lid": "100000000000004@lid"},
            "payload": {
                "id": {"participant": "100000000000002@lid"},
                "chatId": "120363000000000101@g.us",
                "type": "add",
                "recipientIds": ["100000000000002@lid"]
            }
        }
        res_join = self.client.post("/webhook", json=other_join_payload)
        self.assertEqual(res_join.status_code, 200)
        mock_send.assert_not_called()

        # 3. Normal message in the group after someone left/joined must NOT trigger safety-net alert
        msg_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_after_leave_001",
                "from": "120363000000000101@g.us",
                "body": "سلام",
                "fromMe": False,
                "participant": "966500000226@c.us"
            }
        }
        res_msg = self.client.post("/webhook", json=msg_payload)
        self.assertEqual(res_msg.status_code, 200)
        mock_send.assert_not_called()

if __name__ == "__main__":
    unittest.main()
