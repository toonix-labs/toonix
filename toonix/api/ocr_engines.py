"""OCR engines (Settings -> OCR): which text readers exist, which one is selected, and the optional EasyOCR install.

  GET  /api/ocr/engines                   [{id, name, installed, note}], selected, loaded, install state
  POST /api/ocr/engines/easyocr/install   installs EasyOCR (+ PyTorch for CPU) into this Python, in the background

The selection itself is the runtime setting `ocr_engine` (POST /api/settings). RapidOCR (PaddleOCR models, ONNX)
ships with Toonix and stays the default; EasyOCR is never installed or selected without the user asking.
Only a fixed pip command runs here: no user input reaches it.
"""
from __future__ import annotations

import importlib
import logging
import subprocess
import sys
import threading
from collections import deque

from fastapi import FastAPI

from ..config import Settings
from ..core.ocr import TextReader
from ..errors import ConflictError

log = logging.getLogger("toonix.ocr")

# PyTorch from PyPI is CPU-only on Windows; on Linux the default wheel bundles CUDA (~2 GB), so the CPU index is used.
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"


def install_commands(platform: str = sys.platform) -> list[list[str]]:
    pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"]
    first = [pip + ["torch", "torchvision", "--index-url", TORCH_CPU_INDEX]] if platform.startswith("linux") else []
    return first + [pip + ["easyocr"]]


class EasyOcrInstaller:
    def __init__(self) -> None:
        self.state = "idle"            # idle | installing | done | error
        self.error: str | None = None
        self.log: deque[str] = deque(maxlen=12)
        self._lock = threading.Lock()

    def to_dict(self) -> dict:
        return {"state": self.state, "error": self.error, "log": list(self.log)}

    def start(self) -> dict:
        with self._lock:
            if self.state == "installing":
                raise ConflictError("EasyOCR is already being installed.")
            self.state, self.error = "installing", None
            self.log.clear()
        threading.Thread(target=self._run, daemon=True, name="toonix-easyocr-install").start()
        return self.to_dict()

    def _run(self) -> None:
        try:
            for command in install_commands():
                log.info("Installing: %s", " ".join(command[3:]))
                proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace")
                for line in proc.stdout:
                    if line.strip():
                        self.log.append(line.rstrip()[:300])
                if proc.wait() != 0:
                    raise RuntimeError(f"pip exited with code {proc.returncode}: {self.log[-1] if self.log else ''}")
            importlib.invalidate_caches()
            if not TextReader.easyocr_available():
                raise RuntimeError("pip finished but easyocr cannot be imported.")
            self.state = "done"
            log.info("EasyOCR installed")
        except Exception as exc:                       # shown in Settings; the default engine keeps working
            self.state, self.error = "error", str(exc)[:500]
            log.warning("EasyOCR install failed: %s", exc)


def register_ocr_engines(app: FastAPI, reader: TextReader, settings: Settings) -> None:
    installer = EasyOcrInstaller()

    @app.get("/api/ocr/engines")
    def engines():
        return {"engines": [
            {"id": "rapidocr", "name": "RapidOCR (PaddleOCR PP-OCRv6 models)", "installed": TextReader.available(),
             "note": "Built in. ONNX on the CPU."},
            {"id": "easyocr", "name": "EasyOCR", "installed": TextReader.easyocr_available(),
             "note": "Optional. PyTorch on the CPU: about 250 MB to download (more on disk) plus its models, "
                     "downloaded on first use."},
        ], "selected": reader.engine, "loaded": reader.loaded, "install": installer.to_dict()}

    @app.post("/api/ocr/engines/easyocr/install", status_code=202)
    def install_easyocr():
        if TextReader.easyocr_available():
            return {"install": {"state": "done", "error": None, "log": ["EasyOCR is already installed."]}}
        from ..paths import is_frozen
        if is_frozen():                     # no pip inside the packaged app; RapidOCR (built in) keeps working
            raise ConflictError("EasyOCR cannot be installed in this version of Toonix. RapidOCR (built in) is used.")
        return {"install": installer.start()}
