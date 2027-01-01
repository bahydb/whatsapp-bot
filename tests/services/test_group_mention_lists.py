import unittest
import asyncio
from unittest.mock import patch, AsyncMock

from app.database import (
    init_db,
    db_session,
    get_group_mention_list,
)
from app.core.text import normalize_text
from app.messages.router import process_incoming_message


class TestGroupMentionLists(unittest.TestCase):
    def setUp(self):
        init_db()
        self.group1 = "120363000000001@g.us"
        self.group2 = "120363000000002@g.us"
        with db_session() as conn:
            conn.execute(
                "DELETE FROM group_mention_lists WHERE group_id IN (?, ?)",
                (self.group1, self.group2),
            )

    def tearDown(self):
        with db_session() as conn:
            conn.execute(
                "DELETE FROM group_mention_lists WHERE group_id IN (?, ?)",
                (self.group1, self.group2),
            )

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_admin_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_sender_identity", new_callable=AsyncMock)
    def test_admin_create_and_member_trigger(self, mock_resolve_sender, mock_admin_ident, mock_send_text):
        mock_admin_ident.return_value = {"phone": "966500000104", "lid": None}
        mock_send_text.return_value = {"status_code": 200}

        # 1. Admin creates list '-add @ahmed @john منشن ناس' in group1
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        add_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_add_1",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-add @966500000205 @966500000209 منشن ناس",
                "fromMe": True,
                "hasMedia": False,
                "_data": {
                    "mentionedJidList": [
                        "966500000205@c.us",
                        "966500000209@c.us",
                    ]
                },
            },
        }
        asyncio.run(process_incoming_message(add_payload))

        stored = get_group_mention_list(self.group1, normalize_text("منشن ناس"))
        self.assertIsNotNone(stored)
        self.assertEqual(stored["members"], ["966500000205@c.us", "966500000209@c.us"])
        self.assertTrue(mock_send_text.called)

        # 2. Any ordinary member triggers '-منشن ناس' in group1 (not quoting anyone)
        mock_send_text.reset_mock()
        mock_resolve_sender.return_value = {"phone": "966500000225", "lid": None}
        trigger_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "false_120363000000001@g.us_TRIG1_966500000225@c.us",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000225@c.us",
                "body": "-منشن ناس",
                "fromMe": False,
                "hasMedia": False,
            },
        }
        asyncio.run(process_incoming_message(trigger_payload))

        self.assertTrue(mock_send_text.called)
        kwargs = mock_send_text.call_args[1]
        self.assertEqual(kwargs["chat_id"], self.group1)
        self.assertEqual(kwargs["text"], "@966500000205 @966500000209")
        self.assertEqual(kwargs["mentions"], ["966500000205@c.us", "966500000209@c.us"])
        self.assertEqual(kwargs["reply_to"], "false_120363000000001@g.us_TRIG1_966500000225@c.us")

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_admin_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_sender_identity", new_callable=AsyncMock)
    def test_trigger_replies_to_quoted_message_when_quoting(self, mock_resolve_sender, mock_admin_ident, mock_send_text):
        mock_admin_ident.return_value = {"phone": "966500000104", "lid": None}
        mock_send_text.return_value = {"status_code": 200}

        # Admin creates list
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        add_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_add_q",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-add @ahmed منشن ناس",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000205@c.us"],
            },
        }
        asyncio.run(process_incoming_message(add_payload))

        # Member triggers '-منشن ناس' while quoting another message
        mock_send_text.reset_mock()
        mock_resolve_sender.return_value = {"phone": "966500000217", "lid": None}
        quoted_id = f"false_{self.group1}_QUOTEDSTANZA123_966500000221@c.us"
        trigger_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": f"false_{self.group1}_CALLERSTANZA456_966500000217@c.us",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000217@c.us",
                "body": "-منشن ناس",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": quoted_id,
                    "author": "966500000221@c.us",
                },
            },
        }
        asyncio.run(process_incoming_message(trigger_payload))

        self.assertTrue(mock_send_text.called)
        kwargs = mock_send_text.call_args[1]
        self.assertEqual(kwargs["reply_to"], quoted_id)
        self.assertEqual(kwargs["mentions"], ["966500000205@c.us"])

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_admin_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_sender_identity", new_callable=AsyncMock)
    def test_append_members_and_deduplicate(self, mock_resolve_sender, mock_admin_ident, mock_send_text):
        mock_admin_ident.return_value = {"phone": "966500000104", "lid": None}
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        mock_send_text.return_value = {"status_code": 200}

        # 1. Initial create with 2 members
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_add_a1",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-add @u1 @u2 فريق العمل",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000205@c.us", "966500000209@c.us"],
            },
        }))

        # 2. Append 1 existing + 1 new member to 'فريق العمل'
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_add_a2",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-add @u2 @u3 فريق العمل",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000209@c.us", "966500000211@c.us"],
            },
        }))

        stored = get_group_mention_list(self.group1, normalize_text("فريق العمل"))
        self.assertEqual(
            stored["members"],
            ["966500000205@c.us", "966500000209@c.us", "966500000211@c.us"],
        )

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_admin_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_sender_identity", new_callable=AsyncMock)
    def test_group_isolation_and_same_name_in_different_groups(self, mock_resolve_sender, mock_admin_ident, mock_send_text):
        mock_admin_ident.return_value = {"phone": "966500000104", "lid": None}
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        mock_send_text.return_value = {"status_code": 200}

        # Create 'منشن ناس' in group1 with member A
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_g1_add",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-add @memberA منشن ناس",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000205@c.us"],
            },
        }))

        # Trigger '-منشن ناس' in group2 BEFORE creating it in group2 -> should NOT trigger
        mock_send_text.reset_mock()
        mock_resolve_sender.return_value = {"phone": "966500000221", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_g2_trig_empty",
                "chatId": self.group2,
                "from": self.group2,
                "author": "966500000221@c.us",
                "body": "-منشن ناس",
                "fromMe": False,
                "hasMedia": False,
            },
        }))
        self.assertFalse(mock_send_text.called)

        # Now admin creates 'منشن ناس' in group2 with member B
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_g2_add",
                "chatId": self.group2,
                "from": self.group2,
                "author": "966500000104@c.us",
                "body": "-add @memberB منشن ناس",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000226@c.us"],
            },
        }))

        # Trigger in group1 -> mentions member A only
        mock_send_text.reset_mock()
        mock_resolve_sender.return_value = {"phone": "966500000221", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_g1_trig",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000221@c.us",
                "body": "-منشن ناس",
                "fromMe": False,
                "hasMedia": False,
            },
        }))
        self.assertEqual(mock_send_text.call_args[1]["mentions"], ["966500000205@c.us"])

        # Trigger in group2 -> mentions member B only
        mock_send_text.reset_mock()
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_g2_trig",
                "chatId": self.group2,
                "from": self.group2,
                "author": "966500000221@c.us",
                "body": "-منشن ناس",
                "fromMe": False,
                "hasMedia": False,
            },
        }))
        self.assertEqual(mock_send_text.call_args[1]["mentions"], ["966500000226@c.us"])

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_admin_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_sender_identity", new_callable=AsyncMock)
    def test_permissions_and_delete_and_exact_matching(self, mock_resolve_sender, mock_admin_ident, mock_send_text):
        mock_admin_ident.return_value = {"phone": "966500000104", "lid": None}
        mock_send_text.return_value = {"status_code": 200}

        # 1. Non-admin tries '-add @u1 منشن ناس' -> ignored
        mock_resolve_sender.return_value = {"phone": "966500000217", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_nonadmin_add",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000217@c.us",
                "body": "-add @u1 منشن ناس",
                "fromMe": False,
                "hasMedia": False,
                "mentionedIds": ["966500000205@c.us"],
            },
        }))
        self.assertIsNone(get_group_mention_list(self.group1, normalize_text("منشن ناس")))
        self.assertFalse(mock_send_text.called)

        # 2. Admin creates '-add @u1 منشن ناس'
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_admin_add",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-add @u1 منشن ناس",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000205@c.us"],
            },
        }))
        self.assertIsNotNone(get_group_mention_list(self.group1, normalize_text("منشن ناس")))

        # 3. Exact match check: '-منشن الناس' (with ال) or 'منشن ناس' (without '-') should NOT trigger
        mock_send_text.reset_mock()
        mock_resolve_sender.return_value = {"phone": "966500000217", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_wrong_name",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000217@c.us",
                "body": "-منشن الناس",
                "fromMe": False,
                "hasMedia": False,
            },
        }))
        self.assertFalse(mock_send_text.called)

        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_no_dash",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000217@c.us",
                "body": "منشن ناس",
                "fromMe": False,
                "hasMedia": False,
            },
        }))
        self.assertFalse(mock_send_text.called)

        # 4. Non-admin tries '-delete منشن ناس' -> ignored
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_nonadmin_del",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000217@c.us",
                "body": "-delete منشن ناس",
                "fromMe": False,
                "hasMedia": False,
            },
        }))
        self.assertIsNotNone(get_group_mention_list(self.group1, normalize_text("منشن ناس")))

        # 5. Admin runs '-delete منشن ناس' -> deleted
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_admin_del",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-delete منشن ناس",
                "fromMe": True,
                "hasMedia": False,
            },
        }))
        self.assertIsNone(get_group_mention_list(self.group1, normalize_text("منشن ناس")))

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_admin_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_sender_identity", new_callable=AsyncMock)
    def test_refuses_reserved_builtin_command_names(self, mock_resolve_sender, mock_admin_ident, mock_send_text):
        mock_admin_ident.return_value = {"phone": "966500000104", "lid": None}
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        mock_send_text.return_value = {"status_code": 200}

        for reserved_name in ("help", "ستكرها", "حملها", "منشن الكل"):
            mock_send_text.reset_mock()
            asyncio.run(process_incoming_message({
                "event": "message",
                "session": "default",
                "payload": {
                    "id": f"msg_res_{reserved_name}",
                    "chatId": self.group1,
                    "from": self.group1,
                    "author": "966500000104@c.us",
                    "body": f"-add @u1 {reserved_name}",
                    "fromMe": True,
                    "hasMedia": False,
                    "mentionedIds": ["966500000205@c.us"],
                },
            }))
            self.assertIsNone(get_group_mention_list(self.group1, normalize_text(reserved_name)))
            self.assertTrue(mock_send_text.called)
            self.assertIn("محجوز", mock_send_text.call_args[1]["text"])

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_admin_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_sender_identity", new_callable=AsyncMock)
    def test_remove_member_and_auto_delete_when_empty(self, mock_resolve_sender, mock_admin_ident, mock_send_text):
        mock_admin_ident.return_value = {"phone": "966500000104", "lid": None}
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        mock_send_text.return_value = {"status_code": 200}

        # 1. Admin creates list with 2 members
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_rem_add",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-add @u1 @u2 فريق التطوير",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000205@c.us", "966500000209@c.us"],
            },
        }))

        # 2. Non-admin tries '-remove @u1 فريق التطوير' -> ignored
        mock_send_text.reset_mock()
        mock_resolve_sender.return_value = {"phone": "966500000221", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_rem_nonadmin",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000221@c.us",
                "body": "-remove @u1 فريق التطوير",
                "fromMe": False,
                "hasMedia": False,
                "mentionedIds": ["966500000205@c.us"],
            },
        }))
        self.assertFalse(mock_send_text.called)
        stored = get_group_mention_list(self.group1, normalize_text("فريق التطوير"))
        self.assertEqual(stored["members"], ["966500000205@c.us", "966500000209@c.us"])

        # 3. Admin removes @u1 via '-remove @u1 فريق التطوير' -> 1 member remains
        mock_send_text.reset_mock()
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": None}
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_rem_1",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-remove @u1 فريق التطوير",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000205@c.us"],
            },
        }))
        stored = get_group_mention_list(self.group1, normalize_text("فريق التطوير"))
        self.assertIsNotNone(stored)
        self.assertEqual(stored["members"], ["966500000209@c.us"])

        # 4. Admin removes the last remaining member @u2 -> list is automatically deleted
        mock_send_text.reset_mock()
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_rem_2",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-remove @u2 فريق التطوير",
                "fromMe": True,
                "hasMedia": False,
                "mentionedIds": ["966500000209@c.us"],
            },
        }))
        self.assertIsNone(get_group_mention_list(self.group1, normalize_text("فريق التطوير")))
        self.assertIn("حذف القائمة تلقائياً", mock_send_text.call_args[1]["text"])

    @patch("app.whatsapp.send_text", new_callable=AsyncMock)
    @patch("app.whatsapp.get_admin_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_sender_identity", new_callable=AsyncMock)
    @patch("app.whatsapp.resolve_lid_to_phone", new_callable=AsyncMock)
    def test_lid_mention_in_body_does_not_duplicate_as_raw_id(
        self, mock_resolve_lid, mock_resolve_sender, mock_admin_ident, mock_send_text
    ):
        mock_admin_ident.return_value = {"phone": "966500000104", "lid": "100000000000003"}
        mock_resolve_sender.return_value = {"phone": "966500000104", "lid": "100000000000003"}
        mock_resolve_lid.return_value = "966500000102"
        mock_send_text.return_value = {"status_code": 200}

        # Real-world WAHA payload: _data.mentionedJidList has @lid, while body has @<lid_digits>
        add_payload = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_add_lid_dup",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-add @100000000000001 منشن تست",
                "fromMe": True,
                "hasMedia": False,
                "_data": {
                    "mentionedJidList": ["100000000000001@lid"],
                },
            },
        }
        asyncio.run(process_incoming_message(add_payload))

        stored = get_group_mention_list(self.group1, normalize_text("منشن تست"))
        self.assertIsNotNone(stored)
        # Must store ONLY the 1 resolved phone mention, never the raw LID ID!
        self.assertEqual(stored["members"], ["966500000102@c.us"])
        self.assertIn("حفظ 1 عضو", mock_send_text.call_args[1]["text"])

        # Triggering '-منشن تست' must mention ONLY @966500000102
        mock_send_text.reset_mock()
        asyncio.run(process_incoming_message({
            "event": "message",
            "session": "default",
            "payload": {
                "id": "msg_trig_lid_dup",
                "chatId": self.group1,
                "from": self.group1,
                "author": "966500000104@c.us",
                "body": "-منشن تست",
                "fromMe": True,
                "hasMedia": False,
            },
        }))
        self.assertTrue(mock_send_text.called)
        kwargs = mock_send_text.call_args[1]
        self.assertEqual(kwargs["text"], "@966500000102")
        self.assertEqual(kwargs["mentions"], ["966500000102@c.us"])


if __name__ == "__main__":
    unittest.main()
