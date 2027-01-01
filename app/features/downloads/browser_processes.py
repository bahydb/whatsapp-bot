"""
Small helpers for starting, watching and stopping programs on the server.
They run the browser that is logged in to YouTube (see youtube_browser.py).
"""

import errno
import os
import signal
import socket
import time
from pathlib import Path
from typing import Callable, Dict, Optional

PROXY_SETTINGS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")


def environment(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """The settings for a new program, without a proxy (YouTube ends a login that is used from two places)."""
    kept = {name: value for name, value in os.environ.items() if name not in PROXY_SETTINGS}
    return {**kept, **(extra or {})}


def wait_until(is_ready: Callable[[], bool], seconds: float, pause: float = 0.1) -> bool:
    """Asks again and again until is_ready() says yes. Returns False when the time is over."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if is_ready():
            return True
        time.sleep(pause)
    return False


def is_running(pid: Optional[int]) -> bool:
    """Tells whether a program is running. A finished one that only waits to be cleaned up does not count."""
    if not pid or pid <= 0:
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="ignore")
        if stat.rpartition(")")[2].split()[:1] == ["Z"]:
            return False
    except OSError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except OSError as e:
        return e.errno == errno.EPERM


def _ask_to_close(pid: int) -> bool:
    """Only the program itself: when Chromium loses its helpers first, it crashes and saves nothing."""
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except OSError:
        return False


def _send_signal(pid: int, number: int) -> bool:
    """Sends a signal to a program and everything it started. Returns False when nobody received it."""
    senders = [os.kill] if os.name == "nt" else [os.killpg, os.kill]
    for send in senders:
        try:
            send(pid, number)
            return True
        except OSError:
            continue
    return False


def stop(pid: Optional[int], wait_seconds: float = 5.0) -> None:
    """Asks a program to close (so it can save its files), and ends it by force if it does not."""
    if not is_running(pid) or not _ask_to_close(pid):
        return
    wait_until(lambda: not is_running(pid), wait_seconds, pause=0.15)
    _send_signal(pid, getattr(signal, "SIGKILL", signal.SIGTERM))  # it, or helpers that are left


def port_answers(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4):
            return True
    except OSError:
        return False


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
