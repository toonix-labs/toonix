"""Store catalog: the list of plugins offered in the Store tab.

Source: `store/catalog.json` shipped with Toonix (a remote index can replace it later; same schema):

    {
      "schema": 1,
      "publishers": { "toonix-official": { "name": "Toonix", "official": true, "plugins": ["translation"] } },
      "plugins": [
        { "id": "translation", "name": "...", "version": "1.0.0", "publisher": "toonix-official",
          "summary": "...", "permissions": ["chapter:read", ...],
          "source": "builtin" }                         # shipped with the app: install = enable
        # or "source": "package", "package": "packages/<file>.zip", "sha256": "<hex>"
      ]
    }

Only entries whose publisher is official AND allowed by the PublishPolicy to publish that id are
listed; everything else is dropped (and logged), so the store shows exclusively official plugins.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from .permissions import PublishPolicy, policy_from_env

log = logging.getLogger("toonix.store")

PERMISSION_LABELS = {
    "chapter:read": "Read the chapter pages",
    "pages:write": "Save edits into the pages (text, paint)",
    "ocr": "Read text from the pages (OCR)",
    "ai:detect": "Run balloon detection",
    "storage": "Keep its own data in this browser",
    "cleaner:read": "See the cleaner's page and point at it",
    "canvas:read": "Read the chapter pages",                 # alias of chapter:read
    "limpador:access": "See the cleaner's page and point at it",   # alias of cleaner:read
    "app:navigate": "Switch screens",
}


class StoreCatalog:
    def __init__(self, path: Path, policy: PublishPolicy | None = None) -> None:
        self.path = Path(path)
        self.root = self.path.parent
        raw = self._read()
        self.publishers = {k: v for k, v in (raw.get("publishers") or {}).items() if isinstance(v, dict)}
        self.policy = policy or policy_from_env(self.publishers)
        self.entries = self._official(raw.get("plugins") or [])

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError) as exc:
            log.warning("Store catalog not available (%s): %s", self.path, exc)
            return {}

    def _official(self, plugins: list) -> list[dict]:
        listed = []
        for entry in plugins:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            decision = self.policy.can_publish(str(entry.get("publisher", "")), str(entry["id"]))
            if not decision.allowed:
                log.info("Store: %s hidden (%s)", entry.get("id"), decision.reason)
                continue
            publisher = self.publishers[entry["publisher"]]
            listed.append({
                "id": entry["id"], "name": entry.get("name", entry["id"]), "version": entry.get("version", "0.0.0"),
                "summary": entry.get("summary", ""), "description": entry.get("description", ""),
                "icon": entry.get("icon", ""), "source": entry.get("source", "package"),
                "package": entry.get("package"), "sha256": entry.get("sha256"),
                "publisher": {"id": entry["publisher"], "name": publisher.get("name", entry["publisher"]),
                              "official": True, "verified_by": self.policy.name},
                "permissions": [{"id": p, "label": PERMISSION_LABELS.get(p, p)} for p in entry.get("permissions", [])],
                "features": list(entry.get("features", [])),
            })
        return listed

    def get(self, plugin_id: str) -> dict | None:
        return next((e for e in self.entries if e["id"] == plugin_id), None)

    def package_bytes(self, entry: dict) -> bytes:
        package = (self.root / str(entry.get("package") or "")).resolve()
        if self.root.resolve() not in package.parents or not package.is_file():
            raise FileNotFoundError(f"Package for {entry['id']} not found.")
        return package.read_bytes()
