"""One Toonix server per data folder.

Two launches seconds apart (a double click on the icon) both passed the old "is the port busy?" check, because the
first server binds its port only after its start-up work. The second one then ran its own start-up on the same data
folder (chapter recovery included), failed to bind without a word in toonix.log, and still opened a window on the
FIRST server. Closing the first window stopped that server and left the other window on "Failed to fetch".

The lock is an OS file lock: it is taken before any start-up work and the OS drops it when the process ends, even
after a crash, so a stale lock file never blocks the next start.
"""
from __future__ import annotations

import json
import logging
import sys
import time
import urllib.request
from pathlib import Path

log = logging.getLogger("toonix.instance")
LOCK_NAME = "toonix.lock"


class InstanceLock:
    def __init__(self, folder: Path) -> None:
        self.path = Path(folder) / LOCK_NAME
        self._file = None

    def acquire(self) -> bool:
        """True if this process now owns the data folder; False if another Toonix holds it."""
        if self._file is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.path, "a+b")
        try:
            if sys.platform == "win32":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self._file = f
        return True

    def release(self) -> None:
        f, self._file = self._file, None
        if f is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            f.close()


def server_ready(url: str, timeout: float = 2) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=timeout) as response:
            return json.load(response).get("status") == "ok"
    except Exception:
        return False


def wait_until_ready(url: str, timeout: float, is_ready=server_ready, sleep=time.sleep, clock=time.monotonic) -> bool:
    """Poll /api/health with growing pauses (0.25 s up to 2 s) until it answers or `timeout` seconds pass."""
    end, delay = clock() + timeout, 0.25
    while True:
        if is_ready(url):
            return True
        if clock() >= end:
            return False
        sleep(delay)
        delay = min(delay * 1.5, 2.0)


def _ask_focus(url: str) -> dict:
    request = urllib.request.Request(f"{url}/api/window/focus", data=b"", method="POST")
    with urllib.request.urlopen(request, timeout=3) as response:
        return json.load(response)


def focus_running(url: str, timeout: float = 90.0, ask=_ask_focus, sleep=time.sleep, clock=time.monotonic) -> bool:
    """Ask the running Toonix to bring its own window to the front. False if it has no window (or is too old).
    Its server answers before its window appears: while that window is still coming, wait for it (up to `timeout`)
    instead of opening a second window on the same server."""
    end = clock() + timeout
    while True:
        try:
            answer = ask(url)
        except Exception:
            return False
        if answer.get("focused"):
            return True
        if not answer.get("pending") or clock() >= end:
            return False
        sleep(0.5)
