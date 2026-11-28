"""`python -m toonix` or `toonix-server`."""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import urllib.request


def _toonix_running(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=2) as response:
            return json.load(response).get("status") == "ok"
    except Exception:
        return False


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

    if _port_busy(browse_host, settings.port):
        if _toonix_running(url):
            log.info("Toonix is already running at %s", url)
            if "--window" in sys.argv[1:]:
                from .desktop import open_window
                from .paths import user_data_root
                if open_window(url, user_data_root() / "webview"):
                    return 0
                open_browser = True
            if open_browser:
                import webbrowser
                webbrowser.open(url)
            return 0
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
