"""One Toonix per data folder; the server comes back if it stops under an open window; its messages reach the log.

Regression for "Cannot reach the Toonix server (Failed to fetch)": a second launch used to start a second server on
the same data, fail to bind silently, and open a window on the first server, which died with the first window.
"""
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from toonix import desktop, instance
from toonix.config import Settings

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _health(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def test_lock_is_exclusive_and_released(tmp_path):
    first, second = instance.InstanceLock(tmp_path), instance.InstanceLock(tmp_path)
    assert first.acquire() and first.acquire()           # owning it twice is fine
    assert not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_lock_is_held_against_another_process(tmp_path):
    lock = instance.InstanceLock(tmp_path)
    assert lock.acquire()
    code = ("import sys; from toonix.instance import InstanceLock; "
            f"sys.exit(0 if InstanceLock(r'{tmp_path}').acquire() else 7)")
    try:
        assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, timeout=60).returncode == 7
    finally:
        lock.release()
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, timeout=60).returncode == 0


def test_wait_until_ready_backs_off_and_gives_up():
    now, pauses, answers = [0.0], [], iter([False, False, False, True])

    def sleep(seconds):
        pauses.append(seconds)
        now[0] += seconds

    assert instance.wait_until_ready("u", 30, is_ready=lambda u: next(answers), sleep=sleep, clock=lambda: now[0])
    assert pauses == [0.25, 0.375, 0.5625]                # growing pauses
    now[0], pauses[:] = 0.0, []
    assert not instance.wait_until_ready("u", 20, is_ready=lambda u: False, sleep=sleep, clock=lambda: now[0])
    assert max(pauses) == 2.0 and now[0] >= 20            # capped pause, bounded wait


def test_two_launches_at_once_start_one_server_on_the_data(tmp_path):
    port = _free_port()
    env = {**os.environ, "TOONIX_PORT": str(port), "TOONIX_DATA_DIR": str(tmp_path / "data"),
           "TOONIX_LOG_DIR": str(tmp_path / "logs"), "TOONIX_OPEN_BROWSER": "0"}
    first = subprocess.Popen([sys.executable, "-m", "toonix"], cwd=ROOT, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(0.3)                                    # the old race: the first one has not bound its port yet
        second = subprocess.run([sys.executable, "-m", "toonix"], cwd=ROOT, env=env, timeout=150,
                                capture_output=True, text=True)
        assert second.returncode == 0
        assert _health(f"http://127.0.0.1:{port}")         # the first one is still the server
        log = (tmp_path / "logs" / "toonix.log").read_text(encoding="utf-8")
        assert log.count(" ready: ") == 1                  # start-up work (chapter recovery...) ran only once
        assert "Another Toonix is starting or running with this data folder" in log
        assert "error while attempting to bind" not in log
        assert "Uvicorn running on" in log                 # the HTTP server's own messages reach toonix.log
    finally:
        first.terminate()
        first.wait(30)


def test_server_comes_back_after_an_unexpected_stop(tmp_path, monkeypatch):
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    server = desktop._Server(Settings(port=port, data_dir=tmp_path / "data", log_dir=tmp_path / "logs"))
    server.start()
    try:
        assert server.wait_started(60) and _health(url)
        server.supervise()
        first = server.thread
        server.server.should_exit = True                   # the server stops without anyone asking
        first.join(15)
        end = time.monotonic() + 60
        while time.monotonic() < end and not (server.thread is not first and _health(url)):
            time.sleep(0.2)
        assert server.restarts == 1 and _health(url)
    finally:
        server.stop()
    assert not _health(url) and server.done.is_set()


def test_window_focus_route(tmp_path, monkeypatch):
    from toonix.api.app import create_app
    client = TestClient(create_app(Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")),
                        base_url="http://127.0.0.1")
    monkeypatch.setattr(desktop, "_window", None)
    monkeypatch.setattr(desktop, "_window_coming", False)
    assert client.post("/api/window/focus").json() == {"focused": False, "pending": False}   # server/browser mode

    calls = []

    class Window:
        on_top = False
        events = SimpleNamespace(shown=threading.Event())
        def restore(self): calls.append("restore")
        def show(self): calls.append("show")

    monkeypatch.setattr(desktop, "_window_coming", True)                  # server up, window not created yet
    assert client.post("/api/window/focus").json() == {"focused": False, "pending": True}
    window = Window()
    monkeypatch.setattr(desktop, "_window", window)                       # created, not shown yet
    assert client.post("/api/window/focus").json() == {"focused": False, "pending": True}
    assert calls == []
    window.events.shown.set()
    assert client.post("/api/window/focus").json() == {"focused": True, "pending": False}
    assert calls == ["restore", "show"]


def test_second_launch_waits_for_a_window_still_coming():
    answers = iter([{"focused": False, "pending": True}, {"focused": False, "pending": True}, {"focused": True}])
    pauses = []
    assert instance.focus_running("u", ask=lambda url: next(answers), sleep=pauses.append, clock=lambda: 0)
    assert pauses == [0.5, 0.5]
    # no window coming (server/browser mode): no waiting; too old to answer: no waiting
    assert not instance.focus_running("u", ask=lambda url: {"focused": False}, sleep=pauses.append)
    def old(url): raise OSError("404")
    assert not instance.focus_running("u", ask=old, sleep=pauses.append)
    # a window that never appears: give up at the timeout
    now = iter(range(0, 1000, 10))
    assert not instance.focus_running("u", timeout=30, ask=lambda url: {"pending": True}, sleep=lambda s: None,
                                      clock=lambda: next(now))
    assert pauses == [0.5, 0.5]


def test_phone_cannot_reach_the_window_route():
    from toonix.api.mobile import ALWAYS_BLOCKED, _under
    assert _under("/api/window/focus", ALWAYS_BLOCKED)


def test_server_messages_use_the_toonix_log_handlers(tmp_path):
    from toonix.logging_setup import setup_logging
    setup_logging(Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs"))
    toonix_handlers = logging.getLogger("toonix").handlers
    server_log = logging.getLogger("uvicorn")
    assert toonix_handlers and all(h in server_log.handlers for h in toonix_handlers)
    assert server_log.propagate is False and logging.getLogger("uvicorn.access").propagate is False
