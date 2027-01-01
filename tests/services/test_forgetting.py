"""The bot reads, answers and forgets: texts after two hours, and WhatsApp Web keeps no copies of files."""

import time
from unittest.mock import patch

from app.features.transcription import shared_cache
from scripts.patch_waha_sound_stickers import patch_cache_size, patch_stored_copies

WAHA = """class WebjsSession {
    async start() {
        await killOldOnes();
        this.status = enums_dto_1.WAHASessionStatus.STARTING;
        await this.init().catch(() => undefined);
    }
    async stop() {
        this.shouldRestart = false;
        await this.end();
    }
}
"""


def test_old_texts_are_deleted_without_a_new_request():
    with patch.object(shared_cache.time, "time", return_value=time.time() - shared_cache.TTL_SECONDS - 5):
        shared_cache.put("summary", "false_1@c.us_OLD", "old")
    shared_cache.put("summary", "false_1@c.us_NEW", "new")
    shared_cache.forget_old()
    with shared_cache.db_session() as conn:
        kept = [row["key"] for row in conn.execute("SELECT key FROM ai_cache WHERE kind = 'summary'")]
    assert "1@c.us_NEW" in kept and "1@c.us_OLD" not in kept


def test_waha_deletes_its_copies_before_every_start():
    changed, was_changed = patch_stored_copies(WAHA)
    assert was_changed and patch_stored_copies(changed) == (changed, False)
    assert "pupPage" not in changed  # WAHA hides most functions of this page, pupBrowser.pages() gives the real one
    start = changed[changed.index("    async start() {"):]
    assert start.index("deleteStoredCopiesBeforeStart()") < start.index("this.init()")
    assert "clearInterval(this.storedCopiesTimer);" in start[start.index("async stop()"):]
    assert "IndexedDB" not in changed and "Local Storage" not in changed  # the login
    assert patch_cache_size("'--disk-cache-size=1073741824',") == ("'--disk-cache-size=52428800',", True)
