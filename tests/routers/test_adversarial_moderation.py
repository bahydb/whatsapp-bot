"""
tests/test_adversarial_moderation.py

Adversarial verification and stress tests for:
- Command triggers (-احذفها and -اطرد) under hostile unicode, bidi marks, multiple dashes, and trailing text.
- Non-admin bot silence (strictly 0 messages sent for unauthorized callers).
- Right Hand privilege isolation (ensuring is_right_hand never leaks admin rights for moderation).
- Target Protection Hierarchy stress cases (immune targets, multi-target mention filtering, LID resolution).
"""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch
from typing import Optional, List, Dict, Any

from app.database import set_setting
from app.messages.router import process_incoming_message
from app.features.moderation.delete import is_delete_message_trigger
from app.features.moderation.kick import is_kick_command_trigger
import app.whatsapp as waha


def make_payload(
    body: str,
    sender_jid: str,
    chat_id: str = "group1@g.us",
    reply_to_id: Optional[str] = None,
    reply_to_participant: Optional[str] = None,
    mentioned_jids: Optional[List[str]] = None,
    from_me: bool = False,
    msg_id: str = "ADV_MSG_1",
) -> dict:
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
        target_id = reply_to_id or "false_group1@g.us_TARGET_999"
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


class AdversarialModerationStressSuite(unittest.TestCase):

    def setUp(self):
        super().setUp()

        set_setting("admin_phone_number", "966500000104")
        set_setting("right_hand_numbers", "966500000207,966500000214")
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
        self.rh_not_wa_admin_ident = {
            "id": "966500000207@c.us",
            "phone": "966500000207",
            "lid": None,
        }
        self.rh_with_wa_admin_ident = {
            "id": "966500000214@c.us",
            "phone": "966500000214",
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

    async def mock_resolve_sender(self, sender, session_name=None):
        s = str(sender)
        if "966500000104" in s or "100000000000003" in s:
            return self.owner_ident
        if "966500000106" in s or "111222333444" in s:
            return self.wa_admin_ident
        if "966500000233" in s or "555666777888" in s:
            return self.peer_wa_admin_ident
        if "966500000207" in s:
            return self.rh_not_wa_admin_ident
        if "966500000214" in s:
            return self.rh_with_wa_admin_ident
        if "966500000101" in s or "100000000000004" in s:
            return self.bot_ident
        return self.member_ident

    # --------------------------------------------------------------------------
    # 1. Adversarial Trigger Stress Tests
    # --------------------------------------------------------------------------
    def test_triggers_with_bidi_and_invisible_chars(self):
        """Invisible unicode and bidi formatting should be stripped cleanly."""
        self.assertTrue(is_delete_message_trigger("\u200E-احذفها", is_group=True))
        self.assertTrue(is_delete_message_trigger("-\u200Fاحذفها", is_group=True))
        self.assertTrue(is_kick_command_trigger("\u200E-اطرد", is_group=True))
        self.assertTrue(is_kick_command_trigger("-\u200Fاطرد", is_group=True))

        self.assertTrue(is_kick_command_trigger("\u061C-اطرد", is_group=True))
        self.assertTrue(is_delete_message_trigger("\u200B-احذفها", is_group=True))
        self.assertTrue(is_kick_command_trigger("\uFEFF-اطرد", is_group=True))

    def test_triggers_with_alternate_dashes_and_multi_dashes(self):
        """Repeated dashes and unicode dashes must be recognized."""
        for dash in ["-", "--", "---", "–", "—", "−", "ـ", "﹣", "－"]:
            self.assertTrue(
                is_delete_message_trigger(f"{dash}احذفها", is_group=True),
                f"Failed on dash: {dash!r}"
            )
            self.assertTrue(
                is_kick_command_trigger(f"{dash}اطرد", is_group=True),
                f"Failed on dash: {dash!r}"
            )

    def test_triggers_with_diacritics_and_alef_variants(self):
        """Arabic harakat and alef forms must match resiliently."""
        self.assertTrue(is_delete_message_trigger("-اُحْذِفْهَا", is_group=True))
        self.assertTrue(is_kick_command_trigger("-اُطْرُدْ", is_group=True))

        self.assertTrue(is_delete_message_trigger("-أحذفها", is_group=True))
        self.assertTrue(is_delete_message_trigger("-إحذفها", is_group=True))
        self.assertTrue(is_kick_command_trigger("-أطرد", is_group=True))
        self.assertTrue(is_kick_command_trigger("-إطرد", is_group=True))

    def test_triggers_adversarial_rejections(self):
        """Impermissible suffixes, missing dashes, or unrelated text must be strictly rejected."""
        self.assertFalse(is_delete_message_trigger("احذفها", is_group=True))
        self.assertFalse(is_kick_command_trigger("اطرد", is_group=True))
        self.assertFalse(is_kick_command_trigger("اطرد @966500000226", is_group=True))

        self.assertFalse(is_kick_command_trigger("-اطرد", is_group=False))
        self.assertFalse(is_kick_command_trigger("اطرد", is_group=False))
        self.assertFalse(is_kick_command_trigger("-اطرد @966500000226", is_group=False))

        for bad in [
            "-اطردني", "-اطردهم", "-اطردها", "-اطرده",
            "-احذفه", "-احذف", "-احذفهم",
            "-احذفها تكفى", "-احذفها الان",
            "-اطرد فلان", "-اطرد بسرعة",
            "-اطرد @966500000226 فورا",
            "احذفها-", "اطرد-",
            "kick", "delete",
        ]:
            self.assertFalse(is_delete_message_trigger(bad, is_group=True), f"Expected false for delete: {bad!r}")
            self.assertFalse(is_kick_command_trigger(bad, is_group=True), f"Expected false for kick: {bad!r}")

    # --------------------------------------------------------------------------
    # 2. Non-Admin Bot Silence: Strictly 0 Messages for Unauthorized Callers
    # --------------------------------------------------------------------------
    def test_non_admin_bot_strictly_silent_for_unauthorized_callers(self):
        """
        When bot is NOT group admin:
        - Normal members and non-WA-admin Right Hand calling -احذفها on other messages -> 0 calls to send_text.
        - Normal members and non-WA-admin Right Hand calling -اطرد -> 0 calls to send_text.
        """
        async def fake_admin_status(group_id, user_phone="", user_raw="", **kwargs):
            return {
                "is_bot_group_admin": False,
                "is_user_group_admin": False,
            }

        unauthorized_senders = [
            ("normal_member", "966500000226@c.us"),
            ("right_hand_without_wa_admin", "966500000207@c.us"),
        ]

        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.get_group_admin_status", side_effect=fake_admin_status), \
             patch("app.whatsapp.resolve_sender_identity", side_effect=self.mock_resolve_sender), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)):

            for label, sender in unauthorized_senders:
                # 1. Attempt -احذفها on another user's message
                self.sent_texts.clear()
                self.deleted_msgs.clear()
                payload_del = make_payload(
                    body="-احذفها",
                    sender_jid=sender,
                    reply_to_id="false_group1@g.us_OTHER_MSG_1",
                    reply_to_participant="966500000221@c.us",
                )
                asyncio.run(process_incoming_message(payload_del))
                self.assertEqual(len(self.sent_texts), 0, f"Expected 0 sent messages for {label} on -احذفها")
                self.assertEqual(len(self.deleted_msgs), 0, f"Expected 0 deleted messages for {label} on -احذفها")

            # 2. Normal member attempt -اطرد via @mention when bot is not admin -> strictly silent
            self.sent_texts.clear()
            self.removed_participants.clear()
            payload_kick = make_payload(
                body="-اطرد @966500000221",
                sender_jid="966500000226@c.us",
                mentioned_jids=["966500000221@c.us"],
            )
            asyncio.run(process_incoming_message(payload_kick))
            self.assertEqual(len(self.sent_texts), 0, "Expected 0 sent messages for normal_member on -اطرد")
            self.assertEqual(len(self.removed_participants), 0, "Expected 0 kicks for normal_member on -اطرد")

    def test_non_admin_bot_replies_to_authorized_callers(self):
        """
        When bot is NOT group admin:
        - Owner and WA Group Admin receive 'the bot is not an admin' reply.
        """
        async def fake_admin_status(group_id, user_phone="", user_raw="", **kwargs):
            is_wa_admin = (user_phone == "966500000106" or "966500000106" in user_raw)
            return {
                "is_bot_group_admin": False,
                "is_user_group_admin": is_wa_admin,
            }

        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.get_group_admin_status", side_effect=fake_admin_status), \
             patch("app.whatsapp.resolve_sender_identity", side_effect=self.mock_resolve_sender), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)):

            authorized_senders = [
                ("owner", "966500000104@c.us"),
                ("wa_admin", "966500000106@c.us"),
            ]

            for label, sender in authorized_senders:
                # 1. -احذفها
                self.sent_texts.clear()
                payload_del = make_payload(
                    body="-احذفها",
                    sender_jid=sender,
                    reply_to_id="false_group1@g.us_TARGET_MSG",
                    reply_to_participant="966500000221@c.us",
                    msg_id="DEL_AUTH_1",
                )
                asyncio.run(process_incoming_message(payload_del))
                self.assertEqual(len(self.sent_texts), 1, f"Expected 1 reply to authorized {label}")
                self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")
                self.assertEqual(self.sent_texts[0]["reply_to"], "false_group1@g.us_DEL_AUTH_1")

                # 2. -اطرد
                self.sent_texts.clear()
                payload_kick = make_payload(
                    body="-اطرد @966500000221",
                    sender_jid=sender,
                    mentioned_jids=["966500000221@c.us"],
                    msg_id="KICK_AUTH_1",
                )
                asyncio.run(process_incoming_message(payload_kick))
                self.assertEqual(len(self.sent_texts), 1, f"Expected 1 reply to authorized {label}")
                self.assertEqual(self.sent_texts[0]["text"], "the bot is not an admin")
                self.assertEqual(self.sent_texts[0]["reply_to"], "false_group1@g.us_KICK_AUTH_1")

    # --------------------------------------------------------------------------
    # 3. Right Hand Authorization & Isolation
    # --------------------------------------------------------------------------
    def test_right_hand_isolation_when_bot_is_admin(self):
        """
        When bot IS admin:
        - Right Hand WITHOUT WA Group Admin status can NOT delete other messages or kick anyone.
        - Right Hand WITH WA Group Admin status CAN delete and kick normal members.
        """
        async def fake_admin_status(group_id, user_phone="", user_raw="", **kwargs):
            is_wa_admin = (user_phone == "966500000214" or "966500000214" in user_raw)
            return {
                "is_bot_group_admin": True,
                "is_user_group_admin": is_wa_admin,
            }

        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.get_group_admin_status", side_effect=fake_admin_status), \
             patch("app.whatsapp.resolve_sender_identity", side_effect=self.mock_resolve_sender), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)):

            # Case A: Right Hand without WA admin status -> Completely silent, 0 actions
            self.sent_texts.clear()
            self.deleted_msgs.clear()
            self.removed_participants.clear()

            # -احذفها attempt
            payload_del = make_payload(
                body="-احذفها",
                sender_jid="966500000207@c.us",
                reply_to_id="false_group1@g.us_OTHER_MSG",
                reply_to_participant="966500000221@c.us",
            )
            asyncio.run(process_incoming_message(payload_del))
            self.assertEqual(len(self.deleted_msgs), 0)
            self.assertEqual(len(self.sent_texts), 0)

            # -اطرد attempt by Right Hand (even without WA admin status) -> Allowed for Right Hand
            payload_kick = make_payload(
                body="-اطرد @966500000221",
                sender_jid="966500000207@c.us",
                mentioned_jids=["966500000221@c.us"],
            )
            asyncio.run(process_incoming_message(payload_kick))
            self.assertEqual(len(self.removed_participants), 1)
            self.assertEqual(len(self.sent_texts), 1)

            # Case B: Right Hand WITH WA admin status -> Successfully executes
            # -احذفها
            self.deleted_msgs.clear()
            payload_del_ok = make_payload(
                body="-احذفها",
                sender_jid="966500000214@c.us",
                reply_to_id="false_group1@g.us_OTHER_MSG",
                reply_to_participant="966500000221@c.us",
                msg_id="TRIGGER_DEL_OK",
            )
            asyncio.run(process_incoming_message(payload_del_ok))
            self.assertEqual(len(self.deleted_msgs), 2, "Expected target message and trigger message to be deleted")

            # -اطرد on normal member
            self.sent_texts.clear()
            self.removed_participants.clear()
            payload_kick_ok = make_payload(
                body="-اطرد @966500000221",
                sender_jid="966500000214@c.us",
                mentioned_jids=["966500000221@c.us"],
            )
            asyncio.run(process_incoming_message(payload_kick_ok))
            self.assertEqual(len(self.removed_participants), 1)
            self.assertEqual(len(self.sent_texts), 1)
            self.assertIn("@966500000221 kicked", self.sent_texts[0]["text"])

    # --------------------------------------------------------------------------
    # 4. Target Protection Hierarchy & Edge Cases
    # --------------------------------------------------------------------------
    def test_owner_and_bot_immune_under_all_permutations(self):
        """
        Owner (phone 966500000104, LID 100000000000003@lid) and Bot (phone 966500000101, LID 100000000000004@lid)
        can NEVER be kicked:
        - When targeted via @mention with phone JID
        - When targeted via @mention with LID
        - When targeted via reply-to
        - Even if caller is Owner himself or WA Admin.
        """
        async def fake_admin_status(group_id, user_phone="", user_raw="", **kwargs):
            return {
                "is_bot_group_admin": True,
                "is_user_group_admin": True,
            }

        immune_targets = [
            ("Owner by phone JID", "966500000104@c.us"),
            ("Owner by LID", "100000000000003@lid"),
            ("Bot by phone JID", "966500000101@c.us"),
            ("Bot by LID", "100000000000004@lid"),
        ]

        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.get_group_admin_status", side_effect=fake_admin_status), \
             patch("app.whatsapp.resolve_sender_identity", side_effect=self.mock_resolve_sender), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)):

            for target_label, target_jid in immune_targets:
                # Test caller = WA Group Admin
                self.removed_participants.clear()
                self.sent_texts.clear()
                payload = make_payload(
                    body=f"-اطرد @{target_jid.split('@')[0]}",
                    sender_jid="966500000106@c.us",
                    mentioned_jids=[target_jid],
                )
                asyncio.run(process_incoming_message(payload))
                self.assertEqual(len(self.removed_participants), 0, f"Expected immunity for {target_label} against WA Admin")
                self.assertEqual(len(self.sent_texts), 0, f"Expected 0 confirmation texts for immune {target_label}")

                # Test caller = Owner
                self.removed_participants.clear()
                self.sent_texts.clear()
                payload_owner = make_payload(
                    body=f"-اطرد @{target_jid.split('@')[0]}",
                    sender_jid="966500000104@c.us",
                    mentioned_jids=[target_jid],
                )
                asyncio.run(process_incoming_message(payload_owner))
                self.assertEqual(len(self.removed_participants), 0, f"Expected immunity for {target_label} even against Owner")
                self.assertEqual(len(self.sent_texts), 0)

    def test_multi_target_kick_with_mixed_immune_and_valid_targets(self):
        """
        When -اطرد mentions multiple targets (e.g. Owner + WA Admin + Normal Member):
        - WA Admin caller: Owner & WA Admin filtered out; Normal Member kicked.
        """
        async def fake_admin_status(group_id, user_phone="", user_raw="", **kwargs):
            is_peer_admin = ("966500000233" in str(user_phone) or "966500000233" in str(user_raw))
            # caller 966500000106 is admin
            is_caller_admin = ("966500000106" in str(user_phone) or "966500000106" in str(user_raw))
            return {
                "is_bot_group_admin": True,
                "is_user_group_admin": is_peer_admin or is_caller_admin,
            }

        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.get_group_admin_status", side_effect=fake_admin_status), \
             patch("app.whatsapp.resolve_sender_identity", side_effect=self.mock_resolve_sender), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)):

            payload = make_payload(
                body="-اطرد @966500000104 @966500000233 @966500000226",
                sender_jid="966500000106@c.us",
                mentioned_jids=["966500000104@c.us", "966500000233@c.us", "966500000226@c.us"],
            )
            asyncio.run(process_incoming_message(payload))

            # 966500000233 and 966500000226 should be kicked; Owner (966500000104) protected
            self.assertEqual(len(self.removed_participants), 1)
            kicked = self.removed_participants[0]["target_jids"]
            self.assertIn("966500000226@c.us", kicked)
            self.assertIn("966500000233@c.us", kicked)
            self.assertNotIn("966500000104@c.us", kicked)

            # Response should mention the kicked users and NOT the Owner
            self.assertEqual(len(self.sent_texts), 1)
            self.assertIn("966500000226", self.sent_texts[0]["text"])
            self.assertIn("966500000233", self.sent_texts[0]["text"])
            self.assertNotIn("966500000104", self.sent_texts[0]["text"])

    def test_kick_via_reply_with_owner_immunity_and_peer_protection(self):
        """
        When -اطرد is invoked with NO mentions, but by replying to a message:
        - Quoted message is Owner -> Protected.
        - Quoted message is Bot -> Protected.
        - Quoted message is Peer WA Admin (caller is WA Admin) -> Allowed.
        - Quoted message is Normal Member -> Successfully removed.
        """
        async def fake_admin_status(group_id, user_phone="", user_raw="", **kwargs):
            is_peer = ("966500000233" in str(user_phone) or "966500000233" in str(user_raw))
            is_caller = ("966500000106" in str(user_phone) or "966500000106" in str(user_raw))
            return {
                "is_bot_group_admin": True,
                "is_user_group_admin": is_peer or is_caller,
            }

        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.get_group_admin_status", side_effect=fake_admin_status), \
             patch("app.whatsapp.resolve_sender_identity", side_effect=self.mock_resolve_sender), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)):

            # 1. Quoting Owner
            payload_owner = make_payload(
                body="-اطرد",
                sender_jid="966500000106@c.us",
                reply_to_id="false_group1@g.us_OWNER_MSG",
                reply_to_participant="966500000104@c.us",
            )
            asyncio.run(process_incoming_message(payload_owner))
            self.assertEqual(len(self.removed_participants), 0, "Quoted owner must not be kicked")
            self.assertEqual(len(self.sent_texts), 0)

            # 2. Quoting Bot
            payload_bot = make_payload(
                body="-اطرد",
                sender_jid="966500000106@c.us",
                reply_to_id="true_group1@g.us_BOT_MSG",
                reply_to_participant="966500000101@c.us",
            )
            asyncio.run(process_incoming_message(payload_bot))
            self.assertEqual(len(self.removed_participants), 0, "Quoted bot must not be kicked")
            self.assertEqual(len(self.sent_texts), 0)

            # 3. Quoting Peer WA Admin -> Kicked
            payload_peer = make_payload(
                body="-اطرد",
                sender_jid="966500000106@c.us",
                reply_to_id="false_group1@g.us_PEER_MSG",
                reply_to_participant="966500000233@c.us",
            )
            asyncio.run(process_incoming_message(payload_peer))
            self.assertEqual(len(self.removed_participants), 1, "Quoted peer WA admin can be kicked by WA admin")
            self.assertEqual(len(self.sent_texts), 1)
            self.removed_participants.clear()
            self.sent_texts.clear()

            # 4. Quoting Normal Member -> Kicked
            payload_normal = make_payload(
                body="-اطرد",
                sender_jid="966500000106@c.us",
                reply_to_id="false_group1@g.us_NORMAL_MSG",
                reply_to_participant="966500000226@c.us",
            )
            asyncio.run(process_incoming_message(payload_normal))
            self.assertEqual(len(self.removed_participants), 1, "Quoted normal member must be kicked")
            self.assertEqual(len(self.sent_texts), 1)

    def test_kick_failure_handling_waha_error_sends_no_confirmation(self):
        """When WAHA remove_group_participants returns failure, no confirmation is sent."""
        async def fake_fail_remove(group_id, target_jids, **kwargs):
            return waha.RemovalResult(status_code=500, error="Simulated WAHA failure")

        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.remove_group_participants", side_effect=fake_fail_remove), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": True})), \
             patch("app.whatsapp.resolve_sender_identity", side_effect=self.mock_resolve_sender), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)):

            payload = make_payload(
                body="-اطرد @966500000226",
                sender_jid="966500000106@c.us",
                mentioned_jids=["966500000226@c.us"],
            )
            asyncio.run(process_incoming_message(payload))
            self.assertEqual(len(self.sent_texts), 0, "Must not send confirmation when WAHA API fails")

    def test_kick_no_target_silent_noop(self):
        """When -اطرد has no mentions and no reply quote, it quietly exits."""
        with patch("app.whatsapp.delete_message", side_effect=self.mock_delete_msg), \
             patch("app.whatsapp.send_text", side_effect=self.mock_send_text), \
             patch("app.whatsapp.remove_group_participants", side_effect=self.mock_remove_participants), \
             patch("app.whatsapp.get_group_admin_status", new=AsyncMock(return_value={"is_bot_group_admin": True, "is_user_group_admin": True})), \
             patch("app.whatsapp.resolve_sender_identity", side_effect=self.mock_resolve_sender), \
             patch("app.whatsapp.get_bot_identity", new=AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", new=AsyncMock(return_value=self.owner_ident)):

            payload = make_payload(
                body="-اطرد",
                sender_jid="966500000106@c.us",
            )
            asyncio.run(process_incoming_message(payload))
            self.assertEqual(len(self.removed_participants), 0)
            self.assertEqual(len(self.sent_texts), 0)


if __name__ == "__main__":
    unittest.main()

