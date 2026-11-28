"""Runtime settings changed from the Settings tab (persisted in <data_dir>/app-settings.json).

Only things that cost resources in the background or gate what may run are here:
  request_log          write one log line per HTTP request (disk I/O on every call)      default off
  idle_unload_seconds  free the AI models after this long without work (0 = never)       default env/300
  allow_sideload       load plugins that did not come from the official store            default off
  ocr_engine           text reader: rapidocr (PaddleOCR models, built in) or easyocr (optional)  default rapidocr
  ocr_assist_provider  AI OCR: provider whose vision model may receive image CROPS ("" = off)  default off
  ocr_assist_model     AI OCR: that provider's model (must accept images)                   default ""
  update_channel       which signed releases are offered: stable, beta or development      default stable
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from fastapi import FastAPI, Request

from ..config import Settings
from ..errors import InvalidOptionsError

log = logging.getLogger("toonix.settings")
IDLE_CHOICES = (0, 60, 120, 300, 600, 1800)
OCR_ENGINES = ("rapidocr", "easyocr")
UPDATE_CHANNELS = ("stable", "beta", "development")


class RuntimeSettings:
    def __init__(self, settings: Settings) -> None:
        self.path = Path(settings.data_dir) / "app-settings.json"
        self._lock = threading.Lock()
        self.values = {"request_log": False, "idle_unload_seconds": int(settings.idle_unload_seconds),
                       "allow_sideload": False, "ocr_engine": "rapidocr", "ocr_assist_provider": "", "ocr_assist_model": "",
                       "update_channel": "stable"}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.values.update(self._validate(saved, partial=True))
        except (OSError, ValueError, InvalidOptionsError):
            pass

    @staticmethod
    def _validate(data: object, partial: bool) -> dict:
        if not isinstance(data, dict):
            raise InvalidOptionsError("Send a JSON object.")
        out = {}
        for key in ("request_log", "allow_sideload"):
            if key in data:
                if not isinstance(data[key], bool):
                    raise InvalidOptionsError(f"{key} must be true or false.")
                out[key] = data[key]
        if "idle_unload_seconds" in data:
            value = data["idle_unload_seconds"]
            if isinstance(value, bool) or not isinstance(value, int) or value not in IDLE_CHOICES:
                raise InvalidOptionsError(f"idle_unload_seconds must be one of {list(IDLE_CHOICES)}.")
            out["idle_unload_seconds"] = value
        if "ocr_engine" in data:
            if data["ocr_engine"] not in OCR_ENGINES:
                raise InvalidOptionsError(f"ocr_engine must be one of {list(OCR_ENGINES)}.")
            out["ocr_engine"] = data["ocr_engine"]
        if "ocr_assist_provider" in data:
            from ..core.providers import PROVIDERS
            value = data["ocr_assist_provider"]
            if value != "" and (value not in PROVIDERS or PROVIDERS[value].kind == "gcloud"):
                raise InvalidOptionsError("ocr_assist_provider must be an AI provider id, or empty (off).")
            out["ocr_assist_provider"] = value
        if "ocr_assist_model" in data:
            value = data["ocr_assist_model"]
            if not isinstance(value, str) or len(value) > 200:
                raise InvalidOptionsError("ocr_assist_model must be a model name.")
            out["ocr_assist_model"] = value.strip()
        if "update_channel" in data:
            if data["update_channel"] not in UPDATE_CHANNELS:
                raise InvalidOptionsError(f"update_channel must be one of {list(UPDATE_CHANNELS)}.")
            out["update_channel"] = data["update_channel"]
        unknown = set(data) - {"request_log", "allow_sideload", "idle_unload_seconds", "ocr_engine",
                               "ocr_assist_provider", "ocr_assist_model", "update_channel"}
        if unknown and not partial:
            raise InvalidOptionsError(f"Unknown settings: {sorted(unknown)}")
        return out

    def get(self, key: str):
        return self.values[key]

    def update(self, data: object) -> dict:
        changes = self._validate(data, partial=False)
        with self._lock:
            self.values.update(changes)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self.values, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        log.info("Settings changed: %s", changes)
        return dict(self.values)


def register_settings(app: FastAPI, runtime: RuntimeSettings, on_change=lambda values: None) -> None:
    @app.get("/api/settings")
    def get_settings():
        return {"settings": dict(runtime.values), "idle_choices": list(IDLE_CHOICES)}

    @app.post("/api/settings")
    async def set_settings(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = None
        values = runtime.update(body)
        on_change(values)
        return {"settings": values}
