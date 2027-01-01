"""Built-in commands and bot texts: the lists, changing them, the silence switches, and the dashboard API."""

import asyncio
import re
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.core.auth import create_session
from app.core.config import SESSION_COOKIE_NAME
from app.database import get_setting, set_setting
from app.bot_texts import (
    BUILTIN_COMMANDS_REGISTRY,
    BOT_MESSAGES_REGISTRY,
    MessageCategory,
    is_message_silent,
    get_bot_message_text,
    send_bot_message,
    is_command_enabled,
    get_command_triggers,
    update_message,
    update_command,
    normalize_command_key,
)
import app.whatsapp as waha
from tests._helpers import make_message


class TestRegistryCompleteness(unittest.TestCase):

    def test_builtin_commands_registry_has_all_canonical_commands(self):
        expected_commands = {
            "delete_message",
            "kick_member",
            "sticker_maker",
            "video_downloader",
            "voice_transcribe",
            "mention_all",
            "group_mention_lists",
            "save_it",
            "help_menu",
            "ping",
        }
        for cmd_key in expected_commands:
            self.assertIn(cmd_key, BUILTIN_COMMANDS_REGISTRY, f"Missing command: {cmd_key}")
            defn = BUILTIN_COMMANDS_REGISTRY[cmd_key]
            self.assertTrue(defn.name)
            self.assertTrue(defn.description)
            self.assertTrue(defn.permission_badge)
            self.assertTrue(len(defn.default_triggers) >= 1)
            for t in defn.default_triggers:
                self.assertTrue(t.startswith("-"), f"Trigger '{t}' for {cmd_key} must start with '-'")

    def test_bot_messages_registry_has_errors_and_system(self):
        error_count = 0
        system_count = 0
        for k, defn in BOT_MESSAGES_REGISTRY.items():
            if defn.category == MessageCategory.ERROR:
                error_count += 1
            elif defn.category == MessageCategory.SYSTEM:
                system_count += 1

        self.assertGreaterEqual(error_count, 20, "Should have at least 20 error response templates")
        self.assertGreaterEqual(system_count, 15, "Should have at least 15 system response templates")

        # Verify critical error keys
        critical_errors = ["err_bot_not_admin", "err_ban_missing_target", "err_unban_missing_target"]
        for err in critical_errors:
            self.assertIn(err, BOT_MESSAGES_REGISTRY)

        # Verify critical system keys
        critical_systems = ["sys_kick_confirmation", "sys_ban_confirmation", "sys_unban_confirmation", "sys_group_alert", "sys_saveit_success"]
        for sys_key in critical_systems:
            self.assertIn(sys_key, BOT_MESSAGES_REGISTRY)

    def test_the_dashboard_shows_exactly_the_texts_the_bot_can_send(self):
        """A text that is never sent would be a setting that does nothing."""
        code = "\n".join(file.read_text(encoding="utf-8") for file in Path("app/features").rglob("*.py"))
        # f"err_video_{site}" stands for every key that looks like it
        names = {re.sub(r"{[^}]*}", "[a-z]+", name) for name in re.findall(r"""["']([a-z_{}]+)["']""", code)}
        shown = set(BOT_MESSAGES_REGISTRY)
        self.assertEqual({key for key in shown if not any(re.fullmatch(name, key) for name in names)}, set())
        asked = {name for name in names if name.startswith(("err_", "sys_"))}
        self.assertEqual({name for name in asked if not any(re.fullmatch(name, key) for key in shown)}, set())


class TestSilenceHierarchy(unittest.TestCase):

    def test_default_silence_is_false(self):
        self.assertFalse(is_message_silent("err_bot_not_admin"))
        self.assertFalse(is_message_silent("sys_kick_confirmation"))

    def test_individual_message_silence_toggle(self):
        self.assertFalse(is_message_silent("err_bot_not_admin"))
        set_setting("msg_silent_err_bot_not_admin", "1")
        self.assertTrue(is_message_silent("err_bot_not_admin"))

        set_setting("msg_silent_err_bot_not_admin", "0")
        self.assertFalse(is_message_silent("err_bot_not_admin"))

    def test_category_master_silence_error(self):
        # By default, not silent
        self.assertFalse(is_message_silent("err_bot_not_admin"))
        self.assertFalse(is_message_silent("err_ban_missing_target"))

        # Enable master error silence
        set_setting("msg_silent_all_error", "1")
        self.assertTrue(is_message_silent("err_bot_not_admin"))
        self.assertTrue(is_message_silent("err_ban_missing_target"))
        # System messages remain unaffected
        self.assertFalse(is_message_silent("sys_kick_confirmation"))

    def test_category_master_silence_system(self):
        self.assertFalse(is_message_silent("sys_kick_confirmation"))
        self.assertFalse(is_message_silent("sys_group_alert"))

        # Enable master system silence
        set_setting("msg_silent_all_system", "1")
        self.assertTrue(is_message_silent("sys_kick_confirmation"))
        self.assertTrue(is_message_silent("sys_group_alert"))
        # Error messages remain unaffected
        self.assertFalse(is_message_silent("err_bot_not_admin"))

    def test_master_silence_overrides_individual_unsilent(self):
        set_setting("msg_silent_err_bot_not_admin", "0")
        set_setting("msg_silent_all_error", "1")
        self.assertTrue(is_message_silent("err_bot_not_admin"))


class TestTextResolutionAndFallback(unittest.TestCase):

    def test_default_text_resolution(self):
        text = get_bot_message_text("err_bot_not_admin")
        self.assertEqual(text, "the bot is not an admin")

    def test_custom_text_overrides_default(self):
        set_setting("msg_text_err_bot_not_admin", "Custom bot is not admin")
        text = get_bot_message_text("err_bot_not_admin")
        self.assertEqual(text, "Custom bot is not admin")

    def test_legacy_key_fallback_resolution(self):
        # When msg_text_sys_kick_confirmation is not set, falls back to kick_response_template
        set_setting("kick_response_template", "@{mention} has been ousted!")
        text = get_bot_message_text("sys_kick_confirmation")
        self.assertEqual(text, "@{mention} has been ousted!")

    def test_dual_write_on_update(self):
        update_message("sys_kick_confirmation", text="Goodbye @{mention}")
        self.assertEqual(get_setting("msg_text_sys_kick_confirmation"), "Goodbye @{mention}")
        self.assertEqual(get_setting("kick_response_template"), "Goodbye @{mention}")


class TestCommandTriggersAndEnablement(unittest.TestCase):

    def test_command_default_enabled(self):
        self.assertTrue(is_command_enabled("delete_message"))
        self.assertTrue(is_command_enabled("kick_member"))

    def test_command_disable_enable(self):
        update_command("kick_member", enabled=False)
        self.assertFalse(is_command_enabled("kick_member"))
        update_command("kick_member", enabled=True)
        self.assertTrue(is_command_enabled("kick_member"))

    def test_command_triggers_customization_with_dash_enforcement(self):
        # Triggers without '-' should automatically have '-' prepended
        update_command("kick_member", triggers=["طرد", "-اطردني"])
        triggers = get_command_triggers("kick_member")
        self.assertIn("-طرد", triggers)
        self.assertIn("-اطردني", triggers)
        self.assertNotIn("طرد", triggers)

    def test_command_alias_resolution(self):
        # kick_user aliases to kick_member
        self.assertEqual(normalize_command_key("kick_user"), "kick_member")
        self.assertEqual(normalize_command_key("transcribe_audio"), "voice_transcribe")
        update_command("kick_member", enabled=False)
        self.assertFalse(is_command_enabled("kick_user"))


class TestSendBotMessage(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

    def tearDown(self):
        self.loop.close()
        super().tearDown()

    def test_send_bot_message_success_with_placeholders(self):
        with patch.object(waha, "send_text", new_callable=AsyncMock) as mock_send:
            mock_send.return_value = {"status": "ok"}
            res = self.loop.run_until_complete(
                send_bot_message(
                    chat_id="12345@c.us",
                    key="sys_kick_confirmation",
                    placeholders={"mention": "966500000000", "phone": "966500000000"},
                    reply_to="MSG_1",
                )
            )
            self.assertEqual(res, {"status": "ok"})
            mock_send.assert_called_once()
            call_kwargs = mock_send.call_args[1]
            self.assertEqual(call_kwargs["chat_id"], "12345@c.us")
            self.assertEqual(call_kwargs["text"], "@966500000000 kicked")
            self.assertEqual(call_kwargs["reply_to"], "MSG_1")

    def test_send_bot_message_silenced_returns_none(self):
        set_setting("msg_silent_sys_kick_confirmation", "1")
        with patch.object(waha, "send_text", new_callable=AsyncMock) as mock_send:
            res = self.loop.run_until_complete(
                send_bot_message(
                    chat_id="12345@c.us",
                    key="sys_kick_confirmation",
                    placeholders={"mention": "966500000000"},
                )
            )
            self.assertIsNone(res)
            mock_send.assert_not_called()


class TestBotMessagesAPI(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.client = TestClient(app)
        self.auth_token = create_session("admin")
        self.auth_client = TestClient(app)
        self.auth_client.cookies.set(SESSION_COOKIE_NAME, self.auth_token)

    def test_api_unauthorized_access(self):
        unauth_client = TestClient(app)
        res = unauth_client.get("/api/bot-messages")
        self.assertEqual(res.status_code, 401)

    def test_api_get_bot_messages(self):
        res = self.auth_client.get("/api/bot-messages")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("section_silence", data)
        self.assertIn("commands", data)
        self.assertIn("errors", data)
        self.assertIn("system", data)
        self.assertFalse(data["section_silence"]["error"])
        self.assertFalse(data["section_silence"]["system"])
        for cmd in data["commands"]:
            self.assertTrue(cmd.get("name_en"), f"Command {cmd['key']} missing name_en")
            self.assertTrue(cmd.get("description_en"), f"Command {cmd['key']} missing description_en")
            self.assertTrue(cmd.get("permission_badge_en"), f"Command {cmd['key']} missing permission_badge_en")
        for err in data["errors"]:
            self.assertTrue(err.get("name_en"), f"Error {err['key']} missing name_en")
            self.assertTrue(err.get("description_en"), f"Error {err['key']} missing description_en")
        for sys_msg in data["system"]:
            self.assertTrue(sys_msg.get("name_en"), f"System {sys_msg['key']} missing name_en")
            self.assertTrue(sys_msg.get("description_en"), f"System {sys_msg['key']} missing description_en")

    def test_api_put_message_update(self):
        payload = {"text": "Updated bot not admin text", "is_silent": True}
        res = self.auth_client.put("/api/bot-messages/messages/err_bot_not_admin", json=payload)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["item"]["text"], "Updated bot not admin text")
        self.assertTrue(data["item"]["is_silent"])

        # Verify DB directly
        self.assertEqual(get_setting("msg_text_err_bot_not_admin"), "Updated bot not admin text")
        self.assertEqual(get_setting("msg_silent_err_bot_not_admin"), "1")

    def test_api_put_silence_section_valid_and_invalid(self):
        # Valid section: error
        res = self.auth_client.put("/api/bot-messages/silence-section/error", json={"silent": True})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["silent"])
        self.assertEqual(get_setting("msg_silent_all_error"), "1")

        # Valid section: system
        res2 = self.auth_client.put("/api/bot-messages/silence-section/system", json={"silent": True})
        self.assertEqual(res2.status_code, 200)
        self.assertTrue(res2.json()["silent"])
        self.assertEqual(get_setting("msg_silent_all_system"), "1")

        # Invalid section
        res3 = self.auth_client.put("/api/bot-messages/silence-section/invalid", json={"silent": True})
        self.assertEqual(res3.status_code, 400)

    def test_api_put_command_update_enforces_dash(self):
        payload = {"enabled": False, "triggers": ["اطرد", "طرد"]}
        res = self.auth_client.put("/api/bot-messages/commands/kick_member", json=payload)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertFalse(data["item"]["enabled"])
        # Should enforce leading '-'
        self.assertEqual(data["item"]["triggers"], ["-اطرد", "-طرد"])

    def test_api_put_command_empty_triggers_returns_400(self):
        payload = {"triggers": ["   "]}
        res = self.auth_client.put("/api/bot-messages/commands/kick_member", json=payload)
        self.assertEqual(res.status_code, 400)

    def test_api_reset_item(self):
        # Customize a message
        self.auth_client.put("/api/bot-messages/messages/err_bot_not_admin", json={"text": "Custom", "is_silent": True})
        self.assertEqual(get_setting("msg_text_err_bot_not_admin"), "Custom")

        # Reset message
        res = self.auth_client.post("/api/bot-messages/reset/err_bot_not_admin")
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(get_setting("msg_text_err_bot_not_admin"))
        self.assertFalse(is_message_silent("err_bot_not_admin"))

    def test_api_reset_nonexistent_returns_404(self):
        res = self.auth_client.post("/api/bot-messages/reset/totally_bogus_key_123")
        self.assertEqual(res.status_code, 404)


class TestRuntimeSilenceIntegration(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

    def tearDown(self):
        self.loop.close()
        super().tearDown()

    def test_kick_silence_executes_action_without_reply(self):
        from app.features.moderation import kick

        # Silence kick confirmation
        set_setting("msg_silent_sys_kick_confirmation", "1")

        mock_payload = {
            "id": "false_group1@g.us_MSG1",
            "chatId": "group1@g.us",
            "body": "-اطرد @966500000205",
            "mentionedIds": ["966500000205@c.us"],
            "_data": {"mentionedJidList": ["966500000205@c.us"]},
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
            # WAHA participant removal MUST be executed
            mock_remove.assert_called_once()
            self.assertEqual(mock_remove.call_args[1]["target_jids"], ["966500000205@c.us"])
            # But WhatsApp confirmation message MUST be suppressed
            mock_send.assert_not_called()

    def test_delete_not_admin_silence_does_not_reply(self):
        from app.features.moderation import delete

        # Silence bot not admin error
        set_setting("msg_silent_err_bot_not_admin", "1")

        mock_payload = {
            "id": "false_group1@g.us_MSG2",
            "chatId": "group1@g.us",
            "body": "-احذفها",
            "hasQuotedMsg": True,
            "quotedMsg": {"id": "TARGET_MSG", "author": "other@c.us", "fromMe": False},
            "_data": {"quotedMsg": {"id": "TARGET_MSG", "author": "other@c.us", "fromMe": False}},
        }

        with patch.object(waha, "get_group_admin_status", new_callable=AsyncMock) as mock_admin_status, \
             patch.object(waha, "send_text", new_callable=AsyncMock) as mock_send, \
             patch("app.features.moderation.delete.is_message_of_bot", new_callable=AsyncMock) as mock_is_bot_msg:

            mock_is_bot_msg.return_value = False
            mock_admin_status.return_value = {
                "is_bot_group_admin": False,
                "is_user_group_admin": True,
            }

            handled = self.loop.run_until_complete(
                delete.answer(make_message(mock_payload))
            )

            self.assertTrue(handled)
            # Error message sending suppressed
            mock_send.assert_not_called()

    def test_frontend_dashboard_cozy_theme_and_messages_tab(self):
        import re
        from fastapi.testclient import TestClient
        from app.main import app

        client = TestClient(app)
        res_html = client.get("/")
        self.assertEqual(res_html.status_code, 200)
        html = res_html.text
        res_css = client.get("/static/styles.css")
        self.assertEqual(res_css.status_code, 200)

        # Monochrome Brown & Cream Theme + Dark Mode checks
        self.assertIn("/static/styles.css", html)
        self.assertIn("DM Serif Display", res_css.text)
        self.assertIn("#FAF5EC", res_css.text)
        self.assertIn("#6F4E37", res_css.text)
        self.assertIn("#C49A6C", res_css.text)
        self.assertIn("toggleTheme()", html)
        self.assertIn("waha_theme", html)

        # Ensure zero green/red/yellow hex codes remain in HTML
        self.assertNotIn("#0E7C66", html)
        self.assertNotIn("#D9FDD3", html)
        self.assertNotIn("#FEE2E2", html)

        # Ensure zero emojis exist anywhere in the website HTML
        emoji_re = re.compile(r"[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF\u2600-\u27BF]+")
        self.assertEqual(emoji_re.findall(html), [])

        # Responsive Navigation & Unified Messages Tab checks
        self.assertIn("currentTab === 'messages'", html)
        self.assertIn("['commands', 'errors', 'system']", html)
        self.assertIn("messagesSubTab === 'commands'", html)
        self.assertIn("messagesSubTab === 'errors'", html)
        self.assertIn("messagesSubTab === 'system'", html)
        self.assertIn("toggleSectionSilence('error')", html)
        self.assertIn("toggleSectionSilence('system')", html)
        self.assertIn("toggleMessageSilence(", html)
        self.assertIn("toggleBuiltinCommand(", html)
        self.assertIn("phone-menu", html)

        # Verify styles.css is served properly with Light & Dark Mode variables
        res_css = client.get("/static/styles.css")
        self.assertEqual(res_css.status_code, 200)
        self.assertIn("--canvas: #FAF5EC", res_css.text)
        self.assertIn("--accent: #6F4E37", res_css.text)
        self.assertIn("--canvas: #181310", res_css.text)
        self.assertIn("--accent: #C49A6C", res_css.text)
        self.assertNotIn("#0E7C66", res_css.text)


if __name__ == "__main__":
    unittest.main()
