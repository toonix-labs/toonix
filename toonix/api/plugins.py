"""Plugin registry: built-in plugins (client/plugins/<id>/) and user plugins (<plugins_dir>/<id>/).

Provenance: every plugin has a `source`:
  builtin   shipped with Toonix (client/plugins/)
  store     installed from the official store (publisher verified, see toonix/store/)
  sideload  copied/zipped by hand: only loaded and installable when Settings -> "Allow sideloaded
            plugins" (developer option) is on

A plugin is a folder with a `plugin.json` manifest and an ES module entry file:

    {
      "id": "page-notes",            # lowercase, digits, "-" (folder name must match)
      "name": "Page notes",
      "version": "1.0.0",
      "entry": "index.js",           # exports activate(ctx)
      "description": "...", "author": "...", "toonix": ">=0.2"
    }

Permissions and scope (chosen by the user, stored in plugins-state.json):
  "permissions": [...]   what the plugin asks for (see PERMISSIONS). The user grants each one.
                         Built-in/store plugins start with everything they ask for granted;
                         sideloaded plugins start with nothing granted.
  "scopes": ["app", "settings"]   where it can run:
      app       its own tab in the Plugins area (and Side by side), may integrate with other pages
      settings  only inside the Settings tab (no tab, no cleaner access, no navigation)
The browser host (client/modules/plugin-host.js) hands a plugin only the capabilities that were
granted for its scope.

Endpoints
  GET    /api/plugins                  manifests + enabled state + scope/granted
  POST   /api/plugins/{id}/access      {"scope": "app"|"settings", "granted": [...]}
  POST   /api/plugins                  install a .zip (body: the zip file)
  POST   /api/plugins/{id}/enabled     {"enabled": true|false}
  DELETE /api/plugins/{id}             uninstall a user plugin (built-ins can only be disabled)
  GET    /user-plugins/{id}/{path}     files of an installed plugin

Plugins are browser code that runs with the same rights as the Toonix page (they can call the local
API). Only install plugins you trust; the UI says so before installing.
"""
from __future__ import annotations

import io
import json
import logging
import re
import shutil
import threading
import zipfile
from pathlib import Path, PurePosixPath

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..errors import JobNotFoundError, ToonixError

log = logging.getLogger("toonix.plugins")

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
MAX_ZIP_BYTES = 25 * 1024 * 1024
MAX_FILES = 400
MAX_UNPACKED_BYTES = 80 * 1024 * 1024
STATE_FILE = "plugins-state.json"
MIME = {".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json", ".css": "text/css",
        ".html": "text/html", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
        ".webp": "image/webp", ".ttf": "font/ttf", ".otf": "font/otf", ".woff": "font/woff",
        ".woff2": "font/woff2", ".txt": "text/plain", ".md": "text/markdown"}


# id -> what the user sees when granting it
PERMISSIONS = {
    "chapter:read": "Read the chapter pages",
    "pages:write": "Save edits into the pages (text, paint, AI)",
    "ocr": "Read text from the pages (OCR) and machine-translate it (only the text goes online)",
    "ai:detect": "Run balloon detection",
    "cleaner:read": "See which page the cleaner shows and point at it (integration)",
    "app:navigate": "Switch screens (Cleaner, Plugins, Side by side)",
    "storage": "Keep its own data in this browser",
}
# Alternative names accepted in plugin.json (normalised on load).
PERMISSION_ALIASES = {"canvas:read": "chapter:read", "limpador:access": "cleaner:read", "cleaner:access": "cleaner:read"}
SCOPES = ("app", "settings")
# Official (built-in / Store) plugins always keep these when they declare them: their own browser
# storage is harmless and needed to remember UI choices, so it cannot be unticked.
ALWAYS_FOR_OFFICIAL = {"storage"}
# What a plugin may still use when the user restricts it to the Settings tab.
SETTINGS_SCOPE_PERMISSIONS = {"storage"}


class PluginError(ToonixError):
    status = 400
    code = "invalid_plugin"


def validate_manifest(data: object, folder_name: str | None = None) -> dict:
    if not isinstance(data, dict):
        raise PluginError("plugin.json must be a JSON object.")
    plugin_id = str(data.get("id", ""))
    if not ID_RE.match(plugin_id):
        raise PluginError("plugin.json: \"id\" must be 2-41 characters: lowercase letters, digits and '-'.")
    if folder_name is not None and folder_name != plugin_id:
        raise PluginError(f"The plugin folder must be named like its id ({plugin_id}).")
    name = str(data.get("name", "")).strip()
    if not name or len(name) > 60:
        raise PluginError("plugin.json: \"name\" is required (max 60 characters).")
    entry = str(data.get("entry", "index.js"))
    if not entry.endswith((".js", ".mjs")) or entry.startswith(("/", "\\")) or ".." in PurePosixPath(entry).parts:
        raise PluginError("plugin.json: \"entry\" must be a .js file inside the plugin folder.")
    return {
        "id": plugin_id, "name": name, "entry": entry,
        "version": str(data.get("version", "0.0.0"))[:20],
        "description": str(data.get("description", ""))[:300],
        "author": str(data.get("author", ""))[:80],
        "toonix": str(data.get("toonix", ""))[:20],
        "icon": str(data.get("icon", ""))[:4],
        "publisher": str(data.get("publisher", ""))[:60],
        "permissions": list(dict.fromkeys(PERMISSION_ALIASES.get(p, p)
                                          for p in _string_list(data, "permissions", {*PERMISSIONS, *PERMISSION_ALIASES}))),
        "scopes": _string_list(data, "scopes", SCOPES) or list(SCOPES),
        "tools": _tools(data.get("tools", [])),
    }


# G4: tools a plugin declares for the tooltips and the Dictionary (same shape as client/modules/tool-registry.js).
# Plain text only, bounded; the client must render it as text (never HTML).
TOOL_CATEGORIES = ("page", "chapter", "ai-cleanup", "navigation", "regions", "text")
TOOL_PLACES = ("page", "chapter", "cleaner", "review", "app", "translation")
TOOL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def _tools(value: object) -> list[dict]:
    def text(item: dict, key: str, limit: int, required: bool = False) -> str | None:
        raw = item.get(key)
        if raw is None and not required:
            return None
        if not isinstance(raw, str) or not raw.strip() or len(raw) > limit:
            raise PluginError(f"plugin.json: tool \"{key}\" must be text of 1-{limit} characters.")
        return raw.strip()

    if not isinstance(value, list) or len(value) > 80:
        raise PluginError("plugin.json: \"tools\" must be a list of at most 80 tools.")
    tools, seen = [], set()
    for item in value:
        if not isinstance(item, dict) or not TOOL_ID_RE.match(str(item.get("id", ""))) or item["id"] in seen:
            raise PluginError("plugin.json: each tool needs a unique \"id\" (lowercase letters, digits and '-').")
        seen.add(item["id"])
        uses = item.get("uses")
        if not isinstance(uses, list) or not 1 <= len(uses) <= 4:
            raise PluginError("plugin.json: each tool needs 1-4 \"uses\".")
        clean_uses = []
        for use in uses:
            if not isinstance(use, dict) or use.get("where") not in TOOL_PLACES or use.get("category") not in TOOL_CATEGORIES:
                raise PluginError(f"plugin.json: tool \"uses\" need \"where\" ({', '.join(TOOL_PLACES)}) "
                                  f"and \"category\" ({', '.join(TOOL_CATEGORIES)}).")
            clean = {"where": use["where"], "category": use["category"]}
            for key, limit in (("key", 30), ("text", 300)):
                if (found := text(use, key, limit)) is not None:
                    clean[key] = found
            clean_uses.append(clean)
        tools.append({"id": item["id"], "name": text(item, "name", 80, required=True), "uses": clean_uses})
    return tools


def _string_list(data: dict, key: str, allowed) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise PluginError(f"plugin.json: \"{key}\" must be a list of strings.")
    unknown = [item for item in value if item not in allowed]
    if unknown:
        raise PluginError(f"plugin.json: unknown {key}: {', '.join(unknown)}. Allowed: {', '.join(allowed)}.")
    return list(dict.fromkeys(value))


class PluginRegistry:
    def __init__(self, settings: Settings, runtime=None) -> None:
        self.runtime = runtime
        self.user_dir = Path(settings.plugins_dir)
        self.builtin_dir = (Path(settings.frontend_dir) / "plugins") if settings.frontend_dir else None
        self._lock = threading.Lock()
        self.reserved_ids: set[str] = set()   # ids of official Store plugins (set by register_store)

    # ---- state ------------------------------------------------------------------------------
    def _state(self) -> dict:
        try:
            return json.loads((self.user_dir / STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_state(self, state: dict) -> None:
        self.user_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.user_dir / (STATE_FILE + ".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        tmp.replace(self.user_dir / STATE_FILE)

    # ---- listing --------------------------------------------------------------------------------
    def _scan(self, root: Path | None, builtin: bool) -> list[dict]:
        found = []
        if not root or not root.is_dir():
            return found
        for folder in sorted(p for p in root.iterdir() if p.is_dir()):
            manifest_path = folder / "plugin.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8")), folder.name)
            except (ValueError, PluginError) as exc:
                log.warning("Skipping plugin %s: %s", folder.name, exc)
                found.append({"id": folder.name, "name": folder.name, "error": str(exc), "builtin": builtin})
                continue
            base = f"/plugins/{manifest['id']}/" if builtin else f"/user-plugins/{manifest['id']}/"
            found.append({**manifest, "builtin": builtin, "base_url": base, "entry_url": base + manifest["entry"]})
        return found

    def sideload_allowed(self) -> bool:
        return bool(self.runtime and self.runtime.get("allow_sideload"))

    def list(self) -> list[dict]:
        state = self._state()
        builtins = self._scan(self.builtin_dir, True)
        builtin_ids = {p["id"] for p in builtins}
        users = [p for p in self._scan(self.user_dir, False) if p["id"] not in builtin_ids]
        plugins = builtins + users
        sideload = self.sideload_allowed()
        for plugin in plugins:
            info = state.get(plugin["id"], {})
            plugin["source"] = "builtin" if plugin["builtin"] else info.get("source", "sideload")
            plugin["enabled"] = bool(info.get("enabled", True)) and "error" not in plugin
            # `allowed`: the app may load it. Sideloaded code needs the developer option.
            plugin["allowed"] = plugin["source"] != "sideload" or sideload
            if "error" not in plugin:
                scope, granted = self._access(plugin, info)
                plugin["scope"], plugin["granted"] = scope, granted
        return plugins

    @staticmethod
    def _access(plugin: dict, info: dict) -> tuple[str, list[str]]:
        scope = info.get("scope") if info.get("scope") in plugin["scopes"] else plugin["scopes"][0]
        if isinstance(info.get("granted"), list):
            granted = [p for p in info["granted"] if p in plugin["permissions"]]
        else:   # trusted sources start with what they ask for; sideloaded code starts with nothing
            granted = list(plugin["permissions"]) if plugin["source"] in ("builtin", "store") else []
        if plugin["source"] in ("builtin", "store"):
            granted += [p for p in plugin["permissions"] if p in ALWAYS_FOR_OFFICIAL and p not in granted]
        if scope == "settings":
            granted = [p for p in granted if p in SETTINGS_SCOPE_PERMISSIONS]
        return scope, granted

    def set_access(self, plugin_id: str, scope: object, granted: object) -> dict:
        plugin = next((p for p in self.list() if p["id"] == plugin_id and "error" not in p), None)
        if plugin is None:
            raise JobNotFoundError(f"Plugin {plugin_id} is not installed.")
        if scope not in plugin["scopes"]:
            raise PluginError(f"{plugin['name']} can run in: {', '.join(plugin['scopes'])}.")
        if not isinstance(granted, list) or not all(isinstance(p, str) for p in granted):
            raise PluginError('"granted" must be a list of permission ids.')
        extra = [p for p in granted if p not in plugin["permissions"]]
        if extra:
            raise PluginError(f"{plugin['name']} did not ask for: {', '.join(extra)}.")
        with self._lock:
            state = self._state()
            entry = state.setdefault(plugin_id, {})
            entry["scope"], entry["granted"] = scope, list(dict.fromkeys(granted))
            self._save_state(state)
        log.info("Plugin %s: scope=%s granted=%s", plugin_id, scope, granted)
        return next(p for p in self.list() if p["id"] == plugin_id)

    def set_enabled(self, plugin_id: str, enabled: bool) -> dict:
        if not any(p["id"] == plugin_id for p in self.list()):
            raise JobNotFoundError(f"Plugin {plugin_id} is not installed.")
        with self._lock:
            state = self._state()
            state.setdefault(plugin_id, {})["enabled"] = bool(enabled)
            self._save_state(state)
        return next(p for p in self.list() if p["id"] == plugin_id)

    # ---- install / uninstall ----------------------------------------------------------------------
    def install_zip(self, data: bytes, *, source: str = "sideload", publisher: str = "",
                    expected_id: str | None = None) -> dict:
        if source == "sideload" and not self.sideload_allowed():
            raise PluginError("Installing plugins from files is off. Use the Store, or enable "
                              "Settings → Plugins → Allow sideloaded plugins.")
        if not data:
            raise PluginError("Send the plugin as a .zip file.")
        if len(data) > MAX_ZIP_BYTES:
            raise PluginError("The plugin archive is too large (max 25 MB).")
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise PluginError("This is not a valid .zip file.") from exc
        members = [m for m in archive.infolist() if not m.is_dir()]
        if not members or len(members) > MAX_FILES:
            raise PluginError(f"The archive must contain between 1 and {MAX_FILES} files.")
        if sum(m.file_size for m in members) > MAX_UNPACKED_BYTES:
            raise PluginError("The plugin is too large once unpacked (max 80 MB).")
        names = []
        for member in members:
            path = PurePosixPath(member.filename.replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts or (path.parts and ":" in path.parts[0]):
                raise PluginError(f"Unsafe path in the archive: {member.filename}")
            names.append(path)
        # plugin.json at the root, or inside one top-level folder (zip of the folder itself)
        manifests = [n for n in names if n.name == "plugin.json" and len(n.parts) <= 2]
        if len(manifests) != 1:
            raise PluginError("The archive must contain exactly one plugin.json (at the root or in one folder).")
        prefix = manifests[0].parent
        manifest_member = members[names.index(manifests[0])]
        try:
            manifest = validate_manifest(json.loads(archive.read(manifest_member).decode("utf-8-sig")))
        except ValueError as exc:
            raise PluginError(f"plugin.json is not valid JSON: {exc}") from exc
        if self.builtin_dir and (self.builtin_dir / manifest["id"]).is_dir():
            raise PluginError(f"\"{manifest['id']}\" is a built-in plugin id; choose another id.")
        if source == "sideload" and manifest["id"] in self.reserved_ids:
            raise PluginError(f"\"{manifest['id']}\" is an official Store plugin; install it from the Store.")
        if expected_id is not None and manifest["id"] != expected_id:
            raise PluginError(f"The package contains plugin {manifest['id']}, not {expected_id}.")
        entry = prefix / manifest["entry"] if str(prefix) != "." else PurePosixPath(manifest["entry"])
        if entry not in names:
            raise PluginError(f"The entry file {manifest['entry']} is missing from the archive.")
        target = self.user_dir / manifest["id"]
        staging = self.user_dir / f".{manifest['id']}.installing"
        with self._lock:
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True)
            try:
                for member, path in zip(members, names):
                    relative = path.relative_to(prefix) if str(prefix) != "." else path
                    if str(prefix) != "." and not str(path).startswith(str(prefix) + "/"):
                        continue        # files outside the plugin folder are ignored
                    destination = staging.joinpath(*relative.parts)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(member))
                shutil.rmtree(target, ignore_errors=True)
                staging.replace(target)
            finally:
                shutil.rmtree(staging, ignore_errors=True)
            state = self._state()
            state[manifest["id"]] = {"enabled": True, "source": source, "publisher": publisher}
            self._save_state(state)
        log.info("Installed plugin %s %s (%s)", manifest["id"], manifest["version"], source)
        return next(p for p in self.list() if p["id"] == manifest["id"])

    def uninstall(self, plugin_id: str) -> None:
        if not ID_RE.match(plugin_id):
            raise PluginError("Invalid plugin id.")
        if self.builtin_dir and (self.builtin_dir / plugin_id).is_dir():
            raise PluginError("Built-in plugins cannot be removed; disable them instead.")
        target = self.user_dir / plugin_id
        if not target.is_dir():
            raise JobNotFoundError(f"Plugin {plugin_id} is not installed.")
        with self._lock:
            shutil.rmtree(target)
            state = self._state()
            state.pop(plugin_id, None)
            self._save_state(state)
        log.info("Removed plugin %s", plugin_id)

    def file(self, plugin_id: str, relative: str) -> Path:
        if not ID_RE.match(plugin_id):
            raise JobNotFoundError("Plugin not found.")
        if self._state().get(plugin_id, {}).get("source", "sideload") == "sideload" and not self.sideload_allowed():
            raise JobNotFoundError("Sideloaded plugins are disabled (Settings → Plugins).")
        root = (self.user_dir / plugin_id).resolve()
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file():
            raise JobNotFoundError("Plugin file not found.")
        return path


def register_plugins(app: FastAPI, settings: Settings, runtime=None) -> PluginRegistry:
    registry = PluginRegistry(settings, runtime)

    @app.get("/api/plugins")
    def list_plugins():
        return {"plugins": registry.list(), "plugins_dir": str(registry.user_dir.resolve()),
                "sideload_allowed": registry.sideload_allowed()}

    @app.post("/api/plugins")
    async def install_plugin(request: Request):
        data = await request.body()
        plugin = await run_in_threadpool(registry.install_zip, data)
        return {"plugin": plugin}

    @app.post("/api/plugins/{plugin_id}/enabled")
    async def enable_plugin(plugin_id: str, request: Request):
        try:
            body = await request.json()
        except Exception:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
            raise PluginError('Send {"enabled": true} or {"enabled": false}.')
        return {"plugin": registry.set_enabled(plugin_id, body["enabled"])}

    @app.post("/api/plugins/{plugin_id}/access")
    async def plugin_access(plugin_id: str, request: Request):
        try:
            body = await request.json()
        except Exception:
            body = None
        if not isinstance(body, dict):
            raise PluginError('Send {"scope": "app", "granted": [...]}.')
        return {"plugin": registry.set_access(plugin_id, body.get("scope"), body.get("granted"))}

    @app.delete("/api/plugins/{plugin_id}")
    async def remove_plugin(plugin_id: str):
        await run_in_threadpool(registry.uninstall, plugin_id)
        return {"removed": plugin_id}

    @app.get("/user-plugins/{plugin_id}/{path:path}")
    def plugin_file(plugin_id: str, path: str):
        file = registry.file(plugin_id, path)
        return FileResponse(file, media_type=MIME.get(file.suffix.lower(), "application/octet-stream"),
                            headers={"Cache-Control": "no-cache"})

    return registry

