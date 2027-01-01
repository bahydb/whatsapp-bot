"""
Takes the YouTube cookies out of the browser on the server (see youtube_browser.py).

First the normal browser may visit YouTube for a few seconds, so that YouTube renews the login. Then the
cookies are read by a browser without a window and without internet: Google would see that it is a
different one ("HeadlessChrome") and end the login. It hands them over through its developer connection
(CDP), and we write them in the format of a cookies.txt file, which yt-dlp understands.
"""

import asyncio
import json
import logging
import os
import subprocess
import time
import urllib.request
from typing import Any, Dict, List, Tuple

from app.core.locks import COOKIE_OPS_LOCK_PATH, CrossProcessFileLock
from app.features.downloads import browser_processes as processes
from app.features.downloads import youtube_browser as browser

logger = logging.getLogger("downloads")

OUR_SITES = ("youtube.com", "google.com", "youtu.be", "googlevideo.com", "ytimg.com")


def _has_auth_yt_cookies(cookie_text: str) -> bool:
    """YouTube takes LOGIN_INFO away when a login has ended. The other cookies stay, but are worth nothing then."""
    return "\tLOGIN_INFO\t" in cookie_text


def _domain_matches_allowed(domain: str) -> bool:
    clean = (domain or "").strip().lower().lstrip(".")
    if not clean:
        return False
    return any(clean == suffix or clean.endswith(f".{suffix}") for suffix in OUR_SITES)


def _cdp_cookies_to_netscape(cookies: List[Dict[str, Any]]) -> Tuple[str, int]:
    """Formats Chromium CDP cookie objects as a Netscape HTTP Cookie File string."""
    lines = [
        "# Netscape HTTP Cookie File",
        "# Exported from persistent YouTube Chromium profile on the server",
        "",
    ]
    count = 0
    seen = set()
    for c in cookies or []:
        if not isinstance(c, dict):
            continue
        domain = str(c.get("domain") or "").strip()
        name = str(c.get("name") or "")
        value = str(c.get("value") or "")
        if not _domain_matches_allowed(domain) or not name:
            continue
        if any(bad in field for field in (domain, name, value) for bad in ("\n", "\r", "\t")):
            continue
        path = str(c.get("path") or "/")
        if any(bad in path for bad in ("\n", "\r", "\t")):
            path = "/"
        dedup_key = (domain.lower(), path, name)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        flag = "TRUE" if domain.startswith(".") else "FALSE"
        secure = "TRUE" if c.get("secure") else "FALSE"
        raw_exp = c.get("expires", 0)
        try:
            exp_int = max(0, int(float(raw_exp)))
        except (TypeError, ValueError):
            exp_int = 0
        if c.get("session"):
            exp_int = 0

        lines.append(f"{domain}\t{flag}\t{path}\t{secure}\t{exp_int}\t{name}\t{value}")
        count += 1

    return "\n".join(lines) + "\n", count


def _wait_for_cdp_ws_url(port: int, timeout: float = 15.0) -> str:
    """Polls Chromium's local DevTools HTTP endpoint until a WebSocket debugger URL is ready."""
    deadline = time.monotonic() + timeout
    last_err = ""
    while time.monotonic() < deadline:
        for endpoint in ("/json/version", "/json/list"):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{endpoint}", timeout=1.5) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                    if isinstance(payload, dict) and payload.get("webSocketDebuggerUrl"):
                        return str(payload["webSocketDebuggerUrl"])
                    if isinstance(payload, list):
                        for item in payload:
                            if isinstance(item, dict) and item.get("webSocketDebuggerUrl"):
                                return str(item["webSocketDebuggerUrl"])
            except Exception as e:
                last_err = str(e)
        time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for Chromium CDP on port {port}: {last_err}")


def _cdp_fetch_cookies_sync(ws_url: str, timeout: float = 10.0) -> List[Dict[str, Any]]:
    """Reads all browser cookies over CDP using Storage.getCookies with Network.getAllCookies fallback."""
    try:
        from websockets.sync.client import connect as sync_ws_connect
    except ImportError:
        sync_ws_connect = None

    if sync_ws_connect is not None:
        with sync_ws_connect(ws_url, open_timeout=timeout, close_timeout=2.0) as ws:
            for idx, method in enumerate(("Storage.getCookies", "Network.getAllCookies"), start=1):
                ws.send(json.dumps({"id": idx, "method": method}))
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    raw = ws.recv(timeout=max(0.5, deadline - time.monotonic()))
                    msg = json.loads(raw)
                    if msg.get("id") != idx:
                        continue
                    if "error" in msg:
                        break
                    cookies = (msg.get("result") or {}).get("cookies")
                    if cookies is not None:
                        return list(cookies)
        return []

    import websockets

    async def _async_fetch() -> List[Dict[str, Any]]:
        async with websockets.connect(ws_url, open_timeout=timeout, close_timeout=2.0) as ws:
            for idx, method in enumerate(("Storage.getCookies", "Network.getAllCookies"), start=1):
                await ws.send(json.dumps({"id": idx, "method": method}))
                while True:
                    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                    msg = json.loads(raw)
                    if msg.get("id") != idx:
                        continue
                    if "error" in msg:
                        break
                    cookies = (msg.get("result") or {}).get("cookies")
                    if cookies is not None:
                        return list(cookies)
        return []

    return asyncio.run(_async_fetch())


def _read_saved_cookies(chromium: str) -> List[Dict[str, Any]]:
    """Reads the cookies of the saved browser profile, without any contact to the internet."""
    browser.remove_old_profile_locks()
    port = processes.find_free_port()
    command = browser.chromium_command(
        chromium, "--headless=new", f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1",
        "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", "about:blank",
    )
    options = {} if os.name == "nt" else {"start_new_session": True}
    nothing = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    program = subprocess.Popen(command, env=processes.environment(), **nothing, **options)
    try:
        return _cdp_fetch_cookies_sync(_wait_for_cdp_ws_url(port, timeout=15.0), timeout=10.0)
    finally:
        processes.stop(program.pid, wait_seconds=5.0)
        browser.remove_old_profile_locks()


def _export_here(wait_seconds: float) -> Dict[str, Any]:
    """Visits YouTube for so many seconds (0: no visit), and returns the cookies the browser has afterwards."""
    browser.reap_expired_live_session()
    if browser.is_live_login_active():
        return {"success": False, "skipped": True, "reason": "live_login_active"}
    chromium = browser.find_chromium_binary()
    if not chromium:
        return {"success": False, "reason": "chromium_not_installed"}
    if not browser.YT_PROFILE_DIR.exists():
        return {"success": False, "reason": "profile_missing"}

    try:
        if wait_seconds > 0:
            browser.remove_old_profile_locks()
            browser.visit_youtube(chromium, wait_seconds)
        cookies, count = _cdp_cookies_to_netscape(_read_saved_cookies(chromium))
    except Exception as e:
        logger.warning("Could not get the cookies from the browser profile: %s", e)
        return {"success": False, "reason": str(e)}
    authenticated = _has_auth_yt_cookies(cookies)
    logger.info("Read %d cookies from the browser profile (logged in: %s).", count, authenticated)
    return {"success": True, "cookies": cookies, "cookie_count": count, "authenticated": authenticated}


def export_without_lock(wait_seconds: float = 7.0) -> Dict[str, Any]:
    """Like refresh_and_export_cookies_from_profile, for callers that already hold the lock."""
    if not browser.browser_container():
        return _export_here(wait_seconds)
    try:
        seconds = wait_seconds + 60.0  # starting, closing and reading take a moment, on a busy server up to 45 seconds
        return browser.ask_container("POST", "/refresh", payload={"wait_seconds": wait_seconds}, timeout=seconds)
    except Exception as e:
        logger.warning("The browser container did not send cookies: %s", e)
        return {"success": False, "reason": str(e)}


def refresh_and_export_cookies_from_profile(wait_seconds: float = 7.0) -> Dict[str, Any]:
    """Returns {"success", "cookies", "cookie_count", "authenticated"}. With 0 seconds YouTube is not visited."""
    if browser.browser_container():  # the container has its own lock
        return export_without_lock(wait_seconds)
    with CrossProcessFileLock(COOKIE_OPS_LOCK_PATH):
        return export_without_lock(wait_seconds)
