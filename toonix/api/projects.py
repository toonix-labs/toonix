"""Projects (gallery, autosave, versions, crash recovery) and machine translation endpoints.

Projects
  GET    /api/projects                         list (newest first)
  POST   /api/projects                         {"name"} -> new empty project
  POST   /api/projects/import                  body: a .wcu file -> new project
  GET    /api/projects/{id}                    meta
  POST   /api/projects/{id}/rename             {"name"}
  POST   /api/projects/{id}/series             {"series"}  ("" removes it; same series = shared Translation Memory)
  POST   /api/projects/{id}/duplicate          {"name"?}
  DELETE /api/projects/{id}
  GET    /api/projects/{id}/thumb              gallery thumbnail (JPEG)
  GET    /api/projects/{id}/export             download as .wcu
  GET    /api/projects/{id}/versions           saved versions (backups)
  POST   /api/projects/{id}/versions/{n}/restore
  POST   /api/projects/{id}/open               -> {project, batch|null, client}
  POST   /api/projects/{id}/save               {"batch_id"?, "client", "reason"} (409 while another save runs)

Session (crash recovery)
  GET    /api/projects/session                 last session; "recover" when it did not end cleanly
  POST   /api/projects/session                 {"project_id", "batch_id"?}  (open / heartbeat)
  POST   /api/projects/session/close           clean end (page closed, project closed)

Translation endpoints live in translation.py.
"""
from __future__ import annotations

import json
import logging
import shutil
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..core.project_store import ProjectBusyError, ProjectError, ProjectNotFound, ProjectStore, atomic_write_json
from ..errors import InvalidOptionsError, JobNotFoundError, JobNotReadyError, ToonixError
from .batches import BatchManager, BatchStatus

log = logging.getLogger("toonix.projects")


class ProjectApiError(ToonixError):
    status = 400
    code = "project_error"


class ProjectConflictError(ToonixError):
    status = 409
    code = "save_in_progress"


async def _json(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        body = None
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise InvalidOptionsError("Send a JSON object.")
    return body


def _wrap(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ProjectBusyError as exc:
        raise ProjectConflictError(str(exc)) from exc
    except ProjectNotFound as exc:
        raise JobNotFoundError(str(exc)) from exc
    except ProjectError as exc:
        raise ProjectApiError(str(exc)) from exc


def register_projects(app: FastAPI, settings: Settings, batches: BatchManager) -> ProjectStore:
    store = ProjectStore(Path(settings.data_dir) / "projects")
    session_path = store.root / "session.json"
    for kept in batches.all():                       # chapter of a project deleted before a crash: offer it again
        if kept.project_id and not (store.root / kept.project_id).is_dir():
            kept.project_id = None
            batches._save_state(kept, force=True)

    # ---- helpers -------------------------------------------------------------------------------
    def chapter_of(batch) -> dict:
        return {"name": (batch.options or {}).get("chapter_name") or "", "options": batch.options,
                "outputs": batch.outputs, "stats": batch.stats}

    def live_batch(project_id: str):
        with batches._lock:
            for batch in batches._batches.values():
                if batch.project_id == project_id and batch.status is BatchStatus.done:
                    return batch
        return None

    def save(project_id: str, body: dict, reason: str) -> dict:
        batch = None
        if body.get("batch_id"):
            batch = batches.get(str(body["batch_id"]))
            with batch.edit_lock:                   # same lock discard_many holds: check + link never split (M13b)
                if batch.status is not BatchStatus.done:
                    raise JobNotReadyError("The chapter is still being cleaned; it is saved when it finishes.")
                if batch.project_id not in (None, project_id):
                    raise ProjectApiError("This chapter belongs to another project.")
                batch.project_id = project_id
        if isinstance(body.get("client"), dict):
            client = body["client"]
        else:   # no editor state sent (e.g. a size-limited save on page close): keep the saved one
            client = (store.load_version(project_id)[1].get("client") or {})
        if len(json.dumps(client)) > 20 * 1024 * 1024:
            raise ProjectApiError("The editor state is too large to save.")
        if batch is None:            # keep the chapter of the last version, update only the UI state
            _, manifest = store.load_version(project_id)
            if manifest.get("chapter"):
                return _save_ui_only(project_id, manifest, client, reason)
            return store.save(project_id, chapter_dir=None, chapter=None, client=client, reason=reason)
        name = str(body.get("chapter_name") or "")[:200]
        if name:
            batch.options["chapter_name"] = name
        result = store.save(project_id, chapter_dir=batch.dir, chapter=chapter_of(batch), client=client, reason=reason)
        batches._save_state(batch, force=True)      # a restart must know it is in a project (never offered twice)
        return result

    def _save_ui_only(project_id: str, manifest: dict, client: dict, reason: str) -> dict:
        """No chapter open in this session (e.g. it failed to load): never drop the saved pages."""
        if manifest.get("client") == client:
            return {"saved": False, "version": store.meta(project_id)["current_version"], "project": store.get(project_id)}
        lock = store._lock(project_id)
        if not lock.acquire(blocking=False):
            raise ProjectBusyError("A save of this project is already running.")
        try:
            store._commit(project_id, {k: manifest.get(k) for k in ("format", "format_version", "chapter")} | {"client": client}, reason)
        finally:
            lock.release()
        meta = store.get(project_id)
        return {"saved": True, "version": meta["current_version"], "project": meta}

    def open_project(project_id: str) -> dict:
        meta = store.get(project_id)
        batch = live_batch(project_id)
        version, manifest = store.load_version(project_id)
        if batch is None and (manifest.get("chapter") or {}).get("outputs"):
            target = batches.new_batch_dir()
            try:
                store.materialize(project_id, target)
                chapter = manifest["chapter"]
                batch = batches.adopt(target, chapter["outputs"], chapter.get("options") or {}, chapter.get("stats"),
                                      project_id=project_id)
            except Exception:
                shutil.rmtree(target, ignore_errors=True)
                raise
        write_session({"project_id": project_id, "batch_id": batch.id if batch else None})
        log.info("Project %s opened (version %s)", project_id, version)
        return {"project": meta, "version": version, "batch": batch.to_dict() if batch else None,
                "chapter_name": (manifest.get("chapter") or {}).get("name") or "",
                "client": manifest.get("client") or {}}

    def read_session() -> dict:
        try:
            return json.loads(session_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def write_session(values: dict) -> dict:
        session = {**read_session(), **values, "last_seen": time.time(), "closed": False}
        if "project_id" in values and values["project_id"] != read_session().get("project_id"):
            session["opened_at"] = time.time()
        atomic_write_json(session_path, session)
        return session

    # ---- projects ---------------------------------------------------------------------------------
    @app.get("/api/projects")
    def list_projects():
        return {"projects": store.list()}

    @app.post("/api/projects")
    async def create_project(request: Request):
        body = await _json(request)
        return {"project": _wrap(store.create, body.get("name") or "Untitled project")}

    @app.post("/api/projects/import")
    async def import_project(request: Request):
        data = await request.body()
        if not data:
            raise ProjectApiError("Send a .wcu file.")
        return {"project": await run_in_threadpool(_wrap, store.import_wcu, data)}

    # Session routes are declared before /{project_id} routes so "session" is never taken as an id.
    @app.get("/api/projects/session")
    def get_session():
        session = read_session()
        project = None
        if session.get("project_id"):
            try:
                project = store.get(session["project_id"])
            except ProjectError:
                session = {}
        alive = False
        if session.get("batch_id"):
            try:
                alive = batches.get(session["batch_id"]).status is BatchStatus.done
            except ToonixError:
                alive = False
        recover = bool(project and session and not session.get("closed"))
        return {"session": session or None, "project": project, "recover": recover, "batch_alive": alive}

    @app.post("/api/projects/session")
    async def touch_session(request: Request):
        body = await _json(request)
        project_id = str(body.get("project_id") or "")
        _wrap(store.get, project_id)
        return {"session": write_session({"project_id": project_id, "batch_id": body.get("batch_id")})}

    @app.post("/api/projects/session/close")
    def close_session():
        session = read_session()
        if session:
            session.update(closed=True, last_seen=time.time())
            atomic_write_json(session_path, session)
        return {"closed": True}

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str):
        return {"project": _wrap(store.get, project_id)}

    @app.post("/api/projects/{project_id}/rename")
    async def rename_project(project_id: str, request: Request):
        body = await _json(request)
        return {"project": _wrap(store.rename, project_id, body.get("name"))}

    @app.post("/api/projects/{project_id}/series")
    async def set_project_series(project_id: str, request: Request):
        body = await _json(request)
        return {"project": _wrap(store.set_series, project_id, body.get("series"))}

    @app.post("/api/projects/{project_id}/duplicate")
    async def duplicate_project(project_id: str, request: Request):
        body = await _json(request)
        return {"project": await run_in_threadpool(_wrap, store.duplicate, project_id, body.get("name"))}

    @app.delete("/api/projects/{project_id}")
    async def delete_project(project_id: str):
        batch = live_batch(project_id)
        if batch is not None:
            batch.project_id = None
        await run_in_threadpool(_wrap, store.delete, project_id)
        if batch is not None:
            batches._save_state(batch, force=True)  # the chapter stays as a kept chapter the user can discard
        if read_session().get("project_id") == project_id:
            session_path.unlink(missing_ok=True)
        return {"deleted": project_id}

    @app.get("/api/projects/{project_id}/thumb")
    def project_thumb(project_id: str):
        return FileResponse(_wrap(store.thumb, project_id), media_type="image/jpeg",
                            headers={"Cache-Control": "no-cache"})

    @app.get("/api/projects/{project_id}/export")
    async def export_project(project_id: str):
        meta = _wrap(store.get, project_id)
        tmp_dir = Path(tempfile.mkdtemp(prefix="toonix-wcu-"))
        path = await run_in_threadpool(_wrap, store.export_wcu, project_id, tmp_dir / "project.wcu")
        safe = "".join(c if c.isalnum() or c in " -_()" else "_" for c in meta["name"]).strip() or "project"
        return FileResponse(path, media_type="application/octet-stream", filename=f"{safe}.wcu",
                            background=BackgroundTask(shutil.rmtree, tmp_dir, ignore_errors=True))

    @app.get("/api/projects/{project_id}/versions")
    def project_versions(project_id: str):
        return {"versions": _wrap(store.versions, project_id)}

    @app.post("/api/projects/{project_id}/versions/{number}/restore")
    async def restore_version(project_id: str, number: int):
        batch = live_batch(project_id)
        if batch is not None:          # the open chapter must be reloaded from the restored version
            batch.project_id = None
            batches._save_state(batch, force=True)  # also after a restart; the old copy stays a kept chapter
        return {"project": await run_in_threadpool(_wrap, store.restore_version, project_id, number)}

    @app.post("/api/projects/{project_id}/open")
    async def open_project_route(project_id: str):
        return await run_in_threadpool(_wrap, open_project, project_id)

    @app.post("/api/projects/{project_id}/save")
    async def save_project(project_id: str, request: Request, reason: str = "manual", close_session: bool = False):
        body = await _json(request)
        reason = str(body.get("reason") or reason)[:40]
        result = await run_in_threadpool(_wrap, save, project_id, body, reason)
        if close_session:
            close_session_route = read_session()
            close_session_route.update(closed=True, last_seen=time.time())
            atomic_write_json(session_path, close_session_route)
        else:
            write_session({"project_id": project_id, "batch_id": body.get("batch_id")})
        return result

    return store
