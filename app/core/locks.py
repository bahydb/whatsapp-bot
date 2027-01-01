"""
Locks that work between the workers of the bot (they are separate programs) on Linux and on Windows.
They are used for the regular jobs and for changing the YouTube and Instagram logins.
"""

import os
import time
import tempfile
import threading
from pathlib import Path
from typing import Dict, Optional, Union

if os.name == "nt":
    import msvcrt
else:
    import fcntl

KEEPALIVE_LEADER_LOCK_PATH = Path(tempfile.gettempdir()) / "waha_yt_keepalive_leader.lock"
COOKIE_OPS_LOCK_PATH = Path(tempfile.gettempdir()) / "waha_yt_cookie_ops.lock"
INSTAGRAM_LOCK_PATH = Path(tempfile.gettempdir()) / "waha_instagram_login.lock"

_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: Dict[str, threading.Lock] = {}


def _get_thread_lock(resolved_path: str) -> threading.Lock:
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(resolved_path)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[resolved_path] = lock
        return lock


class CrossProcessFileLock:
    """
    Exclusive lock combining a per-path process-local threading.Lock with an
    OS-level advisory file lock (fcntl.flock on POSIX, msvcrt.locking on Windows).
    """

    def __init__(self, path: Union[str, Path]):
        self.path = Path(path)
        self._resolved = str(self.path.resolve())
        self._thread_lock = _get_thread_lock(self._resolved)
        self._fd: Optional[int] = None
        self._acquired = False

    def try_acquire(self) -> bool:
        """Attempts a non-blocking exclusive acquire; returns True on success."""
        if self._acquired:
            return True

        if not self._thread_lock.acquire(blocking=False):
            return False

        fd: Optional[int] = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self._resolved, os.O_CREAT | os.O_RDWR, 0o666)
            if os.name == "nt":
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fd = fd
            self._acquired = True
            return True
        except OSError:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            self._thread_lock.release()
            return False
        except Exception:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            self._thread_lock.release()
            raise

    def acquire(self, timeout: float = 30.0) -> bool:
        """Polls try_acquire() up to timeout seconds; returns True if acquired."""
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if self.try_acquire():
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def release(self) -> None:
        """Releases the OS file lock and process-local thread lock if held."""
        if not self._acquired:
            return
        fd = self._fd
        self._fd = None
        self._acquired = False
        try:
            if fd is not None:
                try:
                    if os.name == "nt":
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                try:
                    os.close(fd)
                except OSError:
                    pass
        finally:
            try:
                self._thread_lock.release()
            except RuntimeError:
                pass

    def __enter__(self) -> "CrossProcessFileLock":
        if not self.acquire():
            raise TimeoutError(f"Timed out waiting for lock: {self.path}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()
