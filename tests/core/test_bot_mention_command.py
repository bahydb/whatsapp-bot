import sys
import unittest

from app.features.custom_commands.triggers import parse_triggers
from app.features.custom_commands.matching import find_matching_command

class TestBotMentionCommand(unittest.TestCase):
    def setUp(self):
        # Configure stdout encoding for Windows console if needed
        if sys.platform == "win32":
            try:
                sys.stdout.reconfigure(encoding="utf-8")
            except Exception:
                pass

    def test_parse_bot_mention_trigger(self):
        cases = [
            ("(bot mention) is that real?", True, "is that real?"),
            ("[bot mention] is that real?", True, "is that real?"),
            ("{bot mention} is that real?", True, "is that real?"),
            ("(منشن البوت) هل هذا حقيقي؟", True, "هل هذا حقيقي؟"),
            ("[منشن البوت] هل هذا حقيقي؟", True, "هل هذا حقيقي؟"),
            ("منشن البوت هل هذا حقيقي؟", True, "هل هذا حقيقي؟"),
            ("@bot is that real?", True, "is that real?"),
            ("@البوت هل هذا حقيقي؟", True, "هل هذا حقيقي؟"),
            ("(bot mention)", True, ""),
            ("@bot", True, ""),
            ("regular command", False, "regular command"),
            ("هل هذا حقيقي؟", False, "هل هذا حقيقي؟"),
        ]
        for trig, expected_req, expected_clean in cases:
            req, clean = parse_triggers(trig)[0]
            self.assertEqual(req, expected_req, f"Failed requirement check for: {trig}")
            self.assertEqual(clean, expected_clean, f"Failed clean text check for: {trig}")

    def test_parse_command_triggers(self):
        trigs_str = "(bot mention) is that real?, @bot is this real, عادي"
        parsed = parse_triggers(trigs_str)
        self.assertTrue(parsed[0][0])
        self.assertEqual(parsed[0][1], "is that real?")
        self.assertTrue(parsed[1][0])
        self.assertEqual(parsed[1][1], "is this real")
        self.assertFalse(parsed[2][0])
        self.assertEqual(parsed[2][1], "عادي")

    def test_find_matching_command_with_bot_mention(self):
        commands = [
            {
                "id": 1,
                "triggers": "(bot mention) is that real?",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Yes, 100% real!",
                "is_active": 1,
                "require_bot_mention": 1
            },
            {
                "id": 2,
                "triggers": "هل هذا حقيقي؟",
                "match_type": "bot_mention",
                "response_type": "text",
                "response_text": "نعم حقيقي تماماً",
                "is_active": 1,
                "require_bot_mention": 1
            },
            {
                "id": 3,
                "triggers": "(bot mention)",
                "match_type": "bot_mention",
                "response_type": "text",
                "response_text": "Hello, how can I help you?",
                "is_active": 1,
                "require_bot_mention": 1
            },
            {
                "id": 4,
                "triggers": "ping",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "pong",
                "is_active": 1,
                "require_bot_mention": 0
            }
        ]

        # 1. Bot mentioned with phone tag in WhatsApp format
        msg1 = "@966500000101 is that real?"
        match = find_matching_command(msg1, commands, is_bot_addressed=True)
        self.assertIsNotNone(match)
        self.assertEqual(match["id"], 1)

        # 2. Bot mentioned with @bot text
        msg2 = "@bot is that real?"
        match = find_matching_command(msg2, commands, is_bot_addressed=True)
        self.assertIsNotNone(match)
        self.assertEqual(match["id"], 1)

        # 3. Arabic command with bot mention
        msg3 = "@966500000101 هل هذا حقيقي؟"
        match = find_matching_command(msg3, commands, is_bot_addressed=True)
        self.assertIsNotNone(match)
        self.assertEqual(match["id"], 2)

        # 4. Pure mention of the bot (no extra text)
        msg4 = "@966500000101"
        match = find_matching_command(msg4, commands, is_bot_addressed=True)
        self.assertIsNotNone(match)
        self.assertEqual(match["id"], 3)

        # 5. Standard command (ping) when bot is mentioned still works
        msg5 = "@966500000101 ping"
        match = find_matching_command(msg5, commands, is_bot_addressed=True)
        self.assertIsNotNone(match)
        self.assertEqual(match["id"], 4)

        # 6. Exact match restriction on bot mention command
        # ID 1 has match_type="exact", so extra trailing text should NOT match ID 1
        msg6 = "@966500000101 is that real? extra text"
        match = find_matching_command(msg6, commands, is_bot_addressed=True)
        self.assertNotEqual(getattr(match, "get", lambda k: None)("id"), 1)

        # 7. Contains match on bot mention command
        # ID 2 has match_type="bot_mention", so surrounding text should match
        msg7 = "يا @966500000101 هل هذا حقيقي؟ ارجوك"
        match = find_matching_command(msg7, commands, is_bot_addressed=True)
        self.assertIsNotNone(match)
        self.assertEqual(match["id"], 2)

    def test_find_matching_command_without_bot_mention(self):
        commands = [
            {
                "id": 1,
                "triggers": "(bot mention) is that real?",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Yes, 100% real!",
                "is_active": 1,
                "require_bot_mention": 1
            },
            {
                "id": 2,
                "triggers": "هل هذا حقيقي؟",
                "match_type": "bot_mention",
                "response_type": "text",
                "response_text": "نعم حقيقي تماماً",
                "is_active": 1,
                "require_bot_mention": 1
            },
            {
                "id": 3,
                "triggers": "ping",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "pong",
                "is_active": 1,
                "require_bot_mention": 0
            }
        ]

        # 1. Mention-required command when bot is NOT mentioned MUST NOT match
        msg1 = "is that real?"
        match = find_matching_command(msg1, commands, is_bot_addressed=False)
        self.assertIsNone(match, "Mention-required command matched even though bot was NOT mentioned!")

        # 2. Arabic mention-required command when bot is NOT mentioned MUST NOT match
        msg2 = "هل هذا حقيقي؟"
        match = find_matching_command(msg2, commands, is_bot_addressed=False)
        self.assertIsNone(match, "Arabic mention-required command matched even though bot was NOT mentioned!")

        # 3. Regular command (ping) matches as normal
        msg3 = "ping"
        match = find_matching_command(msg3, commands, is_bot_addressed=False)
        self.assertIsNotNone(match)
        self.assertEqual(match["id"], 3)

    def test_pick_random_response_variations(self):
        from app.features.custom_commands.answers import pick_random_response

        # User's exact input with mixed dashes (- - - and -- and em-dash)
        exact_user_input = "Yes\n- - -\nNo\n—-\nYes"
        seen = set()
        for _ in range(50):
            chosen = pick_random_response(exact_user_input)
            seen.add(chosen)
            self.assertIn(chosen, ["Yes", "No"])
            # Never return separator lines or combined text
            self.assertNotIn("-", chosen)
            self.assertNotIn("—", chosen)
        self.assertEqual(seen, {"Yes", "No"}, "Should randomly pick both Yes and No over 50 runs")

        # Standard '---'
        std_input = "Choice 1\n---\nChoice 2\n---\nChoice 3"
        chosen_std = pick_random_response(std_input)
        self.assertIn(chosen_std, ["Choice 1", "Choice 2", "Choice 3"])

        # Bullet point with dashes '• - -'
        bullet_input = "Option A\n• - -\nOption B"
        chosen_bullet = pick_random_response(bullet_input)
        self.assertIn(chosen_bullet, ["Option A", "Option B"])

        # Normal single line text unchanged
        single_input = "Just normal reply"
        self.assertEqual(pick_random_response(single_input), "Just normal reply")

    def test_a_dash_after_the_mention_still_finds_the_command(self):
        commands = [
            {"id": 1, "triggers": "ping", "match_type": "exact"},
            {"id": 2, "triggers": "(bot mention)", "match_type": "bot_mention"},
        ]
        for text, expected in (("@bot -ping", 1), ("@bot ping", 1), ("-ping", 1), ("@bot", 2), ("@bot something else", 2)):
            self.assertEqual(find_matching_command(text, commands, is_bot_addressed=True)["id"], expected, text)


if __name__ == "__main__":
    unittest.main()
