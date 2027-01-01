import unittest
from fastapi.testclient import TestClient

from app.main import app
from app.core.auth import require_auth
from app.database import db_session, get_setting, set_setting


SUMMARY_DB_KEYS = (
    "cmd_enabled_summarize",
    "summary_admin_only",
    "summary_max_media_seconds",
    "summary_user_limit",
    "summary_user_window_minutes",
)


def _delete_setting_keys(keys):
    with db_session() as conn:
        for key in keys:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))


class TestSummarySettings(unittest.TestCase):
    def setUp(self):
        self.orig_values = {k: get_setting(k, None) for k in SUMMARY_DB_KEYS}
        _delete_setting_keys(SUMMARY_DB_KEYS)
        app.dependency_overrides[require_auth] = lambda: "test_admin"
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        for key, val in self.orig_values.items():
            if val is None:
                _delete_setting_keys((key,))
            else:
                set_setting(key, val)

    def test_summary_settings_defaults(self):
        res = self.client.get("/api/settings")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["summary_enabled"])
        self.assertFalse(data["summary_admin_only"])
        self.assertEqual(data["summary_max_media_seconds"], 1800)
        self.assertEqual(data["summary_user_limit"], 1)
        self.assertEqual(data["summary_user_window_minutes"], 10)

    def test_summary_settings_save_round_trip(self):
        payload = {
            "summary_enabled": False,
            "summary_admin_only": True,
            "summary_max_media_seconds": 900,
            "summary_user_limit": 0,
            "summary_user_window_minutes": 45,
        }
        save_res = self.client.post("/api/settings", json=payload)
        self.assertEqual(save_res.status_code, 200)
        saved = save_res.json()
        self.assertFalse(saved["summary_enabled"])
        self.assertTrue(saved["summary_admin_only"])
        self.assertEqual(saved["summary_max_media_seconds"], 900)
        self.assertEqual(saved["summary_user_limit"], 0)
        self.assertEqual(saved["summary_user_window_minutes"], 45)

        # Verify SQLite keys and stored representation
        self.assertEqual(get_setting("cmd_enabled_summarize"), "0")
        self.assertEqual(get_setting("summary_admin_only"), "1")
        self.assertEqual(get_setting("summary_max_media_seconds"), "900")
        self.assertEqual(get_setting("summary_user_limit"), "0")
        self.assertEqual(get_setting("summary_user_window_minutes"), "45")

        # Verify GET round trip (including 0 not falling back to the default)
        get_res = self.client.get("/api/settings")
        self.assertEqual(get_res.status_code, 200)
        fetched = get_res.json()
        self.assertFalse(fetched["summary_enabled"])
        self.assertTrue(fetched["summary_admin_only"])
        self.assertEqual(fetched["summary_max_media_seconds"], 900)
        self.assertEqual(fetched["summary_user_limit"], 0)
        self.assertEqual(fetched["summary_user_window_minutes"], 45)

        # Verify min/max valid boundary values and toggling booleans back
        min_res = self.client.post(
            "/api/settings",
            json={
                "summary_enabled": True,
                "summary_admin_only": False,
                "summary_max_media_seconds": 30,
                "summary_user_limit": 0,
                "summary_user_window_minutes": 1,
            },
        )
        self.assertEqual(min_res.status_code, 200)
        self.assertEqual(get_setting("cmd_enabled_summarize"), "1")
        self.assertEqual(get_setting("summary_admin_only"), "0")
        self.assertEqual(min_res.json()["summary_max_media_seconds"], 30)
        self.assertEqual(min_res.json()["summary_user_limit"], 0)
        self.assertEqual(min_res.json()["summary_user_window_minutes"], 1)

        max_res = self.client.post(
            "/api/settings",
            json={
                "summary_max_media_seconds": 3600,
                "summary_user_limit": 100,
                "summary_user_window_minutes": 1440,
            },
        )
        self.assertEqual(max_res.status_code, 200)
        self.assertEqual(max_res.json()["summary_max_media_seconds"], 3600)
        self.assertEqual(max_res.json()["summary_user_limit"], 100)
        self.assertEqual(max_res.json()["summary_user_window_minutes"], 1440)

    def test_summary_settings_out_of_range_rejections(self):
        invalid_payloads = [
            {"summary_max_media_seconds": 29},
            {"summary_max_media_seconds": 3601},
            {"summary_user_limit": -1},
            {"summary_user_limit": 101},
            {"summary_user_window_minutes": 0},
            {"summary_user_window_minutes": 1441},
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                res = self.client.post("/api/settings", json=payload)
                self.assertEqual(res.status_code, 400)

    def test_rejected_request_saves_nothing(self):
        # Establish baseline values in SQLite
        baseline = {
            "summary_enabled": True,
            "summary_admin_only": False,
            "summary_max_media_seconds": 600,
            "summary_user_limit": 3,
            "summary_user_window_minutes": 15,
        }
        init_res = self.client.post("/api/settings", json=baseline)
        self.assertEqual(init_res.status_code, 200)

        # Each bad payload changes all other valid summary fields alongside one invalid field
        bad_requests = [
            {
                "summary_enabled": False,
                "summary_admin_only": True,
                "summary_max_media_seconds": 10,  # invalid (< 30)
                "summary_user_limit": 20,
                "summary_user_window_minutes": 30,
            },
            {
                "summary_enabled": False,
                "summary_admin_only": True,
                "summary_max_media_seconds": 1200,
                "summary_user_limit": 101,  # invalid (> 100)
                "summary_user_window_minutes": 30,
            },
            {
                "summary_enabled": False,
                "summary_admin_only": True,
                "summary_max_media_seconds": 1200,
                "summary_user_limit": 20,
                "summary_user_window_minutes": 0,  # invalid (< 1)
            },
        ]

        for bad in bad_requests:
            with self.subTest(bad=bad):
                res = self.client.post("/api/settings", json=bad)
                self.assertEqual(res.status_code, 400)

                # Confirm nothing changed in SQLite or API response
                self.assertEqual(get_setting("cmd_enabled_summarize"), "1")
                self.assertEqual(get_setting("summary_admin_only"), "0")
                self.assertEqual(get_setting("summary_max_media_seconds"), "600")
                self.assertEqual(get_setting("summary_user_limit"), "3")
                self.assertEqual(get_setting("summary_user_window_minutes"), "15")

                fetched = self.client.get("/api/settings").json()
                for field, expected in baseline.items():
                    self.assertEqual(fetched[field], expected)


if __name__ == "__main__":
    unittest.main()
