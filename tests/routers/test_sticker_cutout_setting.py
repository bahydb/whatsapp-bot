import unittest
from fastapi.testclient import TestClient

from app.main import app
from app.core.auth import require_auth
from app.database import db_session, get_setting, set_setting


STICKER_FLAG_DB_KEYS = (
    "sticker_cutout_flag",
    "sticker_sound_flag",
    "sticker_rights_flag",
)


def _delete_setting_keys(keys):
    with db_session() as conn:
        for key in keys:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))


class TestStickerCutoutSetting(unittest.TestCase):
    def setUp(self):
        self.orig_values = {k: get_setting(k, None) for k in STICKER_FLAG_DB_KEYS}
        _delete_setting_keys(STICKER_FLAG_DB_KEYS)
        app.dependency_overrides[require_auth] = lambda: "test_admin"
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        for key, val in self.orig_values.items():
            if val is None:
                _delete_setting_keys((key,))
            else:
                set_setting(key, val)

    def test_default_is_sheen(self):
        res = self.client.get("/api/settings")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["sticker_cutout_flag"], "ش")

    def test_save_custom_value_round_trip(self):
        save_res = self.client.post("/api/settings", json={"sticker_cutout_flag": "خلفية"})
        self.assertEqual(save_res.status_code, 200)
        self.assertEqual(save_res.json()["sticker_cutout_flag"], "خلفية")
        self.assertEqual(get_setting("sticker_cutout_flag"), "خلفية")

        get_res = self.client.get("/api/settings")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["sticker_cutout_flag"], "خلفية")

    def test_save_only_spaces_falls_back_to_default(self):
        self.client.post("/api/settings", json={"sticker_cutout_flag": "خلفية"})
        save_res = self.client.post("/api/settings", json={"sticker_cutout_flag": "   "})
        self.assertEqual(save_res.status_code, 200)
        self.assertEqual(save_res.json()["sticker_cutout_flag"], "ش")
        self.assertEqual(get_setting("sticker_cutout_flag"), "ش")

    def test_saving_cutout_flag_leaves_other_sticker_flags_unchanged(self):
        set_setting("sticker_sound_flag", "صوت")
        set_setting("sticker_rights_flag", "حق")

        save_res = self.client.post("/api/settings", json={"sticker_cutout_flag": "خلفية"})
        self.assertEqual(save_res.status_code, 200)
        data = save_res.json()
        self.assertEqual(data["sticker_cutout_flag"], "خلفية")
        self.assertEqual(data["sticker_sound_flag"], "صوت")
        self.assertEqual(data["sticker_rights_flag"], "حق")
        self.assertEqual(get_setting("sticker_sound_flag"), "صوت")
        self.assertEqual(get_setting("sticker_rights_flag"), "حق")

    def test_the_letter_can_be_changed_on_the_dashboard(self):
        self.assertIn('x-model="settings.sticker_cutout_flag"', self.client.get("/").text)


if __name__ == "__main__":
    unittest.main()
