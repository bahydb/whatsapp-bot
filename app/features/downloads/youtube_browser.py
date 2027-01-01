"""
The Chromium browser on the server that is logged in to YouTube.

The owner logs in once from the dashboard: the browser runs on a virtual screen (Xvfb), and
x11vnc + noVNC show that screen in the dashboard. browser_cookies.py then takes the cookies out of it,
and forget_login() empties the browser. From then on only yt-dlp uses the login: as soon as YouTube sees
it in the browser again, Google signs the account out everywhere.

With YT_BROWSER_URL the browser runs in its own container (docker/yt_browser_server.py), and this
file only passes the requests on.
"""

import glob
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import DATA_DIR, YT_BROWSER_URL
from app.core.locks import COOKIE_OPS_LOCK_PATH, CrossProcessFileLock
from app.features.downloads import browser_processes as processes

logger = logging.getLogger("youtube_browser")

YT_PROFILE_DIR = Path(os.getenv("YT_PROFILE_DIR", str(DATA_DIR / "yt_profile")))
# The programs of the open login window, so every worker of the bot knows about them.
SESSION_FILE = Path(tempfile.gettempdir()) / "waha_yt_browser_session.json"
LOG_FILE = Path(tempfile.gettempdir()) / "waha_yt_browser_live.log"

NOVNC_ROOT = Path("/usr/share/novnc")
NOVNC_IFRAME_PATH = (
    "/api/settings/youtube-browser/novnc/vnc.html"
    "?path=api/settings/youtube-browser/ws&autoconnect=1&resize=scale"
)
LIVE_DISPLAY = ":99"
HIDDEN_DISPLAY = ":98"  # for the visits nobody looks at
LIVE_VNC_PORT = 5999
LIVE_SESSION_TTL_SECONDS = 900  # the login window closes after 15 minutes
LOGIN_PAGE = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https://www.youtube.com/"
YOUTUBE = "https://www.youtube.com/"


# -- The separate browser container ------------------------------------------

def browser_container() -> str:
    """Returns the address of the separate browser container, or "" when there is none."""
    return (os.getenv("YT_BROWSER_URL", YT_BROWSER_URL) or "").strip().rstrip("/")


def ask_container(method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: float = 15.0) -> Dict[str, Any]:
    """Passes a request on to the browser container."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {} if data is None else {"Content-Type": "application/json"}
    request = urllib.request.Request(f"{browser_container()}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        text = response.read().decode("utf-8", errors="replace")
    answer = json.loads(text) if text.strip() else {}
    return answer if isinstance(answer, dict) else {}


# -- What is installed, and what is running ------------------------------------

def find_chromium_binary() -> Optional[str]:
    """Finds the Chromium of Playwright, or else one that is installed on the system."""
    root = Path.home() / ".cache" / "ms-playwright"
    found: List[str] = []
    for pattern in ("chromium-*/chrome-linux*/chrome", "chromium-*/chrome-win*/chrome.exe"):
        found.extend(glob.glob(str(root / pattern)))
    for path in sorted(found, reverse=True):
        if os.path.isfile(path) and (os.name == "nt" or os.access(path, os.X_OK)):
            return path

    names = ("chromium", "chromium-browser", "google-chrome", "chrome")
    return next(filter(None, map(shutil.which, names)), None)


def get_browser_capabilities() -> Dict[str, Any]:
    """Tells which of the needed programs are installed, and whether the browser has a saved profile."""
    if browser_container():
        try:
            return ask_container("GET", "/capabilities", timeout=4.0)
        except Exception as e:
            logger.debug("The browser container does not answer: %s", e)
            nothing = dict.fromkeys(
                ("available", "live_view_available", "profile_exists", "xvfb", "x11vnc", "novnc", "fluxbox"), False
            )
            return {**nothing, "chromium_path": "", "remote_error": str(e)}

    chromium = find_chromium_binary() or ""
    installed = {
        "xvfb": bool(shutil.which("Xvfb")),
        "x11vnc": bool(shutil.which("x11vnc")),
        "novnc": (NOVNC_ROOT / "vnc.html").exists(),
    }
    return {
        "available": bool(chromium),
        "live_view_available": bool(chromium) and all(installed.values()),
        "profile_exists": (YT_PROFILE_DIR / "Default").exists(),
        "chromium_path": chromium,
        **installed,
        "fluxbox": bool(shutil.which("fluxbox")),
    }


def _read_session() -> Dict[str, Any]:
    try:
        session = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return session if isinstance(session, dict) else {}


def _save_session(session: Dict[str, Any]) -> None:
    new_file = SESSION_FILE.with_suffix(".tmp")
    new_file.write_text(json.dumps(session), encoding="utf-8")
    os.replace(new_file, SESSION_FILE)


def _is_session_alive(session: Dict[str, Any]) -> bool:
    pids = session.get("pids") or {}
    return any(processes.is_running(pids.get(name)) for name in ("chromium", "x11vnc", "xvfb"))


def is_live_login_active() -> bool:
    """Tells whether the login window is open right now."""
    if browser_container():
        try:
            return bool(ask_container("GET", "/status", timeout=4.0).get("active"))
        except Exception:
            return False
    return _is_session_alive(_read_session())


def get_browser_status() -> Dict[str, Any]:
    """Everything the dashboard shows about the browser and the YouTube login."""
    from app.database import get_setting  # the browser container has no database

    reap_expired_live_session()
    capabilities = get_browser_capabilities()
    is_active = "remote_error" not in capabilities and is_live_login_active()
    return {
        **capabilities,
        "live_login_active": is_active,
        "novnc_url": NOVNC_IFRAME_PATH if is_active else "",
        "youtube_cookie_status": get_setting("youtube_cookie_status", "missing"),
        "youtube_last_refresh_at": get_setting("youtube_last_refresh_at", ""),
        "youtube_last_export_at": get_setting("youtube_last_export_at", ""),
        "youtube_consecutive_failures": int(get_setting("youtube_consecutive_failures", "0") or 0),
    }


# -- Closing the login window --------------------------------------------------

def remove_old_profile_locks() -> None:
    """Removes the lock files a crashed Chromium leaves behind, so it can start again."""
    if is_live_login_active():
        return
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        try:
            (YT_PROFILE_DIR / name).unlink(missing_ok=True)
        except OSError:
            pass


def _end_session(session: Dict[str, Any]) -> None:
    """Closes the programs. Chromium comes first and gets the most time, because it still saves its cookies."""
    pids = session.get("pids") or {}
    for name, seconds in (("chromium", 5.0), ("x11vnc", 2.0), ("fluxbox", 2.0), ("xvfb", 2.0)):
        processes.stop(pids.get(name), wait_seconds=seconds)
    try:
        SESSION_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def reap_expired_live_session() -> bool:
    """Closes a login window that crashed or was open for too long. Returns whether there was one."""
    session = {} if browser_container() else _read_session()
    if not session:
        return False
    started_at = float(session.get("started_at") or 0)
    is_too_old = started_at > 0 and time.time() - started_at > LIVE_SESSION_TTL_SECONDS
    if _is_session_alive(session) and not is_too_old:
        return False
    logger.info("Closing an old YouTube login window (too old: %s).", is_too_old)
    _end_session(session)
    remove_old_profile_locks()
    return True


def stop_live_login() -> Dict[str, Any]:
    """Closes the login window."""
    if browser_container():
        try:
            return ask_container("POST", "/stop", timeout=15.0)
        except Exception as e:
            logger.debug("The browser container could not close the login window: %s", e)
    else:
        with CrossProcessFileLock(COOKIE_OPS_LOCK_PATH):
            _end_session(_read_session())
            remove_old_profile_locks()
        logger.info("Closed the YouTube login window.")
    return {"success": True, "active": False, "stopped": True}


def forget_login() -> None:
    """Empties the browser after its login was saved. This does not log out: the saved cookies go on working."""
    if browser_container():
        ask_container("POST", "/forget", timeout=30.0)
        return
    with CrossProcessFileLock(COOKIE_OPS_LOCK_PATH):
        if is_live_login_active():
            return
        shutil.rmtree(YT_PROFILE_DIR / "Default", ignore_errors=True)
    logger.info("The browser has forgotten the YouTube login.")


# -- Opening the login window --------------------------------------------------

def _open_log():
    try:
        return open(LOG_FILE, "ab")
    except OSError:
        return open(os.devnull, "ab")


def _start(command: List[str], env: Dict[str, str], log) -> int:
    """Starts a program that runs on its own, and returns its number."""
    options = {} if os.name == "nt" else {"start_new_session": True}
    return subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **options).pid


def _start_screen(display: str, pids: Dict[str, int], log) -> Dict[str, str]:
    """Starts a virtual screen. Returns the settings for programs that should appear on it."""
    command = ["Xvfb", display, "-screen", "0", "1280x800x24", "-nolisten", "tcp"]
    pids["xvfb"] = _start(command, processes.environment(), log)
    if not processes.wait_until(Path(f"/tmp/.X11-unix/X{display.lstrip(':')}").exists, 4.0):
        raise RuntimeError(f"Xvfb did not open the screen {display}")
    return processes.environment({"DISPLAY": display})


def chromium_command(chromium: str, *more: str) -> List[str]:
    """
    A normal browser window without any "controlled by a program" options: Google refuses those.
    The login and every later visit use the same one, because Google ends a login that another browser seems to use.
    """
    is_root = hasattr(os, "geteuid") and os.geteuid() == 0
    return [
        chromium, f"--user-data-dir={YT_PROFILE_DIR}", "--no-first-run", "--no-default-browser-check",
        "--disable-dev-shm-usage", "--window-position=0,0", "--window-size=1280,800", "--password-store=basic",
        *(["--no-sandbox"] if is_root else []), *more,
    ]


def _start_programs(chromium: str, pids: Dict[str, int], log) -> None:
    """Starts the virtual screen, the viewer and the browser, and notes their numbers in pids."""

    def start(name: str, command: List[str], env: Dict[str, str]) -> None:
        pids[name] = _start(command, env, log)

    env = _start_screen(LIVE_DISPLAY, pids, log)
    fluxbox = shutil.which("fluxbox")  # a small window manager; the login works without it too
    if fluxbox:
        start("fluxbox", [fluxbox], env)
        time.sleep(0.3)

    only_this_computer = [] if os.getenv("YT_BROWSER_BIND_ALL", "0") == "1" else ["-localhost"]
    start("x11vnc", [
        "x11vnc", "-display", LIVE_DISPLAY, "-nopw", *only_this_computer,
        "-rfbport", str(LIVE_VNC_PORT), "-shared", "-forever", "-noxdamage", "-quiet",
    ], env)
    if not processes.wait_until(lambda: processes.port_answers(LIVE_VNC_PORT), 4.0):
        raise RuntimeError(f"x11vnc does not answer on port {LIVE_VNC_PORT}")

    start("chromium", chromium_command(chromium, LOGIN_PAGE), env)
    time.sleep(1.0)
    if not processes.is_running(pids["chromium"]):
        raise RuntimeError(f"Chromium closed right after the start, see {LOG_FILE}")


def visit_youtube(chromium: str, seconds: float) -> None:
    """Opens YouTube on a hidden screen for a few seconds, so that it renews the login, and closes it again."""
    if not shutil.which("Xvfb"):
        logger.info("No visit to YouTube: the program Xvfb is missing.")
        return
    pids: Dict[str, int] = {}
    try:
        with _open_log() as log:
            env = _start_screen(HIDDEN_DISPLAY, pids, log)
            pids["chromium"] = _start(chromium_command(chromium, YOUTUBE), env, log)
        time.sleep(seconds)
        if not processes.is_running(pids["chromium"]):
            logger.warning("The browser closed during the visit to YouTube, see %s", LOG_FILE)
    finally:
        processes.stop(pids.get("chromium"), wait_seconds=8.0)  # it saves its cookies when it closes
        processes.stop(pids.get("xvfb"), wait_seconds=2.0)


def start_live_login() -> Dict[str, Any]:
    """Opens the login window. The dashboard shows it with the address in "novnc_url"."""
    if browser_container():
        answer = ask_container("POST", "/start", timeout=20.0)
        if not answer.get("success"):
            raise RuntimeError(answer.get("detail") or answer.get("error") or "The browser container could not start the browser.")
        return {"novnc_url": NOVNC_IFRAME_PATH, **answer}

    found = get_browser_capabilities()
    if not found["live_view_available"]:
        missing = [name for name in ("available", "xvfb", "x11vnc", "novnc") if not found[name]]
        names = ", ".join("chromium" if name == "available" else name for name in missing)
        raise RuntimeError(f"These programs are missing on the server: {names}")

    with CrossProcessFileLock(COOKIE_OPS_LOCK_PATH):
        _end_session(_read_session())
        YT_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        remove_old_profile_locks()

        pids: Dict[str, int] = {}
        screen = {"display": LIVE_DISPLAY, "vnc_port": LIVE_VNC_PORT}
        try:
            with _open_log() as log:
                _start_programs(found["chromium_path"], pids, log)
            _save_session({"pids": pids, "started_at": time.time(), **screen})
        except Exception:
            _end_session({"pids": pids})
            raise
        logger.info("Opened the YouTube login window (%s).", pids)
        return {"success": True, "active": True, "novnc_url": NOVNC_IFRAME_PATH, **screen}
