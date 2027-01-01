import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import random
import unittest
from fastapi.testclient import TestClient

from app.core.phones import (
    get_command_allowed_numbers_list,
    is_sender_in_allowed_numbers,
)
from app.features.custom_commands.matching import find_matching_command
from app.core.auth import require_auth
from app.main import app


class TestAdversarialAntiShadowing(unittest.TestCase):
    """
    Stress test multi-command shadowing scenarios:
    Multiple commands with exact same triggers, overlapping triggers (startswith vs exact vs contains vs bot_mention),
    varying permissions (User A allowed, User B allowed, public, admin_only).
    Verify zero shadowing and zero unintended executions.
    """

    def test_same_trigger_different_permissions_matrix(self):
        """
        Verify multiple commands with identical triggers:
        - Cmd 1: User A only
        - Cmd 2: User B only
        - Cmd 3: Admin only
        - Cmd 4: Public (fallback)
        """
        commands = [
            {
                "id": 1,
                "triggers": "menu",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Menu for User A",
                "is_active": 1,
                "admin_only": 0,
                "allowed_numbers": "966500000001"
            },
            {
                "id": 2,
                "triggers": "menu",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Menu for User B",
                "is_active": 1,
                "admin_only": 0,
                "allowed_numbers": "966500000002"
            },
            {
                "id": 3,
                "triggers": "menu",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Menu for Admin",
                "is_active": 1,
                "admin_only": 1,
                "allowed_numbers": ""
            },
            {
                "id": 4,
                "triggers": "menu",
                "match_type": "exact",
                "response_type": "text",
                "response_text": "Public Menu",
                "is_active": 1,
                "admin_only": 0,
                "allowed_numbers": ""
            }
        ]

        # 1. User A should match Cmd 1
        m_a = find_matching_command("menu", commands, sender_ids=["966500000001"], is_admin=False)
        self.assertIsNotNone(m_a)
        self.assertEqual(m_a["id"], 1)
        self.assertEqual(m_a["response_text"], "Menu for User A")

        # 2. User B should match Cmd 2 (Cmd 1 MUST NOT shadow Cmd 2)
        m_b = find_matching_command("menu", commands, sender_ids=["966500000002"], is_admin=False)
        self.assertIsNotNone(m_b)
        self.assertEqual(m_b["id"], 2)
        self.assertEqual(m_b["response_text"], "Menu for User B")

        # 3. Admin (phone not in A or B) should match Admin Cmd 3 (neither A nor B shadows it)
        m_admin = find_matching_command("menu", commands, sender_ids=["966500000104"], is_admin=True)
        self.assertIsNotNone(m_admin)
        self.assertEqual(m_admin["id"], 3)
        self.assertEqual(m_admin["response_text"], "Menu for Admin")

        # 4. General Public (User C, not admin, not in A or B) should match Public Cmd 4
        m_c = find_matching_command("menu", commands, sender_ids=["966500000003"], is_admin=False)
        self.assertIsNotNone(m_c)
        self.assertEqual(m_c["id"], 4)
        self.assertEqual(m_c["response_text"], "Public Menu")

        # 5. Unauthorized sender when NO public command exists
        restricted_only = [commands[0], commands[1], commands[2]]
        m_unauth = find_matching_command("menu", restricted_only, sender_ids=["966500000003"], is_admin=False)
        self.assertIsNone(m_unauth, "Unauthorized sender must receive None when no accessible command exists")

    def test_reverse_order_commands_no_shadowing(self):
        """
        Verify that command order in list does not allow unauthorized command to shadow authorized one.
        Even if public command is listed FIRST, what if User A wants their specific command?
        Wait: if Public command is FIRST in commands list and User A calls it:
        Both Public and User A commands match. In standard execution, first match in same bucket wins.
        If User A command is listed FIRST, User A gets User A.
        More importantly: User A command listed FIRST does NOT shadow User B or Public.
        """
        # User A is first, User B is second, Public is third
        commands_a_first = [
            {"id": 1, "triggers": "ping", "match_type": "exact", "response_text": "Resp A", "is_active": 1, "allowed_numbers": "966500000001"},
            {"id": 2, "triggers": "ping", "match_type": "exact", "response_text": "Resp B", "is_active": 1, "allowed_numbers": "966500000002"},
            {"id": 3, "triggers": "ping", "match_type": "exact", "response_text": "Resp Pub", "is_active": 1, "allowed_numbers": ""}
        ]

        # For User B: Cmd 1 is filtered out; Cmd 2 matches.
        res_b = find_matching_command("ping", commands_a_first, sender_ids=["966500000002"])
        self.assertEqual(res_b["id"], 2)

        # For Public: Cmd 1 and 2 are filtered out; Cmd 3 matches.
        res_pub = find_matching_command("ping", commands_a_first, sender_ids=["966500000099"])
        self.assertEqual(res_pub["id"], 3)

    def test_overlapping_match_types_shadowing(self):
        """
        Test interaction between different match types with permissions:
        - exact match: restricted to User A
        - startswith: public
        - contains: restricted to User B
        - bot_mention: restricted to User C
        """
        commands = [
            {
                "id": 10,
                "triggers": "order",
                "match_type": "exact",
                "response_text": "Exact Order (User A)",
                "is_active": 1,
                "allowed_numbers": "966500000001"
            },
            {
                "id": 20,
                "triggers": "order",
                "match_type": "startswith",
                "response_text": "Startswith Order (Public)",
                "is_active": 1,
                "allowed_numbers": ""
            },
            {
                "id": 30,
                "triggers": "order",
                "match_type": "contains",
                "response_text": "Contains Order (User B)",
                "is_active": 1,
                "allowed_numbers": "966500000002"
            },
            {
                "id": 40,
                "triggers": "order",
                "match_type": "bot_mention",
                "response_text": "Mention Order (User C)",
                "is_active": 1,
                "require_bot_mention": 1,
                "allowed_numbers": "966500000003"
            }
        ]

        # User A sends exact "order" -> matches Cmd 10 (exact beats startswith)
        mA = find_matching_command("order", commands, sender_ids=["966500000001"])
        self.assertEqual(mA["id"], 10)

        # User B sends exact "order" -> Cmd 10 is inaccessible to B!
        # Cmd 20 is accessible (startswith matches "order"!), Cmd 30 is accessible (contains).
        # startswith has higher precedence than contains -> matches Cmd 20!
        mB = find_matching_command("order", commands, sender_ids=["966500000002"])
        self.assertEqual(mB["id"], 20)

        # User B sends "new order today" -> Cmd 10 (exact) doesn't match; Cmd 20 (startswith) doesn't match;
        # Cmd 30 (contains "order") matches for User B!
        mB_contains = find_matching_command("new order today", commands, sender_ids=["966500000002"])
        self.assertEqual(mB_contains["id"], 30)

        # User A sends "new order today" -> Cmd 30 is inaccessible to User A; Cmd 20 doesn't match; None!
        mA_contains = find_matching_command("new order today", commands, sender_ids=["966500000001"])
        self.assertIsNone(mA_contains)

        # User C mentions bot "@bot order" -> Cmd 40 matches!
        mC_mention = find_matching_command("@bot order", commands, sender_ids=["966500000003"], is_bot_addressed=True)
        self.assertEqual(mC_mention["id"], 40)

        # User A mentions bot "@bot order" -> Cmd 40 is inaccessible to User A; matches Cmd 10 or Cmd 20
        # In find_matching_command, if bot mention cmd not accessible, falls back to regular exact/startswith!
        mA_mention = find_matching_command("@bot order", commands, sender_ids=["966500000001"], is_bot_addressed=True)
        self.assertIsNotNone(mA_mention)
        self.assertEqual(mA_mention["id"], 10)

    def test_random_generated_stress_test(self):
        """
        Adversarial generator: 200 commands with overlapping and identical triggers across 50 users.
        Verify:
        - Never returns a command whose allowed_numbers excludes the sender.
        - Never returns an admin_only command if sender is not admin.
        - Never crashes on any input.
        """
        triggers_pool = ["help", "status", "info", "test", "balance", "ping", "start", "stop", "reset", "cancel"]
        match_types = ["exact", "startswith", "contains"]
        users = [f"96650000{i:04d}" for i in range(1, 51)]

        commands = []
        cmd_id = 1
        for trig in triggers_pool:
            for mtype in match_types:
                # 1 public command
                commands.append({
                    "id": cmd_id,
                    "triggers": trig,
                    "match_type": mtype,
                    "response_text": f"pub_{cmd_id}",
                    "is_active": 1,
                    "admin_only": 0,
                    "allowed_numbers": ""
                })
                cmd_id += 1

                # 1 admin-only command
                commands.append({
                    "id": cmd_id,
                    "triggers": trig,
                    "match_type": mtype,
                    "response_text": f"admin_{cmd_id}",
                    "is_active": 1,
                    "admin_only": 1,
                    "allowed_numbers": ""
                })
                cmd_id += 1

                # 3 user-restricted commands
                for _ in range(3):
                    assigned_users = random.sample(users, k=random.randint(1, 3))
                    commands.append({
                        "id": cmd_id,
                        "triggers": trig,
                        "match_type": mtype,
                        "response_text": f"user_{cmd_id}",
                        "is_active": 1,
                        "admin_only": 0,
                        "allowed_numbers": ", ".join(assigned_users)
                    })
                    cmd_id += 1

        # Execute 500 random queries
        for _ in range(500):
            query_user = random.choice(users + ["966500000234"])  # include unauthorized user
            query_is_admin = random.choice([True, False])
            base_trig = random.choice(triggers_pool)
            query_text = random.choice([
                base_trig,
                f"{base_trig} extra args",
                f"prefix {base_trig} suffix",
                f"unrelated_{random.randint(1000, 9999)}"
            ])

            match = find_matching_command(
                query_text,
                commands,
                is_bot_addressed=False,
                sender_ids=[query_user],
                is_admin=query_is_admin
            )

            if match:
                # Invariant 1: If command has admin_only, sender MUST be admin
                if match.get("admin_only", 0) == 1:
                    self.assertTrue(query_is_admin, f"Non-admin matched admin_only command {match['id']}")

                # Invariant 2: If command has allowed_numbers, query_user MUST be in it
                allowed_str = (match.get("allowed_numbers") or "").strip()
                if allowed_str:
                    in_allowed = is_sender_in_allowed_numbers(allowed_str, query_user)
                    self.assertTrue(in_allowed, f"User {query_user} matched command {match['id']} without being allowed: {allowed_str}")


class TestAdversarialAdminStrictness(unittest.TestCase):
    """
    Verify primary admin restriction:
    Ensure admin is strictly rejected when their number is absent from allowed_numbers.
    """

    def test_admin_strictly_rejected_when_not_in_allowed_numbers(self):
        cmd = {
            "id": 99,
            "triggers": "confidential",
            "match_type": "exact",
            "response_text": "Secret",
            "is_active": 1,
            "admin_only": 0,
            "allowed_numbers": "966500000207, 966500000210"
        }
        admin_phone = "966500000104"

        # Admin tries to execute with is_admin=True
        m = find_matching_command(
            "confidential", [cmd],
            is_admin=True,
            sender_ids=[admin_phone, *[admin_phone, f"{admin_phone}@c.us"]]
        )
        self.assertIsNone(m, "Primary admin must be strictly rejected when not in allowed_numbers!")

    def test_admin_rejected_even_when_admin_only_is_true(self):
        """
        If a command has BOTH admin_only=1 AND allowed_numbers="UserX",
        an admin whose number is NOT UserX must still be rejected!
        """
        cmd = {
            "id": 100,
            "triggers": "super_admin",
            "match_type": "exact",
            "response_text": "Specific Admin Only",
            "is_active": 1,
            "admin_only": 1,
            "allowed_numbers": "966500000207"
        }
        admin_phone = "966500000104"

        m = find_matching_command(
            "super_admin", [cmd],
            is_admin=True,
            sender_ids=[admin_phone, *[admin_phone]]
        )
        self.assertIsNone(m, "Admin must be rejected if admin_only=1 but their number is not in allowed_numbers")

    def test_admin_accepted_when_number_is_included(self):
        admin_phone = "966500000104"
        cmd = {
            "id": 101,
            "triggers": "admin_tool",
            "match_type": "exact",
            "response_text": "Tool Access",
            "is_active": 1,
            "admin_only": 1,
            "allowed_numbers": f"966500000207, {admin_phone}"
        }

        m = find_matching_command(
            "admin_tool", [cmd],
            is_admin=True,
            sender_ids=[admin_phone, *[admin_phone]]
        )
        self.assertIsNotNone(m)
        self.assertEqual(m["id"], 101)

    def test_no_sender_context_admin_flag_only(self):
        """
        If caller sets is_admin=True but provides no sender phone or candidates,
        and the command has allowed_numbers, it MUST be rejected.
        """
        cmd = {
            "id": 102,
            "triggers": "test",
            "match_type": "exact",
            "response_text": "Resp",
            "is_active": 1,
            "allowed_numbers": "966500000207"
        }
        m = find_matching_command("test", [cmd], is_admin=True, sender_ids=[None, *[]])
        self.assertIsNone(m)


class TestAdversarialPhoneFormatting(unittest.TestCase):
    """
    Verify phone number formatting edge cases:
    - international vs local formats
    - JID variants
    - space-separated, comma-separated, Arabic commas
    - trailing/leading whitespace
    - invalid phone characters, malicious inputs
    """

    def test_international_and_local_variants_matching(self):
        # Stored in allowed_numbers as local Saudi format
        allowed = "0500000104"

        # Candidate sender formats:
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000104"))       # International
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "+966500000104"))      # With +
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "00966500000104"))     # With 00
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "0500000104"))        # Local 05
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "500000104"))         # 9-digit
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "+966 50 000 0104"))   # Formatted with spaces
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "050-000-0104"))      # Formatted with dashes

    def test_jid_variants_matching(self):
        allowed = "966500000104"

        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000104@c.us"))
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000104@s.whatsapp.net"))
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000104:1@s.whatsapp.net"))
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "966500000104:99@c.us"))
        self.assertTrue(is_sender_in_allowed_numbers(allowed, "0500000104@c.us"))

    def test_delimiters_and_spacing_edge_cases(self):
        # Mixture of English commas, Arabic commas (،), semicolons, newlines, tabs, multiple spaces
        raw = """
        0500000207 , 966500000210 ;
        0500000212، 0500000214
        0500000215\t0500000216
        """
        parsed = get_command_allowed_numbers_list(raw)
        expected = [
            "966500000207",
            "966500000210",
            "966500000212",
            "966500000214",
            "966500000215",
            "966500000216"
        ]
        self.assertEqual(parsed, expected)

    def test_adversarial_malformed_inputs_handling(self):
        """Verify no exceptions on garbage, SQL injection, emojis, RTL markers."""
        adversarial_inputs = [
            "'; DROP TABLE commands; --",
            "<script>alert(1)</script>",
            "None",
            "null",
            "NaN",
            "undefined",
            "!@#$%^&*()_+=-~`",
            "   \r\n\t  ",
            "📱📞☎️",
            "\u202e966500000207\u202c",  # BiDi override
            ",,,,,,,,,",
            ";;;;;;;;;",
            "،،،،،،،،،",
            "a" * 10000,  # 10k characters
            "966" * 500,   # long digits
        ]

        for mal in adversarial_inputs:
            # Must not crash
            try:
                res = get_command_allowed_numbers_list(mal)
                self.assertIsInstance(res, list)
                check = is_sender_in_allowed_numbers(mal, "966500000207")
                self.assertIsInstance(check, bool)
            except Exception as e:
                self.fail(f"Crashed on input '{mal[:30]}...': {e}")


class TestAdversarialAPICRUD(unittest.TestCase):
    """
    Verify API CRUD with TestClient:
    - Create, Read, Update (partial update with None preserving value vs updating to new value vs clearing to empty string).
    - Boundary conditions: long strings, whitespace-only, special characters.
    """

    def setUp(self):
        super().setUp()
        app.dependency_overrides[require_auth] = lambda: "admin"
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.pop(require_auth, None)
        super().tearDown()

    def test_crud_allowed_numbers_lifecycle(self):
        # 1. Create with allowed_numbers
        payload = {
            "triggers": "crud_test",
            "match_type": "exact",
            "response_type": "text",
            "response_text": "Initial Text",
            "allowed_numbers": "966500000207, 966500000210"
        }
        res = self.client.post("/api/commands", json=payload)
        self.assertEqual(res.status_code, 200)
        cmd_id = res.json()["id"]

        # 2. Read and verify
        get_res = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res.status_code, 200)
        data = get_res.json()
        self.assertEqual(data["allowed_numbers"], "966500000207, 966500000210")

        # 3. Partial update with allowed_numbers = None (omitted in JSON or None)
        # Verify allowed_numbers is preserved!
        upd_res = self.client.put(f"/api/commands/{cmd_id}", json={
            "response_text": "Updated Text",
            "allowed_numbers": None
        })
        self.assertEqual(upd_res.status_code, 200)

        get_res = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res.json()["response_text"], "Updated Text")
        self.assertEqual(get_res.json()["allowed_numbers"], "966500000207, 966500000210", "Partial update with None must preserve existing allowed_numbers!")

        # 4. Partial update omitting allowed_numbers entirely
        upd_res2 = self.client.put(f"/api/commands/{cmd_id}", json={
            "triggers": "crud_test_renamed"
        })
        self.assertEqual(upd_res2.status_code, 200)

        get_res2 = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res2.json()["triggers"], "crud_test_renamed")
        self.assertEqual(get_res2.json()["allowed_numbers"], "966500000207, 966500000210")

        # 5. Update to new allowed_numbers
        upd_res3 = self.client.put(f"/api/commands/{cmd_id}", json={
            "allowed_numbers": "966500000224"
        })
        self.assertEqual(upd_res3.status_code, 200)

        get_res3 = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res3.json()["allowed_numbers"], "966500000224")

        # 6. Clear allowed_numbers to empty string
        upd_res4 = self.client.put(f"/api/commands/{cmd_id}", json={
            "allowed_numbers": ""
        })
        self.assertEqual(upd_res4.status_code, 200)

        get_res4 = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res4.json()["allowed_numbers"], "")

        # 7. Update to whitespace-only -> stripped to empty string
        upd_res5 = self.client.put(f"/api/commands/{cmd_id}", json={
            "allowed_numbers": "    \t   "
        })
        self.assertEqual(upd_res5.status_code, 200)

        get_res5 = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res5.json()["allowed_numbers"], "")

        # 8. Delete command cleanup
        del_res = self.client.delete(f"/api/commands/{cmd_id}")
        self.assertEqual(del_res.status_code, 200)

        get_del = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_del.status_code, 404)

    def test_sql_injection_safety_in_api(self):
        sql_payload = "15550001111'; DROP TABLE commands; --"
        res = self.client.post("/api/commands", json={
            "triggers": "sql_test",
            "match_type": "exact",
            "response_type": "text",
            "response_text": "safe",
            "allowed_numbers": sql_payload
        })
        self.assertEqual(res.status_code, 200)
        cmd_id = res.json()["id"]

        # Table commands still exists and record is preserved as literal
        get_res = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["allowed_numbers"], sql_payload)

        # Cleanup
        self.client.delete(f"/api/commands/{cmd_id}")

    def test_api_create_allowed_numbers_none_defaults_to_empty(self):
        res = self.client.post("/api/commands", json={
            "triggers": "default_test",
            "match_type": "exact",
            "response_type": "text",
            "response_text": "default",
            "allowed_numbers": None
        })
        self.assertEqual(res.status_code, 200)
        cmd_id = res.json()["id"]

        get_res = self.client.get(f"/api/commands/{cmd_id}")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["allowed_numbers"], "")
        self.client.delete(f"/api/commands/{cmd_id}")


class TestAdversarialEdgeCases(unittest.TestCase):
    """Additional edge cases for robustness, fail-closed behavior, and group contexts."""

    def test_group_candidates_resolution(self):
        cmd = {
            "id": 501,
            "triggers": "group_cmd",
            "match_type": "exact",
            "response_text": "Group Cmd Response",
            "is_active": 1,
            "allowed_numbers": "0500000207"
        }
        # In group context: sender_phone might be empty, but sender_candidates has author JID
        matched = find_matching_command(
            "group_cmd",
            [cmd],
            sender_ids=["", *["120363012345678901@g.us", "966500000207@c.us"]]
        )
        self.assertIsNotNone(matched)
        self.assertEqual(matched["id"], 501)

    def test_invalid_only_allowed_numbers_fails_closed(self):
        """If allowed_numbers contains only delimiters or garbage, nobody should match."""
        cmd = {
            "id": 502,
            "triggers": "fail_closed",
            "match_type": "exact",
            "response_text": "Nobody",
            "is_active": 1,
            "allowed_numbers": ",,,  ;;;  ،،،"
        }
        matched = find_matching_command(
            "fail_closed",
            [cmd],
            sender_ids=["966500000207"]
        )
        self.assertIsNone(matched, "Command with no valid allowed numbers must fail closed and return None")

    def test_inactive_command_does_not_shadow_active_command(self):
        commands = [
            {
                "id": 601,
                "triggers": "toggle_cmd",
                "match_type": "exact",
                "response_text": "Inactive Command",
                "is_active": 0,
                "allowed_numbers": "966500000207"
            },
            {
                "id": 602,
                "triggers": "toggle_cmd",
                "match_type": "exact",
                "response_text": "Active Command",
                "is_active": 1,
                "allowed_numbers": "966500000207"
            }
        ]
        matched = find_matching_command("toggle_cmd", commands, sender_ids=["966500000207"])
        self.assertIsNotNone(matched)
        self.assertEqual(matched["id"], 602)

    def test_multi_number_comma_and_space_ordering(self):
        """Test multiple numbers in list, verifying all authorized match and unauthorized blocked."""
        allowed_str = "0500000207, 966500000210, +966 50 000 0212, 0500000214@c.us"
        cmd = {
            "id": 701,
            "triggers": "team_cmd",
            "match_type": "exact",
            "response_text": "Team Only",
            "is_active": 1,
            "allowed_numbers": allowed_str
        }

        # Test each authorized number
        for cand in ["966500000207", "0500000210", "966500000212", "966500000214"]:
            m = find_matching_command("team_cmd", [cmd], sender_ids=[cand])
            self.assertIsNotNone(m, f"Failed to match authorized candidate {cand}")
            self.assertEqual(m["id"], 701)

        # Test unauthorized numbers
        for unauth in ["966500000226", "0500000000", "1234567890"]:
            m = find_matching_command("team_cmd", [cmd], sender_ids=[unauth])
            self.assertIsNone(m, f"Unauthorized candidate {unauth} should not match")


if __name__ == "__main__":
    unittest.main()

