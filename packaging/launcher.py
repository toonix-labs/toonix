"""Entry point of the packaged app (Toonix.exe). Fase M10a2.

    Toonix.exe                 own window (same as `python -m toonix --window`)
    Toonix.exe --setup-models  download/verify the AI models into the user folder, then exit (used by the installer)
    Toonix.exe --browser       server + default browser, no window
    Toonix.exe --wait-pid N    first wait for process N to end (restart after a differential update)
"""
import os
import sys
import time

WAIT_PID_SECONDS = 120


def wait_pid(argv: list) -> None:
    """--wait-pid N (a restart after an update): wait until process N has ended, then start normally."""
    if "--wait-pid" not in argv:
        return
    i = argv.index("--wait-pid")
    try:
        pid = int(argv[i + 1])
    except (IndexError, ValueError):
        pid = 0
    del argv[i:i + 2]
    if pid <= 0:
        return
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x00100000, False, pid)          # SYNCHRONIZE
        if handle:
            k32.WaitForSingleObject(handle, WAIT_PID_SECONDS * 1000)
            k32.CloseHandle(handle)
        return
    end = time.monotonic() + WAIT_PID_SECONDS
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.1)


def run() -> int:
    wait_pid(sys.argv)
    args = sys.argv[1:]
    if "--setup-models" in args:
        from toonix.setup_models import main as setup_models
        return setup_models()
    if "--browser" in args:
        os.environ.setdefault("TOONIX_OPEN_BROWSER", "1")
    elif "--window" not in args:
        sys.argv.append("--window")
    from toonix.__main__ import main
    return main()


if __name__ == "__main__":
    sys.exit(run())
