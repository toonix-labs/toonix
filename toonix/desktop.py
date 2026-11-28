"""Toonix in its own window (Fase M7): `python -m toonix --window`.

The server runs in a background thread (same `create_app` as always) and pywebview shows it in a native window:
WebView2 (Edge Chromium) on Windows, GTK/WebKit or Qt on Linux. No browser tab, no address bar. Closing the window
stops the server.

If the window cannot open (pywebview missing, no WebView2 runtime, no GTK/Qt on Linux), Toonix logs why and opens
the default browser instead, exactly like before: the app keeps working.

If the window toolkit dies inside its own thread (seen: a .NET exception in WinForms), `webview.start` never returns.
A watchdog waits for the window's `shown` event; without it in WINDOW_TIMEOUT seconds Toonix logs the error, tells
the user, stops the server and ends the process, so no server is left running without a window (Fase M11a).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
import webbrowser

log = logging.getLogger("toonix.desktop")
WINDOW_TIMEOUT = float(os.environ.get("TOONIX_WINDOW_TIMEOUT") or 90)   # WebView2's first start can be slow
_hard_exit = os._exit          # the GUI thread is stuck, so a normal exit would wait for it forever


def _tell_user(text: str) -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "Toonix", 0x10)   # MB_ICONERROR
        except Exception:
            pass


def _watch(window, on_failure) -> None:
    def watchdog():
        if window.events.shown.wait(WINDOW_TIMEOUT):
            return
        log.error("The Toonix window did not appear within %.0f s; stopping Toonix.", WINDOW_TIMEOUT)
        try:
            if on_failure:
                on_failure()
            _tell_user("O Toonix não conseguiu abrir a janela e foi fechado.\n"          # PT-BR: default UI language
                       "Detalhes: toonix.log, na pasta logs em %LOCALAPPDATA%\\Toonix.")
        finally:
            _hard_exit(3)
    threading.Thread(target=watchdog, daemon=True, name="toonix-window-watchdog").start()


CLOSE_SAVE_TIMEOUT = 5.0     # longest wait for the project's exit save before the window closes anyway
# The page's own exit save (client/modules/project-session.js, "pagehide"), then one more request to our server so
# the save request is already in flight when the window and the server stop.
_PAGEHIDE_JS = """(async () => {
  window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false }));
  try { await fetch("/api/health", { cache: "no-store" }); } catch (e) { /* closing anyway */ }
  return true;
})()"""


def _home_if_none(create_file_dialog):
    """pywebview's GTK Save dialog starts in the XDG Downloads folder; when that folder is not configured GLib gives
    None and GTK raises TypeError: no dialog opened and WebKit saved the ZIP in the home folder without telling the
    user where. Open the dialog in the home folder then."""
    def wrapper(self, dialog_type, directory, *args, **kwargs):
        return create_file_dialog(self, dialog_type, directory or os.path.expanduser("~"), *args, **kwargs)
    return wrapper


def _exit_save_on_close(window, timeout: float = CLOSE_SAVE_TIMEOUT):
    """GTK/WebKit closes the page without a `pagehide` event, so the project's exit save never ran and the next start
    reported "not closed normally". On the first X: keep the window, run the page's exit save (bounded wait), close.
    The `closing` handler runs on the GTK thread, where evaluate_js would wait forever: the work runs in a thread."""
    state = {"stage": "open"}

    def save_then_close():
        done = threading.Event()
        try:
            window.evaluate_js(_PAGEHIDE_JS, callback=lambda _result: done.set())
            if not done.wait(timeout):
                log.warning("The project's exit save did not finish in %.0f s; closing anyway.", timeout)
        except Exception:
            log.warning("The project's exit save could not run; the last autosave is kept.", exc_info=True)
        finally:
            state["stage"] = "closing"
            window.destroy()

    def on_closing():
        if state["stage"] == "closing":
            return None                                    # our own destroy(): let it close
        if state["stage"] == "open":
            state["stage"] = "saving"
            threading.Thread(target=save_then_close, daemon=True, name="toonix-exit-save").start()
        return False                                       # keep the window until the exit save ran

    return on_closing


def _linux_gtk_fixes(window) -> None:
    """Linux GTK window only (Windows/WebView2 and Qt unchanged)."""
    if sys.platform == "win32" or os.environ.get("PYWEBVIEW_GUI", "").lower() == "qt":
        return
    try:
        from webview.platforms import gtk
    except (ImportError, ValueError) as exc:               # no GTK/WebKit: pywebview tries Qt or the browser opens
        log.info("GTK window fixes skipped (%s).", exc)
        return
    # shortcut: patches pywebview 6.2.1 internals; drop when pywebview handles a missing Downloads folder itself
    gtk.BrowserView.create_file_dialog = _home_if_none(gtk.BrowserView.create_file_dialog)
    window.events.closing += _exit_save_on_close(window)


def open_window(url: str, storage_dir, on_failure=None) -> bool:
    """Show Toonix in a native window until the user closes it. False if no window could be opened.
    If the window never appears, `on_failure` runs (stop the server) and the process ends with code 3."""
    try:
        import webview
    except ImportError as exc:
        log.error("Desktop window unavailable (pywebview is not installed: %s); opening the browser instead.", exc)
        return False
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True        # chapter export, diagnostics report (Ctrl+Shift+L)
        window = webview.create_window("Toonix", url, width=1440, height=900, min_size=(960, 600))
        _watch(window, on_failure)
        _linux_gtk_fixes(window)
        # Windows: only Edge Chromium (WebView2). The old MSHTML fallback cannot run the editor.
        gui = "edgechromium" if sys.platform == "win32" else None
        from .paths import app_root
        # WinForms (Windows) only accepts .ico: a .png crashes its UI thread and no window opens
        icon = app_root() / "client" / ("icon.ico" if sys.platform == "win32" else "icon.png")
        webview.start(gui=gui, private_mode=False, storage_path=str(storage_dir),   # keeps localStorage
                      icon=str(icon) if icon.is_file() else None)
        return True
    except Exception as exc:                               # no WebView2 / GTK / Qt, display missing, ...
        log.error("Desktop window could not start (%s); opening the browser instead.", exc)
        return False


def wait_forever(thread: threading.Thread) -> None:
    while thread.is_alive():
        thread.join(0.5)


def run_window(settings, url: str, is_ready) -> int:
    import uvicorn

    from .api.app import create_app
    from .paths import user_data_root

    server = uvicorn.Server(uvicorn.Config(create_app(settings), host=settings.host, port=settings.port,
                                           log_config=None))
    thread = threading.Thread(target=server.run, daemon=True, name="toonix-server")
    thread.start()
    for _ in range(240):
        if is_ready(url) or not thread.is_alive():
            break
        time.sleep(0.25)
    if not thread.is_alive():
        log.error("The Toonix server stopped during start-up (see the messages above).")
        return 1
    def stop_server() -> None:
        server.should_exit = True
        thread.join(timeout=15)

    try:
        if not open_window(url, user_data_root() / "webview", on_failure=stop_server):
            webbrowser.open(url)
            log.warning("Toonix is running at %s. Keep this window open; press Ctrl+C to stop.", url)
            wait_forever(thread)
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        thread.join(timeout=15)
    return 0
