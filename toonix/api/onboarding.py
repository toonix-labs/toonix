"""First-run onboarding: guided-tutorial progress and the recommended initial settings (docs/ONBOARDING.md).

  GET  /api/onboarding                  progress + whether the welcome must be shown
  POST /api/onboarding                  {"status"?, "step"?, "track"?, "welcome_seen"?}  save the tutorial progress
  GET  /api/onboarding/recommendation   this computer (RAM, CPU, GPU, disk, local models) + recommended settings
  POST /api/onboarding/preconfig        {"mode": "first_run" | "restore"}  apply the recommended settings

Kept in <data_dir>/onboarding.json, apart from app-settings.json and from the AI providers (the tutorial state is
never mixed with the NVIDIA configuration). The data folder survives updates, so the progress does too.

First run = the data folder has no trace of use yet (MARKERS). An existing installation never gets the welcome
pop-up nor the pre-configuration: its settings are the user's. The pre-configuration of a new installation only
writes settings that were never saved, once; "restore" is the user's own request (Settings or the learning centre).
Nothing here downloads a model, turns on a paid service or touches an API key.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request

from ..errors import InvalidOptionsError

log = logging.getLogger("toonix.onboarding")

STATUSES = ("not_started", "skipped", "in_progress", "completed")
TRACKS = ("full", "project", "ai", "nvidia", "editing", "export")
_STEP = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
# Files and folders that only exist after Toonix was used: their presence means "existing installation".
MARKERS = ("app-settings.json", "translate-providers.json", "translation-memory.json", "projects", "fonts", "jobs",
           "batches", "translate-usage.jsonl")
GB = 1024 ** 3


def _has_content(path: Path) -> bool:
    if path.is_file():
        return True
    try:
        return path.is_dir() and any(path.iterdir())
    except OSError:
        return False


def is_existing_install(data_dir: Path) -> bool:
    return any(_has_content(Path(data_dir) / name) for name in MARKERS)


def probe_hardware(data_dir: Path) -> dict:
    """What this computer offers. Every value may be None when the system does not tell (never raises)."""
    out = {"ram_gb": None, "ram_available_gb": None, "logical_cpus": os.cpu_count(), "physical_cpus": None,
           "gpu": "none", "gpu_name": None, "disk_free_gb": None}
    try:
        import psutil
        memory = psutil.virtual_memory()
        out["ram_gb"] = round(memory.total / GB, 1)
        out["ram_available_gb"] = round(memory.available / GB, 1)
        out["physical_cpus"] = psutil.cpu_count(logical=False)
    except Exception as exc:                       # psutil missing or blocked: recommendations fall back to safe values
        log.debug("psutil unavailable: %s", exc)
    try:
        from ..core.runtime import cuda_available
        if cuda_available():
            out["gpu"] = "cuda"
            out["gpu_name"] = "NVIDIA (CUDA)"
    except Exception as exc:
        log.debug("GPU check failed: %s", exc)
    try:
        target = Path(data_dir)
        while not target.exists() and target.parent != target:
            target = target.parent
        out["disk_free_gb"] = round(shutil.disk_usage(target).free / GB, 1)
    except OSError:
        pass
    return out


def local_models(settings) -> dict:
    """Which local models are already on disk (nothing is downloaded here)."""
    translate = Path(settings.lama_model).parent / "translate"
    argos = translate.is_dir() and any(p.is_dir() and "argos" in p.name.lower() for p in translate.iterdir())
    return {"lama": Path(settings.lama_model).is_file(), "balloon_detector": Path(settings.bubble_model).is_file(),
            "offline_translation": bool(argos)}


def recommend(hw: dict, models: dict) -> dict:
    """Balanced first settings. Unknown hardware is treated as a modest computer (never the heavy options)."""
    ram = hw.get("ram_gb")
    cpus = hw.get("logical_cpus") or 1
    small = ram is None or ram < 6 or cpus <= 2
    big = ram is not None and ram >= 16 and cpus >= 8
    profile = "eco" if small else "fast" if big else "balanced"
    reasons = [f"profile:{profile}"]
    if hw.get("gpu") == "cuda":
        reasons.append("gpu:cuda")
    idle = 120 if ram is None or ram < 8 else 300
    client = {
        "performance": profile,                       # Settings → Performance → Processing speed
        "interfaceMode": "auto",                      # import, Process chapter, review only what needs you
        "cleanStrategy": "single" if small else "joined",
        "translateEngine": "argos",                   # offline and free; its model downloads only after the user confirms
        "autoTranslate": True,
        "balloonPrefetch": False,                     # background extras stay off
        "statusPolling": False,
    }
    server = {"idle_unload_seconds": idle, "ocr_engine": "rapidocr"}
    if not models.get("offline_translation"):
        reasons.append("download:offline_translation")   # asked (with its size) the first time it is used
    return {"profile": profile, "client": client, "server": server, "reasons": reasons}


class OnboardingStore:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "onboarding.json"
        self._lock = threading.Lock()
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                raise ValueError("not an object")
            self.state = self._defaults(saved.get("install") == "existing")
            self.state.update({k: v for k, v in saved.items() if k in self.state})
            self._sanitise()
        except FileNotFoundError:
            existing = is_existing_install(data_dir)
            self.state = self._defaults(existing)
            self._write()
            log.info("Onboarding: %s installation", "existing" if existing else "new")
        except (OSError, ValueError) as exc:          # damaged file: start over without losing the app
            log.warning("onboarding.json unreadable (%s); starting again", exc)
            self.state = self._defaults(True)

    @staticmethod
    def _defaults(existing: bool) -> dict:
        return {"schema": 1, "install": "existing" if existing else "new",
                "welcome": "seen" if existing else "pending",
                "status": "not_started", "track": "full", "step": None, "completed_count": 0, "updated_at": None,
                "preconfig": {"state": "skipped" if existing else "pending", "at": None, "values": None}}

    def _sanitise(self) -> None:
        s = self.state
        if s["status"] not in STATUSES:
            s["status"] = "not_started"
        if s["track"] not in TRACKS:
            s["track"] = "full"
        if s["step"] is not None and not (isinstance(s["step"], str) and _STEP.match(s["step"])):
            s["step"] = None
        if s["welcome"] not in ("pending", "seen"):
            s["welcome"] = "seen"
        if not isinstance(s["completed_count"], int) or s["completed_count"] < 0:
            s["completed_count"] = 0
        if not isinstance(s["preconfig"], dict) or s["preconfig"].get("state") not in ("pending", "applied", "skipped"):
            s["preconfig"] = {"state": "skipped", "at": None, "values": None}

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def view(self) -> dict:
        return {**self.state, "show_welcome": self.state["welcome"] == "pending"}

    def update(self, data: object) -> dict:
        if not isinstance(data, dict):
            raise InvalidOptionsError("Send a JSON object.")
        unknown = set(data) - {"status", "step", "track", "welcome_seen"}
        if unknown:
            raise InvalidOptionsError(f"Unknown onboarding fields: {sorted(unknown)}")
        changes: dict = {}
        if "status" in data:
            if data["status"] not in STATUSES:
                raise InvalidOptionsError(f"status must be one of {list(STATUSES)}.")
            changes["status"] = data["status"]
        if "track" in data:
            if data["track"] not in TRACKS:
                raise InvalidOptionsError(f"track must be one of {list(TRACKS)}.")
            changes["track"] = data["track"]
        if "step" in data:
            step = data["step"]
            if step is not None and not (isinstance(step, str) and _STEP.match(step)):
                raise InvalidOptionsError("step must be a short step id or null.")
            changes["step"] = step
        if "welcome_seen" in data:
            if data["welcome_seen"] is not True:
                raise InvalidOptionsError("welcome_seen can only be set to true.")
            changes["welcome"] = "seen"
        with self._lock:
            if changes.get("status") == "completed" and self.state["status"] != "completed":
                changes["completed_count"] = self.state["completed_count"] + 1
            self.state.update(changes)
            self.state["updated_at"] = time.time()
            self._write()
        return self.view()

    def mark_preconfig(self, values: dict) -> None:
        with self._lock:
            self.state["preconfig"] = {"state": "applied", "at": time.time(), "values": values}
            self._write()


def _saved_server_keys(runtime) -> set:
    try:
        saved = json.loads(Path(runtime.path).read_text(encoding="utf-8"))
        return set(saved) if isinstance(saved, dict) else set()
    except (OSError, ValueError):
        return set()


def register_onboarding(app: FastAPI, settings, runtime, store: OnboardingStore, on_change=lambda values: None) -> None:
    def recommendation() -> dict:
        hw = probe_hardware(settings.data_dir)
        models = local_models(settings)
        return {"hardware": hw, "models": models, "recommended": recommend(hw, models)}

    @app.get("/api/onboarding")
    def get_onboarding():
        return {"onboarding": store.view()}

    @app.post("/api/onboarding")
    async def set_onboarding(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = None
        return {"onboarding": store.update(body)}

    @app.get("/api/onboarding/recommendation")
    def get_recommendation():
        return recommendation()

    @app.post("/api/onboarding/preconfig")
    async def preconfig(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = None
        mode = body.get("mode") if isinstance(body, dict) else None
        if mode not in ("first_run", "restore"):
            raise InvalidOptionsError('mode must be "first_run" or "restore".')
        rec = recommendation()
        server = dict(rec["recommended"]["server"])
        if mode == "first_run":
            if store.state["preconfig"]["state"] != "pending":
                return {"applied": False, "reason": store.state["preconfig"]["state"], "onboarding": store.view(), **rec}
            for key in _saved_server_keys(runtime):     # never overwrite what was already saved
                server.pop(key, None)
        values = runtime.update(server) if server else dict(runtime.values)
        if server:
            on_change(values)
        store.mark_preconfig({"client": rec["recommended"]["client"], "server": server, "mode": mode})
        log.info("Recommended settings applied (%s): server %s, profile %s", mode, server, rec["recommended"]["profile"])
        # The client applies its own part (browser settings) — on first_run only the keys the user never set.
        return {"applied": True, "mode": mode, "server": server, "onboarding": store.view(), **rec}
