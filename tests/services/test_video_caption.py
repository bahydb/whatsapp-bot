"""The caption the owner can set for downloaded videos."""

import unittest
from app.database import set_setting
from app.features.downloads.handler import _own_caption

LINK = "https://www.tiktok.com/@user/video/1"


class TestOwnCaption(unittest.TestCase):
    def test_videos_have_no_caption_by_default(self):
        self.assertEqual(_own_caption(LINK), "")

    def test_the_caption_from_either_page_of_the_dashboard_is_used(self):
        set_setting("video_download_caption", "from the downloads page")
        self.assertEqual(_own_caption(LINK), "from the downloads page")
        set_setting("msg_text_sys_video_caption", "Source: {url}")
        self.assertEqual(_own_caption(LINK), f"Source: {LINK}")

    def test_a_silenced_caption_is_left_out(self):
        set_setting("msg_text_sys_video_caption", "hello")
        set_setting("msg_silent_sys_video_caption", "1")
        self.assertEqual(_own_caption(LINK), "")
