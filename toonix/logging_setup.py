"""Console + rotating-file logging. Safe to call more than once."""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from .config import Settings

_FMT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(settings: Settings) -> None:
    root = logging.getLogger("toonix")
    if getattr(root, "_toonix_configured", False):
        return
    root.setLevel(settings.log_level)
    root.propagate = False
    fmt = logging.Formatter(_FMT)

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(fmt)
    root.addHandler(console)

    try:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        # utf-8 explicitly: avoids the Windows 'charmap' codec crash seen in the old app
        fh = RotatingFileHandler(settings.log_dir / "toonix.log", maxBytes=5_000_000,
                                 backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError as exc:  # read-only dir etc: keep running with console only
        root.warning("File logging disabled: %s", exc)
    root._toonix_configured = True  # type: ignore[attr-defined]
