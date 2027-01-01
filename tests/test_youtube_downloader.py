"""
tests/test_youtube_downloader.py

Unit tests for YouTube downloader validation and multi-tier fallback pipeline.
"""

import os
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.database import get_setting, set_setting
from app.core.locks import CrossProcessFileLock
from app.core.config import BGUTIL_POT_URL
from app.features.downloads.youtube import download_youtube_video
from app.features.downloads.youtube_cookies import (
    has_authenticated_youtube_cookies,
    is_valid_youtube_cookie,
    save_youtube_cookies,
    write_safely,
)
from app.features.downloads.youtube_health import record_failure
from app.features.downloads.youtube_login import refresh_youtube_cookies
from app.features.downloads.common import find_first_valid_video_url, read_video_link


AUTH_COOKIE_SAMPLE = (
    "# Netscape HTTP Cookie File\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1799999999\tLOGIN_INFO\tAFmmF2swRQIhA_real_account_token\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1799999999\tSAPISID\t1234567890/abcdef\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1799999999\t__Secure-1PSID\tg.a000real_psid\n"
)

GUEST_COOKIE_SAMPLE = (
    "# Netscape HTTP Cookie File\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1799999999\tVISITOR_INFO1_LIVE\tXQWZ4Ro0Ph4\n"
    ".youtube.com\tTRUE\t/\tTRUE\t1799999999\tYSC\tk_v1234abcd\n"
)


class TestYouTubeDownloader:
    def test_cookie_validation(self):
        # Empty or short cookies
        assert not is_valid_youtube_cookie("")
        assert not is_valid_youtube_cookie("abc")
        assert not is_valid_youtube_cookie(None)

        # Corrupted / dummy fake cookies
        fake_cookie = (
            "# Netscape HTTP Cookie File\n"
            ".youtube.com\tTRUE\t/\tTRUE\t1799999999\t__Secure-3PSID\tAIe9_fake_psid_token_1234567890\n"
        )
        assert not is_valid_youtube_cookie(fake_cookie)
        assert not has_authenticated_youtube_cookies(fake_cookie)

        # Valid visitor/session cookies (guest only)
        assert is_valid_youtube_cookie(GUEST_COOKIE_SAMPLE)
        assert not has_authenticated_youtube_cookies(GUEST_COOKIE_SAMPLE)

        # Stale .google.com-only cookies without LOGIN_INFO and <2 youtube.com auth tokens must fail auth check
        stale_google_only = (
            "# Netscape HTTP Cookie File\n"
            ".google.com\tTRUE\t/\tTRUE\t1799999999\t__Secure-1PSID\tg.a000stale\n"
            ".google.com\tTRUE\t/\tTRUE\t1799999999\tSAPISID\t1234/abcd\n"
            ".youtube.com\tTRUE\t/\tTRUE\t1799999999\t__Secure-3PSID\tg.a000single\n"
        )
        assert is_valid_youtube_cookie(stale_google_only)
        assert not has_authenticated_youtube_cookies(stale_google_only)

        # Genuine logged-in account cookies
        assert is_valid_youtube_cookie(AUTH_COOKIE_SAMPLE)
        assert has_authenticated_youtube_cookies(AUTH_COOKIE_SAMPLE)

    def test_url_cleaning_and_detection(self):
        url_with_tracking = "https://youtube.com/shorts/zbCPNqu6nXI?si=abcdef123456"
        assert read_video_link(url_with_tracking) == ("youtube", "https://youtube.com/shorts/zbCPNqu6nXI")

        # Standard video (not shorts) should not match supported shorts url
        assert read_video_link("https://youtube.com/watch?v=dQw4w9WgXcQ") == ("", "")
        # The Shorts page of a whole channel has hundreds of videos
        assert read_video_link("https://www.youtube.com/@somebody/shorts") == ("", "")

    def test_a_link_never_leads_into_our_own_network(self):
        """The name of a site somewhere in the link is not enough: it must be the address itself."""
        for link in (
            "http://127.0.0.1:3000/api/sessions/default?youtube.com/shorts/x",
            "http://127.0.0.1:3000/youtube.com/shorts/x",
            "http://169.254.169.254/latest/meta-data?https://x.com/a/status/1",
            "http://waha:3000/instagram.com/reel/abc",
            "http://localhost/tiktok.com/video/123",
            "http://youtube.com:3000/shorts/abc",
            "http://youtube.com@127.0.0.1/shorts/abc",
            "http://127.0.0.1\\@youtube.com/shorts/abc",
            "http://127.0.0.1#youtube.com/shorts/abc",
            "http://youtube.com.example.org/shorts/abc",
            "https://www.youtube.com/redirect?q=http://127.0.0.1/shorts/abc",
            "https://l.instagram.com/?u=http://127.0.0.1/reel/abc",
        ):
            assert find_first_valid_video_url(f"-download {link}") is None, link

    def test_links_of_helper_sites_open_the_video_on_the_real_site(self):
        for written, opened in (
            ("https://fxtwitter.com/user/status/123?s=20", "https://twitter.com/user/status/123"),
            ("https://vxtwitter.com/user/status/123", "https://twitter.com/user/status/123"),
            ("https://fixupx.com/user/status/123", "https://x.com/user/status/123"),
            ("https://ddinstagram.com/reel/AbC_d-1/", "https://instagram.com/reel/AbC_d-1/"),
            ("https://mobile.twitter.com/i/web/status/123/video/1", "https://mobile.twitter.com/i/web/status/123"),
        ):
            assert find_first_valid_video_url(written) == opened

    def test_text_around_a_link_is_left_out(self):
        for text in ("https://youtube.com/shorts/abc_-1.", "(https://youtube.com/shorts/abc_-1)", "*https://youtube.com/shorts/abc_-1*",
                     "https://youtube.com/shorts/abc_-1، حملها", "https://youtube.com/shorts/abc_-1حملها", "HTTPS://YOUTUBE.com/shorts/abc_-1/?si=1&x=2"):
            assert find_first_valid_video_url(text) == "https://youtube.com/shorts/abc_-1", text

    def test_leader_lock_mutual_exclusion(self, tmp_path):
        lock_file = tmp_path / "leader.lock"
        lock1 = CrossProcessFileLock(lock_file)
        lock2 = CrossProcessFileLock(lock_file)

        assert lock1.try_acquire() is True
        assert lock2.try_acquire() is False

        lock1.release()
        assert lock2.try_acquire() is True
        lock2.release()

    def test_a_failed_save_leaves_no_copy_of_the_login_behind(self, tmp_path, monkeypatch):
        def in_use(*_):
            raise OSError("the file is in use")

        file = tmp_path / "cookies.txt"
        write_safely(file, "old")
        monkeypatch.setattr("app.features.downloads.youtube_cookies.os.replace", in_use)
        write_safely(file, "new")
        assert [(found.name, found.read_text()) for found in tmp_path.iterdir()] == [("cookies.txt", "old")]

    def test_save_cookies_refuses_downgrade_unless_forced(self, tmp_path, monkeypatch):
        disk_cookie = tmp_path / "cookies.txt"
        monkeypatch.setattr("app.features.downloads.youtube_cookies.COOKIES_FILE", disk_cookie)

        assert save_youtube_cookies(AUTH_COOKIE_SAMPLE, force=True) is True
        assert get_setting("youtube_cookie_status", "") == "authenticated"
        assert has_authenticated_youtube_cookies(get_setting("youtube_cookies", "")) is True

        # Downgrading authenticated -> guest must be refused without force=True
        assert save_youtube_cookies(GUEST_COOKIE_SAMPLE, force=False) is False
        assert has_authenticated_youtube_cookies(get_setting("youtube_cookies", "")) is True

        # Forced save overwrites cleanly
        assert save_youtube_cookies(GUEST_COOKIE_SAMPLE, force=True) is True
        assert get_setting("youtube_cookie_status", "") == "guest_only"

    def test_alert_requires_three_failures_over_six_hours_and_retry(self):
        set_setting("youtube_consecutive_failures", "0")
        set_setting("youtube_first_failure_ts", "")
        set_setting("youtube_expiry_notified", "0")
        set_setting("youtube_cookie_status", "authenticated")

        with patch("app.features.downloads.youtube_health.tell_owner") as mock_notify, patch(
            "app.features.downloads.youtube_health.get_residential_proxy_url", return_value="socks5h://127.0.0.1:10800"
        ):
            # 1st failure -> suppressed, status reflects working fallback
            res1 = record_failure("Sign in to confirm", "expired", try_again=lambda: False)
            assert res1["alerted"] is False
            assert get_setting("youtube_consecutive_failures") == "1"
            assert res1["status"] == "still_working"
            mock_notify.assert_not_called()

            # 2nd failure -> suppressed
            res2 = record_failure("Sign in to confirm", "expired", try_again=lambda: False)
            assert res2["alerted"] is False
            assert get_setting("youtube_consecutive_failures") == "2"
            mock_notify.assert_not_called()

            # 3rd failure within 1 hour (< 6h) -> still suppressed
            now = int(time.time())
            set_setting("youtube_first_failure_ts", str(now - 3600))
            res3 = record_failure("Sign in to confirm", "expired", try_again=lambda: False)
            assert res3["alerted"] is False
            assert get_setting("youtube_consecutive_failures") == "3"
            mock_notify.assert_not_called()

            # Once >=6 hours elapsed, if fresh retry SUCCEEDS -> recovered, no alert!
            set_setting("youtube_first_failure_ts", str(now - 6 * 3600 - 10))
            res_rec = record_failure("Sign in to confirm", "expired", try_again=lambda: True)
            assert res_rec["alerted"] is False
            assert res_rec["recovered"] is True
            assert res_rec["status"] == "recovered"
            assert get_setting("youtube_consecutive_failures") == "0"
            mock_notify.assert_not_called()

            # Simulate 3 failures >= 6h where fresh retry ALSO fails -> alerts once!
            set_setting("youtube_consecutive_failures", "2")
            set_setting("youtube_first_failure_ts", str(now - 6 * 3600 - 60))
            res_alert = record_failure("Sign in to confirm", "expired", try_again=lambda: False)
            assert res_alert["alerted"] is True
            assert res_alert["status"] == "expired"
            mock_notify.assert_called_once()

    def test_refresh_uses_direct_server_ip_and_bgutil(self, tmp_path, monkeypatch):
        monkeypatch.setattr("app.features.downloads.youtube_cookies.COOKIES_FILE", tmp_path / "cookies.txt")
        save_youtube_cookies(AUTH_COOKIE_SAMPLE, force=True)

        captured_opts = []

        class FakeYDL:
            def __init__(self, opts):
                captured_opts.append(opts)
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def extract_info(self, url, download=False):
                return {"id": "zbCPNqu6nXI"}

        fake_ytdlp = MagicMock(YoutubeDL=FakeYDL)
        with patch.dict("sys.modules", {"yt_dlp": fake_ytdlp}), patch(
            "app.features.downloads.youtube.get_residential_proxy_url",
            return_value="socks5h://127.0.0.1:10800",
        ), patch(
            "app.features.downloads.youtube_browser.is_live_login_active", return_value=False
        ), patch(
            "app.features.downloads.youtube_browser.get_browser_capabilities",
            return_value={"available": False, "profile_exists": False},
        ):
            res = refresh_youtube_cookies()

        assert res["success"] is True
        assert res["status"] == "authenticated"
        assert len(captured_opts) == 1
        assert "proxy" not in captured_opts[0]
        assert captured_opts[0]["extractor_args"]["youtubepot-bgutilhttp"]["base_url"] == [BGUTIL_POT_URL]

    def test_download_tiers_never_open_the_browser(self, tmp_path, monkeypatch):
        monkeypatch.setattr("app.features.downloads.youtube_cookies.COOKIES_FILE", tmp_path / "cookies.txt")
        stale_cookie = AUTH_COOKIE_SAMPLE.replace("g.a000real_psid", "g.a000old_psid")
        save_youtube_cookies(stale_cookie, force=True)

        call_log = []
        out_dir = tmp_path / "dl"
        out_dir.mkdir()

        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts
                cookie_content = ""
                if opts.get("cookiefile") and os.path.exists(opts["cookiefile"]):
                    cookie_content = Path(opts["cookiefile"]).read_text(encoding="utf-8")
                call_log.append(
                    {
                        "proxy": opts.get("proxy"),
                        "has_cookie": bool(opts.get("cookiefile")),
                        "cookie_content": cookie_content,
                        "extractor_args": opts.get("extractor_args"),
                    }
                )
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def download(self, urls):
                # Tier 1: proxy without cookies fails with timeout
                if self.opts.get("proxy"):
                    raise RuntimeError("proxy tunnel timeout")
                # Tier 2 & 3 with stale cookie fail with bot check
                cookie_path = self.opts.get("cookiefile")
                if cookie_path and "g.a000old_psid" in Path(cookie_path).read_text(encoding="utf-8"):
                    raise RuntimeError("ERROR: [youtube] zbCPNqu6nXI: Sign in to confirm you’re not a bot")
                # Tier 4 without cookies succeeds!
                (out_dir / "raw_video.mp4").write_bytes(b"fake_mp4_bytes")

        fake_ytdlp = MagicMock(YoutubeDL=FakeYDL)
        with patch.dict("sys.modules", {"yt_dlp": fake_ytdlp}), patch(
            "app.features.downloads.youtube.get_residential_proxy_url",
            return_value="socks5h://127.0.0.1:10800",
        ), patch(
            "app.features.downloads.ytdlp.ensure_whatsapp_compatible_mp4",
            side_effect=lambda p, d: p,
        ), patch(
            "app.features.downloads.browser_cookies.refresh_and_export_cookies_from_profile",
        ) as browser:
            result = download_youtube_video("https://youtube.com/shorts/zbCPNqu6nXI", str(out_dir))

        assert result == str(out_dir / "raw_video.mp4")
        browser.assert_not_called()  # YouTube would end the login
        # Verify call sequence:
        # 0: Tier 1 proxy without cookies + fetch_pot=never
        assert call_log[0]["proxy"] == "socks5h://127.0.0.1:10800"
        assert call_log[0]["has_cookie"] is False
        assert call_log[0]["extractor_args"]["youtube"]["fetch_pot"] == ["never"]
        # 1: Tier 2 direct IP with cookies (NO proxy!)
        assert call_log[1]["proxy"] is None
        assert call_log[1]["has_cookie"] is True
        assert "g.a000old_psid" in call_log[1]["cookie_content"]
        # 2: Tier 3 direct multi-client (NO proxy!)
        assert call_log[2]["proxy"] is None
        assert call_log[2]["has_cookie"] is True
        # 3: Tier 4 without cookies on direct IP (NO proxy!)
        assert call_log[3]["proxy"] is None
        assert call_log[3]["has_cookie"] is False


class TestYouTubeAutoUpdateAndAlerts:
    def test_auto_update_ytdlp_cooldown_and_cache_clear(self, tmp_path):
        from app.features.downloads import ytdlp_update

        with patch("app.features.downloads.ytdlp_update.get_installed_ytdlp_version", side_effect=["2026.10.26", "2026.11.23"]), \
             patch("app.features.downloads.ytdlp_update._clear_ytdlp_cache") as mock_clear, \
             patch("app.features.downloads.ytdlp_update.subprocess.run") as mock_run:
            mock_run.side_effect = [
                MagicMock(returncode=0, stdout="", stderr=""),
                MagicMock(returncode=0, stdout="2026.11.23\n", stderr=""),
            ]
            res1 = ytdlp_update.auto_update_ytdlp_if_needed("Requested format is not available")
            assert res1["upgraded"] is True
            assert res1["new_version"] == "2026.11.23"
            mock_clear.assert_called_once()

            # Second non-forced call within 6h hits cooldown
            res2 = ytdlp_update.auto_update_ytdlp_if_needed("Requested format is not available")
            assert res2["updated"] is False
            assert res2["skipped"] == "cooldown"

    def test_sustained_extractor_error_notifies_owner_dm(self):
        set_setting("admin_phone_number", "966500000104")
        old_ts = str(int(time.time()) - 7 * 3600)
        set_setting("youtube_first_failure_ts", old_ts)
        set_setting("youtube_consecutive_failures", "2")
        set_setting("youtube_expiry_notified", "0")

        with patch("app.features.downloads.youtube_health.tell_owner") as mock_alert:
            res = record_failure("ERROR: [youtube] xyz: Requested format is not available", "extractor_error")

        assert res["alerted"] is True
        assert res["status"] == "extractor_error"
        mock_alert.assert_called_once()
        assert mock_alert.call_args[0][0] == "extractor_error"

