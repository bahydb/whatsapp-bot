import sys
from pathlib import Path

# Ensure root directory is in sys.path so test runs cleanly via both
# 'pytest tests/test_command_allowed_numbers.py' and 'python -m pytest ...'
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import unittest
from fastapi.testclient import TestClient

from app.database import init_db, db_session, get_active_commands
from app.core.phones import (
    get_command_allowed_numbers_list,
    is_sender_in_allowed_numbers,
)
from app.features.custom_commands.matching import find_matching_command
from app.core.auth import require_auth
from app.main import app


class TestAllowedNumbersDB(unittest.TestCase):
    """Tests for database schema, auto-migration, and helpers (Requirement R1)."""

    def test_schema_includes_allowed_numbers(self):
        with db_session() as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(commands)")
            cols = {row["name"]: row for row in cursor.fetchall()}
            self.assertIn("allowed_numbers", cols)
            # Default value should be empty string or equivalent
            dflt = cols["allowed_numbers"]["dflt_value"]
            self.assertIn(dflt, ("''", "''", None, ""))

    def test_auto_migration_adds_allowed_numbers(self):
        """Simulate an old database without allowed_numbers column and verify init_db adds it."""
        # Create an in-memory/temp table without allowed_numbers
        with db_session() as conn:
            cursor = conn.cursor()
            cursor.execute("DROP TABLE IF EXISTS commands")
            cursor.execute("""
            CREATE TABLE commands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                triggers TEXT NOT NULL,
                match_type TEXT NOT NULL,
                response_type TEXT NOT NULL,
                response_text TEXT,
                media_id INTEGER,
                is_active INTEGER DEFAULT 1,
                reply_to_message INTEGER DEFAULT 1,
                admin_only INTEGER DEFAULT 0,
                target_quoted INTEGER DEFAULT 0
            )
            """)
            cursor.execute("""
            INSERT INTO commands (triggers, match_type, response_type, response_text)
            VALUES ('old_cmd', 'exact', 'text', 'old response')
            """)

        # Re-run init_db() to trigger auto-migration
        init_db()

        with db_session() as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(commands)")
            cols = [row["name"] for row in cursor.fetchall()]
            self.assertIn("allowed_numbers", cols)

            cursor.execute("SELECT triggers, allowed_numbers FROM commands WHERE triggers = 'old_cmd'")
            row = cursor.fetchone()
            self.assertEqual(row["triggers"], "old_cmd")
            self.assertEqual(row["allowed_numbers"] or "", "")

    def test_get_active_commands_returns_allowed_numbers(self):
        with db_session() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO commands (triggers, match_type, response_type, response_text, is_active, allowed_numbers)
            VALUES ('hello', 'exact', 'text', 'world', 1, '966500000207, 966500000210')
            """)
        

        active = get_active_commands()
        matched = [c for c in active if c["triggers"] == "hello"]
        self.assertEqual(len(matched), 1)
        self.assertIn("allowed_numbers", matched[0])
        self.assertEqual(matched[0]["allowed_numbers"], "966500000207, 966500000210")

    def test_get_command_allowed_numbers_list_parsing(self):
        # Empty and None
        self.assertEqual(get_command_allowed_numbers_list(""), [])
        self.assertEqual(get_command_allowed_numbers_list(None), [])
        self.assertEqual(get_command_allowed_numbers_list("   \n\r  "), [])

        # Delimiters: commas, Arabic commas, semicolons, newlines
        raw = "0500000104, 966500000230\n0500000207; 0500000104، 966500000000"
        expected = ["966500000104", "966500000230", "966500000207", "966500000000"]
        self.assertEqual(get_command_allowed_numbers_list(raw), expected)

        # Phone formats: Local Saudi, + prefix, spaces, dashes
        formatted = "+966 50 000 0104, 050-000-0207, 500000104"
        self.assertEqual(get_command_allowed_numbers_list(formatted), ["966500000104", "966500000207"])

        # JID formats: @c.us, :device
        jids = "966500000104@c.us, 966500000207:1@s.whatsapp.net"
        self.assertEqual(get_command_allowed_numbers_list(jids), ["966500000104", "966500000207"])

        # Deduplication preserving first order
        dups = "966500000207, 0500000207, 966500000210, 966500000207"
        self.assertEqual(get_command_allowed_numbers_list(dups), ["966500000207", "966500000210"])

    def test_is_sender_in_allowed_numbers_validation(self):
        allowed = "0500000104, 966500000207"

        # Matching international against local in list
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000104"))
        # Matching local against local in list
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "0500000104"))
        # Matching JID format
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000104@c.us"))
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000207:1@s.whatsapp.net"))

        # Multiple candidates where second matches
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000234", "0500000207"))

        # Unauthorized sender
        self.assertFalse(is_sender_in_allowed_numbers(allowed, "966500000000"))
        self.assertFalse(is_sender_in_allowed_numbers(allowed, "0500000000"))

        # Empty allowed list or empty candidates
        self.assertFalse(is_sender_in_allowed_numbers("", "966500000104"))
        self.assertFalse(is_sender_in_allowed_numbers(None, "966500000104"))
        self.assertFalse(is_sender_in_allowed_numbers(allowed))
        self.assertFalse(is_sender_in_allowed_numbers(allowed, None, ""))

    def test_no_example_abc_in_database(self):
        """Verifies database constraint: example command 'abc' is NOT present."""
        with db_session() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM commands WHERE triggers LIKE '%abc%'")
            count = cursor.fetchone()[0]
            self.assertEqual(count, 0, "Example command 'abc' must not be in the database!")


class TestAllowedNumbersAPI(unittest.TestCase):
    """Tests for Commands API serialization, creation, updating (Requirement R2)."""

    def setUp(self):
        super().setUp()
        app.dependency_overrides[require_auth] = lambda: "testadmin"
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.pop(require_auth, None)
        super().tearDown()

    def test_create_and_list_command_with_allowed_numbers(self):
        # 1. Create command with allowed_numbers
        payload = {
            "triggers": "vip_ping",
            "match_type": "exact",
            "response_type": "text",
            "response_text": "VIP Pong",
            "allowed_numbers": "966500000207, 966500000210"
        }
        res = self.client.post("/api/commands", json=payload)
        self.assertEqual(res.status_code, 200, res.text)
        cmd_id = res.json()["id"]

        # 2. Get single command
        get_res = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res.status_code, 200)
        cmd_data = get_res.json()
        self.assertEqual(cmd_data["allowed_numbers"], "966500000207, 966500000210")

        # 3. List commands includes allowed_numbers
        list_res = self.client.get("/api/commands")
        self.assertEqual(list_res.status_code, 200)
        items = [i for i in list_res.json() if i["id"] == cmd_id]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["allowed_numbers"], "966500000207, 966500000210")

    def test_create_command_default_allowed_numbers(self):
        payload = {
            "triggers": "public_cmd",
            "match_type": "exact",
            "response_type": "text",
            "response_text": "Public",
        }
        res = self.client.post("/api/commands", json=payload)
        self.assertEqual(res.status_code, 200)
        cmd_id = res.json()["id"]

        get_res = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["allowed_numbers"], "")

    def test_update_command_allowed_numbers(self):
        # Create
        res = self.client.post("/api/commands", json={
            "triggers": "updatable_cmd",
            "match_type": "exact",
            "response_type": "text",
            "response_text": "Test",
            "allowed_numbers": "966500000207"
        })
        cmd_id = res.json()["id"]

        # Update allowed_numbers
        put_res = self.client.put(f"/api/commands/{cmd_id}", json={
            "allowed_numbers": "966500000224, 966500000220"
        })
        self.assertEqual(put_res.status_code, 200)

        get_res = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res.json()["allowed_numbers"], "966500000224, 966500000220")

        # Update other fields without touching allowed_numbers (allowed_numbers=None in payload)
        put_res2 = self.client.put(f"/api/commands/{cmd_id}", json={
            "response_text": "New Text"
        })
        self.assertEqual(put_res2.status_code, 200)

        get_res2 = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res2.json()["response_text"], "New Text")
        # Existing allowed_numbers must be preserved
        self.assertEqual(get_res2.json()["allowed_numbers"], "966500000224, 966500000220")


class TestAllowedNumbersMatcher(unittest.TestCase):
    """Tests for matcher authorization, primary admin strictness, and anti-shadowing (Requirement R3)."""

    def test_matcher_authorized_and_unauthorized_senders(self):
        commands = [
            {
                "id": 1,
                "triggers": "vip",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "VIP Content",
                "is_active": 1,
                "allowed_numbers": "966500000207, 966500000210"
            }
        ]

        # Authorized sender 1 (international)
        m1 = find_matching_command("vip", commands, sender_ids=["966500000207"])
        self.assertIsNotNone(m1)
        self.assertEqual(m1["id"], 1)

        # Authorized sender 2 (local Saudi format 0500000210)
        m2 = find_matching_command("vip", commands, sender_ids=["0500000210"])
        self.assertIsNotNone(m2)
        self.assertEqual(m2["id"], 1)

        # Authorized sender via candidate list (e.g. JID in sender_candidates)
        m3 = find_matching_command(
            "vip", commands,
            sender_ids=["", *["unknown@lid", "966500000207@c.us"]]
        )
        self.assertIsNotNone(m3)
        self.assertEqual(m3["id"], 1)

        # Unauthorized sender
        m_unauth = find_matching_command("vip", commands, sender_ids=["966500000226"])
        self.assertIsNone(m_unauth)

        # Unauthorized sender without sender info
        m_nosender = find_matching_command("vip", commands)
        self.assertIsNone(m_nosender)

    def test_primary_admin_strict_restriction(self):
        """
        Requirement R3: 'strictly only phone numbers listed in allowed_numbers can trigger
        that command (no unauthorized phone numbers, not even the primary admin unless their
        number is also in allowed_numbers).'
        """
        commands = [
            {
                "id": 10,
                "triggers": "ceo_only",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "CEO Confidential",
                "is_active": 1,
                "allowed_numbers": "966500000226"
            }
        ]

        admin_phone = "966500000104"

        # Admin is NOT in allowed_numbers -> MUST BE BLOCKED
        m_blocked = find_matching_command(
            "ceo_only", commands,
            is_admin=True,
            sender_ids=[admin_phone, *[admin_phone, f"{admin_phone}@c.us"]]
        )
        self.assertIsNone(m_blocked, "Primary admin must NOT trigger allowed_numbers command unless listed!")

        # Now include admin's number in allowed_numbers -> MUST BE ALLOWED
        commands[0]["allowed_numbers"] = "966500000226, 966500000104"
        m_allowed = find_matching_command(
            "ceo_only", commands,
            is_admin=True,
            sender_ids=[admin_phone, *[admin_phone, f"{admin_phone}@c.us"]]
        )
        self.assertIsNotNone(m_allowed)
        self.assertEqual(m_allowed["id"], 10)

    def test_anti_shadowing_between_restricted_users_and_public(self):
        """
        Requirement R3: 'Ensure a command restricted to User A does NOT shadow another
        command with the same trigger for User B or general public.'
        """
        commands = [
            {
                "id": 101,
                "triggers": "report",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "User A Report",
                "is_active": 1,
                "allowed_numbers": "966500000001"
            },
            {
                "id": 102,
                "triggers": "report",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "User B Report",
                "is_active": 1,
                "allowed_numbers": "966500000002"
            },
            {
                "id": 103,
                "triggers": "report",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Public General Report",
                "is_active": 1,
                "allowed_numbers": ""
            }
        ]

        # User A triggers -> should match Command 101
        res_a = find_matching_command("report", commands, sender_ids=["966500000001"])
        self.assertIsNotNone(res_a)
        self.assertEqual(res_a["id"], 101)
        self.assertEqual(res_a["response_text"], "User A Report")

        # User B triggers -> Command 101 is filtered out; should match Command 102 (no shadowing!)
        res_b = find_matching_command("report", commands, sender_ids=["966500000002"])
        self.assertIsNotNone(res_b)
        self.assertEqual(res_b["id"], 102)
        self.assertEqual(res_b["response_text"], "User B Report")

        # User C (general public) triggers -> Commands 101 and 102 filtered out; matches Command 103
        res_c = find_matching_command("report", commands, sender_ids=["966500000003"])
        self.assertIsNotNone(res_c)
        self.assertEqual(res_c["id"], 103)
        self.assertEqual(res_c["response_text"], "Public General Report")

        # If Public command is removed, User C receives None (no unauthorized response)
        restricted_only = [commands[0], commands[1]]
        res_c_none = find_matching_command("report", restricted_only, sender_ids=["966500000003"])
        self.assertIsNone(res_c_none)

    def test_anti_shadowing_admin_only_and_public(self):
        commands = [
            {
                "id": 201,
                "triggers": "settings",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Admin Control Panel",
                "is_active": 1,
                "admin_only": 1,
                "allowed_numbers": ""
            },
            {
                "id": 202,
                "triggers": "settings",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Public Info",
                "is_active": 1,
                "admin_only": 0,
                "allowed_numbers": ""
            }
        ]

        # Admin triggers -> matches 201
        m_admin = find_matching_command("settings", commands, sender_ids=["966500000104"], is_admin=True)
        self.assertIsNotNone(m_admin)
        self.assertEqual(m_admin["id"], 201)

        # Non-admin triggers -> Command 201 filtered out; matches 202
        m_user = find_matching_command("settings", commands, sender_ids=["966500000000"], is_admin=False)
        self.assertIsNotNone(m_user)
        self.assertEqual(m_user["id"], 202)

    def test_bot_mention_command_with_allowed_numbers(self):
        commands = [
            {
                "id": 301,
                "triggers": "secretbot",
                "match_type": "bot_mention",
                "response_type": "text",
                "response_text": "Secret Bot Response",
                "is_active": 1,
                "require_bot_mention": 1,
                "allowed_numbers": "966500000207"
            }
        ]

        # Authorized sender + bot mentioned -> matches
        m_ok = find_matching_command(
            "@bot secretbot", commands,
            is_bot_addressed=True,
            sender_ids=["966500000207"]
        )
        self.assertIsNotNone(m_ok)
        self.assertEqual(m_ok["id"], 301)

        # Unauthorized sender + bot mentioned -> None
        m_unauth = find_matching_command(
            "@bot secretbot", commands,
            is_bot_addressed=True,
            sender_ids=["966500000226"]
        )
        self.assertIsNone(m_unauth)


if __name__ == "__main__":
    unittest.main()
