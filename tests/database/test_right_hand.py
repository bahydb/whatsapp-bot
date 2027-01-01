import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import unittest
import asyncio
from unittest.mock import AsyncMock, patch

from app.database import (
    init_db, set_setting, get_setting,
    is_phone_right_hand, add_phone_to_blacklist, is_phone_blacklisted, remove_phone_from_blacklist_by_number
)
from app.messages.router import process_incoming_message
from app.features import group_alerts


class TestRightHand(unittest.TestCase):
    def setUp(self):
        init_db()
        self._orig_right_hand = get_setting("right_hand_numbers", "")
        
        # Clean up any leftover test data
        from app.database import db_session, delete_group_mention_list
        delete_group_mention_list("group_rh@g.us", "team")
        with db_session() as conn:
            conn.cursor().execute("DELETE FROM group_alerts WHERE group_id LIKE '%999111222333%'")
        # Set primary admin
        set_setting("admin_phone_number", "966500000104")
        # Set right hand numbers: one local Saudi format and one international
        set_setting("right_hand_numbers", "0500000207, 966500000230")
        set_setting("reply_in_groups", "1")
        set_setting("bot_enabled", "1")

    def tearDown(self):
        set_setting("right_hand_numbers", self._orig_right_hand)

    def test_right_hand_db_helpers(self):
        # Local format matching
        self.assertTrue(is_phone_right_hand("966500000207"))
        self.assertTrue(is_phone_right_hand("0500000207"))
        self.assertTrue(is_phone_right_hand("+966500000207"))
        self.assertTrue(is_phone_right_hand("966500000207@c.us"))

        # International format matching
        self.assertTrue(is_phone_right_hand("966500000230"))
        self.assertTrue(is_phone_right_hand("0500000230"))

        # Non-right-hand number
        self.assertFalse(is_phone_right_hand("966500000000"))
        self.assertFalse(is_phone_right_hand("0500000000"))

        # Primary admin is not necessarily in right hand list unless added
        self.assertFalse(is_phone_right_hand("966500000104"))

    def test_right_hand_can_execute_admin_only_custom_command(self):
        # Admin-only custom command
        mock_commands = [
            {
                "id": 101,
                "triggers": "secret",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Confidential info",
                "admin_only": 1,
                "is_active": 1,
            }
        ]

        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        # 1. Right hand member sends 'secret' -> should be allowed
        payload_rh = {
            "event": "message",
            "payload": {
                "id": "msg_rh_1",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000207@c.us",
                "body": "secret",
                "fromMe": False,
                "hasMedia": False,
            }
        }

        with patch("app.features.custom_commands.handler.get_active_commands", return_value=mock_commands), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_rh))
            self.assertEqual(len(sent_texts), 1)
            self.assertEqual(sent_texts[0]["text"], "Confidential info")

        # 2. Ordinary user sends 'secret' -> should be ignored (admin_only gate)
        sent_texts.clear()
        payload_ordinary = {
            "event": "message",
            "payload": {
                "id": "msg_ord_1",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000226@c.us",
                "body": "secret",
                "fromMe": False,
                "hasMedia": False,
            }
        }

        with patch("app.features.custom_commands.handler.get_active_commands", return_value=mock_commands), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_ordinary))
            self.assertEqual(len(sent_texts), 0)

    def test_right_hand_can_ban_and_unban(self):
        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        # Target user to ban
        target_phone = "966500000217"
        remove_phone_from_blacklist_by_number(target_phone)
        self.assertFalse(is_phone_blacklisted(target_phone))

        # Right Hand member replies 'ban' to target
        payload_ban = {
            "event": "message",
            "payload": {
                "id": "msg_ban_1",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000207@c.us",
                "body": "-ban",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "target_msg_1",
                    "participant": f"{target_phone}@c.us"
                }
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_ban))
            self.assertTrue(is_phone_blacklisted(target_phone))
            self.assertEqual(len(sent_texts), 1)

        # Right Hand member replies 'unban' to target
        sent_texts.clear()
        payload_unban = {
            "event": "message",
            "payload": {
                "id": "msg_unban_1",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000207@c.us",
                "body": "-unban",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "target_msg_1",
                    "participant": f"{target_phone}@c.us"
                }
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_unban))
            self.assertFalse(is_phone_blacklisted(target_phone))
            self.assertEqual(len(sent_texts), 1)

    def test_primary_admin_can_ban_and_unban_right_hand(self):
        rh_phone = "966500000207"
        remove_phone_from_blacklist_by_number(rh_phone)
        self.assertFalse(is_phone_blacklisted(rh_phone))

        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        # 1. Primary admin replies 'ban' to right hand
        payload_ban_rh = {
            "event": "message",
            "payload": {
                "id": "msg_ban_rh",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000104@c.us",  # Primary admin
                "body": "-ban",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "rh_msg_1",
                    "participant": f"{rh_phone}@c.us"
                }
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_ban_rh))
            # Right hand MUST be blacklisted by primary admin!
            self.assertTrue(is_phone_blacklisted(rh_phone))
            self.assertEqual(len(sent_texts), 1)

        # 2. Blacklisted right hand tries to execute admin command -> ignored / blocked!
        mock_commands = [
            {
                "id": 102,
                "triggers": "rhsecret",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Secret data",
                "admin_only": 1,
                "is_active": 1,
            }
        ]
        sent_texts.clear()
        payload_blocked_rh = {
            "event": "message",
            "payload": {
                "id": "msg_rh_blocked",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": f"{rh_phone}@c.us",
                "body": "rhsecret",
                "fromMe": False,
                "hasMedia": False,
            }
        }
        with patch("app.features.custom_commands.handler.get_active_commands", return_value=mock_commands), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_blocked_rh))
            self.assertEqual(len(sent_texts), 0)

        # 3. Primary admin replies 'unban' to right hand
        sent_texts.clear()
        payload_unban_rh = {
            "event": "message",
            "payload": {
                "id": "msg_unban_rh",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000104@c.us",  # Primary admin
                "body": "-unban",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "rh_msg_1",
                    "participant": f"{rh_phone}@c.us"
                }
            }
        }
        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_unban_rh))
            # Right hand is unbanned!
            self.assertFalse(is_phone_blacklisted(rh_phone))
            self.assertEqual(len(sent_texts), 1)

    def test_right_hand_cannot_ban_primary_admin(self):
        admin_phone = "966500000104"
        rh_phone = "966500000207"
        remove_phone_from_blacklist_by_number(admin_phone)

        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        # Right Hand tries to ban primary admin
        payload = {
            "event": "message",
            "payload": {
                "id": "msg_rh_ban_admin",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": f"{rh_phone}@c.us",
                "body": "-ban",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "admin_msg_1",
                    "participant": f"{admin_phone}@c.us"
                }
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload))
            # Primary admin must NOT be blacklisted
            self.assertFalse(is_phone_blacklisted(admin_phone))
            # Command must be silently ignored
            self.assertEqual(len(sent_texts), 0)

    def test_right_hand_cannot_ban_another_right_hand(self):
        rh1_phone = "966500000207"
        rh2_phone = "966500000230"
        remove_phone_from_blacklist_by_number(rh2_phone)

        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        # Right Hand 1 tries to ban Right Hand 2
        payload = {
            "event": "message",
            "payload": {
                "id": "msg_rh_ban_rh",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": f"{rh1_phone}@c.us",
                "body": "-ban",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "rh2_msg_1",
                    "participant": f"{rh2_phone}@c.us"
                }
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload))
            # Right Hand 2 must NOT be blacklisted
            self.assertFalse(is_phone_blacklisted(rh2_phone))
            # Silently ignored
            self.assertEqual(len(sent_texts), 0)

    def test_right_hand_cannot_unban_another_right_hand(self):
        rh1_phone = "966500000207"
        rh2_phone = "966500000230"
        add_phone_to_blacklist(rh2_phone, reason="Banned by primary admin")
        self.assertTrue(is_phone_blacklisted(rh2_phone))

        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        # Right Hand 1 tries to unban Right Hand 2
        payload = {
            "event": "message",
            "payload": {
                "id": "msg_rh_unban_rh",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": f"{rh1_phone}@c.us",
                "body": "-unban",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "rh2_msg_1",
                    "participant": f"{rh2_phone}@c.us"
                }
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload))
            # Right Hand 2 must STILL be blacklisted!
            self.assertTrue(is_phone_blacklisted(rh2_phone))
            # Silently ignored
            self.assertEqual(len(sent_texts), 0)

        # Cleanup
        remove_phone_from_blacklist_by_number(rh2_phone)

    def test_right_hand_can_use_add_and_delete_mention_list(self):
        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        # Right Hand creates list: -add @966500000221 team
        payload_add = {
            "event": "message",
            "payload": {
                "id": "msg_add_1",
                "chatId": "group_rh@g.us",
                "from": "group_rh@g.us",
                "author": "966500000207@c.us",
                "body": "-add @966500000221 team",
                "fromMe": False,
                "hasMedia": False,
                "mentionedIds": ["966500000221@c.us"]
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_add))
            self.assertEqual(len(sent_texts), 1)
            self.assertIn("تم إنشاء قائمة المنشن `-team`", sent_texts[0]["text"])

        # Right Hand deletes list: -delete team
        sent_texts.clear()
        payload_del = {
            "event": "message",
            "payload": {
                "id": "msg_del_1",
                "chatId": "group_rh@g.us",
                "from": "group_rh@g.us",
                "author": "966500000207@c.us",
                "body": "-delete team",
                "fromMe": False,
                "hasMedia": False,
            }
        }

        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_del))
            self.assertEqual(len(sent_texts), 1)
            self.assertIn("تم حذف قائمة المنشن `-team`", sent_texts[0]["text"])

    def test_group_addition_alert_sent_only_to_primary_admin(self):
        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        payload_join = {
            "event": "group.v2.join",
            "session": "default",
            "payload": {
                "group": {"id": "120363999111222333@g.us", "subject": "New Test Group"},
                "author": "966500000208@c.us"
            }
        }

        admin_ident = {"phone": "966500000104", "lid": "100000000000003"}

        with patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=admin_ident)), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(group_alerts.check("group.v2.join", payload_join, "default"))
            self.assertEqual(len(sent_texts), 1)
            # Must be sent ONLY to primary admin, NOT to right hand
            self.assertEqual(sent_texts[0]["chat_id"], "966500000104@c.us")
            self.assertNotEqual(sent_texts[0]["chat_id"], "966500000207@c.us")
            self.assertNotEqual(sent_texts[0]["chat_id"], "966500000230@c.us")

    def test_right_hand_can_delete_messages_with_ahzifha(self):
        deleted_msgs = []
        sent_texts = []

        async def mock_delete_msg(chat_id, message_id, **kwargs):
            deleted_msgs.append({"chat_id": chat_id, "message_id": message_id})
            return {"status_code": 200}

        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        bot_ident = {"id": "966500000101@c.us", "phone": "966500000101", "lid": "100000000000004@lid", "push_name": "My Bot"}
        admin_ident = {"phone": "966500000104", "lid": "100000000000003"}
        rh_ident = {"phone": "966500000207", "lid": None}

        # Right Hand replies '-احذفها' to another user's message in a group
        payload_del_msg = {
            "event": "message",
            "session": "default",
            "payload": {
                "id": "false_group1@g.us_RH_DEL_TRIG",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000207@c.us",
                "body": "-احذفها",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "false_group1@g.us_TARGET_MSG",
                    "participant": "966500000226@c.us"
                }
            }
        }

        # Case A: Right Hand WITHOUT WA group admin status -> silently rejected (0 deleted messages, 0 sent texts)
        with patch("app.whatsapp.delete_message", side_effect=mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=admin_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=rh_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_del_msg))
            self.assertEqual(len(deleted_msgs), 0, "Right Hand without WA group admin status must not delete messages")
            self.assertEqual(len(sent_texts), 0, "Unauthorized deletion attempt must be silently ignored")

        # Case B: Right Hand WITH WA group admin status -> authorized (deletes both target message and trigger message)
        deleted_msgs.clear()
        sent_texts.clear()
        with patch("app.whatsapp.delete_message", side_effect=mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=admin_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=rh_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": True})):
            asyncio.run(process_incoming_message(payload_del_msg))
            self.assertEqual(len(deleted_msgs), 2, "Right Hand with WA group admin status must delete target and trigger")
            self.assertEqual(deleted_msgs[0]["message_id"], "false_group1@g.us_TARGET_MSG")
            self.assertEqual(deleted_msgs[1]["message_id"], "false_group1@g.us_RH_DEL_TRIG")
            self.assertEqual(len(sent_texts), 0)

    def test_settings_api_right_hand_crud(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.core.auth import create_session
        from app.core.config import SESSION_COOKIE_NAME

        client = TestClient(app)
        token = create_session("admin")
        client.cookies.set(SESSION_COOKIE_NAME, token)

        # 1. Update right_hand_numbers via API
        update_res = client.post("/api/settings", json={
            "right_hand_numbers": "966500000222, 966500000228"
        })
        self.assertEqual(update_res.status_code, 200)
        self.assertEqual(get_setting("right_hand_numbers"), "966500000222, 966500000228")

        # 2. Get settings via API
        get_res = client.get("/api/settings")
        self.assertEqual(get_res.status_code, 200)
        data = get_res.json()
        self.assertEqual(data.get("right_hand_numbers"), "966500000222, 966500000228")

    def test_db_add_and_remove_right_hand_helpers(self):
        from app.database import add_right_hand_number, remove_right_hand_number
        set_setting("right_hand_numbers", "0500000207")
        
        # Add new number
        self.assertTrue(add_right_hand_number("966500000214"))
        self.assertTrue(is_phone_right_hand("966500000214"))
        
        # Adding same number again returns False
        self.assertFalse(add_right_hand_number("0500000214"))
        
        # Remove existing number
        self.assertTrue(remove_right_hand_number("966500000214"))
        self.assertFalse(is_phone_right_hand("966500000214"))
        
        # Removing non-existing returns False
        self.assertFalse(remove_right_hand_number("966500000214"))

    def test_primary_admin_add_and_remove_right_hand_in_group(self):
        set_setting("right_hand_numbers", "0500000207")
        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text, "mentions": kwargs.get("mentions", [])})
            return {"status_code": 200}

        target_phone = "966500000224"
        self.assertFalse(is_phone_right_hand(target_phone))

        # 1. Primary admin: -add @target right hand
        payload_add = {
            "event": "message",
            "payload": {
                "id": "msg_rh_add_1",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000104@c.us",  # Primary admin
                "body": f"-add @{target_phone} right hand",
                "fromMe": False,
                "hasMedia": False,
                "mentionedIds": [f"{target_phone}@c.us"]
            }
        }
        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_add))
            self.assertTrue(is_phone_right_hand(target_phone))
            self.assertEqual(len(sent_texts), 1)
            self.assertIn(f"✅ Added @{target_phone} to Right Hand", sent_texts[0]["text"])

        # 2. Primary admin tries to add target again -> already Right Hand
        sent_texts.clear()
        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_add))
            self.assertEqual(len(sent_texts), 1)
            self.assertIn(f"@{target_phone} is already a Right Hand", sent_texts[0]["text"])

        # 3. Primary admin: -remove @target right hand
        sent_texts.clear()
        payload_remove = {
            "event": "message",
            "payload": {
                "id": "msg_rh_rem_1",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000104@c.us",  # Primary admin
                "body": f"-remove @{target_phone} right hand",
                "fromMe": False,
                "hasMedia": False,
                "mentionedIds": [f"{target_phone}@c.us"]
            }
        }
        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_remove))
            self.assertFalse(is_phone_right_hand(target_phone))
            self.assertEqual(len(sent_texts), 1)
            self.assertIn(f"✅ Removed @{target_phone} from Right Hand", sent_texts[0]["text"])

        # 4. Primary admin tries to remove target again -> not in Right Hand
        sent_texts.clear()
        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_remove))
            self.assertEqual(len(sent_texts), 1)
            self.assertIn(f"@{target_phone} is not in Right Hand", sent_texts[0]["text"])

    def test_primary_admin_add_and_remove_by_quoting(self):
        set_setting("right_hand_numbers", "")
        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        target_phone = "966500000213"
        # 1. Primary admin replies "-add right hand" to target's message
        payload_quote_add = {
            "event": "message",
            "payload": {
                "id": "msg_quote_add",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000104@c.us",  # Primary admin
                "body": "-add right hand",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "target_msg_id",
                    "participant": f"{target_phone}@c.us"
                }
            }
        }
        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_quote_add))
            self.assertTrue(is_phone_right_hand(target_phone))
            self.assertEqual(len(sent_texts), 1)
            self.assertIn(f"✅ Added @{target_phone} to Right Hand", sent_texts[0]["text"])

        # 2. Primary admin replies "-remove right hand" to target's message
        sent_texts.clear()
        payload_quote_remove = {
            "event": "message",
            "payload": {
                "id": "msg_quote_rem",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": "966500000104@c.us",  # Primary admin
                "body": "-remove right hand",
                "fromMe": False,
                "hasMedia": False,
                "replyTo": {
                    "id": "target_msg_id",
                    "participant": f"{target_phone}@c.us"
                }
            }
        }
        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload_quote_remove))
            self.assertFalse(is_phone_right_hand(target_phone))
            self.assertEqual(len(sent_texts), 1)
            self.assertIn(f"✅ Removed @{target_phone} from Right Hand", sent_texts[0]["text"])

    def test_non_primary_admin_cannot_add_or_remove_right_hand(self):
        # A Right Hand member (or regular user) tries to use -add @user right hand
        rh_caller = "966500000207"
        set_setting("right_hand_numbers", rh_caller)
        target_phone = "966500000221"

        sent_texts = []
        async def mock_send_text(chat_id, text, **kwargs):
            sent_texts.append({"chat_id": chat_id, "text": text})
            return {"status_code": 200}

        payload = {
            "event": "message",
            "payload": {
                "id": "msg_rh_unauth",
                "chatId": "group1@g.us",
                "from": "group1@g.us",
                "author": f"{rh_caller}@c.us",
                "body": f"-add @{target_phone} right hand",
                "fromMe": False,
                "hasMedia": False,
                "mentionedIds": [f"{target_phone}@c.us"]
            }
        }
        with patch("app.whatsapp.send_text", side_effect=mock_send_text):
            asyncio.run(process_incoming_message(payload))
            # Must NOT be added!
            self.assertFalse(is_phone_right_hand(target_phone))
            # Must be silently ignored
            self.assertEqual(len(sent_texts), 0)


if __name__ == "__main__":
    unittest.main()
