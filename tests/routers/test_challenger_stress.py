"""
tests/test_challenger_stress.py

Adversarial stress testing suite for M1 Build 1:
1. Kick Response Template substitution & escaping edge cases.
2. Settings REST API PUT /api/settings/custom-responses partial/invalid/unauthorized payloads.
3. WAHA remove_group_participants resolution, mixed formats, duplicates, and network/HTTP errors.
4. Webhook flow edge cases (mixed protected/unprotected targets, multi-target mentions).
"""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch, MagicMock
from typing import Optional, List, Dict, Any

from fastapi.testclient import TestClient

from app.main import app
from app.core.auth import create_session
from app.core.config import SESSION_COOKIE_NAME
from app.database import get_setting, set_setting, db_session
from app.messages.router import process_incoming_message
from app.features.moderation.kick import is_kick_command_trigger
from app.whatsapp import RemovalResult, remove_group_participants


def make_msg_payload(
    body: str,
    sender_jid: str,
    chat_id: str = "group1@g.us",
    reply_to_id: Optional[str] = None,
    reply_to_participant: Optional[str] = None,
    mentioned_jids: Optional[List[str]] = None,
    from_me: bool = False,
    msg_id: str = "STRESS_MSG_100",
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


class ChallengerStressTestCase(unittest.TestCase):
    """Stress test harness with isolated DB, mocked identities, and network tracking."""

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


# =========================================================================
# 1. Stress Tests: Kick Response Template Substitution & Formatting
# =========================================================================
class TestKickTemplateSubstitution(ChallengerStressTestCase):

    def _run_kick_with_template(self, template: str, mentioned_phone: str = "966500000226"):
        set_setting("kick_response_template", template)

        sent_messages: List[dict] = []
        removed_participants: List[dict] = []

        async def fake_send_text(chat_id, text, session_name=None, reply_to=None, mentions=None):
            sent_messages.append({
                "chat_id": chat_id,
                "text": text,
                "reply_to": reply_to,
                "mentions": mentions or [],
            })
            return {"status_code": 200}

        async def fake_remove_parts(group_id, target_jids, session_name=None):
            removed_participants.append({"group_id": group_id, "targets": target_jids})
            return RemovalResult(status_code=200, removed_jids=target_jids)

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.send_text", AsyncMock(side_effect=fake_send_text)), \
             patch("app.whatsapp.remove_group_participants", AsyncMock(side_effect=fake_remove_parts)):

            raw_payload = make_msg_payload(
                body=f"-اطرد @{mentioned_phone}",
                sender_jid=self.owner_ident["id"],
                mentioned_jids=[f"{mentioned_phone}@c.us"],
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(removed_participants), 1)
        self.assertEqual(len(sent_messages), 1)
        return sent_messages[0]

    def test_template_with_only_phone(self):
        msg = self._run_kick_with_template("User with phone +{phone} booted.")
        self.assertEqual(msg["text"], "User with phone +966500000226 booted.")
        self.assertIn("966500000226@c.us", msg["mentions"])

    def test_template_with_both_mention_and_phone(self):
        msg = self._run_kick_with_template("Bye @{mention} (Number: {phone})")
        self.assertEqual(msg["text"], "Bye @966500000226 (Number: 966500000226)")

    def test_template_with_multiple_occurrences(self):
        msg = self._run_kick_with_template("{mention} - {phone} - {mention} - {phone}")
        self.assertEqual(msg["text"], "966500000226 - 966500000226 - 966500000226 - 966500000226")

    def test_template_with_neither_token(self):
        msg = self._run_kick_with_template("A participant was kicked from this room.")
        self.assertEqual(msg["text"], "A participant was kicked from this room.")
        self.assertIn("966500000226@c.us", msg["mentions"])

    def test_template_with_special_regex_and_formatting_characters(self):
        # Stress-test with regex metachars, format specifiers, and unclosed brackets
        raw_tmpl = r"Kick: @{mention} | \g<0> $1 .* ^ [a-z]+ ? (test) {unclosed} %s %d \d \w \s"
        msg = self._run_kick_with_template(raw_tmpl)
        expected = r"Kick: @966500000226 | \g<0> $1 .* ^ [a-z]+ ? (test) {unclosed} %s %d \d \w \s"
        self.assertEqual(msg["text"], expected)

    def test_template_with_arabic_and_bidi_unicode(self):
        raw_tmpl = "🚨 تم طرد العضو @{mention} بنجاح!\n📞 الرقم: {phone}\nمع السلامة 👋"
        msg = self._run_kick_with_template(raw_tmpl)
        expected = "🚨 تم طرد العضو @966500000226 بنجاح!\n📞 الرقم: 966500000226\nمع السلامة 👋"
        self.assertEqual(msg["text"], expected)

    def test_template_empty_in_db_falls_back_or_sends_empty(self):
        # If DB contains empty string directly
        with db_session() as conn:
            conn.execute("UPDATE settings SET value = '' WHERE key = 'kick_response_template'")

        msg = self._run_kick_with_template("", mentioned_phone="966500000226")
        self.assertEqual(msg["text"], "")
        self.assertIn("966500000226@c.us", msg["mentions"])

    def test_multi_target_kick_confirmation_formatting(self):
        # Test kicking multiple targets in one command
        set_setting("kick_response_template", "@{mention} kicked")

        sent_messages: List[dict] = []
        removed_participants: List[dict] = []

        async def fake_send_text(chat_id, text, session_name=None, reply_to=None, mentions=None):
            sent_messages.append({"text": text, "mentions": mentions or []})
            return {"status_code": 200}

        async def fake_remove_parts(group_id, target_jids, session_name=None):
            removed_participants.append({"targets": target_jids})
            return RemovalResult(status_code=200, removed_jids=target_jids)

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.send_text", AsyncMock(side_effect=fake_send_text)), \
             patch("app.whatsapp.remove_group_participants", AsyncMock(side_effect=fake_remove_parts)):

            raw_payload = make_msg_payload(
                body="-اطرد @966500000205 @966500000209",
                sender_jid=self.owner_ident["id"],
                mentioned_jids=["966500000205@c.us", "966500000209@c.us"],
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(sent_messages), 1)
        self.assertEqual(sent_messages[0]["text"], "@966500000205 kicked\n@966500000209 kicked")
        self.assertIn("966500000205@c.us", sent_messages[0]["mentions"])
        self.assertIn("966500000209@c.us", sent_messages[0]["mentions"])


# =========================================================================
# 2. Stress Tests: Settings REST API PUT /api/settings/custom-responses
# =========================================================================
class TestCustomResponsesAPIPersistence(ChallengerStressTestCase):

    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.token = create_session("admin")
        self.client.cookies.set(SESSION_COOKIE_NAME, self.token)

    def test_put_partial_update_preserves_other_settings(self):
        # Ensure initial state
        set_setting("ban_response_template", "Initial Ban Template")
        set_setting("unban_response_template", "Initial Unban Template")
        set_setting("kick_response_template", "Initial Kick Template")

        resp = self.client.put(
            "/api/settings/custom-responses",
            json={"kick_response_template": "Updated Kick Template: @{mention}"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["kick_response_template"], "Updated Kick Template: @{mention}")
        # Verify ban and unban templates were NOT altered or wiped
        self.assertEqual(data["ban_response_template"], "Initial Ban Template")
        self.assertEqual(data["unban_response_template"], "Initial Unban Template")
        self.assertEqual(get_setting("kick_response_template"), "Updated Kick Template: @{mention}")
        self.assertEqual(get_setting("ban_response_template"), "Initial Ban Template")

    def test_put_with_empty_or_whitespace_reverts_to_default(self):
        # When sending empty or whitespace string, endpoint falls back to default
        resp = self.client.put(
            "/api/settings/custom-responses",
            json={"kick_response_template": "   "},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(get_setting("kick_response_template"), "@{mention} kicked")

    def test_put_invalid_json_payload(self):
        # Send raw malformed JSON body
        resp = self.client.put(
            "/api/settings/custom-responses",
            content=b"{invalid_json_body",
            headers={"Content-Type": "application/json"},
        )
        self.assertIn(resp.status_code, (400, 422))

    def test_put_invalid_types_rejected(self):
        # Sending list or dict for string template should fail schema validation
        resp = self.client.put(
            "/api/settings/custom-responses",
            json={"kick_response_template": ["invalid", "list"]},
        )
        self.assertEqual(resp.status_code, 422)

    def test_put_unauthorized_returns_401(self):
        anon_client = TestClient(app)
        resp = anon_client.put(
            "/api/settings/custom-responses",
            json={"kick_response_template": "Hacked Template"},
        )
        self.assertEqual(resp.status_code, 401)

    def test_put_bogus_cookie_returns_401(self):
        bad_client = TestClient(app)
        bad_client.cookies.set(SESSION_COOKIE_NAME, "totally_bogus_session_token_12345")
        resp = bad_client.put(
            "/api/settings/custom-responses",
            json={"kick_response_template": "Hacked Template"},
        )
        self.assertEqual(resp.status_code, 401)


# =========================================================================
# 3. Stress Tests: WAHA remove_group_participants API Client
# =========================================================================
class TestWAHARemoveGroupParticipants(ChallengerStressTestCase):

    def test_empty_target_list(self):
        res = asyncio.run(remove_group_participants("120363025447@g.us", []))
        self.assertFalse(res)
        self.assertEqual(res["status_code"], 400)
        self.assertEqual(res["removed_jids"], [])

    def test_invalid_group_id(self):
        res = asyncio.run(remove_group_participants("not_a_group_chat", ["966500000207@c.us"]))
        self.assertFalse(res)
        self.assertEqual(res["status_code"], 400)

    def test_target_list_with_valid_and_non_members(self):
        # WAHA participant list has user A but not user B
        group_participants = ["966500000205@c.us"]
        targets = ["966500000205@c.us", "966500000226@c.us"]

        captured_requests: List[dict] = []

        class MockResponse:
            status_code = 200
            text = '{"success": true}'

        async def fake_post(url, headers=None, json=None, timeout=None):
            captured_requests.append({"url": url, "json": json})
            return MockResponse()

        mock_http = MagicMock()
        mock_http.post = AsyncMock(side_effect=fake_post)

        with patch("app.whatsapp.get_group_participants", AsyncMock(return_value=group_participants)), \
             patch("app.whatsapp.get_http_client", return_value=mock_http):

            res = asyncio.run(remove_group_participants("120363025447@g.us", targets))

        self.assertTrue(res)
        self.assertEqual(res["status_code"], 200)
        # Verify valid member resolved and non-member fell back cleanly to clean@c.us
        self.assertIn("966500000205@c.us", res["removed_jids"])
        self.assertIn("966500000226@c.us", res["removed_jids"])
        self.assertEqual(len(captured_requests), 1)
        sent_payload = captured_requests[0]["json"]
        self.assertEqual(
            sent_payload["participants"],
            [{"id": "966500000205@c.us"}, {"id": "966500000226@c.us"}],
        )

    def test_mixed_c_us_and_lid_formats(self):
        # Group contains one participant as LID and another as c.us
        group_participants = [
            "100000000000004@lid",
            "966500000106@c.us",
        ]
        targets = [
            "100000000000004@lid",
            "966500000106:5@c.us", # device suffix
        ]

        captured_payloads: List[dict] = []

        class MockResponse:
            status_code = 200
            text = '{"success": true}'

        async def fake_post(url, headers=None, json=None, timeout=None):
            captured_payloads.append(json)
            return MockResponse()

        mock_http = MagicMock()
        mock_http.post = AsyncMock(side_effect=fake_post)

        with patch("app.whatsapp.get_group_participants", AsyncMock(return_value=group_participants)), \
             patch("app.whatsapp.resolve_lid_to_phone", AsyncMock(return_value=None)), \
             patch("app.whatsapp.get_http_client", return_value=mock_http):

            res = asyncio.run(remove_group_participants("120363025447@g.us", targets))

        self.assertTrue(res)
        self.assertIn("100000000000004@lid", res["removed_jids"])
        self.assertIn("966500000106@c.us", res["removed_jids"])

    def test_duplicate_target_jids_deduplicated(self):
        group_participants = ["966500000205@c.us"]
        targets = ["966500000205@c.us", "966500000205:1@c.us", "966500000205@c.us"]

        captured_payloads: List[dict] = []

        class MockResponse:
            status_code = 200
            text = '{"success": true}'

        async def fake_post(url, headers=None, json=None, timeout=None):
            captured_payloads.append(json)
            return MockResponse()

        mock_http = MagicMock()
        mock_http.post = AsyncMock(side_effect=fake_post)

        with patch("app.whatsapp.get_group_participants", AsyncMock(return_value=group_participants)), \
             patch("app.whatsapp.get_http_client", return_value=mock_http):

            res = asyncio.run(remove_group_participants("120363025447@g.us", targets))

        self.assertTrue(res)
        # Should be deduplicated into a single participant ID in the request
        self.assertEqual(len(res["removed_jids"]), 1)
        self.assertEqual(len(captured_payloads[0]["participants"]), 1)

    def test_waha_http_500_error_handling(self):
        class MockErrorResponse:
            status_code = 500
            text = "Internal WAHA Server Error"

        mock_http = MagicMock()
        mock_http.post = AsyncMock(return_value=MockErrorResponse())

        with patch("app.whatsapp.get_group_participants", AsyncMock(return_value=["966500000207@c.us"])), \
             patch("app.whatsapp.get_http_client", return_value=mock_http):

            res = asyncio.run(remove_group_participants("120363025447@g.us", ["966500000207@c.us"]))

        self.assertFalse(res)
        self.assertEqual(res["status_code"], 500)
        self.assertIn("Internal WAHA Server Error", res["error"])

    def test_waha_network_exception_handling(self):
        mock_http = MagicMock()
        mock_http.post = AsyncMock(side_effect=ConnectionResetError("Socket reset by peer"))

        with patch("app.whatsapp.get_group_participants", AsyncMock(return_value=["966500000207@c.us"])), \
             patch("app.whatsapp.get_http_client", return_value=mock_http):

            res = asyncio.run(remove_group_participants("120363025447@g.us", ["966500000207@c.us"]))

        self.assertFalse(res)
        self.assertEqual(res["status_code"], 500)
        self.assertIn("Socket reset", res["error"])

    def test_waha_remove_response_truthiness_and_dict_compatibility(self):
        res_ok = RemovalResult(status_code=200, removed_jids=["123@c.us"])
        self.assertTrue(res_ok)
        self.assertEqual(res_ok["status_code"], 200)
        self.assertEqual(res_ok["removed_jids"], ["123@c.us"])

        res_201 = RemovalResult(status_code=201, removed_jids=["123@c.us"])
        self.assertTrue(res_201)

        res_204 = RemovalResult(status_code=204, removed_jids=[])
        self.assertTrue(res_204)

        res_bad = RemovalResult(status_code=400, error="Bad request")
        self.assertFalse(res_bad)
        self.assertEqual(res_bad["status_code"], 400)

        res_err = RemovalResult(status_code=500, error="Server error")
        self.assertFalse(res_err)


# =========================================================================
# 4. Stress Tests: Webhook Target Protection & Multi-Target Scenarios
# =========================================================================
class TestWebhookTargetProtectionScenarios(ChallengerStressTestCase):

    def test_mixed_protected_and_unprotected_targets(self):
        # Caller is WA Group Admin. Targets:
        # 1. Bot Owner (immune)
        # 2. Bot itself (immune)
        # 3. Normal member (can be kicked)
        sent_messages: List[dict] = []
        removed_participants: List[dict] = []

        async def fake_send_text(chat_id, text, session_name=None, reply_to=None, mentions=None):
            sent_messages.append({"text": text, "mentions": mentions or []})
            return {"status_code": 200}

        async def fake_remove_parts(group_id, target_jids, session_name=None):
            removed_participants.append({"targets": target_jids})
            return RemovalResult(status_code=200, removed_jids=target_jids)

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            is_caller = bool((user_raw and "00000106" in user_raw) or (user_phone and "00000106" in user_phone))
            return {"is_bot_group_admin": True, "is_user_group_admin": is_caller}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.send_text", AsyncMock(side_effect=fake_send_text)), \
             patch("app.whatsapp.remove_group_participants", AsyncMock(side_effect=fake_remove_parts)):

            raw_payload = make_msg_payload(
                body="-اطرد @966500000104 @966500000101 @966500000226",
                sender_jid=self.wa_admin_ident["id"],
                mentioned_jids=[
                    self.owner_ident["id"],
                    self.bot_ident["id"],
                    self.member_ident["id"],
                ],
            )
            asyncio.run(process_incoming_message(raw_payload))

        # Only the normal member should be removed
        self.assertEqual(len(removed_participants), 1)
        self.assertEqual(removed_participants[0]["targets"], [self.member_ident["id"]])
        self.assertEqual(len(sent_messages), 1)
        self.assertEqual(sent_messages[0]["text"], "@966500000226 kicked")
        self.assertIn(self.member_ident["id"], sent_messages[0]["mentions"])

    def test_all_targets_protected_silently_ignored(self):
        # Caller targets ONLY Bot Owner and Bot
        sent_messages: List[dict] = []
        removed_participants: List[dict] = []

        async def fake_send_text(chat_id, text, session_name=None, reply_to=None, mentions=None):
            sent_messages.append({"text": text})
            return {"status_code": 200}

        async def fake_remove_parts(group_id, target_jids, session_name=None):
            removed_participants.append({"targets": target_jids})
            return RemovalResult(status_code=200, removed_jids=target_jids)

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.send_text", AsyncMock(side_effect=fake_send_text)), \
             patch("app.whatsapp.remove_group_participants", AsyncMock(side_effect=fake_remove_parts)):

            raw_payload = make_msg_payload(
                body="-اطرد @966500000104 @966500000101",
                sender_jid=self.wa_admin_ident["id"],
                mentioned_jids=[
                    self.owner_ident["id"],
                    self.bot_ident["id"],
                ],
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(removed_participants), 0)
        self.assertEqual(len(sent_messages), 0)


# =========================================================================
# 5. Stress Tests: Delete Message Command Authorization & Edge Cases
# =========================================================================
class TestDeleteMessageAuthorizationAndEdgeCases(ChallengerStressTestCase):

    def test_unauthorized_member_delete_other_msg_bot_admin_silently_ignored(self):
        deleted_msgs = []
        sent_texts = []

        async def fake_delete(chat_id, message_id, session_name=None):
            deleted_msgs.append(message_id)
            return {"status_code": 200}

        async def fake_send(chat_id, text, session_name=None, reply_to=None, mentions=None):
            sent_texts.append(text)
            return {"status_code": 200}

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": False}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.delete_message", AsyncMock(side_effect=fake_delete)), \
             patch("app.whatsapp.send_text", AsyncMock(side_effect=fake_send)):

            raw_payload = make_msg_payload(
                body="-احذفها",
                sender_jid=self.member_ident["id"],
                reply_to_id="false_group1@g.us_OTHER_MSG_123",
                reply_to_participant="966500000231@c.us",
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(deleted_msgs), 0)
        self.assertEqual(len(sent_texts), 0)

    def test_right_hand_without_wa_admin_delete_other_msg_bot_admin_silently_ignored(self):
        deleted_msgs = []
        sent_texts = []

        async def fake_delete(chat_id, message_id, session_name=None):
            deleted_msgs.append(message_id)
            return {"status_code": 200}

        async def fake_send(chat_id, text, session_name=None, reply_to=None, mentions=None):
            sent_texts.append(text)
            return {"status_code": 200}

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": False}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.delete_message", AsyncMock(side_effect=fake_delete)), \
             patch("app.whatsapp.send_text", AsyncMock(side_effect=fake_send)):

            raw_payload = make_msg_payload(
                body="-احذفها",
                sender_jid=self.rh_ident["id"],
                reply_to_id="false_group1@g.us_OTHER_MSG_123",
                reply_to_participant="966500000231@c.us",
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(deleted_msgs), 0)
        self.assertEqual(len(sent_texts), 0)

    def test_right_hand_with_wa_admin_delete_other_msg_bot_admin_success(self):
        deleted_msgs = []

        async def fake_delete(chat_id, message_id, session_name=None):
            deleted_msgs.append(message_id)
            return {"status_code": 200}

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.delete_message", AsyncMock(side_effect=fake_delete)):

            raw_payload = make_msg_payload(
                body="-احذفها",
                sender_jid=self.rh_ident["id"],
                reply_to_id="false_group1@g.us_OTHER_MSG_123",
                reply_to_participant="966500000231@c.us",
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(deleted_msgs), 2)
        self.assertIn("false_group1@g.us_OTHER_MSG_123", deleted_msgs)

    def test_owner_delete_other_msg_bot_admin_success(self):
        deleted_msgs = []

        async def fake_delete(chat_id, message_id, session_name=None):
            deleted_msgs.append(message_id)
            return {"status_code": 200}

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": False}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.delete_message", AsyncMock(side_effect=fake_delete)):

            raw_payload = make_msg_payload(
                body="-احذفها",
                sender_jid=self.owner_ident["id"],
                reply_to_id="false_group1@g.us_OTHER_MSG_123",
                reply_to_participant="966500000231@c.us",
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(deleted_msgs), 2)
        self.assertIn("false_group1@g.us_OTHER_MSG_123", deleted_msgs)

    def test_delete_without_quoted_msg_silently_ignored(self):
        deleted_msgs = []

        async def fake_delete(chat_id, message_id, session_name=None):
            deleted_msgs.append(message_id)
            return {"status_code": 200}

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.delete_message", AsyncMock(side_effect=fake_delete)):

            # No reply_to quoted message
            raw_payload = make_msg_payload(
                body="-احذفها",
                sender_jid=self.owner_ident["id"],
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(deleted_msgs), 0)

    def test_waha_delete_api_failure_handled_gracefully(self):
        async def fake_failing_delete(chat_id, message_id, session_name=None):
            return {"status_code": 500, "error": "WAHA upstream deletion failed"}

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.delete_message", AsyncMock(side_effect=fake_failing_delete)):

            raw_payload = make_msg_payload(
                body="-احذفها",
                sender_jid=self.owner_ident["id"],
                reply_to_id="false_group1@g.us_OTHER_MSG_123",
                reply_to_participant="966500000231@c.us",
            )
            # Should not raise an exception
            asyncio.run(process_incoming_message(raw_payload))


# =========================================================================
# 6. Stress Tests: Kick Additional Edge Cases
# =========================================================================
class TestKickAdditionalEdgeCases(ChallengerStressTestCase):

    def test_kick_quoted_bot_owner_blocked(self):
        removed_participants = []

        async def fake_remove_parts(group_id, target_jids, session_name=None):
            removed_participants.append(target_jids)
            return RemovalResult(status_code=200, removed_jids=target_jids)

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.remove_group_participants", AsyncMock(side_effect=fake_remove_parts)):

            # WA Admin attempts to kick Owner by replying to Owner's message
            raw_payload = make_msg_payload(
                body="-اطرد",
                sender_jid=self.wa_admin_ident["id"],
                reply_to_id="false_group1@g.us_OWNER_MSG_1",
                reply_to_participant=self.owner_ident["id"],
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(removed_participants), 0)

    def test_kick_quoted_bot_itself_blocked(self):
        removed_participants = []

        async def fake_remove_parts(group_id, target_jids, session_name=None):
            removed_participants.append(target_jids)
            return RemovalResult(status_code=200, removed_jids=target_jids)

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.remove_group_participants", AsyncMock(side_effect=fake_remove_parts)):

            # WA Admin attempts to kick Bot by replying to Bot's message
            raw_payload = make_msg_payload(
                body="-اطرد",
                sender_jid=self.wa_admin_ident["id"],
                reply_to_id="true_group1@g.us_BOT_MSG_1",
                reply_to_participant=self.bot_ident["id"],
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(removed_participants), 0)

    def test_kick_without_mention_or_quote_silently_ignored(self):
        removed_participants = []

        async def fake_remove_parts(group_id, target_jids, session_name=None):
            removed_participants.append(target_jids)
            return RemovalResult(status_code=200, removed_jids=target_jids)

        async def fake_admin_status(group_id, user_phone="", user_lid="", user_raw="", session_name=None):
            return {"is_bot_group_admin": True, "is_user_group_admin": True}

        with patch("app.whatsapp.get_bot_identity", AsyncMock(return_value=self.bot_ident)), \
             patch("app.whatsapp.get_admin_identity", AsyncMock(return_value=self.owner_ident)), \
             patch("app.whatsapp.get_group_admin_status", AsyncMock(side_effect=fake_admin_status)), \
             patch("app.whatsapp.remove_group_participants", AsyncMock(side_effect=fake_remove_parts)):

            # No mention, no reply
            raw_payload = make_msg_payload(
                body="-اطرد",
                sender_jid=self.owner_ident["id"],
            )
            asyncio.run(process_incoming_message(raw_payload))

        self.assertEqual(len(removed_participants), 0)

    def test_kick_in_dm_strictly_ignored(self):
        self.assertFalse(is_kick_command_trigger("-اطرد", is_group=False))
        self.assertFalse(is_kick_command_trigger("-اطرد @966500000226", is_group=False))

    def test_kick_trigger_variants_rejected(self):
        self.assertFalse(is_kick_command_trigger("اطرد", is_group=True))
        self.assertFalse(is_kick_command_trigger("-اطردني", is_group=True))
        self.assertFalse(is_kick_command_trigger("-اطردهم", is_group=True))
        self.assertFalse(is_kick_command_trigger("-طرد", is_group=True))

    def test_kick_trigger_with_invisible_bidi_characters(self):
        # Even with leading invisible marks, dash and command are correctly recognized
        bidi_body = "\u200e-\u200fاطرد @966500000226"
        self.assertTrue(is_kick_command_trigger(bidi_body, is_group=True))


if __name__ == "__main__":
    unittest.main()

