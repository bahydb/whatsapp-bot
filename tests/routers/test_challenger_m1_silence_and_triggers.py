"""
tests/test_challenger_m1_silence_and_triggers.py

Empirical stress tests for Milestone 1:
1. Master section silence for errors ('msg_silent_all_error') and system responses ('msg_silent_all_system') across multiple keys.
2. Individual message silence override when master is off, and master override over individual unsilence.
3. Command trigger validation: accepting triggers with leading '-', sanitizing triggers without leading '-', rejecting empty/whitespace triggers.
4. Dynamic command disabling: when cmd_enabled_<key> is 0, the command trigger does not match or execute across webhook and services.
5. Fallback hierarchy and reset endpoint: custom text -> legacy key -> default text, and resetting restores default text and triggers.
"""

import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.core.auth import create_session
from app.core.config import SESSION_COOKIE_NAME
from app.database import get_setting, set_setting, delete_setting
from app.bot_texts import (
    BUILTIN_COMMANDS_REGISTRY,
    is_message_silent,
    get_bot_message_text,
    send_bot_message,
    is_command_enabled,
    get_command_triggers,
    update_command,
)
import app.whatsapp as waha
from tests._helpers import make_message


class TestChallengerMasterSilence(unittest.TestCase):
    """
    Stress-test master section silence for errors and system responses across multiple keys.
    """

    def setUp(self):
        super().setUp()
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.client = TestClient(app)
        self.auth_token = create_session("admin")
        self.auth_client = TestClient(app)
        self.auth_client.cookies.set(SESSION_COOKIE_NAME, self.auth_token)

    def tearDown(self):
        self.loop.close()
        super().tearDown()

    def test_master_error_silence_suppresses_multiple_error_keys(self):
        error_keys = [
            "err_bot_not_admin",
            "err_ban_missing_target",
            "err_unban_missing_target",
            "err_righthand_missing_target",
            "err_transcribe_failed",
            "err_transcribe_no_media",
            "err_sticker_no_media",
            "err_sticker_failed",
            "err_saveit_no_media",
            "err_video_youtube",
            "err_mention_list_format",
        ]

        # Baseline: All must be unsilenced by default
        for k in error_keys:
            self.assertFalse(is_message_silent(k), f"Key {k} should be unsilenced by default")

        # Activate master error silence
        set_setting("msg_silent_all_error", "1")

        # All error keys MUST be silenced
        for k in error_keys:
            self.assertTrue(is_message_silent(k), f"Key {k} must be silenced when msg_silent_all_error=1")

        # Test send_bot_message returns None without calling WAHA
        with patch.object(waha, "send_text", new_callable=AsyncMock) as mock_send:
            for k in error_keys[:5]:
                res = self.loop.run_until_complete(
                    send_bot_message(
                        chat_id="group@g.us",
                        key=k,
                        reply_to="MSG1",
                    )
                )
                self.assertIsNone(res)
            mock_send.assert_not_called()

    def test_master_error_silence_does_not_affect_system_keys(self):
        system_keys = [
            "sys_kick_confirmation",
            "sys_ban_confirmation",
            "sys_unban_confirmation",
            "sys_group_alert",
            "sys_saveit_success",
            "sys_sticker_trimmed",
        ]

        # Enable master error silence
        set_setting("msg_silent_all_error", "1")

        # System keys must NOT be silenced
        for k in system_keys:
            self.assertFalse(is_message_silent(k), f"System key {k} should NOT be silenced by msg_silent_all_error")

    def test_master_system_silence_suppresses_multiple_system_keys(self):
        system_keys = [
            "sys_kick_confirmation",
            "sys_ban_confirmation",
            "sys_unban_confirmation",
            "sys_group_alert",
            "sys_saveit_success",
            "sys_sticker_trimmed",
        ]

        # Baseline: All must be unsilenced by default
        for k in system_keys:
            self.assertFalse(is_message_silent(k), f"Key {k} should be unsilenced by default")

        # Activate master system silence
        set_setting("msg_silent_all_system", "1")

        # All system keys MUST be silenced
        for k in system_keys:
            self.assertTrue(is_message_silent(k), f"Key {k} must be silenced when msg_silent_all_system=1")

        # Test send_bot_message returns None without calling WAHA
        with patch.object(waha, "send_text", new_callable=AsyncMock) as mock_send:
            for k in system_keys:
                res = self.loop.run_until_complete(
                    send_bot_message(
                        chat_id="group@g.us",
                        key=k,
                        placeholders={"mention": "966500000000", "phone": "966500000000"},
                    )
                )
                self.assertIsNone(res)
            mock_send.assert_not_called()

    def test_master_system_silence_does_not_affect_error_keys(self):
        error_keys = [
            "err_bot_not_admin",
            "err_ban_missing_target",
            "err_transcribe_failed",
        ]

        # Enable master system silence
        set_setting("msg_silent_all_system", "1")

        # Error keys must NOT be silenced
        for k in error_keys:
            self.assertFalse(is_message_silent(k), f"Error key {k} should NOT be silenced by msg_silent_all_system")

    def test_both_master_silence_switches_active(self):
        set_setting("msg_silent_all_error", "1")
        set_setting("msg_silent_all_system", "1")

        self.assertTrue(is_message_silent("err_bot_not_admin"))
        self.assertTrue(is_message_silent("sys_kick_confirmation"))
        self.assertTrue(is_message_silent("err_transcribe_failed"))
        self.assertTrue(is_message_silent("sys_group_alert"))

    def test_rest_api_section_silence_toggle_and_validation(self):
        # 1. Enable error silence
        res = self.auth_client.put("/api/bot-messages/silence-section/error", json={"silent": True})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["silent"])
        self.assertEqual(get_setting("msg_silent_all_error"), "1")

        # 2. Case-insensitive section name 'System'
        res2 = self.auth_client.put("/api/bot-messages/silence-section/System", json={"silent": True})
        self.assertEqual(res2.status_code, 200)
        self.assertTrue(res2.json()["silent"])
        self.assertEqual(get_setting("msg_silent_all_system"), "1")

        # 3. Verify GET reflects both section silences
        get_res = self.auth_client.get("/api/bot-messages")
        self.assertEqual(get_res.status_code, 200)
        sec_silence = get_res.json()["section_silence"]
        self.assertTrue(sec_silence["error"])
        self.assertTrue(sec_silence["system"])

        # 4. Turn off error silence
        res3 = self.auth_client.put("/api/bot-messages/silence-section/error", json={"silent": False})
        self.assertEqual(res3.status_code, 200)
        self.assertFalse(res3.json()["silent"])
        self.assertEqual(get_setting("msg_silent_all_error"), "0")

        # 5. Invalid sections return 400 Bad Request
        for bad_sec in ["commands", "general", "admin", "unknown", "   "]:
            bad_res = self.auth_client.put(f"/api/bot-messages/silence-section/{bad_sec}", json={"silent": True})
            self.assertEqual(bad_res.status_code, 400, f"Section '{bad_sec}' should return 400")


class TestChallengerIndividualSilenceOverride(unittest.TestCase):
    """
    Stress-test individual message silence override when master is off,
    and verify that master silence wins over individual unsilenced setting.
    """

    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.auth_token = create_session("admin")
        self.auth_client = TestClient(app)
        self.auth_client.cookies.set(SESSION_COOKIE_NAME, self.auth_token)

    def test_individual_message_silence_when_master_is_off(self):
        # Master switches explicitly off
        set_setting("msg_silent_all_error", "0")
        set_setting("msg_silent_all_system", "0")

        # Silence only err_bot_not_admin
        set_setting("msg_silent_err_bot_not_admin", "1")
        self.assertTrue(is_message_silent("err_bot_not_admin"))

        # Other error keys remain unsilenced!
        self.assertFalse(is_message_silent("err_ban_missing_target"))

        # Silence only sys_kick_confirmation
        set_setting("msg_silent_sys_kick_confirmation", "1")
        self.assertTrue(is_message_silent("sys_kick_confirmation"))

        # Other system keys remain unsilenced!
        self.assertFalse(is_message_silent("sys_ban_confirmation"))
        self.assertFalse(is_message_silent("sys_saveit_success"))

    def test_master_silence_overrides_individual_unsilence(self):
        """
        Adversarial test: An individual message has explicit msg_silent_<key>=0 (unsilenced).
        When the master switch is enabled (msg_silent_all_error=1), the message MUST be silenced.
        """
        # Individual is explicitly 0
        set_setting("msg_silent_err_bot_not_admin", "0")
        self.assertFalse(is_message_silent("err_bot_not_admin"))

        # Master is enabled
        set_setting("msg_silent_all_error", "1")
        self.assertTrue(
            is_message_silent("err_bot_not_admin"),
            "Master silence MUST override individual unsilenced setting!",
        )

        # Same for system category
        set_setting("msg_silent_sys_kick_confirmation", "0")
        self.assertFalse(is_message_silent("sys_kick_confirmation"))
        set_setting("msg_silent_all_system", "1")
        self.assertTrue(
            is_message_silent("sys_kick_confirmation"),
            "Master silence MUST override individual unsilenced setting!",
        )

    def test_api_message_update_preserves_text_when_silence_only(self):
        default_text = get_bot_message_text("err_bot_not_admin")

        # PUT only is_silent
        res = self.auth_client.put(
            "/api/bot-messages/messages/err_bot_not_admin",
            json={"is_silent": True},
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["item"]["is_silent"])
        # Text must be preserved intact
        self.assertEqual(res.json()["item"]["text"], default_text)
        self.assertTrue(is_message_silent("err_bot_not_admin"))

        # PUT only text
        res2 = self.auth_client.put(
            "/api/bot-messages/messages/err_bot_not_admin",
            json={"text": "Custom Bot Admin Error"},
        )
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.json()["item"]["text"], "Custom Bot Admin Error")
        # Silence state must be preserved as True
        self.assertTrue(res2.json()["item"]["is_silent"])


class TestChallengerCommandTriggerValidation(unittest.TestCase):
    """
    Stress-test command trigger validation:
    - Enforcing leading '-' prefix
    - Accepting triggers with leading '-'
    - Sanitizing triggers without leading '-'
    - Rejecting empty / whitespace-only triggers
    - Deduplicating triggers
    """

    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.auth_token = create_session("admin")
        self.auth_client = TestClient(app)
        self.auth_client.cookies.set(SESSION_COOKIE_NAME, self.auth_token)

    def test_accepts_triggers_with_leading_dash(self):
        payload = {"triggers": ["-اطرد", "-kick", "-remove"]}
        res = self.auth_client.put("/api/bot-messages/commands/kick_member", json=payload)
        self.assertEqual(res.status_code, 200)
        saved = get_command_triggers("kick_member")
        self.assertEqual(saved, ["-اطرد", "-kick", "-remove"])

    def test_auto_prefixes_triggers_without_leading_dash(self):
        # Adversarial input: Triggers lacking '-'
        payload = {"triggers": ["اطرد", "kick", "remove"]}
        res = self.auth_client.put("/api/bot-messages/commands/kick_member", json=payload)
        self.assertEqual(res.status_code, 200)
        saved = get_command_triggers("kick_member")
        # All must be coerced to start with '-' for group safety
        self.assertEqual(saved, ["-اطرد", "-kick", "-remove"])
        for t in saved:
            self.assertTrue(t.startswith("-"), f"Trigger '{t}' must start with '-'")

    def test_mixed_triggers_sanitization_and_deduplication(self):
        payload = {"triggers": ["-اطرد", "اطرد", "  -kick  ", "kick", "-kick"]}
        res = self.auth_client.put("/api/bot-messages/commands/kick_member", json=payload)
        self.assertEqual(res.status_code, 200)
        saved = get_command_triggers("kick_member")
        self.assertEqual(saved, ["-اطرد", "-kick"])

    def test_rejects_empty_triggers_list(self):
        payload = {"triggers": []}
        res = self.auth_client.put("/api/bot-messages/commands/kick_member", json=payload)
        self.assertEqual(res.status_code, 400)

    def test_rejects_whitespace_only_triggers(self):
        for bad_triggers in [[""], ["   "], ["\t", "\n"], ["", "  ", "   "]]:
            payload = {"triggers": bad_triggers}
            res = self.auth_client.put("/api/bot-messages/commands/kick_member", json=payload)
            self.assertEqual(res.status_code, 400, f"Triggers {bad_triggers} should return 400")

    def test_invalid_command_key_returns_404(self):
        res = self.auth_client.put("/api/bot-messages/commands/nonexistent_command_123", json={"enabled": True})
        self.assertEqual(res.status_code, 404)

    def test_corrupted_json_in_db_falls_back_gracefully(self):
        # Simulate corrupt SQLite entry
        set_setting("cmd_triggers_kick_member", "{corrupt json [")
        # Must not raise an exception; falls back to registry default triggers
        triggers = get_command_triggers("kick_member")
        self.assertEqual(triggers, ["-اطرد", "-kick"])


class TestChallengerDynamicCommandDisabling(unittest.TestCase):
    """
    Stress-test dynamic command disabling:
    When cmd_enabled_<key> is 0, the command trigger does not match or execute across webhook and services.
    """

    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.auth_token = create_session("admin")
        self.auth_client = TestClient(app)
        self.auth_client.cookies.set(SESSION_COOKIE_NAME, self.auth_token)

    def test_all_commands_default_to_enabled(self):
        for cmd_key in BUILTIN_COMMANDS_REGISTRY:
            self.assertTrue(is_command_enabled(cmd_key), f"Command '{cmd_key}' should be enabled by default")

    def test_disabled_delete_message_command_fails_trigger_match(self):
        from app.features.moderation.delete import is_delete_message_trigger

        # Baseline: matches
        self.assertTrue(is_delete_message_trigger("-احذفها", is_group=True))
        self.assertTrue(is_delete_message_trigger("احذفها", is_group=False))

        # Disable command
        set_setting("cmd_enabled_delete_message", "0")
        self.assertFalse(is_command_enabled("delete_message"))

        # Both group and DM triggers must immediately fail to match!
        self.assertFalse(is_delete_message_trigger("-احذفها", is_group=True))
        self.assertFalse(is_delete_message_trigger("احذفها", is_group=False))
        self.assertFalse(is_delete_message_trigger("-احذفها", is_group=False))

        # Re-enable
        set_setting("cmd_enabled_delete_message", "1")
        self.assertTrue(is_delete_message_trigger("-احذفها", is_group=True))

    def test_disabled_kick_member_command_fails_trigger_match(self):
        from app.features.moderation.kick import is_kick_command_trigger

        # Baseline: matches
        self.assertTrue(is_kick_command_trigger("-اطرد @966500000205", is_group=True))
        self.assertTrue(is_kick_command_trigger("-اطرد", is_group=True))

        # Disable command
        set_setting("cmd_enabled_kick_member", "0")
        self.assertFalse(is_command_enabled("kick_member"))

        # Trigger must immediately fail to match!
        self.assertFalse(is_kick_command_trigger("-اطرد @966500000205", is_group=True))
        self.assertFalse(is_kick_command_trigger("-اطرد", is_group=True))

        # Re-enable
        set_setting("cmd_enabled_kick_member", "1")
        self.assertTrue(is_kick_command_trigger("-اطرد @966500000205", is_group=True))

    def test_disabled_sticker_maker_fails_trigger_match(self):
        from app.features.stickers.command import is_sticker_trigger

        # Baseline: matches
        self.assertTrue(is_sticker_trigger("-ستكرها"))

        # Disable command
        set_setting("cmd_enabled_sticker_maker", "0")
        self.assertFalse(is_command_enabled("sticker_maker"))
        self.assertFalse(is_sticker_trigger("-ستكرها"))

        # Re-enable
        set_setting("cmd_enabled_sticker_maker", "1")
        self.assertTrue(is_sticker_trigger("-ستكرها"))

    def test_disabled_transcription_fails_trigger_match_and_shows_in_the_settings(self):
        from app.features.transcription.command import is_transcribe_trigger

        # Baseline: matches
        self.assertTrue(is_transcribe_trigger("-اكتبها"))

        # Disable via update_command
        update_command("voice_transcribe", enabled=False)
        self.assertFalse(is_command_enabled("voice_transcribe"))
        self.assertFalse(is_transcribe_trigger("-اكتبها"))
        # The page with the voice settings shows the same state
        self.assertFalse(self.auth_client.get("/api/settings").json()["transcription_enabled"])

        # Re-enable via API
        res = self.auth_client.put("/api/bot-messages/commands/voice_transcribe", json={"enabled": True})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(is_command_enabled("voice_transcribe"))
        self.assertTrue(is_transcribe_trigger("-اكتبها"))
        self.assertTrue(self.auth_client.get("/api/settings").json()["transcription_enabled"])


class TestChallengerFallbackAndReset(unittest.TestCase):
    """
    Stress-test text fallback cascade and reset endpoint:
    custom text -> legacy key -> default text, and resetting restores default text and triggers.
    """

    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.auth_token = create_session("admin")
        self.auth_client = TestClient(app)
        self.auth_client.cookies.set(SESSION_COOKIE_NAME, self.auth_token)

    def test_fallback_hierarchy_3_stages(self):
        # Stage 1: Fresh state -> returns registry default
        self.assertEqual(get_bot_message_text("sys_kick_confirmation"), "@{mention} kicked")

        # Stage 2: Legacy key set in SQLite -> returns legacy text
        set_setting("kick_response_template", "Legacy: @{mention} kicked out")
        self.assertEqual(get_bot_message_text("sys_kick_confirmation"), "Legacy: @{mention} kicked out")

        # Stage 3: Custom setting set in SQLite -> takes precedence over legacy key!
        set_setting("msg_text_sys_kick_confirmation", "Brand New: @{mention} ousted")
        self.assertEqual(get_bot_message_text("sys_kick_confirmation"), "Brand New: @{mention} ousted")

        # Removing custom setting falls back to legacy setting
        delete_setting("msg_text_sys_kick_confirmation")
        self.assertEqual(get_bot_message_text("sys_kick_confirmation"), "Legacy: @{mention} kicked out")

        # Removing legacy setting falls back to registry default
        delete_setting("kick_response_template")
        self.assertEqual(get_bot_message_text("sys_kick_confirmation"), "@{mention} kicked")

    def test_reset_message_endpoint_restores_defaults(self):
        # Customize message text and silence
        self.auth_client.put(
            "/api/bot-messages/messages/sys_kick_confirmation",
            json={"text": "Custom Kick Confirmation @{mention}", "is_silent": True},
        )
        self.assertEqual(get_setting("msg_text_sys_kick_confirmation"), "Custom Kick Confirmation @{mention}")
        self.assertEqual(get_setting("kick_response_template"), "Custom Kick Confirmation @{mention}")
        self.assertTrue(is_message_silent("sys_kick_confirmation"))

        # Reset via POST /api/bot-messages/reset/{key}
        res = self.auth_client.post("/api/bot-messages/reset/sys_kick_confirmation")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["success"])

        # Verify DB customized keys were deleted
        self.assertIsNone(get_setting("msg_text_sys_kick_confirmation"))
        self.assertIsNone(get_setting("msg_silent_sys_kick_confirmation"))
        # Verify legacy key was restored to default text
        self.assertEqual(get_setting("kick_response_template"), "@{mention} kicked")
        # Verify text and silence reverted to defaults
        self.assertEqual(get_bot_message_text("sys_kick_confirmation"), "@{mention} kicked")
        self.assertFalse(is_message_silent("sys_kick_confirmation"))

    def test_reset_command_endpoint_restores_defaults(self):
        # Customize command
        self.auth_client.put(
            "/api/bot-messages/commands/delete_message",
            json={"enabled": False, "triggers": ["-امسحها", "-حذف"]},
        )
        self.assertFalse(is_command_enabled("delete_message"))
        self.assertEqual(get_command_triggers("delete_message"), ["-امسحها", "-حذف"])

        # Reset command
        res = self.auth_client.post("/api/bot-messages/reset/delete_message")
        self.assertEqual(res.status_code, 200)

        # Verify DB customized keys deleted
        self.assertIsNone(get_setting("cmd_enabled_delete_message"))
        self.assertIsNone(get_setting("cmd_triggers_delete_message"))

        # Verify command reverted to enabled and default triggers
        self.assertTrue(is_command_enabled("delete_message"))
        self.assertEqual(get_command_triggers("delete_message"), ["-احذفها", "-delete", "-del"])

    def test_reset_with_alias_resolves_correctly(self):
        # kick_user aliases to kick_member
        update_command("kick_member", enabled=False, triggers=["-طرد_عضو"])
        self.assertFalse(is_command_enabled("kick_member"))

        res = self.auth_client.post("/api/bot-messages/reset/kick_user")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["key"], "kick_member")
        self.assertTrue(is_command_enabled("kick_member"))
        self.assertEqual(get_command_triggers("kick_member"), ["-اطرد", "-kick"])

    def test_reset_nonexistent_item_returns_404(self):
        res = self.auth_client.post("/api/bot-messages/reset/completely_bogus_key_xyz")
        self.assertEqual(res.status_code, 404)


class TestChallengerAdvancedAdversarial(unittest.TestCase):
    """
    Adversarial scenarios:
    1. Dynamic trigger replacement alters runtime matching.
    2. Disabled command with custom triggers still fails match.
    3. Runtime master error silence suppresses webhook bot not admin reply.
    4. Runtime master system silence suppresses webhook kick confirmation while performing kick.
    5. Placeholder injection and missing keys safety.
    """

    def setUp(self):
        super().setUp()
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.client = TestClient(app)
        self.auth_token = create_session("admin")
        self.auth_client = TestClient(app)
        self.auth_client.cookies.set(SESSION_COOKIE_NAME, self.auth_token)

    def tearDown(self):
        self.loop.close()
        super().tearDown()

    def test_dynamic_trigger_replacement_alters_runtime_matching(self):
        from app.features.moderation.delete import is_delete_message_trigger

        # Default trigger matches
        self.assertTrue(is_delete_message_trigger("-احذفها", is_group=True))
        self.assertFalse(is_delete_message_trigger("-امسح_الرسالة", is_group=True))

        # Dynamically replace triggers via API
        res = self.auth_client.put(
            "/api/bot-messages/commands/delete_message",
            json={"triggers": ["-امسح_الرسالة"]},
        )
        self.assertEqual(res.status_code, 200)

        # Default trigger must NO LONGER match!
        self.assertFalse(is_delete_message_trigger("-احذفها", is_group=True))
        # New trigger MUST match!
        self.assertTrue(is_delete_message_trigger("-امسح_الرسالة", is_group=True))

        # Reset via API
        res_reset = self.auth_client.post("/api/bot-messages/reset/delete_message")
        self.assertEqual(res_reset.status_code, 200)

        # Default trigger matches again, custom trigger no longer matches
        self.assertTrue(is_delete_message_trigger("-احذفها", is_group=True))
        self.assertFalse(is_delete_message_trigger("-امسح_الرسالة", is_group=True))

    def test_disabled_command_with_custom_triggers_fails_match(self):
        from app.features.moderation.delete import is_delete_message_trigger

        # Set custom triggers and disable command
        self.auth_client.put(
            "/api/bot-messages/commands/delete_message",
            json={"enabled": False, "triggers": ["-احذف_لي"]},
        )
        self.assertFalse(is_command_enabled("delete_message"))

        # Neither default nor custom trigger should match
        self.assertFalse(is_delete_message_trigger("-احذفها", is_group=True))
        self.assertFalse(is_delete_message_trigger("-احذف_لي", is_group=True))

    def test_runtime_master_error_silence_webhook_delete(self):
        from app.features.moderation import delete

        # Enable master error silence
        set_setting("msg_silent_all_error", "1")

        mock_payload = {
            "id": "false_group1@g.us_MSG_ADV1",
            "chatId": "group1@g.us",
            "body": "-احذفها",
            "hasQuotedMsg": True,
            "quotedMsg": {"id": "OTHER_MSG", "author": "target@c.us", "fromMe": False},
            "_data": {"quotedMsg": {"id": "OTHER_MSG", "author": "target@c.us", "fromMe": False}},
        }

        with patch.object(waha, "get_group_admin_status", new_callable=AsyncMock) as mock_admin_status, \
             patch.object(waha, "send_text", new_callable=AsyncMock) as mock_send, \
             patch("app.features.moderation.delete.is_message_of_bot", new_callable=AsyncMock) as mock_is_bot_msg:

            mock_is_bot_msg.return_value = False
            # Bot is NOT admin; sender is WA admin
            mock_admin_status.return_value = {
                "is_bot_group_admin": False,
                "is_user_group_admin": True,
            }

            handled = self.loop.run_until_complete(
                delete.answer(make_message(mock_payload))
            )

            self.assertTrue(handled)
            # send_text must be suppressed because msg_silent_all_error=1
            mock_send.assert_not_called()

    def test_runtime_master_system_silence_webhook_kick(self):
        from app.features.moderation import kick

        # Enable master system silence
        set_setting("msg_silent_all_system", "1")

        mock_payload = {
            "id": "false_group1@g.us_MSG_ADV2",
            "chatId": "group1@g.us",
            "body": "-اطرد @966500000226",
            "mentionedIds": ["966500000226@c.us"],
            "_data": {"mentionedJidList": ["966500000226@c.us"]},
        }

        with patch.object(waha, "get_group_admin_status", new_callable=AsyncMock) as mock_admin_status, \
             patch.object(waha, "get_admin_identity", new_callable=AsyncMock) as mock_admin_id, \
             patch.object(waha, "get_bot_identity", new_callable=AsyncMock) as mock_bot_id, \
             patch.object(waha, "remove_group_participants", new_callable=AsyncMock) as mock_remove, \
             patch.object(waha, "send_text", new_callable=AsyncMock) as mock_send:

            mock_admin_status.return_value = {
                "is_bot_group_admin": True,
                "is_user_group_admin": True,
            }
            mock_admin_id.return_value = {"phone": "966500000104", "lid": ""}
            mock_bot_id.return_value = {"id": "bot@c.us", "phone": "966500000234", "lid": ""}
            mock_remove.return_value = True

            handled = self.loop.run_until_complete(
                kick.answer(make_message(mock_payload, is_owner=True))
            )

            self.assertTrue(handled)
            # Kick execution MUST happen
            mock_remove.assert_called_once()
            # But WhatsApp confirmation is completely suppressed by master system silence
            mock_send.assert_not_called()

    def test_placeholder_injection_and_missing_keys_safety(self):
        # Set template with extra placeholders
        set_setting("msg_text_sys_kick_confirmation", "Kicked @{mention} from {group_title} by {admin_name} count={count}")

        with patch.object(waha, "send_text", new_callable=AsyncMock) as mock_send:
            mock_send.return_value = {"status": "ok"}

            # Only provide mention and count (int)
            res = self.loop.run_until_complete(
                send_bot_message(
                    chat_id="group1@g.us",
                    key="sys_kick_confirmation",
                    placeholders={"mention": "966500000205", "count": 42},
                )
            )

            self.assertEqual(res, {"status": "ok"})
            mock_send.assert_called_once()
            sent_text = mock_send.call_args[1]["text"]
            self.assertIn("@966500000205", sent_text)
            self.assertIn("count=42", sent_text)
            # Missing placeholders {group_title} and {admin_name} remain safe literals
            self.assertIn("{group_title}", sent_text)
            self.assertIn("{admin_name}", sent_text)


if __name__ == "__main__":
    unittest.main()

