"""
tests/test_delete_and_kick.py
"""

import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import asyncio
import unittest
from unittest.mock import AsyncMock, patch, MagicMock
from typing import Optional, List, Dict, Any

from fastapi.testclient import TestClient

from app.main import app
from app.core.auth import create_session
from app.core.config import SESSION_COOKIE_NAME
from app.database import init_db, get_setting, set_setting
from app.messages.router import process_incoming_message
from app.features.moderation.delete import is_delete_message_trigger
from app.features.moderation.kick import is_kick_command_trigger
import app.whatsapp as waha


def make_msg_payload(
    body: str,
    sender_jid: str,
    chat_id: str = "group1@g.us",
    reply_to_id: Optional[str] = None,
    reply_to_participant: Optional[str] = None,
    mentioned_jids: Optional[List[str]] = None,
    from_me: bool = False,
    msg_id: str = "TRIG_MSG_100",
) -> dict:
    """Builds a standardized WAHA message webhook payload."""
    payload: Dict[str, Any] = {
        "id": f"false_{chat_id}_{msg_id}",
        "chatId": chat_id,
        "from": chat_id,
        "author": sender_jid,
        "body": body,
        "fromMe": from_me,
        "hasMedia": False,
        "_data": {},
    }
    if reply_to_id or reply_to_participant:
        target_id = reply_to_id or "false_group1@g.us_TARGET_MSG_200"
        target_part = reply_to_participant or "966500000226@c.us"
        payload["replyTo"] = {
            "id": target_id,
            "participant": target_part,
        }
        payload["_data"]["quotedMsg"] = {
            "id": target_id,
            "author": target_part,
            "fromMe": False,
        }
    if mentioned_jids:
        payload["mentionedIds"] = mentioned_jids
        payload["_data"]["mentionedJidList"] = mentioned_jids

    return {
        "event": "message",
        "session": "default",
        "payload": payload,
    }


class BaseModerationTestCase(unittest.TestCase):
    """Common setup providing identities and mock accumulators."""

    def setUp(self):
        super().setUp()

        set_setting("admin_phone_number", "966500000104")
        set_setting("right_hand_numbers", "966500000207")
        set_setting("reply_in_groups", "1")
        set_setting("bot_enabled", "1")

        self.bot_ident = {
            "id": "966500000101@c.us",
            "phone": "966500000101",
            "lid": "100000000000004@lid",
            "push_name": "My Bot",
        }
        self.owner_ident = {
            "id": "966500000104@c.us",
            "phone": "966500000104",
            "lid": "100000000000003@lid",
        }
        self.wa_admin_ident = {
            "id": "966500000106@c.us",
            "phone": "966500000106",
            "lid": "111222333444@lid",
        }
        self.peer_wa_admin_ident = {
            "id": "966500000233@c.us",
            "phone": "966500000233",
            "lid": "555666777888@lid",
        }
        self.rh_ident = {
            "id": "966500000207@c.us",
            "phone": "966500000207",
            "lid": None,
        }
        self.member_ident = {
            "id": "966500000226@c.us",
            "phone": "966500000226",
            "lid": None,
        }

        self.deleted_msgs: List[Dict[str, Any]] = []
        self.sent_texts: List[Dict[str, Any]] = []
        self.removed_participants: List[Dict[str, Any]] = []

    async def mock_delete_msg(self, chat_id, message_id, **kwargs):
        self.deleted_msgs.append({"chat_id": chat_id, "message_id": message_id})
        return {"status_code": 200}

    async def mock_send_text(self, chat_id, text, reply_to=None, mentions=None, **kwargs):
        self.sent_texts.append({
            "chat_id": chat_id,
            "text": text,
            "reply_to": reply_to,
            "mentions": mentions or [],
        })
        return {"status_code": 200}

    async def mock_remove_participants(self, group_id, target_jids, **kwargs):
        self.removed_participants.append({
            "group_id": group_id,
            "target_jids": target_jids,
        })
        return {"status_code": 200, "removed_jids": target_jids}


# ==============================================================================
# SUITE 1: Trigger Parsing & Normalization
# ==============================================================================
class TestTriggerParsing(unittest.TestCase):

    def test_delete_trigger_in_groups(self):
        # Strict leading dash required in groups
        self.assertTrue(is_delete_message_trigger("-احذفها", is_group=True))
        self.assertTrue(is_delete_message_trigger("- احذفها", is_group=True))
        self.assertTrue(is_delete_message_trigger("—احذفها", is_group=True))
        self.assertTrue(is_delete_message_trigger("–احذفها", is_group=True))
        self.assertTrue(is_delete_message_trigger("ـاحذفها", is_group=True))

        # Bare command without dash must fail in groups
        self.assertFalse(is_delete_message_trigger("احذفها", is_group=True))
        # Variant conjugations must fail
        self.assertFalse(is_delete_message_trigger("-احذفه", is_group=True))
        self.assertFalse(is_delete_message_trigger("-احذف", is_group=True))
        self.assertFalse(is_delete_message_trigger("-احذفها بسرعة", is_group=True))
        self.assertFalse(is_delete_message_trigger("", is_group=True))
        self.assertFalse(is_delete_message_trigger(None, is_group=True))

    def test_delete_trigger_in_dms(self):
        # Optional leading dash in DMs
        self.assertTrue(is_delete_message_trigger("احذفها", is_group=False))
        self.assertTrue(is_delete_message_trigger("-احذفها", is_group=False))
        self.assertTrue(is_delete_message_trigger("—احذفها", is_group=False))
        self.assertFalse(is_delete_message_trigger("احذفه", is_group=False))

    def test_kick_trigger_in_groups(self):
        # Strictly -اطرد with leading dash in groups
        self.assertTrue(is_kick_command_trigger("-اطرد", is_group=True))
        self.assertTrue(is_kick_command_trigger("- اطرد", is_group=True))
        self.assertTrue(is_kick_command_trigger("—اطرد", is_group=True))
        self.assertTrue(is_kick_command_trigger("–اطرد", is_group=True))

        # Mentions must be stripped cleanly
        self.assertTrue(is_kick_command_trigger("-اطرد @966500000226", is_group=True))
        self.assertTrue(is_kick_command_trigger("-اطرد @966500000226 @966500000221", is_group=True))
        self.assertTrue(is_kick_command_trigger("-اطرد @100000000000003@lid", is_group=True))

        # Rejections
        self.assertFalse(is_kick_command_trigger("اطرد", is_group=True), "Bare 'اطرد' without dash must be rejected")
        self.assertFalse(is_kick_command_trigger("-اطردني", is_group=True))
        self.assertFalse(is_kick_command_trigger("-اطردهم", is_group=True))
        self.assertFalse(is_kick_command_trigger("-طرد", is_group=True))
        self.assertFalse(is_kick_command_trigger("kick", is_group=True))
        self.assertTrue(is_kick_command_trigger("-kick", is_group=True))
        self.assertFalse(is_kick_command_trigger("-اطرد فلان", is_group=True), "Non-mention trailing text rejected")
        self.assertFalse(is_kick_command_trigger("", is_group=True))
        self.assertFalse(is_kick_command_trigger(None, is_group=True))

    def test_kick_trigger_in_dms_strictly_ignored(self):
        # -اطرد is strictly groups-only; never active in DMs
        self.assertFalse(is_kick_command_trigger("-اطرد", is_group=False))
        self.assertFalse(is_kick_command_trigger("اطرد", is_group=False))
        self.assertFalse(is_kick_command_trigger("-اطرد @966500000226", is_group=False))


# ==============================================================================
# SUITE 2: Bot Non-Admin Behavior
# ==============================================================================
class TestBotNonAdminBehavior(BaseModerationTestCase):

    def test_delete_bot_own_msg_allowed_by_any_member_when_bot_not_admin(self):
        # When bot is not admin, ANY member can delete the bot's own message
        payload = make_msg_payload(
            body="-احذفها",
            sender_jid="966500000226@c.us",
            reply_to_id="true_group1@g.us_BOT_MSG_123",
            reply_to_participant="966500000101@c.us",
        )
        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.member_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload))

            # Only bot's own message is deleted; trigger msg is not deleted because bot is not admin
            self.assertEqual(len(self.deleted_msgs), 1)
            self.assertEqual(self.deleted_msgs[0]["message_id"], "true_group1@g.us_BOT_MSG_123")
            # Silent operation; no error message sent
            self.assertEqual(len(self.sent_texts), 0)

    def test_delete_other_msg_bot_not_admin_owner_gets_reply(self):
        payload = make_msg_payload(
            body="-احذفها",
            sender_jid="966500000104@c.us",
            reply_to_id="false_group1@g.us_USER_MSG_456",
            reply_to_participant="966500000226@c.us",
            msg_id="OWNER_DEL_TRIG",
        )
        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload))

            self.assertEqual(len(self.deleted_msgs), 0)
            self.assertEqual(len(self.sent_texts), 1)
            self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")
            self.assertEqual(self.sent_texts[0]["reply_to"], "false_group1@g.us_OWNER_DEL_TRIG")

    def test_delete_other_msg_bot_not_admin_wa_admin_gets_reply(self):
        payload = make_msg_payload(
            body="-احذفها",
            sender_jid="966500000106@c.us",
            reply_to_id="false_group1@g.us_USER_MSG_456",
            reply_to_participant="966500000226@c.us",
            msg_id="WA_ADMIN_DEL_TRIG",
        )
        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.wa_admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": True})):
            asyncio.run(process_incoming_message(payload))

            self.assertEqual(len(self.deleted_msgs), 0)
            self.assertEqual(len(self.sent_texts), 1)
            self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")

    def test_delete_other_msg_bot_not_admin_unauthorized_silently_ignored(self):
        # 1. Normal member
        payload_normal = make_msg_payload(
            body="-احذفها",
            sender_jid="966500000226@c.us",
            reply_to_id="false_group1@g.us_USER_MSG_456",
            reply_to_participant="966500000221@c.us",
        )
        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.member_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_normal))
            self.assertEqual(len(self.deleted_msgs), 0)
            self.assertEqual(len(self.sent_texts), 0, "Normal member attempt must be silently ignored")

        # 2. Right Hand without WA admin status
        payload_rh = make_msg_payload(
            body="-احذفها",
            sender_jid="966500000207@c.us",
            reply_to_id="false_group1@g.us_USER_MSG_456",
            reply_to_participant="966500000221@c.us",
        )
        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.rh_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_rh))
            self.assertEqual(len(self.deleted_msgs), 0)
            self.assertEqual(len(self.sent_texts), 0, "Right Hand without WA admin status must be silently ignored")

    def test_kick_bot_not_admin_authorized_callers_get_reply(self):
        # Owner attempts kick when bot is not admin
        payload_owner = make_msg_payload(
            body="-اطرد @966500000226",
            sender_jid="966500000104@c.us",
            mentioned_jids=["966500000226@c.us"],
            msg_id="KICK_TRIG_OWNER",
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_owner))
            self.assertEqual(len(self.removed_participants), 0)
            self.assertEqual(len(self.sent_texts), 1)
            self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")
            self.assertEqual(self.sent_texts[0]["reply_to"], "false_group1@g.us_KICK_TRIG_OWNER")

        # WA Admin attempts kick when bot is not admin
        self.sent_texts.clear()
        payload_wa_admin = make_msg_payload(
            body="-اطرد @966500000226",
            sender_jid="966500000106@c.us",
            mentioned_jids=["966500000226@c.us"],
            msg_id="KICK_TRIG_ADMIN",
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.wa_admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": True})):
            asyncio.run(process_incoming_message(payload_wa_admin))
            self.assertEqual(len(self.removed_participants), 0)
            self.assertEqual(len(self.sent_texts), 1)
            self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")

    def test_kick_bot_not_admin_unauthorized_silently_ignored(self):
        # Normal member attempts kick when bot is not admin
        payload_normal = make_msg_payload(
            body="-اطرد @966500000226",
            sender_jid="966500000226@c.us",
            mentioned_jids=["966500000226@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.member_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_normal))
            self.assertEqual(len(self.removed_participants), 0)
            self.assertEqual(len(self.sent_texts), 0, "Normal member kick must be silently ignored")

        # Right Hand IS authorized for kick -> receives 'the bot is not an admin' when bot is not admin
        payload_rh = make_msg_payload(
            body="-اطرد @966500000226",
            sender_jid="966500000207@c.us",
            mentioned_jids=["966500000226@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.rh_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": False, "is_user_group_admin": False})):
            asyncio.run(process_incoming_message(payload_rh))
            self.assertEqual(len(self.removed_participants), 0)
            self.assertEqual(len(self.sent_texts), 1, "Right Hand is authorized for kick and gets bot-not-admin notice")
            self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")


# ==============================================================================
# SUITE 3: Target Protection Hierarchy (Bot IS Admin)
# ==============================================================================
class TestKickProtectionHierarchy(BaseModerationTestCase):

    def _setup_status_mock(self, caller_admin: bool, target_admin_jids: Optional[List[str]] = None):
        """Creates a mock get_group_admin_status responding dynamically to caller & targets."""
        target_admin_jids = target_admin_jids or []

        async def mock_status(group_id, user_phone="", user_lid="", user_raw="", **kwargs):
            raw_target = str(user_raw or user_phone or user_lid)
            is_target_match = any(admin_jid in raw_target for admin_jid in target_admin_jids)
            if user_raw and not (user_phone or user_lid):
                # Checking target peer admin status
                is_user_admin = is_target_match
            else:
                # Checking caller admin status
                is_user_admin = caller_admin or is_target_match
            return {
                "is_bot_group_admin": True,
                "is_user_group_admin": is_user_admin,
            }
        return mock_status

    def test_kick_owner_and_bot_immune(self):
        # 1. WA Admin tries to kick Owner -> Blocked
        payload_kick_owner = make_msg_payload(
            body="-اطرد @966500000104",
            sender_jid="966500000106@c.us",
            mentioned_jids=["966500000104@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.wa_admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", side_effect=self._setup_status_mock(caller_admin=True, target_admin_jids=["966500000104@c.us"])):
            asyncio.run(process_incoming_message(payload_kick_owner))
            self.assertEqual(len(self.removed_participants), 0, "Bot Owner cannot be kicked by WA Admin")
            self.assertEqual(len(self.sent_texts), 0)

        # 2. WA Admin tries to kick Bot -> Blocked
        payload_kick_bot = make_msg_payload(
            body="-اطرد @966500000101",
            sender_jid="966500000106@c.us",
            mentioned_jids=["966500000101@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.wa_admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", side_effect=self._setup_status_mock(caller_admin=True)):
            asyncio.run(process_incoming_message(payload_kick_bot))
            self.assertEqual(len(self.removed_participants), 0, "Bot itself cannot be kicked")
            self.assertEqual(len(self.sent_texts), 0)

    def test_kick_owner_sends_protection_sticker_when_configured(self):
        import base64
        from app.database import set_setting
        dummy_webp = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x000\x01\x00\x9d\x01*\x01\x00\x01\x00\x02\x004%\xa4\x00\x03p\x00\xfe\xfb\x94\x00\x00"
        set_setting("owner_protect_sticker", base64.b64encode(dummy_webp).decode("ascii"))
        sent_stickers = []

        async def mock_send_sticker(chat_id, file_bytes, mimetype="image/webp", session_name="default", reply_to=None):
            sent_stickers.append({"chat_id": chat_id, "file_bytes": file_bytes, "reply_to": reply_to})

        payload_kick_owner = make_msg_payload(
            body="-اطرد @966500000104",
            sender_jid="966500000106@c.us",
            mentioned_jids=["966500000104@c.us"],
            msg_id="OWNER_KICK_TRY",
        )
        try:
            with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
                 patch("app.whatsapp.send_sticker", side_effect=mock_send_sticker), \
                 patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.wa_admin_ident)), \
                 patch("app.whatsapp.get_group_admin_status", side_effect=self._setup_status_mock(caller_admin=True, target_admin_jids=["966500000104@c.us"])):
                asyncio.run(process_incoming_message(payload_kick_owner))
                self.assertEqual(len(self.removed_participants), 0, "Owner must not be kicked")
                self.assertEqual(len(sent_stickers), 1, "Protection sticker must be sent when someone tries to kick Owner")
                self.assertEqual(sent_stickers[0]["file_bytes"], dummy_webp)
                self.assertEqual(sent_stickers[0]["reply_to"], "false_group1@g.us_OWNER_KICK_TRY")
        finally:
            set_setting("owner_protect_sticker", "")

    def test_owner_authority_can_kick_anyone(self):
        # Owner can kick a WA Group Admin
        payload = make_msg_payload(
            body="-اطرد @966500000106",
            sender_jid="966500000104@c.us",
            mentioned_jids=["966500000106@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", side_effect=self._setup_status_mock(caller_admin=True, target_admin_jids=["966500000106@c.us"])):
            asyncio.run(process_incoming_message(payload))
            self.assertEqual(len(self.removed_participants), 1, "Owner can kick WA Group Admins")
            self.assertIn("966500000106@c.us", self.removed_participants[0]["target_jids"])
            self.assertEqual(len(self.sent_texts), 1)

    def test_wa_admin_can_kick_peer_wa_admin(self):
        # WA Admin kicks another WA Admin -> Allowed (for groups where all members have isAdmin: true)
        payload = make_msg_payload(
            body="-اطرد @966500000233",
            sender_jid="966500000106@c.us",
            mentioned_jids=["966500000233@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.wa_admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", side_effect=self._setup_status_mock(caller_admin=True, target_admin_jids=["966500000233@c.us"])):
            asyncio.run(process_incoming_message(payload))
            self.assertEqual(len(self.removed_participants), 1, "WA Admin can kick peer WA Admin")
            self.assertEqual(len(self.sent_texts), 1)

    def test_wa_admin_can_kick_normal_member(self):
        # WA Admin kicks normal member -> Allowed
        payload = make_msg_payload(
            body="-اطرد @966500000226",
            sender_jid="966500000106@c.us",
            mentioned_jids=["966500000226@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.wa_admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", side_effect=self._setup_status_mock(caller_admin=True, target_admin_jids=[])):
            asyncio.run(process_incoming_message(payload))
            self.assertEqual(len(self.removed_participants), 1, "WA Admin can kick normal member")
            self.assertEqual(len(self.sent_texts), 1)

    def test_wa_admin_can_kick_right_hand_without_wa_admin_status(self):
        # WA Admin kicks Right Hand member (who is NOT a WA group admin) -> Allowed
        payload = make_msg_payload(
            body="-اطرد @966500000207",
            sender_jid="966500000106@c.us",
            mentioned_jids=["966500000207@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.wa_admin_ident)), \
             patch("app.whatsapp.get_group_admin_status", side_effect=self._setup_status_mock(caller_admin=True, target_admin_jids=[])):
            asyncio.run(process_incoming_message(payload))
            self.assertEqual(len(self.removed_participants), 1, "Right Hand without WA admin status can be kicked")
            self.assertEqual(len(self.sent_texts), 1)

    def test_right_hand_with_wa_admin_status_can_kick_normal_member(self):
        # Right Hand member WITH WA group admin status kicks normal member -> Allowed
        payload = make_msg_payload(
            body="-اطرد @966500000226",
            sender_jid="966500000207@c.us",
            mentioned_jids=["966500000226@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.rh_ident)), \
             patch("app.whatsapp.get_group_admin_status", side_effect=self._setup_status_mock(caller_admin=True, target_admin_jids=[])):
            asyncio.run(process_incoming_message(payload))
            self.assertEqual(len(self.removed_participants), 1, "Right Hand with WA admin status can kick members")
            self.assertEqual(len(self.sent_texts), 1)


# ==============================================================================
# SUITE 4: WAHA Participant Removal & Confirmation Responses
# ==============================================================================
class TestWAHAParticipantRemovalAndResponse(BaseModerationTestCase):

    def test_waha_remove_group_participants_api(self):
        # Unit test for waha.remove_group_participants function
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b'{"status": "success"}'
        mock_response.json.return_value = {"status": "success"}

        mock_group_meta_resp = MagicMock()
        mock_group_meta_resp.status_code = 200
        mock_group_meta_resp.json.return_value = {
            "participants": [
                {"id": "966500000226@c.us"},
                {"id": "100000000000003@lid"},
            ]
        }

        mock_http_client = AsyncMock()
        mock_http_client.get.return_value = mock_group_meta_resp
        mock_http_client.post.return_value = mock_response

        with patch("app.whatsapp.get_http_client", return_value=mock_http_client):
            res = asyncio.run(waha.remove_group_participants(
                group_id="group1@g.us",
                target_jids=["966500000226@c.us"],
                session_name="default"
            ))

            self.assertEqual(res["status_code"], 200)
            self.assertIn("966500000226@c.us", res["removed_jids"])

            # Verify POST payload sent to WAHA API
            called_url = mock_http_client.post.call_args[0][0]
            self.assertIn("/api/default/groups/group1%40g.us/participants/remove", called_url)
            sent_payload = mock_http_client.post.call_args[1]["json"]
            self.assertEqual(sent_payload, {"participants": [{"id": "966500000226@c.us"}]})

    def test_kick_via_reply_confirmation_message_formatting(self):
        # Kicking via reply generates correct confirmation response and mentions
        payload = make_msg_payload(
            body="-اطرد",
            sender_jid="966500000104@c.us",
            reply_to_id="false_group1@g.us_TARGET_MSG",
            reply_to_participant="966500000226@c.us",
            msg_id="KICK_REPLY_TRIG",
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": True})):
            asyncio.run(process_incoming_message(payload))

            self.assertEqual(len(self.removed_participants), 1)
            self.assertEqual(len(self.sent_texts), 1)
            confirmation = self.sent_texts[0]
            self.assertEqual(confirmation["text"], "@966500000226 kicked")
            self.assertEqual(confirmation["reply_to"], "false_group1@g.us_KICK_REPLY_TRIG")
            self.assertIn("966500000226@c.us", confirmation["mentions"])

    def test_kick_custom_template_formatting(self):
        # Custom kick_response_template with {mention} and {phone}
        set_setting("kick_response_template", "وداعاً @{mention} - تم طردك بنجاح ({phone})")

        payload = make_msg_payload(
            body="-اطرد @966500000226",
            sender_jid="966500000104@c.us",
            mentioned_jids=["966500000226@c.us"],
        )
        with patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.resolve_sender_identity", new=AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": True})):
            asyncio.run(process_incoming_message(payload))

            self.assertEqual(len(self.sent_texts), 1)
            self.assertEqual(
                self.sent_texts[0]["text"],
                "وداعاً @966500000226 - تم طردك بنجاح (966500000226)"
            )
            self.assertIn("966500000226@c.us", self.sent_texts[0]["mentions"])


# ==============================================================================
# SUITE 5: Settings, Database & REST API
# ==============================================================================
class TestKickSettingsDatabaseAndAPI(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.auth_token = create_session("admin")
        self.client.cookies.set(SESSION_COOKIE_NAME, self.auth_token)

    def test_kick_template_seeded_by_default(self):
        # Database seeds '@{mention} kicked' on initialization
        self.assertEqual(get_setting("kick_response_template"), "@{mention} kicked")

        # Calling init_db again is idempotent and preserves custom changes
        set_setting("kick_response_template", "Custom: @{mention}")
        init_db()
        self.assertEqual(get_setting("kick_response_template"), "Custom: @{mention}")

    def test_api_get_settings_includes_kick_template(self):
        res = self.client.get("/api/settings")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("kick_response_template", data)
        self.assertEqual(data["kick_response_template"], "@{mention} kicked")

    def test_api_post_settings_updates_kick_template(self):
        res = self.client.post("/api/settings", json={
            "kick_response_template": "Kicked: @{mention}"
        })
        self.assertEqual(res.status_code, 200)
        self.assertEqual(get_setting("kick_response_template"), "Kicked: @{mention}")

    def test_api_put_custom_responses(self):
        res = self.client.put("/api/settings/custom-responses", json={
            "kick_response_template": "Out: @{mention}",
            "ban_response_template": "Banned: @{mention}"
        })
        self.assertEqual(res.status_code, 200)
        self.assertEqual(get_setting("kick_response_template"), "Out: @{mention}")
        self.assertEqual(get_setting("ban_response_template"), "Banned: @{mention}")

    def test_api_settings_unauthenticated_returns_401(self):
        unauth_client = TestClient(app)
        res_get = unauth_client.get("/api/settings")
        self.assertEqual(res_get.status_code, 401)

        res_post = unauth_client.post("/api/settings", json={"kick_response_template": "Test"})
        self.assertEqual(res_post.status_code, 401)

        res_put = unauth_client.put("/api/settings/custom-responses", json={"kick_response_template": "Test"})
        self.assertEqual(res_put.status_code, 401)


if __name__ == "__main__":
    unittest.main()
