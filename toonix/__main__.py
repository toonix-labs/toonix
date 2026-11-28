"""`python -m toonix` or `toonix-server`."""
from __future__ import annotations

import os
import socket
import sys
import threading
import time


from .instance import server_ready as _toonix_running

OTHER_START_WAIT = 120.0   # a second launch waits this long for the first one to finish starting (models, WebView2)


def _port_busy(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        return sock.connect_ex((host, port)) == 0


def _open_browser_when_ready(url: str) -> None:
    def wait_and_open() -> None:
        import webbrowser
        for _ in range(120):
            if _toonix_running(url):
                webbrowser.open(url)
                return
            time.sleep(0.5)
    threading.Thread(target=wait_and_open, daemon=True, name="toonix-open-browser").start()


def main() -> int:
    from .config import Settings
    settings = Settings.from_env()
    from .logging_setup import setup_logging
    setup_logging(settings)
    import logging
    log = logging.getLogger("toonix")
    browse_host = "127.0.0.1" if settings.host in {"0.0.0.0", "::"} else settings.host
    url = f"http://{browse_host}:{settings.port}"
    open_browser = os.environ.get("TOONIX_OPEN_BROWSER", "").strip().lower() in {"1", "true", "yes", "on"}

    from .instance import InstanceLock, wait_until_ready
    lock = InstanceLock(settings.data_dir)
    if not lock.acquire():                           # another Toonix owns this data folder (maybe still starting)
        log.info("Another Toonix is starting or running with this data folder; waiting for it at %s", url)
        started = time.monotonic()
        if not wait_until_ready(url, OTHER_START_WAIT):
            log.error("The Toonix that is already open did not answer at %s within %.0f s; not starting a second "
                      "one on the same data.", url, OTHER_START_WAIT)
            from .desktop import _tell_user
            _tell_user("O Toonix já está aberto, mas não respondeu.\n"
                       "Feche-o (ou reinicie o computador) e abra de novo.")
            return 1
        log.info("The open Toonix answered after %.1f s", time.monotonic() - started)
        return _use_running(url, open_browser, log)
    try:
        if _settle_patch(log):                       # files put back: this process already loaded newer code
            from pathlib import Path

            from .update import relaunch_after_exit
            relaunch_after_exit(Path(sys.executable))
            return 0
        return _serve(settings, url, browse_host, open_browser, log)
    finally:
        lock.release()


def _settle_patch(log) -> bool:
    """Finish or undo a differential update (toonix/patcher.py) before anything else runs. True = files restored."""
    if not (getattr(sys, "frozen", False) and sys.platform == "win32"):
        return False
    from pathlib import Path

    from . import patcher
    try:
        outcome = patcher.recover(Path(sys.executable).resolve().parent)
    except Exception:
        log.exception("Could not check the last differential update")
        return False
    if outcome == "pending":
        log.info("First starts of a patched version: the previous files are kept until it has stayed up")
    elif outcome == "failed":
        log.error("A differential update could not be undone; reinstall Toonix with the full installer")
    elif outcome:
        log.warning("Differential update: %s", outcome)
    return outcome == "rolled_back"


def _use_running(url: str, open_browser: bool, log) -> int:
    """This launch is a second click: show the Toonix that is already open instead of starting another one."""
    from .instance import focus_running
    if focus_running(url):
        log.info("Toonix is already running at %s; brought its window to the front", url)
        return 0
    log.info("Toonix is already running at %s", url)
    if "--window" in sys.argv[1:]:                   # it has no window of its own (server or browser mode)
        from .desktop import open_window
        from .paths import user_data_root
        if open_window(url, user_data_root() / "webview"):
            return 0
        open_browser = True
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    return 0


def _serve(settings, url: str, browse_host: str, open_browser: bool, log) -> int:
    if _port_busy(browse_host, settings.port):
        if _toonix_running(url):                     # another data folder or an older Toonix without the lock
            return _use_running(url, open_browser, log)
        log.error("Port %d is used by another program. Set TOONIX_PORT to a free port (for example in .env).",
                  settings.port)
        return 1

    if "--window" in sys.argv[1:]:                     # own desktop window (pywebview); browser if it fails
        log.info("Listening on %s (desktop window)", url)
        from .desktop import run_window
        return run_window(settings, url, _toonix_running)

    try:
        import uvicorn
        log.info("Listening on %s", url)
        if open_browser:
            _open_browser_when_ready(url)
        if "--dev" in sys.argv[1:]:
            # Development: the backend restarts when a .py file in toonix/ changes; client/ needs only F5.
            log.warning("DEV MODE: saving a .py file restarts the server; a running chapter comes back as "
                        "'interrupted' (resume it in the app; finished pages are not redone).")
            uvicorn.run("toonix.api.app:create_app", factory=True, reload=True, reload_dirs=["toonix"],
                        host=settings.host, port=settings.port, log_config=None)
        else:
            from .api.app import create_app
            uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_config=None)
    except OSError as exc:
        log.error("Could not bind %s:%d (%s). Set TOONIX_PORT to a free port.", settings.host, settings.port, exc)
        return 1
    except Exception:
        log.exception("Fatal error during startup")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
