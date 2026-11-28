"""Entry point of the packaged app (Toonix.exe). Fase M10a2.

    Toonix.exe                 own window (same as `python -m toonix --window`)
    Toonix.exe --setup-models  download/verify the AI models into the user folder, then exit (used by the installer)
    Toonix.exe --browser       server + default browser, no window
"""
import os
import sys


def run() -> int:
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
