"""Store endpoints (official plugins only).

  GET  /api/store                    official catalog + install state
  POST /api/store/{id}/install       builtin: enable · package: verify (policy + SHA-256) and install
  POST /api/store/{id}/uninstall     builtin: disable · package: remove
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..errors import JobNotFoundError
from ..store.catalog import StoreCatalog
from ..update import parse_version
from .plugins import PluginError, PluginRegistry

log = logging.getLogger(__name__)

DEFAULT_CATALOG = Path(__file__).resolve().parents[2] / "store" / "catalog.json"


def register_store(app: FastAPI, settings: Settings, registry: PluginRegistry,
                   catalog_path: Path | None = None) -> StoreCatalog:
    catalog = StoreCatalog(catalog_path or DEFAULT_CATALOG)
    registry.reserved_ids = {entry["id"] for entry in catalog.entries}   # no sideloaded look-alikes

    def entry_or_404(plugin_id: str) -> dict:
        entry = catalog.get(plugin_id)
        if entry is None:
            raise JobNotFoundError(f"{plugin_id} is not an official store plugin.")
        return entry

    def view() -> list[dict]:
        installed = {p["id"]: p for p in registry.list()}
        out = []
        for entry in catalog.entries:
            plugin = installed.get(entry["id"])
            state = "available"
            if plugin and plugin["enabled"] and "error" not in plugin:
                state = "installed"
            if plugin and plugin.get("version") and plugin["version"] != entry["version"] and entry["source"] == "package":
                state = "update"
            out.append({**{k: v for k, v in entry.items() if k not in ("package", "sha256")},
                        "state": state, "installed_version": plugin.get("version") if plugin else None})
        return out

    def install(plugin_id: str) -> dict:
        entry = entry_or_404(plugin_id)
        if entry["source"] == "builtin":
            if not any(p["id"] == plugin_id and p["builtin"] for p in registry.list()):
                raise PluginError(f"{plugin_id} is not shipped with this Toonix version.")
            registry.set_enabled(plugin_id, True)
            return entry
        data = catalog.package_bytes(entry)
        decision = catalog.policy.verify_package(entry, data)
        if not decision.allowed:
            raise PluginError(decision.reason)
        registry.install_zip(data, source="store", publisher=entry["publisher"]["id"], expected_id=plugin_id)
        return entry

    def uninstall(plugin_id: str) -> None:
        entry = entry_or_404(plugin_id)
        if entry["source"] == "builtin":
            registry.set_enabled(plugin_id, False)
        else:
            registry.uninstall(plugin_id)

    def update_installed() -> None:
        """An official plugin installed from the Store follows the newer version shipped with this Toonix, with the
        same checks as the Store's Update button. Without it the app kept running an old copy (the Store only offers
        the update) and fixes in the plugin never reached the user. Disabled, sideloaded or broken copies stay as they are."""
        for plugin in registry.list():
            entry = catalog.get(plugin["id"])
            if (entry is None or entry["source"] != "package" or plugin.get("source") != "store"
                    or not plugin.get("enabled") or "error" in plugin):
                continue
            try:
                if parse_version(plugin.get("version") or "") >= parse_version(entry["version"]):
                    continue
                install(plugin["id"])
                log.info("Plugin %s updated %s -> %s (shipped with this Toonix)", plugin["id"], plugin.get("version"), entry["version"])
            except Exception as exc:          # never blocks the start: the Store still offers the update
                log.warning("Plugin %s not updated to %s: %s", plugin["id"], entry["version"], exc)

    update_installed()

    @app.get("/api/store")
    def store():
        return {"plugins": view(), "policy": catalog.policy.name,
                "publishers": [{"id": k, "name": v.get("name", k)} for k, v in catalog.publishers.items() if v.get("official")]}

    @app.post("/api/store/{plugin_id}/install")
    async def store_install(plugin_id: str):
        await run_in_threadpool(install, plugin_id)
        return {"plugins": view()}

    @app.post("/api/store/{plugin_id}/uninstall")
    async def store_uninstall(plugin_id: str):
        await run_in_threadpool(uninstall, plugin_id)
        return {"plugins": view()}

    return catalog
