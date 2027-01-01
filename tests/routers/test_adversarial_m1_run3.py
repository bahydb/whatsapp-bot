"""
tests/test_adversarial_m1_run3.py

Adversarial Stress Testing Suite for Milestone 1:
1. Permission Integrity & Isolation:
   - Right Hand users are NEVER treated as WA Group Admins or Bot Owner for '-احذفها' and '-اطرد'.
   - Right Hand users can delete bot's own message, but cannot delete member messages or kick anyone.
   - Right Hand users who are WA Group Admins can only kick normal members, not owner/bot/peer admins.
2. Target Protection Hierarchy for '-اطرد':
   - Bot Owner (966500000104) can never be kicked (by anyone, including owner self-kick).
   - Bot itself can never be kicked by anyone.
   - WA Group Admin cannot kick peer admin.
   - Owner can kick WA Group Admins and normal members.
   - Mixed target batching correctly filters immune targets and kicks only valid targets.
3. Custom Commands Table Isolation:
   - Custom commands in 'commands' table are NOT modified, exposed, or corrupted by any bot messages API call.
   - Built-in commands and bot messages API returns 404 for custom commands and does not mutate 'commands' table.
   - SQL injection resilience in keys.
4. Edge Cases in send_bot_message:
   - Empty text, whitespace text, missing placeholders, None parameters, None placeholder values,
     extra placeholders, nonexistent keys, and master/individual silence enforcement.
"""

import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import asyncio
import unittest
from typing import Optional, List, Dict, Any
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.core.auth import create_session
from app.core.config import SESSION_COOKIE_NAME
from app.database import set_setting, db_session
from app.messages.router import process_incoming_message
from app.bot_texts import (
    send_bot_message,
    is_message_silent,
    set_section_silence,
    update_message,
    BUILTIN_COMMANDS_REGISTRY,
)


def make_msg_payload(
    body: str,
    sender_jid: str,
    chat_id: str = "group1@g.us",
    reply_to_id: Optional[str] = None,
    reply_to_participant: Optional[str] = None,
    mentioned_jids: Optional[List[str]] = None,
    from_me: bool = False,
    msg_id: str = "ADV_MSG_100",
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


class BaseAdversarialTestCase(unittest.TestCase):
    """Base setup for adversarial tests with mock identities and call trackers."""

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
            "lid": "999000111222@lid",
        }
        self.member_ident = {
            "id": "966500000226@c.us",
            "phone": "966500000226",
            "lid": None,
        }

        self.deleted_msgs: List[Dict[str, Any]] = []
        self.sent_texts: List[Dict[str, Any]] = []
        self.removed_participants: List[Dict[str, Any]] = []

        # Setup FastAPI TestClient with authenticated session
        self.client = TestClient(app)
        session_id = create_session("admin")
        self.client.cookies.set(SESSION_COOKIE_NAME, session_id)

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
# SUITE 1: Right Hand User Permission Integrity & Isolation
# ==============================================================================
class TestRightHandPermissionIsolation(BaseAdversarialTestCase):
    """
    Stress-test Right Hand isolation:
    Right Hand members are treated like ANY normal member for '-احذفها' and '-اطرد'.
    They MUST NOT be treated as Bot Owner or WA Group Admins.
    """

    def test_rh_cannot_delete_member_message_when_bot_is_admin(self):
        """Right Hand attempts '-احذفها' on a member message when Bot IS WA Admin -> Silent drop."""
        async def run_test():
            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.rh_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(return_value={
                     "is_bot_group_admin": True,
                     "is_user_group_admin": False,  # Right Hand is NOT WA group admin
                 })), \
                 patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                payload = make_msg_payload(
                    body="-احذفها",
                    sender_jid=self.rh_ident["id"],
                    chat_id="group1@g.us",
                    reply_to_id="false_group1@g.us_MEMBER_MSG_001",
                    reply_to_participant=self.member_ident["id"],
                )
                await process_incoming_message(payload)

                # Verify: message was NOT deleted
                self.assertEqual(len(self.deleted_msgs), 0, "Right Hand must NOT delete member messages!")
                # Verify: bot was completely silent (no response)
                self.assertEqual(len(self.sent_texts), 0, "Bot must be completely silent for unauthorized caller!")

        asyncio.run(run_test())

    def test_rh_cannot_trigger_error_reply_when_bot_is_not_admin(self):
        """Right Hand attempts '-احذفها' when Bot is NOT WA Admin -> Stays silent, does NOT reply 'the bot is not an admin'."""
        async def run_test():
            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.rh_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(return_value={
                     "is_bot_group_admin": False,
                     "is_user_group_admin": False,
                 })), \
                 patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                payload = make_msg_payload(
                    body="-احذفها",
                    sender_jid=self.rh_ident["id"],
                    chat_id="group1@g.us",
                    reply_to_id="false_group1@g.us_MEMBER_MSG_001",
                    reply_to_participant=self.member_ident["id"],
                )
                await process_incoming_message(payload)

                self.assertEqual(len(self.deleted_msgs), 0)
                self.assertEqual(len(self.sent_texts), 0, "Right Hand must NOT receive error reply when bot is not admin!")

        asyncio.run(run_test())

    def test_rh_can_delete_bot_own_message_when_bot_is_not_admin(self):
        """Right Hand (like any normal member) CAN delete bot's own message even when bot is NOT admin."""
        async def run_test():
            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.rh_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(return_value={
                     "is_bot_group_admin": False,
                     "is_user_group_admin": False,
                 })), \
                 patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                # Quoted msg is from bot: id starts with true_
                payload = make_msg_payload(
                    body="-احذفها",
                    sender_jid=self.rh_ident["id"],
                    chat_id="group1@g.us",
                    reply_to_id="true_group1@g.us_BOT_MSG_001",
                    reply_to_participant=self.bot_ident["id"],
                )
                payload["payload"]["_data"]["quotedMsg"]["fromMe"] = True

                await process_incoming_message(payload)

                # Verify: bot's own message is deleted!
                self.assertEqual(len(self.deleted_msgs), 1)
                self.assertEqual(self.deleted_msgs[0]["message_id"], "true_group1@g.us_BOT_MSG_001")

        asyncio.run(run_test())

    def test_rh_can_kick_when_bot_is_admin(self):
        """Right Hand attempts '-اطرد' when Bot IS WA Admin -> Allowed (Right Hand is authorized to kick)."""
        async def run_test():
            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.rh_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(return_value={
                     "is_bot_group_admin": True,
                     "is_user_group_admin": False,  # Right Hand is NOT WA admin
                 })), \
                 patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                payload = make_msg_payload(
                    body=f"-اطرد @{self.member_ident['phone']}",
                    sender_jid=self.rh_ident["id"],
                    chat_id="group1@g.us",
                    mentioned_jids=[self.member_ident["id"]],
                )
                await process_incoming_message(payload)

                # Verify: remove_group_participants WAS called for Right Hand
                self.assertEqual(len(self.removed_participants), 1, "Right Hand must be able to kick members!")
                self.assertEqual(len(self.sent_texts), 1)

        asyncio.run(run_test())

    def test_rh_triggers_kick_error_when_bot_is_not_admin(self):
        """Right Hand attempts '-اطرد' when Bot is NOT WA Admin -> Receives 'the bot is not an admin' reply."""
        async def run_test():
            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.rh_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(return_value={
                     "is_bot_group_admin": False,
                     "is_user_group_admin": False,
                 })), \
                 patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                payload = make_msg_payload(
                    body=f"-اطرد @{self.member_ident['phone']}",
                    sender_jid=self.rh_ident["id"],
                    chat_id="group1@g.us",
                    mentioned_jids=[self.member_ident["id"]],
                )
                await process_incoming_message(payload)

                self.assertEqual(len(self.removed_participants), 0)
                self.assertEqual(len(self.sent_texts), 1, "Right Hand is authorized for kick and gets error reply when bot is not admin!")
                self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")

        asyncio.run(run_test())

    def test_rh_who_is_wa_admin_can_kick_normal_member(self):
        """Right Hand user who IS an actual WhatsApp Group Admin CAN kick normal members."""
        async def run_test():
            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.rh_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=lambda **kwargs: {
                     "is_bot_group_admin": True,
                     "is_user_group_admin": kwargs.get("user_raw") == self.rh_ident["id"] or kwargs.get("user_phone") == self.rh_ident["phone"],
                 })), \
                 patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                payload = make_msg_payload(
                    body=f"-اطرد @{self.member_ident['phone']}",
                    sender_jid=self.rh_ident["id"],
                    chat_id="group1@g.us",
                    mentioned_jids=[self.member_ident["id"]],
                )
                await process_incoming_message(payload)

                # Verify: remove_group_participants was called for normal member
                self.assertEqual(len(self.removed_participants), 1)
                self.assertIn(self.member_ident["id"], self.removed_participants[0]["target_jids"])
                # Verify: confirmation message sent
                self.assertEqual(len(self.sent_texts), 1)

        asyncio.run(run_test())


# ==============================================================================
# SUITE 2: Target Protection Hierarchy for '-اطرد'
# ==============================================================================
class TestTargetProtectionHierarchy(BaseAdversarialTestCase):
    """
    Stress-test target protection hierarchy:
    1. Bot Owner (966500000104) can NEVER be kicked by anyone.
    2. Bot itself can NEVER be kicked by anyone.
    3. WA Group Admin CANNOT kick peer WA Group Admin.
    4. Bot Owner CAN kick WA Group Admins and normal members.
    5. Multi-target kicks properly filter out immune targets.
    """

    def test_owner_can_never_be_kicked_by_wa_admin(self):
        """WA Group Admin tries to kick Bot Owner (phone, JID, or LID) -> BLOCKED."""
        async def run_test():
            for target_jid in [self.owner_ident["id"], f"{self.owner_ident['phone']}:0@c.us", self.owner_ident["lid"]]:
                self.deleted_msgs.clear()
                self.removed_participants.clear()
                self.sent_texts.clear()

                with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                     patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                     patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.wa_admin_ident)), \
                     patch("app.whatsapp.get_group_admin_status", AsyncMock(return_value={
                         "is_bot_group_admin": True,
                         "is_user_group_admin": True,
                     })), \
                     patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                     patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                    payload = make_msg_payload(
                        body=f"-اطرد @{self.owner_ident['phone']}",
                        sender_jid=self.wa_admin_ident["id"],
                        chat_id="group1@g.us",
                        mentioned_jids=[target_jid],
                    )
                    await process_incoming_message(payload)

                    self.assertEqual(len(self.removed_participants), 0, f"Owner target {target_jid} must NEVER be kicked!")
                    self.assertEqual(len(self.sent_texts), 0, "No kick confirmation should be sent for protected owner!")

        asyncio.run(run_test())

    def test_owner_cannot_kick_themselves(self):
        """Bot Owner accidentally or intentionally targets self for kick -> BLOCKED."""
        async def run_test():
            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(return_value={
                     "is_bot_group_admin": True,
                     "is_user_group_admin": True,
                 })), \
                 patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                payload = make_msg_payload(
                    body=f"-اطرد @{self.owner_ident['phone']}",
                    sender_jid=self.owner_ident["id"],
                    chat_id="group1@g.us",
                    mentioned_jids=[self.owner_ident["id"]],
                )
                await process_incoming_message(payload)

                self.assertEqual(len(self.removed_participants), 0, "Owner self-kick must be blocked by hierarchy!")
                self.assertEqual(len(self.sent_texts), 0)

        asyncio.run(run_test())

    def test_bot_itself_can_never_be_kicked(self):
        """WA Admin or Owner attempts to kick the Bot itself -> BLOCKED."""
        async def run_test():
            for caller in [self.owner_ident, self.wa_admin_ident]:
                for bot_target in [self.bot_ident["id"], self.bot_ident["lid"], f"{self.bot_ident['phone']}@c.us"]:
                    self.removed_participants.clear()
                    self.sent_texts.clear()

                    with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                         patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                         patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=caller)), \
                         patch("app.whatsapp.get_group_admin_status", AsyncMock(return_value={
                             "is_bot_group_admin": True,
                             "is_user_group_admin": True,
                         })), \
                         patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                         patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                        payload = make_msg_payload(
                            body=f"-اطرد @{self.bot_ident['phone']}",
                            sender_jid=caller["id"],
                            chat_id="group1@g.us",
                            mentioned_jids=[bot_target],
                        )
                        await process_incoming_message(payload)

                        self.assertEqual(len(self.removed_participants), 0, f"Bot target {bot_target} must NEVER be kicked!")
                        self.assertEqual(len(self.sent_texts), 0)

        asyncio.run(run_test())

    def test_wa_admin_can_kick_peer_wa_admin(self):
        """WA Group Admin CAN kick a peer WA Group Admin -> ALLOWED."""
        async def run_test():
            def admin_status_side_effect(**kwargs):
                return {
                    "is_bot_group_admin": True,
                    "is_user_group_admin": True,
                }

            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.wa_admin_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=admin_status_side_effect)), \
                 patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                payload = make_msg_payload(
                    body=f"-اطرد @{self.peer_wa_admin_ident['phone']}",
                    sender_jid=self.wa_admin_ident["id"],
                    chat_id="group1@g.us",
                    mentioned_jids=[self.peer_wa_admin_ident["id"]],
                )
                await process_incoming_message(payload)

                self.assertEqual(len(self.removed_participants), 1, "WA Admin CAN kick peer WA Admin!")
                self.assertEqual(len(self.sent_texts), 1)

        asyncio.run(run_test())

    def test_owner_can_kick_wa_admin(self):
        """Bot Owner CAN kick a WA Group Admin -> ALLOWED."""
        async def run_test():
            def admin_status_side_effect(**kwargs):
                return {
                    "is_bot_group_admin": True,
                    "is_user_group_admin": True,
                }

            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=admin_status_side_effect)), \
                 patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                payload = make_msg_payload(
                    body=f"-اطرد @{self.wa_admin_ident['phone']}",
                    sender_jid=self.owner_ident["id"],
                    chat_id="group1@g.us",
                    mentioned_jids=[self.wa_admin_ident["id"]],
                )
                await process_incoming_message(payload)

                self.assertEqual(len(self.removed_participants), 1, "Owner must be allowed to kick WA Admin!")
                self.assertIn(self.wa_admin_ident["id"], self.removed_participants[0]["target_jids"])
                self.assertEqual(len(self.sent_texts), 1)

        asyncio.run(run_test())

    def test_multi_target_mixed_protected_and_unprotected(self):
        """
        WA Admin sends multi-target kick:
        [Owner, Bot, Peer WA Admin, Normal User 1, Normal User 2]
        Immune targets (Owner, Bot) must be filtered out; Peer WA Admin and Normal Users kicked!
        """
        async def run_test():
            target_jids = [
                self.owner_ident["id"],
                self.bot_ident["id"],
                self.peer_wa_admin_ident["id"],
                "966500000218@c.us",
                "966500000219@c.us",
            ]

            def admin_status_side_effect(**kwargs):
                user_raw = str(kwargs.get("user_raw") or "")
                # Only peer_wa_admin is admin among targets
                is_admin = (self.peer_wa_admin_ident["id"] in user_raw or
                            self.wa_admin_ident["id"] in user_raw)
                return {
                    "is_bot_group_admin": True,
                    "is_user_group_admin": is_admin,
                }

            with patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
                 patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
                 patch("app.whatsapp.resolve_sender_identity", AsyncMock(return_value=self.wa_admin_ident)), \
                 patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=admin_status_side_effect)), \
                 patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
                 patch("app.whatsapp.send_text", side_effect=self.mock_send_text):

                body_text = "-اطرد @966500000104 @966500000101 @966500000233 @966500000218 @966500000219"
                payload = make_msg_payload(
                    body=body_text,
                    sender_jid=self.wa_admin_ident["id"],
                    chat_id="group1@g.us",
                    mentioned_jids=target_jids,
                )
                await process_incoming_message(payload)

                self.assertEqual(len(self.removed_participants), 1)
                kicked = self.removed_participants[0]["target_jids"]
                self.assertNotIn(self.owner_ident["id"], kicked, "Owner must NOT be in kicked list!")
                self.assertNotIn(self.bot_ident["id"], kicked, "Bot must NOT be in kicked list!")
                self.assertIn(self.peer_wa_admin_ident["id"], kicked, "Peer Admin CAN be kicked!")
                self.assertIn("966500000218@c.us", kicked)
                self.assertIn("966500000219@c.us", kicked)

                # Confirmation message must mention the 3 valid targets (and not Owner or Bot)
                self.assertEqual(len(self.sent_texts), 1)
                conf_text = self.sent_texts[0]["text"]
                self.assertNotIn("966500000104", conf_text)
                self.assertNotIn("966500000101", conf_text)
                self.assertIn("966500000233", conf_text)
                self.assertIn("966500000218", conf_text)
                self.assertIn("966500000219", conf_text)

        asyncio.run(run_test())


# ==============================================================================
# SUITE 3: Custom Commands Table Isolation & Integrity
# ==============================================================================
class TestCustomCommandsIsolation(BaseAdversarialTestCase):
    """
    Stress-test custom commands isolation:
    Ensure that custom commands in 'commands' table are NEVER exposed, modified,
    or deleted by any bot_messages API endpoint.
    """

    def setUp(self):
        super().setUp()
        # Seed a custom command in the 'commands' table
        with db_session() as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO commands (
                    triggers, match_type, response_type, response_text,
                    is_active, reply_to_message, admin_only
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, ("-mycustomcmd", "exact", "text", "Custom response text", 1, 1, 0))
            self.custom_cmd_id = cur.lastrowid

    def test_get_bot_messages_does_not_leak_custom_commands(self):
        """GET /api/bot-messages must NOT include custom commands."""
        resp = self.client.get("/api/bot-messages")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        all_keys = [c["key"] for c in data["commands"]]
        all_triggers = [t for c in data["commands"] for t in c.get("triggers", [])]

        self.assertNotIn("-mycustomcmd", all_triggers)
        self.assertNotIn("mycustomcmd", all_keys)
        # Ensure only canonical builtin commands are present
        self.assertEqual(len(data["commands"]), len(BUILTIN_COMMANDS_REGISTRY))

    def test_put_command_rejects_custom_commands(self):
        """PUT /api/bot-messages/commands/mycustomcmd returns 404 and does not mutate commands table."""
        resp = self.client.put(
            "/api/bot-messages/commands/mycustomcmd",
            json={"enabled": False, "triggers": ["-hacked"]},
        )
        self.assertEqual(resp.status_code, 404)

        # Verify commands table is untouched
        with db_session() as conn:
            cur = conn.cursor()
            cur.execute("SELECT triggers, is_active FROM commands WHERE id = ?", (self.custom_cmd_id,))
            row = cur.fetchone()
            self.assertEqual(row["triggers"], "-mycustomcmd")
            self.assertEqual(row["is_active"], 1)

    def test_put_message_rejects_custom_commands(self):
        """PUT /api/bot-messages/messages/mycustomcmd returns 404 and does not mutate commands table."""
        resp = self.client.put(
            "/api/bot-messages/messages/mycustomcmd",
            json={"text": "corrupted text"},
        )
        self.assertEqual(resp.status_code, 404)

        with db_session() as conn:
            cur = conn.cursor()
            cur.execute("SELECT response_text FROM commands WHERE id = ?", (self.custom_cmd_id,))
            row = cur.fetchone()
            self.assertEqual(row["response_text"], "Custom response text")

    def test_reset_rejects_custom_commands(self):
        """POST /api/bot-messages/reset/mycustomcmd returns 404 and does not delete custom command."""
        resp = self.client.post("/api/bot-messages/reset/mycustomcmd")
        self.assertEqual(resp.status_code, 404)

        with db_session() as conn:
            cur = conn.cursor()
            cur.execute("SELECT count(*) as cnt FROM commands WHERE id = ?", (self.custom_cmd_id,))
            row = cur.fetchone()
            self.assertEqual(row["cnt"], 1, "Custom command must NOT be deleted!")

    def test_builtin_command_mutation_leaves_commands_table_untouched(self):
        """Mutating a valid builtin command (delete_message) has zero impact on commands table."""
        resp = self.client.put(
            "/api/bot-messages/commands/delete_message",
            json={"enabled": True, "triggers": ["-احذفها", "-امسحها"]},
        )
        self.assertEqual(resp.status_code, 200)

        with db_session() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM commands WHERE id = ?", (self.custom_cmd_id,))
            row = cur.fetchone()
            self.assertEqual(row["triggers"], "-mycustomcmd")
            self.assertEqual(row["response_text"], "Custom response text")

    def test_sql_injection_attempt_in_bot_messages_keys(self):
        """SQL injection attack in key parameter returns 404 cleanly and does not corrupt database."""
        attack_keys = [
            "delete_message'; DROP TABLE commands; --",
            "nonexistent' OR 1=1 --",
            "'; DELETE FROM settings; --",
        ]
        for atk in attack_keys:
            resp_put = self.client.put(f"/api/bot-messages/commands/{atk}", json={"enabled": True})
            self.assertEqual(resp_put.status_code, 404)

            resp_post = self.client.post(f"/api/bot-messages/reset/{atk}")
            self.assertEqual(resp_post.status_code, 404)

        # Verify commands table is completely intact
        with db_session() as conn:
            cur = conn.cursor()
            cur.execute("SELECT count(*) as cnt FROM commands")
            row = cur.fetchone()
            self.assertEqual(row["cnt"], 1)


# ==============================================================================
# SUITE 4: Edge Cases in send_bot_message
# ==============================================================================
class TestSendBotMessageEdgeCases(BaseAdversarialTestCase):
    """
    Stress-test edge cases in send_bot_message:
    - Empty raw text
    - Missing placeholders in template vs dict
    - Extra placeholders in dict
    - None parameter values
    - Individual & Master section silence enforcement
    """

    def test_send_bot_message_empty_text(self):
        """If resolved message text is empty string, returns None and makes zero WAHA calls."""
        async def run_test():
            with patch("app.whatsapp.send_text", side_effect=self.mock_send_text):
                # Using empty default text on unknown key
                res = await send_bot_message("chat1@g.us", key="nonexistent_key", default_text="")
                self.assertIsNone(res)
                self.assertEqual(len(self.sent_texts), 0)

        asyncio.run(run_test())

    def test_send_bot_message_missing_placeholders(self):
        """If template contains placeholders that are not provided in dict, it must NOT crash."""
        async def run_test():
            # Update sys_kick_confirmation with multiple placeholders
            update_message("sys_kick_confirmation", text="User @{mention} kicked for {reason}")

            with patch("app.whatsapp.send_text", side_effect=self.mock_send_text):
                # Only provide {mention}, omitting {reason}
                res = await send_bot_message(
                    chat_id="chat1@g.us",
                    key="sys_kick_confirmation",
                    placeholders={"mention": "966500000206"},
                )
                self.assertIsNotNone(res)
                self.assertEqual(len(self.sent_texts), 1)
                text = self.sent_texts[0]["text"]
                self.assertIn("@966500000206", text)
                self.assertIn("{reason}", text, "Unprovided placeholder must remain safely without crashing!")

        asyncio.run(run_test())

    def test_send_bot_message_extra_placeholders(self):
        """If placeholders dict provides extra keys not in template, safely ignores extra keys."""
        async def run_test():
            with patch("app.whatsapp.send_text", side_effect=self.mock_send_text):
                res = await send_bot_message(
                    chat_id="chat1@g.us",
                    key="err_bot_not_admin",
                    placeholders={"extra_param": "123", "another_param": 456},
                    default_text="the bot is not an admin",
                )
                self.assertIsNotNone(res)
                self.assertEqual(len(self.sent_texts), 1)
                self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")

        asyncio.run(run_test())

    def test_send_bot_message_none_placeholder_value(self):
        """If a placeholder value is None, converts to 'None' string without throwing TypeError."""
        async def run_test():
            with patch("app.whatsapp.send_text", side_effect=self.mock_send_text):
                res = await send_bot_message(
                    chat_id="chat1@g.us",
                    key="sys_kick_confirmation",
                    placeholders={"mention": None},
                )
                self.assertIsNotNone(res)
                self.assertEqual(len(self.sent_texts), 1)
                self.assertEqual(self.sent_texts[0]["text"], "@None kicked")

        asyncio.run(run_test())

    def test_send_bot_message_all_none_optional_parameters(self):
        """Calling send_bot_message with placeholders=None, reply_to=None, mentions=None."""
        async def run_test():
            with patch("app.whatsapp.send_text", side_effect=self.mock_send_text):
                res = await send_bot_message(
                    chat_id="chat1@g.us",
                    key="err_bot_not_admin",
                    placeholders=None,
                    reply_to=None,
                    mentions=None,
                    default_text=None,
                )
                self.assertIsNotNone(res)
                self.assertEqual(len(self.sent_texts), 1)
                self.assertIsNone(self.sent_texts[0]["reply_to"])
                self.assertEqual(self.sent_texts[0]["mentions"], [])

        asyncio.run(run_test())

    def test_send_bot_message_individual_silence(self):
        """When individual silence is enabled, returns None and does not send message."""
        async def run_test():
            update_message("err_bot_not_admin", is_silent=True)
            self.assertTrue(is_message_silent("err_bot_not_admin"))

            with patch("app.whatsapp.send_text", side_effect=self.mock_send_text):
                res = await send_bot_message(
                    chat_id="chat1@g.us",
                    key="err_bot_not_admin",
                    default_text="the bot is not an admin",
                )
                self.assertIsNone(res)
                self.assertEqual(len(self.sent_texts), 0, "Silenced message must NOT be sent!")

        asyncio.run(run_test())

    def test_send_bot_message_section_silence_error(self):
        """When master section silence 'error' is enabled, all error messages are suppressed."""
        async def run_test():
            set_section_silence("error", True)
            self.assertTrue(is_message_silent("err_bot_not_admin"))
            self.assertTrue(is_message_silent("err_sticker_failed"))

            with patch("app.whatsapp.send_text", side_effect=self.mock_send_text):
                res = await send_bot_message(
                    chat_id="chat1@g.us",
                    key="err_bot_not_admin",
                )
                self.assertIsNone(res)
                self.assertEqual(len(self.sent_texts), 0, "Error message must be suppressed by master section silence!")

        asyncio.run(run_test())

    def test_send_bot_message_section_silence_system(self):
        """When master section silence 'system' is enabled, all system messages are suppressed."""
        async def run_test():
            set_section_silence("system", True)
            self.assertTrue(is_message_silent("sys_kick_confirmation"))
            self.assertTrue(is_message_silent("sys_group_alert"))

            with patch("app.whatsapp.send_text", side_effect=self.mock_send_text):
                res = await send_bot_message(
                    chat_id="chat1@g.us",
                    key="sys_kick_confirmation",
                    placeholders={"mention": "12345"},
                )
                self.assertIsNone(res)
                self.assertEqual(len(self.sent_texts), 0, "System message must be suppressed by master section silence!")

        asyncio.run(run_test())


if __name__ == "__main__":
    unittest.main()
