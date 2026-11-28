"""Update endpoints (M12b1, M12b3a): check a signed manifest, download the installer, start it after confirmation.

  GET  /api/update           channel, version, platform and the current check/download state
  POST /api/update/check     fetch + verify latest-<channel>.json (only channels this user accepts)
  POST /api/update/download  download the offer of the LAST verified check (resumes a partial file)
  POST /api/update/install   {"version", "confirm": true}: re-check everything, then start the installer (M12b3a)

The client never sends a URL or a hash: the download uses only what the server verified itself.
After an install (M13b): `updates/installed.json` names the version and file; the next start removes the older
installers only once that version is the one running and has stayed up `confirm_seconds`. A failed or rolled-back
update keeps every file. The installer of the running version is kept (repairs it); AppImage `.previous` lives
next to the AppImage, never here.
Source: TOONIX_UPDATE_URL (https, folder holding the manifests); empty = updates not configured.

Differential updates (toonix/patcher.py): when the signed manifest offers a patch from the running version, the
platform allows it (Windows program folder the user can write) and it is clearly smaller, the offer's "kind" is
"patch": only the patch zip is downloaded and applied in place, then Toonix restarts (launcher --wait-pid). A
patch that does not fit this install or fails (rolled back) switches the offer to the full package.
"""
from __future__ import annotations

import json
import logging
import shutil
import signal
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from .. import __version__, patcher, update
from ..config import Settings
from ..core.project_store import atomic_write_json
from ..errors import ConflictError, InvalidOptionsError, ToonixError
from .app_settings import RuntimeSettings

log = logging.getLogger("toonix.update")
MARKER = "installed.json"


class UpdateService:
    confirm_seconds = 60.0          # the new version must stay up this long before older installers are removed
    def __init__(self, settings: Settings, runtime: RuntimeSettings, public_key: bytes | None = None,
                 platform: str | None = None, launcher=None, quit_app=None, install_root=None,
                 relaunch=None) -> None:
        self.base_url = settings.update_url
        self.dest = Path(settings.data_dir) / "updates"
        self.runtime = runtime
        self.public_key = public_key                   # None = the key embedded in toonix/update.py
        self.platform = platform or update.current_platform()
        self.launcher = launcher or update.launch_installer      # tests inject a fake; M12b3b/c: real per platform
        self.quit_app = quit_app or quit_for_installer          # the installer waits for this process to end
        root = install_root if install_root is not None else update.install_root()
        self.install_root = Path(root) if root and self.platform in update.PATCH_PLATFORMS else None
        self.relaunch = relaunch or update.relaunch_after_exit
        for old in self.dest.glob("install-*"):                 # copies run by a previous update (M12b3b)
            shutil.rmtree(old, ignore_errors=True)
        self._lock = threading.Lock()
        self._state = {"state": "idle", "offer": None, "received": 0, "total": 0, "error": "", "file": None,
                       "started": None,                 # set when a download starts: it is listed in /api/tasks
                       "kind": None, "notice": ""}      # kind: "patch" or "full"; notice: result of the last patch
        self._settle_last_install()
        self._settle_patch()

    def _settle_patch(self) -> None:
        """Report how the last patch ended (toonix/__main__.py ran patcher.recover at start-up) and, if this start
        is the first of a patched version, drop the backup once it has stayed up."""
        if self.install_root is None:
            return
        result = patcher.last_result(self.install_root)
        if result and result.get("state") == "rolled_back":
            self._state.update(state="failed", error=f"A atualização para {result.get('to')} foi desfeita "
                                                     f"({result.get('error')}); a versão {__version__} continua.")
        journal = patcher._read_json(self.install_root / patcher.WORK / patcher.JOURNAL)
        if journal and journal.get("state") == "applied":
            self._state["notice"] = f"Atualizado para {journal.get('to')}: só os arquivos alterados foram baixados."
            self.patch_timer = threading.Timer(self.confirm_seconds, self._confirm_patch)
            self.patch_timer.daemon = True
            self.patch_timer.start()

    def _confirm_patch(self) -> None:
        try:
            if patcher.confirm(self.install_root):
                log.info("Patch to %s confirmed: backup of the previous files removed", __version__)
        except OSError as e:
            log.warning("Patch backup not removed yet: %s", e)

    def _kind(self, offer: dict | None) -> str | None:
        """patch when this install can take the offered patch and it is clearly smaller; full otherwise."""
        if not offer:
            return None
        patch = offer.get("patch")
        if (patch and self.install_root is not None and patch["size"] <= offer["size"] * update.PATCH_MAX_RATIO
                and update.can_write(self.install_root)):
            return "patch"
        return "full"

    @staticmethod
    def _entry(offer: dict, kind: str) -> dict:
        """What to download and verify: the patch zip or the full package (version and channel always the offer's)."""
        return {**offer, **offer["patch"]} if kind == "patch" else offer

    def _settle_last_install(self) -> None:
        marker = self.dest / MARKER
        try:
            info = json.loads(marker.read_text(encoding="utf-8"))
            target, keep = str(info["to"]), str(info["file"])
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("Update marker unreadable: installers kept")
            return
        try:
            running_target = update.compare_versions(__version__, target) == 0
        except update.UpdateError:
            running_target = False
        if not running_target:                          # the install failed or was rolled back: keep everything
            if not info.get("reported"):
                log.warning("Update to %s not completed (running %s): installers kept", target, __version__)
                self._state.update(state="failed", error=f"A atualização para {target} não foi concluída; "
                                                         "os instaladores foram mantidos.")
                try:
                    atomic_write_json(marker, {**info, "reported": True})
                except OSError:
                    pass
            return
        old = [p for p in self.dest.iterdir() if p.is_file() and not p.is_symlink() and p.name not in (keep, MARKER)]
        self.confirm_timer = threading.Timer(self.confirm_seconds, self._remove_old_installers, args=(old, marker))
        self.confirm_timer.daemon = True
        self.confirm_timer.start()

    def _remove_old_installers(self, old: list[Path], marker: Path) -> None:
        """Runs once the updated version has stayed up; a crash before this point removes nothing."""
        with self._lock:
            if self._state["state"] in ("downloading", "installing"):
                return                                  # busy with the next update: try again at the next start
        freed = 0
        for path in old:
            try:
                size = path.stat().st_size
                path.unlink()
                freed += size
            except OSError as e:
                log.warning("Old installer %s not removed: %s", path.name, e)
        marker.unlink(missing_ok=True)
        log.info("Update to %s confirmed: %d old installer file(s) removed (%d MB)", __version__, len(old), freed >> 20)

    def view(self) -> dict:
        with self._lock:
            state = dict(self._state)
        if state["file"]:
            state["file"] = Path(state["file"]).name   # never expose full local paths
        if state["offer"]:
            state["download_size"] = self._entry(state["offer"], state["kind"])["size"]
        return {"configured": bool(self.base_url), "supported": self.platform is not None,
                "channel": self.runtime.get("update_channel"), "current": __version__,
                "platform": self.platform, **state}

    def _set(self, **changes) -> None:
        with self._lock:
            self._state.update(changes)

    def check(self) -> dict:
        if not self.base_url or self.platform is None:
            return self.view()
        with self._lock:
            if self._state["state"] in ("downloading", "installing"):
                raise ConflictError("Um download ou instalação de atualização está em andamento.")
            self._state.update(state="checking", error="", started=None)
        try:
            offer = update.check(self.base_url, self.runtime.get("update_channel"), self.platform, __version__,
                                 self.public_key)
        except ToonixError as e:
            self._set(state="failed", offer=None, error=e.message)
            log.warning("Update check failed: %s", e.message)
            raise
        kind = self._kind(offer)
        self._set(state="idle", offer=offer, kind=kind, received=0, file=None, started=None,
                  total=self._entry(offer, kind)["size"] if offer else 0)
        log.info("Update check: %s", f"{offer['version']} ({kind})" if offer else "up to date")
        return self.view()

    def start_download(self) -> dict:
        with self._lock:
            offer = self._state["offer"]
            if self._state["state"] == "installing":
                raise ConflictError("Uma instalação de atualização está em andamento.")
            if offer is None:
                raise ConflictError("Nenhuma atualização verificada para baixar; verifique primeiro.")
            # channel changed after the check: a beta offer must never reach someone back on stable
            if offer["channel"] not in update.ACCEPTS[self.runtime.get("update_channel")]:
                raise ConflictError("O canal de atualização mudou; verifique de novo antes de baixar.")
            busy = self._state["state"] == "downloading"
            entry = self._entry(offer, self._state["kind"])
            if not busy:
                self._state.update(state="downloading", error="", received=0, total=entry["size"], started=time.time())
        if not busy:                                   # view() takes the lock again: call it after releasing
            threading.Thread(target=self._download, args=(entry,), name="toonix-update-download", daemon=True).start()
        return self.view()

    def _download(self, offer: dict) -> None:
        try:
            path = update.download(offer, self.dest, progress=lambda done, total: self._set(received=done))
        except ToonixError as e:
            self._set(state="failed", error=e.message)
            log.warning("Update download failed: %s", e.message)
            return
        except Exception:                               # unexpected: keep the app alive, report it
            log.exception("Update download crashed")
            self._set(state="failed", error="Erro inesperado no download da atualização.")
            return
        self._set(state="ready", received=offer["size"], file=str(path))
        log.info("Update %s downloaded and verified", offer["version"])

    def install(self, body) -> dict:
        """Run the downloaded installer after an explicit confirmation of the version that is ready.

        The client only confirms: the offer, file and channel are the server's own, and all of them are checked
        again (update.installable) right before the launch. One install at a time; a failure leaves Toonix as it was.
        """
        if not isinstance(body, dict) or body.get("confirm") is not True or not isinstance(body.get("version"), str):
            raise InvalidOptionsError('Confirme a instalação: envie {"version": "<versão pronta>", "confirm": true}.')
        with self._lock:
            s = self._state
            if s["state"] == "installing":
                raise ConflictError("Uma instalação de atualização já está em andamento.")
            if s["state"] != "ready" or not s["offer"] or not s["file"]:
                raise ConflictError("Nenhuma atualização baixada e verificada para instalar.")
            if body["version"] != s["offer"]["version"]:
                raise ConflictError("A versão confirmada não é a que está pronta; confirme de novo.")
            offer, file, kind = s["offer"], s["file"], s["kind"]
            s.update(state="installing", error="")
        if kind == "patch":
            return self._install_patch(offer, file)
        try:
            path = update.installable(offer, file, self.dest, self.runtime.get("update_channel"), __version__)
        except update.UpdateError as e:                 # no longer acceptable: must be checked/downloaded again
            self._set(state="failed", error=e.message, file=None)
            log.warning("Update install refused: %s", e.message)
            raise
        marker = self.dest / MARKER
        try:
            atomic_write_json(marker, {"from": __version__, "to": offer["version"], "file": path.name,
                                       "at": time.time()})
        except OSError as e:                            # without it nothing is ever cleaned up: still install
            log.warning("Update marker not written: %s", e)
        launched = False
        try:
            self.launcher(path, offer, self.platform)
            launched = True
        except update.UpdateError as e:                # the private copy did not match: run nothing, check again
            self._set(state="failed", error=e.message, file=None)
            log.warning("Update install refused: %s", e.message)
            raise
        except ToonixError as e:                        # installer did not start: still ready, Toonix unchanged
            self._set(state="ready", error=e.message)
            log.warning("Update installer did not start: %s", e.message)
            raise
        except Exception:
            log.exception("Update installer crashed while starting")
            self._set(state="ready", error="O instalador não pôde ser iniciado; o Toonix continua como estava.")
            raise update.UpdateUnavailableError("O instalador não pôde ser iniciado; o Toonix continua como estava.") from None
        finally:
            if not launched:
                marker.unlink(missing_ok=True)          # nothing was installed: no cleanup at the next start
        log.info("Update %s installer started; closing Toonix so it can replace the program files", offer["version"])
        threading.Thread(target=self.quit_app, name="toonix-quit-for-update", daemon=True).start()
        return self.view()

    def _install_patch(self, offer: dict, file: str) -> dict:
        """Apply the verified patch zip to the program folder, then restart. Any refusal or rollback: the offer
        switches to the full package (Toonix is unchanged)."""
        entry = self._entry(offer, "patch")
        try:
            path = update.installable(entry, file, self.dest, self.runtime.get("update_channel"), __version__)
        except update.UpdateError as e:
            self._set(state="failed", error=e.message, file=None)
            log.warning("Patch install refused: %s", e.message)
            raise
        try:
            result = patcher.apply(self.install_root, path)
        except patcher.PatchError as e:                # nothing changed, or rolled back to this version
            message = f"{e} Baixe a atualização completa."
            self._set(state="idle", kind="full", file=None, received=0, total=offer["size"], error=message)
            log.warning("Patch to %s not applied (%s); offering the full package", offer["version"], e)
            raise update.UpdateUnavailableError(message) from None
        except Exception:
            log.exception("Patch to %s crashed", offer["version"])
            self._set(state="idle", kind="full", file=None, received=0, total=offer["size"],
                      error="Erro inesperado na atualização parcial. Baixe a atualização completa.")
            raise update.UpdateUnavailableError("Erro inesperado na atualização parcial. Baixe a atualização "
                                                "completa.") from None
        try:
            atomic_write_json(self.dest / MARKER, {"from": __version__, "to": offer["version"], "file": path.name,
                                                   "at": time.time()})
        except OSError as e:
            log.warning("Update marker not written: %s", e)
        log.info("Patch %s -> %s applied (%d files, %d removed); restarting", result["from"], result["to"],
                 result["files"], result["removed"])
        exe = Path(update.sys.executable) if getattr(update.sys, "frozen", False) else self.install_root / "Toonix.exe"
        try:
            self.relaunch(exe)
        except ToonixError as e:                        # applied: the next manual start opens the new version
            self._set(error=e.message)
            log.warning("%s", e.message)
        threading.Thread(target=self.quit_app, name="toonix-quit-for-update", daemon=True).start()
        return self.view()

    def task(self) -> dict | None:
        """The download as one /api/tasks entry (None if no download was started since the last check)."""
        with self._lock:
            s = dict(self._state)
        if s["started"] is None or s["offer"] is None:
            return None
        return {"version": s["offer"]["version"], "state": s["state"], "received": s["received"],
                "total": s["total"], "error": s["error"], "started": s["started"]}


def quit_for_installer(delay: float = 1.5) -> None:
    """Close Toonix the normal way (jobs stop, files are released) once the install response has left."""
    time.sleep(delay)
    try:
        import webview                                  # desktop window: closing it stops the server (desktop.py)
        windows = list(webview.windows)
    except Exception:
        windows = []
    for window in windows:
        try:
            window.destroy()
        except Exception:
            log.exception("Could not close the window for the update")
    if not windows:                                     # server only (browser mode): uvicorn's own Ctrl+C path
        signal.raise_signal(signal.SIGINT)


def register_updates(app: FastAPI, settings: Settings, runtime: RuntimeSettings, **kwargs) -> UpdateService:
    service = UpdateService(settings, runtime, **kwargs)

    @app.get("/api/update")
    def update_status():
        return service.view()

    @app.post("/api/update/check")
    async def update_check():
        return await run_in_threadpool(service.check)

    @app.post("/api/update/download")
    def update_download():
        return service.start_download()

    @app.post("/api/update/install")
    async def update_install(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = None
        return await run_in_threadpool(service.install, body)   # hashing a large installer must not block the loop

    return service
