"""GET /api/diagnostics: one technical report for support (Ctrl+Shift+L in the app).

Never contains API keys: provider keys live in the OS vault and are not read here, and the log tail is passed
through `redact()` (key-shaped tokens, Authorization headers) before it leaves the process. The user's home folder
is shown as `~`.
"""
from __future__ import annotations

import platform
import re
import sys
from collections import deque
from importlib import metadata
from pathlib import Path

from fastapi import FastAPI

from .. import __version__

PACKAGES = ("fastapi", "uvicorn", "numpy", "opencv-python-headless", "onnxruntime", "onnxruntime-gpu", "rapidocr",
            "ctranslate2", "sentencepiece", "pillow", "psutil", "keyring", "easyocr")
LOG_LINES = 200

_SECRETS = [
    re.compile(r"(?i)(authorization|x-api-key|x-goog-api-key|api[_-]?key|token|secret|password)(\"?\s*[:=]\s*\"?)"
               r"(bearer\s+)?[^\s\"',}]+"),
    re.compile(r"\b(sk-[A-Za-z0-9_\-]{8,}|sk-ant-[A-Za-z0-9_\-]{8,}|nvapi-[A-Za-z0-9_\-]{8,}|AIza[0-9A-Za-z_\-]{20,}"
               r"|gsk_[A-Za-z0-9]{8,}|hf_[A-Za-z0-9]{8,})"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"),
]


def redact(text: str) -> str:
    text = _SECRETS[0].sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text)
    for pattern in _SECRETS[1:]:
        text = pattern.sub("[redacted]", text)
    home = str(Path.home())
    return text.replace(home, "~").replace(home.replace("\\", "/"), "~")


def _versions() -> dict:
    out = {}
    for name in PACKAGES:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return out


def _models(settings) -> list[dict]:
    files = [settings.lama_model, settings.bubble_model]
    translate = Path(settings.lama_model).parent / "translate"
    if translate.is_dir():
        files += sorted(p for p in translate.iterdir() if p.is_dir())
    out = []
    for path in files:
        path = Path(path)
        size = (sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir()
                else path.stat().st_size if path.is_file() else 0)
        out.append({"name": path.name, "present": path.exists(), "mb": round(size / 1_048_576, 1)})
    return out


def _log_tail(settings) -> list[str]:
    path = Path(settings.log_dir) / "toonix.log"
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            return [redact(line.rstrip("\n")) for line in deque(handle, maxlen=LOG_LINES)]
    except OSError:
        return []


def register_diagnostics(app: FastAPI, settings, pipe, batches, runtime) -> None:
    @app.get("/api/diagnostics")
    def diagnostics():
        from ..core.runtime import process_memory_mb
        return {
            "toonix": __version__,
            "system": {"os": platform.platform(), "machine": platform.machine(), "python": sys.version.split()[0]},
            "folders": {"data": redact(str(Path(settings.data_dir).resolve())),
                        "logs": redact(str(Path(settings.log_dir).resolve()))},
            "packages": _versions(),
            "engine": pipe.describe(),
            "models": _models(settings),
            "chapters": batches.status_counts(),
            "memory_mb": process_memory_mb(),
            "settings": dict(runtime.values),     # preferences only; keys are never stored there
            "log_tail": _log_tail(settings),
        }
