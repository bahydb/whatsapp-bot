import os
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import app
from app.core.auth import require_auth
from app.features.downloads.browser_cookies import _cdp_cookies_to_netscape


class TestYouTubeBrowserRoutes(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[require_auth] = lambda: "test_admin"
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_cdp_cookies_to_netscape_filters_and_formats(self):
        cookies = [
            {
                "domain": ".youtube.com",
                "path": "/",
                "secure": True,
                "expires": 1828859270.9,
                "name": "LOGIN_INFO",
                "value": "AFmmF2_test_token",
                "session": False,
            },
            {
                "domain": "accounts.google.com",
                "path": "/",
                "secure": True,
                "expires": 0,
                "name": "LSID",
                "value": "session_val",
                "session": True,
            },
            {
                "domain": ".example.com",
                "path": "/",
                "secure": True,
                "expires": 1828859270,
                "name": "TRACKER",
                "value": "should_not_include",
            },
            {
                "domain": ".youtube.com",
                "path": "/",
                "secure": False,
                "expires": 1828859270,
                "name": "BAD\tNAME",
                "value": "val",
            },
        ]
        netscape, count = _cdp_cookies_to_netscape(cookies)
        self.assertEqual(count, 2)
        self.assertIn(".youtube.com\tTRUE\t/\tTRUE\t1828859270\tLOGIN_INFO\tAFmmF2_test_token", netscape)
        self.assertIn("accounts.google.com\tFALSE\t/\tTRUE\t0\tLSID\tsession_val", netscape)
        self.assertNotIn("example.com", netscape)
        self.assertNotIn("BAD", netscape)

    @patch(
        "app.features.downloads.youtube_browser.get_browser_status",
        return_value={"available": True, "live_view_available": True, "live_login_active": False},
    )
    @patch(
        "app.features.downloads.youtube_browser.start_live_login",
        return_value={"success": True, "active": True, "novnc_url": "/api/settings/youtube-browser/novnc/vnc.html"},
    )
    @patch(
        "app.dashboard.api.youtube_browser.finish_live_login",
        return_value={"success": True, "authenticated": True, "cookie_count": 12, "status": "authenticated"},
    )
    @patch(
        "app.features.downloads.youtube_browser.stop_live_login",
        return_value={"success": True, "active": False, "stopped": True},
    )
    def test_browser_lifecycle_endpoints(self, mock_stop, mock_finish, mock_start, mock_status):
        r_status = self.client.get("/api/settings/youtube-browser/status")
        self.assertEqual(r_status.status_code, 200)
        self.assertTrue(r_status.json()["live_view_available"])
        mock_status.assert_called_once()

        r_start = self.client.post("/api/settings/youtube-browser/start")
        self.assertEqual(r_start.status_code, 200)
        self.assertTrue(r_start.json()["active"])
        mock_start.assert_called_once()

        r_finish = self.client.post("/api/settings/youtube-browser/finish")
        self.assertEqual(r_finish.status_code, 200)
        self.assertTrue(r_finish.json()["authenticated"])
        mock_finish.assert_called_once()

        r_stop = self.client.post("/api/settings/youtube-browser/stop")
        self.assertEqual(r_stop.status_code, 200)
        self.assertFalse(r_stop.json()["active"])
        mock_stop.assert_called_once()

    def test_novnc_rejects_path_traversal_and_serves_valid_asset(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "vnc.html").write_text("<html>ok</html>", encoding="utf-8")
            with patch("app.features.downloads.youtube_browser.NOVNC_ROOT", root):
                res_ok = self.client.get("/api/settings/youtube-browser/novnc/vnc.html")
                self.assertEqual(res_ok.status_code, 200)
                self.assertIn("<html>ok</html>", res_ok.text)

                res_trav = self.client.get("/api/settings/youtube-browser/novnc/%2e%2e/%2e%2e/etc/passwd")
                self.assertIn(res_trav.status_code, (400, 403, 404))

                res_missing = self.client.get("/api/settings/youtube-browser/novnc/does_not_exist.js")
                self.assertEqual(res_missing.status_code, 404)

    def test_novnc_websocket_requires_auth_cookie(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/api/settings/youtube-browser/ws"):
                pass

    def test_novnc_proxies_remote_yt_browser_when_local_missing(self):
        import tempfile
        from unittest.mock import AsyncMock, MagicMock

        with tempfile.TemporaryDirectory() as td:
            missing_root = Path(td) / "missing_novnc"
            fake_resp = MagicMock()
            fake_resp.status_code = 200
            fake_resp.content = b"<html>proxied-novnc</html>"
            fake_resp.headers = {"content-type": "text/html"}

            fake_client = MagicMock()
            fake_client.__aenter__ = AsyncMock(return_value=fake_client)
            fake_client.__aexit__ = AsyncMock(return_value=False)
            fake_client.get = AsyncMock(return_value=fake_resp)

            with patch("app.features.downloads.youtube_browser.NOVNC_ROOT", missing_root), \
                 patch("app.dashboard.api.youtube_browser.YT_BROWSER_URL", "http://yt-browser:6099"), \
                 patch("app.dashboard.api.youtube_browser.httpx.AsyncClient", return_value=fake_client):
                res = self.client.get("/api/settings/youtube-browser/novnc/vnc.html")
                self.assertEqual(res.status_code, 200)
                self.assertIn("proxied-novnc", res.text)
                fake_client.get.assert_awaited_once_with("http://yt-browser:6099/novnc/vnc.html")

    def test_yt_browser_remote_microservice_delegation(self):
        from app.features.downloads import browser_cookies, youtube_browser as yt_browser

        with patch.dict(os.environ, {"YT_BROWSER_URL": "http://yt-browser:6099"}), \
             patch("app.features.downloads.youtube_browser.ask_container") as mock_req:
            mock_req.return_value = {"available": True, "live_view_available": True}
            caps = yt_browser.get_browser_capabilities()
            self.assertTrue(caps["live_view_available"])
            mock_req.assert_called_with("GET", "/capabilities", timeout=4.0)

            mock_req.return_value = {"active": True}
            self.assertTrue(yt_browser.is_live_login_active())
            mock_req.assert_called_with("GET", "/status", timeout=4.0)

            mock_req.return_value = {"success": True, "active": True}
            started = yt_browser.start_live_login()
            self.assertEqual(started["novnc_url"], yt_browser.NOVNC_IFRAME_PATH)
            mock_req.assert_called_with("POST", "/start", timeout=20.0)

            browser_cookies.refresh_and_export_cookies_from_profile(wait_seconds=3.0)
            mock_req.assert_called_with("POST", "/refresh", payload={"wait_seconds": 3.0}, timeout=63.0)
