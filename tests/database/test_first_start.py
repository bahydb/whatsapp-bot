"""The very first start: several workers create the same empty database at the same moment."""

import os
import subprocess
import sys
import tempfile
import time
import unittest

from app.database import db_session, get_active_commands, get_setting, set_setting

WORKER = """
import sys, time
from app.database import get_setting, init_db
while time.time() < float(sys.argv[1]): pass
init_db()
print(get_setting("admin_password_hash"))
"""


class TestFirstStart(unittest.TestCase):
    def test_workers_starting_together_do_not_crash(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, "BOT_DATA_DIR": folder, "BOT_DB_PATH": os.path.join(folder, "bot.db")}
            start = [sys.executable, "-c", WORKER, str(time.time() + 1.5)]
            workers = [
                subprocess.Popen(start, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for _ in range(6)
            ]
            results = [worker.communicate() for worker in workers]
        for worker, (_, errors) in zip(workers, results):
            self.assertEqual(worker.returncode, 0, errors)
        passwords = {output.strip().splitlines()[-1] for output, _ in results}
        self.assertEqual(len(passwords), 1, "every worker must use the same admin password")


class TestNewDatabase(unittest.TestCase):
    def test_it_has_no_commands_and_no_files(self):
        self.assertEqual(get_active_commands(), [])
        with db_session() as conn:
            for table in ("commands", "media_files", "blacklist", "group_mention_lists"):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)


class TestSettingsInMemory(unittest.TestCase):
    def test_changes_are_seen_at_once(self):
        for value in ("1", "2", "3"):
            set_setting("cooldown_seconds", value)
            self.assertEqual(get_setting("cooldown_seconds"), value)

    def test_changes_of_another_worker_are_seen(self):
        self.assertEqual(get_setting("bot_enabled"), "1")
        other_worker = "from app.database import set_setting; set_setting('bot_enabled', '0')"
        subprocess.run([sys.executable, "-c", other_worker], check=True, env={**os.environ})
        self.assertEqual(get_setting("bot_enabled"), "0")


if __name__ == "__main__":
    unittest.main()
