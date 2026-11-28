"""Where Toonix keeps its files (Fase M4).

- Program files (code, client, models, plugins, .env): next to the code, `app_root()`, no longer the current folder.
- User data (projects, settings, jobs) and logs: a per-user folder that survives reinstalls and is writable even
  when the program sits in a read-only place: Windows `%LOCALAPPDATA%\\Toonix`, Linux `$XDG_DATA_HOME/toonix`
  (`~/.local/share/toonix`), elsewhere `~/.toonix`.
- Old installs kept data in `<app_root>/data`. `migrate_legacy()` COPIES it once (never moves or deletes it),
  checks every copy with SHA-256, never overwrites a file that already exists in the new folder, and writes the
  marker `.migrated-from` only when everything checked out. Any problem: keep using the old folder this run.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path

log = logging.getLogger("toonix.paths")
MARKER = ".migrated-from"


def app_root() -> Path:
    return Path(__file__).resolve().parents[1]


def is_frozen() -> bool:
    """True inside a packaged build (PyInstaller): the program folder may be read-only (Program Files)."""
    return bool(getattr(sys, "frozen", False))


def models_root() -> Path:
    """AI models (~200 MB+, downloaded on demand). Source checkout: <app>/models as always; packaged: per-user."""
    return (user_data_root() if is_frozen() else app_root()) / "models"


def plugins_root() -> Path:
    """User-installed plugins: same rule as the models."""
    return (user_data_root() if is_frozen() else app_root()) / "plugins"


def user_data_root() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Toonix"
    if sys.platform.startswith("linux"):
        return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "toonix"
    return Path.home() / ".toonix"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def migrate_legacy(old: Path, new: Path) -> Path:
    """Return the data folder to use: `new`, after copying `old` into it once if needed."""
    if (new / MARKER).is_file() or not old.is_dir():
        return new
    copied = kept = 0
    try:
        for src in sorted(p for p in old.rglob("*") if p.is_file()):
            dst = new / src.relative_to(old)
            source_hash = _sha256(src)
            if dst.exists():                                      # never overwrite what is already there
                if _sha256(dst) != source_hash:
                    kept += 1
                    log.warning("Data migration: %s already exists in the new folder and differs; kept it", dst)
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".toonix-copy")
            shutil.copy2(src, tmp)                                 # copy2 keeps owner-only modes (secrets file)
            if _sha256(tmp) != source_hash:
                tmp.unlink(missing_ok=True)
                raise OSError(f"copy of {src.name} does not match the original")
            os.replace(tmp, dst)
            copied += 1
        (new / MARKER).write_text(json.dumps({"from": str(old), "at": time.time(), "copied": copied,
                                              "kept_existing": kept}), encoding="utf-8")
    except OSError as exc:
        log.error("Data migration to %s failed (%s); still using %s. Nothing was deleted.", new, exc, old)
        return old
    log.warning("Data copied from %s to %s (%d files, verified). The old folder was kept.", old, new, copied)
    return new
