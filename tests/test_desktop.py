"""Fase M7: own window with pywebview; when it cannot open, the browser is used and the server keeps running."""
import builtins
import socket
import threading
import urllib.request

from toonix import desktop
from toonix.config import Settings


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def test_open_window_reports_failure_when_pywebview_is_missing(monkeypatch, tmp_path):
    real_import = builtins.__import__

    def no_webview(name, *args, **kwargs):
        if name == "webview":
            raise ImportError("not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_webview)
    assert desktop.open_window("http://127.0.0.1:1", tmp_path) is False


def _run(monkeypatch, tmp_path, window_ok: bool):
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    settings = Settings(port=port, data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    seen = {}

    def fake_window(u, storage, on_failure=None):
        seen["window"] = _ready(u)               # the server answers while the window is open
        return window_ok

    def fake_wait(thread):
        seen["wait"] = thread.is_alive()

    monkeypatch.setattr(desktop, "open_window", fake_window)
    monkeypatch.setattr(desktop, "wait_forever", fake_wait)
    monkeypatch.setattr(desktop.webbrowser, "open", lambda u: seen.setdefault("browser", u))
    assert desktop.run_window(settings, url, _ready) == 0
    return url, seen


def test_window_closed_stops_the_server(monkeypatch, tmp_path):
    url, seen = _run(monkeypatch, tmp_path, window_ok=True)
    assert seen == {"window": True}              # no browser
    assert not _ready(url)                       # closing the window stopped the server


def test_window_failure_falls_back_to_the_browser(monkeypatch, tmp_path):
    url, seen = _run(monkeypatch, tmp_path, window_ok=False)
    assert seen["browser"] == url and seen["wait"] is True


class _FakeWebview:
    """pywebview stand-in: the window shows (or never does, like a GUI thread that died) and start() blocks."""

    def __init__(self, shows: bool):
        import threading
        self.shows, self.release, self.settings = shows, threading.Event(), {}
        self.window = None

    def create_window(self, *args, **kwargs):
        import threading
        from types import SimpleNamespace
        self.window = SimpleNamespace(events=SimpleNamespace(shown=threading.Event()))
        return self.window

    def start(self, **kwargs):
        if self.shows:
            self.window.events.shown.set()
            return                                  # the user closed the window
        self.release.wait(10)                       # stuck GUI thread


def _with_fake_webview(monkeypatch, fake, exits):
    import sys
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(desktop, "WINDOW_TIMEOUT", 0.5)
    monkeypatch.setattr(desktop, "_tell_user", lambda text: None)
    monkeypatch.setattr(desktop, "_hard_exit", lambda code: (exits.append(code), fake.release.set()))


def test_window_that_never_appears_stops_the_server_and_ends_the_process(monkeypatch, tmp_path):
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    exits, fake = [], _FakeWebview(shows=False)
    _with_fake_webview(monkeypatch, fake, exits)
    settings = Settings(port=port, data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    desktop.run_window(settings, url, _ready)
    assert exits == [3]                              # process would end with code 3
    assert not _ready(url)                           # and no server is left running


def test_window_that_appears_is_not_killed_by_the_watchdog(monkeypatch, tmp_path):
    exits, fake = [], _FakeWebview(shows=True)
    _with_fake_webview(monkeypatch, fake, exits)
    assert desktop.open_window("http://127.0.0.1:1", tmp_path) is True
    import time
    time.sleep(1.0)                                  # longer than WINDOW_TIMEOUT
    assert exits == []


def test_gtk_save_dialog_starts_in_home_when_downloads_folder_is_not_configured():
    calls = []
    wrapped = desktop._home_if_none(lambda self, kind, directory, *rest: calls.append(directory))
    wrapped(None, "save", None, False, "chapter.zip", ())
    wrapped(None, "save", "/home/u/Downloads", False, "chapter.zip", ())
    assert calls == [desktop.os.path.expanduser("~"), "/home/u/Downloads"]


class _ClosingWindow:
    def __init__(self, answers=True):
        self.answers, self.scripts, self.destroyed, self.gate = answers, [], threading.Event(), threading.Event()

    def evaluate_js(self, script, callback=None):
        self.scripts.append(script)
        if self.answers:
            self.gate.wait(2)                            # the page answers when the test says so
            callback(True)

    def destroy(self):
        self.destroyed.set()


def test_x_on_gtk_runs_the_page_exit_save_once_then_closes():
    window = _ClosingWindow()
    on_closing = desktop._exit_save_on_close(window, timeout=2)
    assert on_closing() is False                 # first X: window kept while the exit save runs
    assert on_closing() is False                 # a second X meanwhile starts nothing new
    assert not window.destroyed.is_set()
    window.gate.set()
    assert window.destroyed.wait(2)
    assert len(window.scripts) == 1 and "pagehide" in window.scripts[0]
    assert on_closing() is None                  # the close coming from our destroy() goes through


def test_x_on_gtk_closes_even_if_the_page_never_answers():
    window = _ClosingWindow(answers=False)
    on_closing = desktop._exit_save_on_close(window, timeout=0.2)
    assert on_closing() is False
    assert window.destroyed.wait(2)
