"""
tests/test_instagram_downloader.py

Unit tests for Instagram downloader, automatic session handling, and keepalive.
"""

import unittest
from unittest.mock import patch

from app.features.downloads.common import read_video_link
from app.features.downloads.instagram import (
    shortcode_to_media_id,
    extract_shortcode,
)
from app.features.downloads.handler import _download


class TestInstagramDownloader(unittest.TestCase):

    def test_shortcode_extraction(self):
        self.assertEqual(extract_shortcode("https://www.instagram.com/reel/DfUzzj2uQsc/"), "DfUzzj2uQsc")
        self.assertEqual(extract_shortcode("https://www.instagram.com/p/CG7y9e8rK-P/"), "CG7y9e8rK-P")
        self.assertEqual(extract_shortcode("https://instagram.com/tv/B-xxxxxxx/"), "B-xxxxxxx")
        self.assertIsNone(extract_shortcode("https://youtube.com/shorts/12345"))

    def test_shortcode_to_media_id(self):
        # Known Instagram shortcode conversion
        self.assertEqual(shortcode_to_media_id("DfUzzj2uQsc"), 4023068210713135900)

    def test_supported_urls(self):
        self.assertEqual(read_video_link("https://www.instagram.com/reel/DfUzzj2uQsc/")[0], "instagram")
        self.assertEqual(read_video_link("https://www.instagram.com/reels/DfUzzj2uQsc/")[0], "instagram")
        self.assertEqual(read_video_link("https://www.instagram.com/p/CG7y9e8rK-P/")[0], "instagram")
        self.assertEqual(read_video_link("https://www.youtube.com/shorts/dQw4w9WgXcQ")[0], "youtube")
        self.assertEqual(read_video_link("https://x.com/user/status/123456789")[0], "x")
        self.assertEqual(read_video_link("https://youtube.com/watch?v=12345"), ("", ""))
        self.assertEqual(read_video_link("https://google.com"), ("", ""))

    def test_worker_routing(self):
        with patch("app.features.downloads.handler.download_instagram") as mock_ig:
            mock_ig.return_value = ["/tmp/fake.mp4"]
            res = _download("https://www.instagram.com/reel/DfUzzj2uQsc/", "/tmp")
            mock_ig.assert_called_once()
            self.assertEqual(res, (["/tmp/fake.mp4"], None))

        with patch("app.features.downloads.handler.download_twitter_videos_with_caption") as mock_tw:
            mock_tw.return_value = (["/tmp/twitter.mp4"], "text of the post")
            res = _download("https://x.com/user/status/123456", "/tmp")
            mock_tw.assert_called_once()
            self.assertEqual(res, (["/tmp/twitter.mp4"], "text of the post"))

        with patch("app.features.downloads.handler.download_youtube_video") as mock_yt:
            mock_yt.return_value = "/tmp/yt.mp4"
            res = _download("https://youtube.com/shorts/12345", "/tmp")
            mock_yt.assert_called_once()
            self.assertEqual(res, (["/tmp/yt.mp4"], None))


if __name__ == "__main__":
    unittest.main()
