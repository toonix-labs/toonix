"""FastAPI application factory."""
from __future__ import annotations

import ipaddress
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__
from ..config import Settings
from ..core.factory import build_pipeline
from ..core.imageio import decode_image, decode_mask, encode_png
from ..core.pipeline import CleanOptions, CleaningPipeline
from ..errors import InvalidOptionsError, PayloadTooLargeError, ToonixError
from ..logging_setup import setup_logging
from .jobs import JobManager
from .batches import BatchManager
from .page_tools import register_page_tools
from .translate_tools import register_translate_tools
from .plugins import register_plugins

# Bump when the browser code needs new server routes. The page compares it with its own value and
# asks for a server restart instead of failing with obscure errors (e.g. "Install" doing nothing).
API_LEVEL = 9
from .app_settings import RuntimeSettings, register_settings
from .onboarding import OnboardingStore, register_onboarding
from .ocr_engines import register_ocr_engines
from .store import register_store
from .projects import register_projects
from .translation import register_translation
from ..core.translation_memory import TranslationMemory
from .autopilot import AutoPilot, register_autopilot
from .fonts import register_fonts
from .scanner import RegionService, register_scanner
from .diagnostics import register_diagnostics
from .tasks import register_tasks
from .mobile import register_mobile
from .updates import register_updates

log = logging.getLogger("toonix.api")


def _envelope(status: int, code: str, message: str, request: Request, details: dict | None = None):
    body = {"error": {"code": code, "message": message, "details": details or {},
                      "request_id": getattr(request.state, "request_id", "-")}}
    return JSONResponse(body, status_code=status)


def _local_host(host: str, configured: str) -> bool:
    """Host header names this machine in a way no website can rebind: an IP, localhost or the TOONIX_HOST name."""
    try:
        name = urlsplit("//" + host).hostname or ""
    except ValueError:
        return False
    if name in ("localhost", configured.lower()):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


async def _read_limited(upload: UploadFile | None, limit: int) -> bytes | None:
    if upload is None:
        return None
    chunks, total = [], 0
    while chunk := await upload.read(1024 * 1024):
        total += len(chunk)
        if total > limit:
            raise PayloadTooLargeError(f"Upload exceeds {limit // (1024 * 1024)} MB.")
        chunks.append(chunk)
    return b"".join(chunks) or None


def create_app(settings: Settings | None = None, pipeline: CleaningPipeline | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    setup_logging(settings)
    # Before anything writes to the data folder: "new or existing installation" is read from what is already there.
    onboarding = OnboardingStore(settings.data_dir)
    pipe = pipeline or build_pipeline(settings)
    jobs = JobManager(pipe, settings)
    batches = BatchManager(pipe, settings)
    runtime = RuntimeSettings(settings)

    def keep_single_page(job) -> str:
        """M12b3e: a cleaned page is kept as a chapter of one page; a new cleanup of it supersedes the old one."""
        batch = batches.keep_single(job.dir / "original", job.original_type, job.dir / "result.png",
                                    job.options, job.stats, job.name)
        if job.replaces and job.replaces != batch.id:
            try:
                old = batches.get(job.replaces)
                if old.project_id is None and (old.options or {}).get("single_page"):
                    batches.discard(old.id)
            except ToonixError:
                pass                                    # gone, in a project or busy: keep it (never lose work)
        return batch.id

    jobs.on_done = keep_single_page

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        log.info("Toonix %s ready: %s", __version__, pipe.describe())
        starter = getattr(pipe, "start_idle_reaper", None)
        if callable(starter):
            starter(runtime.get("idle_unload_seconds"))
        yield
        stopper = getattr(pipe, "stop_idle_reaper", None)
        if callable(stopper):
            stopper()
        jobs.shutdown()
        batches.shutdown()

    app = FastAPI(title="Toonix Backend", version=__version__, lifespan=lifespan)
    app.state.jobs, app.state.batches, app.state.pipeline, app.state.settings = jobs, batches, pipe, settings

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                           allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Request-ID", "X-Toonix-Stats"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        # Phone access (toonix/api/mobile.py): requests on the phone listener need the pairing secret
        mobile = getattr(request.app.state, "mobile", None)
        refused = mobile.gate(request) if mobile is not None else None
        if refused is not None:
            refused.headers["X-Request-ID"] = request.state.request_id
            return refused
        # DNS rebinding: a website re-points its own name to 127.0.0.1, so Origin == Host and it could read and
        # change everything. Only a domain name can be rebound: IP hosts (LAN too), localhost and TOONIX_HOST pass.
        host = request.headers.get("host")
        if host and not _local_host(host, settings.host):
            return _envelope(403, "forbidden_host", "Requests addressed to another host name are not allowed.",
                             request, {"host": host})
        # Another website open in the browser can send simple POST/PUT/DELETE requests to this local server
        # (no CORS preflight for form/text bodies). Browsers always send Origin on those: only our own page
        # (same host) and configured CORS origins may change anything. Tools without Origin (curl) still work.
        origin = request.headers.get("origin")
        # ("null" = sandboxed iframe or file: page, never ours, so it is refused too)
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin not in settings.cors_origins                 and (origin == "null" or urlsplit(origin).netloc != request.headers.get("host")):
            return JSONResponse(status_code=403, content={"error": {
                "code": "forbidden_origin", "message": "Requests from other websites are not allowed.",
                "details": {"origin": origin}, "request_id": request.state.request_id}})
        t0 = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        if not request.url.path.startswith("/api/") and "cache-control" not in response.headers:
            # Frontend files (HTML/JS modules): always revalidate, so an updated Toonix is picked up
            # on a normal reload (ES modules are otherwise cached heuristically by the browser).
            response.headers["Cache-Control"] = "no-cache"
        # Per-request access log is optional (Settings): it writes to disk on every call. Errors
        # (4xx/5xx) are always logged.
        if response.status_code >= 400 or (runtime.get("request_log") and not request.url.path.startswith("/api/health")):
            log.info("%s %s -> %d (%d ms) [%s]", request.method, request.url.path, response.status_code,
                     (time.perf_counter() - t0) * 1000, request.state.request_id)
        return response

    # ---- error handlers: every failure returns the same JSON envelope --------------------
    @app.exception_handler(ToonixError)
    async def _toonix_error(request: Request, exc: ToonixError):
        return _envelope(exc.status, exc.code, exc.message, request, exc.details)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        errs = [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()]
        return _envelope(422, "validation_error", "Invalid request parameters.", request, {"errors": errs})

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        return _envelope(exc.status_code, "http_error", str(exc.detail), request)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("Unhandled error [%s]", getattr(request.state, "request_id", "-"))
        return _envelope(500, "internal_error", "Unexpected server error. See the server log.", request)

    # ---- routes ---------------------------------------------------------------------------
    def _options(auto_detect: bool, engine: str, min_confidence: float, dilate_px: int, margin_px: int,
                 clean_free_text: bool = True, performance: str = "balanced", scan_only: bool = False,
                 join_pages: bool = True):
        return CleanOptions(auto_detect=auto_detect, engine=engine, min_confidence=min_confidence,
                            dilate_px=dilate_px, margin_px=margin_px, clean_free_text=clean_free_text,
                            performance=performance, scan_only=scan_only, join_pages=join_pages)

    @app.get("/api/status")
    def status():
        """Live resource state: whether the AI models are in RAM and how much memory is used."""
        from ..core.runtime import process_memory_mb
        idle = time.monotonic() - getattr(pipe, "last_used", time.monotonic())
        return {"models_loaded": bool(getattr(pipe, "models_loaded", lambda: False)()),
                "models_loading": bool(getattr(pipe, "models_loading", False)),
                "cleaning_paused": bool(getattr(pipe, "cleaning_paused", False)),
                "cleaning_active": int(getattr(pipe, "_active_runs", 0)),
                "memory_mb": process_memory_mb(), "idle_seconds": round(idle),
                "idle_unload_seconds": runtime.get("idle_unload_seconds")}

    @app.post("/api/cleaning/pause")
    def pause_cleaning(lease_seconds: float = 90.0):
        """Pause automatic cleaning at its next checkpoint. Renew before the lease ends."""
        pipe.pause_cleaning(min(600.0, lease_seconds))
        return {"paused": True, "lease_seconds": min(600.0, lease_seconds)}

    @app.post("/api/cleaning/resume")
    def resume_cleaning():
        pipe.resume_cleaning()
        return {"paused": False}

    @app.post("/api/release")
    def release():
        """Free the AI models right now (they reload automatically on the next cleanup)."""
        pipe._keep_until = 0.0     # the user asked explicitly: drop any keep-alive
        released = bool(getattr(pipe, "release_models", lambda force=True: False)(force=True))
        return {"released": released}

    @app.post("/api/models/warm")
    def warm_models(keep_seconds: float = 300.0, detector: bool = False):
        """Start loading LaMa (and the detector) in the background and keep them loaded for
        `keep_seconds` (renew while an AI tool stays selected). Returns immediately."""
        return pipe.warm(("lama", "detector") if detector else ("lama",), keep_seconds=keep_seconds)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__, "api_level": API_LEVEL}

    @app.post("/api/window/focus")
    def window_focus():
        """A second launch of Toonix asks this one to show its window instead of opening another (toonix/instance.py)."""
        from ..desktop import focus_window, window_pending
        return {"focused": focus_window(), "pending": window_pending()}

    @app.get("/api/capabilities")
    def capabilities():
        return {**pipe.describe(), "limits": {"max_upload_mb": settings.max_upload_mb,
                                              "max_pixels": settings.max_pixels,
                                              "max_batch_pages": settings.max_batch_pages,
                                              "max_batch_upload_mb": settings.max_batch_upload_mb},
                "text_detection": pipe.describe().get("bubble_detection", {})}

    @app.post("/api/jobs", status_code=202)
    async def create_job(image: UploadFile = File(...), mask: UploadFile | None = File(None),
                         auto_detect: bool = Form(True), engine: str = Form("auto"),
                         min_confidence: float = Form(0.35), dilate_px: int = Form(6),
                         margin_px: int = Form(48), clean_free_text: bool = Form(True), performance: str = Form("balanced"),
                         replaces: str = Form("")):
        opts = _options(auto_detect, engine, min_confidence, dilate_px, margin_px, clean_free_text, performance)
        img_bytes = await _read_limited(image, settings.max_upload_bytes)
        mask_bytes = await _read_limited(mask, settings.max_upload_bytes)
        job = await run_in_threadpool(jobs.submit, img_bytes or b"", mask_bytes, opts, image.filename or "page",
                                      replaces.strip()[:64] or None)
        return {"job": job.to_dict()}

    @app.post("/api/batches", status_code=202)
    async def create_batch(request: Request):
        """Queue a chapter (any number of pages unless TOONIX_MAX_BATCH_PAGES is set); neighboring
        same-width pages are joined for cleanup and split back.
        Form: repeated `files` + auto_detect, engine, min_confidence, dilate_px, margin_px, clean_free_text,
        performance, scan_only (detect the regions of every page and clean nothing yet),
        join_pages (default true; false = every page detected and cleaned alone).
        The form is parsed here (not with File/Form params) because Starlette's default parser refuses
        more than 1000 files per request."""
        form = await request.form(max_files=float("inf"))
        try:
            files = [f for f in form.getlist("files") if isinstance(f, StarletteUploadFile)]

            def field(name, default, kind):
                value = form.get(name)
                if value is None or isinstance(value, StarletteUploadFile):
                    return default
                value = str(value).strip()
                try:
                    if kind is bool:
                        if value.lower() in {"1", "true", "on", "yes"}:
                            return True
                        if value.lower() in {"0", "false", "off", "no"}:
                            return False
                        raise ValueError(value)
                    return kind(value)
                except ValueError as exc:
                    raise InvalidOptionsError(f"Invalid value for {name}: {value!r}") from exc

            opts = _options(field("auto_detect", True, bool), field("engine", "auto", str),
                            field("min_confidence", 0.35, float), field("dilate_px", 6, int), field("margin_px", 48, int),
                            field("clean_free_text", True, bool), field("performance", "balanced", str),
                            field("scan_only", False, bool), field("join_pages", True, bool))
            raw_chapter_name = form.get("chapter_name")
            chapter_name = "" if raw_chapter_name is None or isinstance(raw_chapter_name, StarletteUploadFile) \
                else str(raw_chapter_name).strip()
            if len(chapter_name) > 200:
                raise InvalidOptionsError("Chapter name must be 200 characters or fewer.")
            if settings.max_batch_pages and len(files) > settings.max_batch_pages:
                raise PayloadTooLargeError(f"A chapter can contain up to {settings.max_batch_pages} pages.",
                                           details={"max_pages": settings.max_batch_pages})
            batch = await run_in_threadpool(
                batches.submit,
                [(upload.filename or f"page-{index:03d}.png", upload.file) for index, upload in enumerate(files, 1)],
                opts,
                chapter_name,
            )
        finally:
            await form.close()
        return {"batch": batch.to_dict()}

    @app.get("/api/batches/interrupted")      # before /{batch_id}, or "interrupted" would be read as an id
    def interrupted_batches():
        """Chapters stopped by a crash or a restart; they can be resumed (only unfinished pages are redone)."""
        return {"batches": [b.to_dict(outputs=False) for b in batches.interrupted()]}

    def pilot_busy(batch_id: str) -> bool:
        return app.state.autopilot.running(batch_id)

    @app.get("/api/batches/storage")          # before /{batch_id}, or "storage" would be read as an id
    def chapter_storage():
        """M13b: every chapter on disk with its size; `blocked` = why it cannot be discarded (project/processing)."""
        rows = []
        for b in batches.all():
            blocked = batches._discard_block(b) or ("processing" if pilot_busy(b.id) else None)
            rows.append({**b.to_dict(outputs=False), "size_bytes": batches.disk_size(b), "blocked": blocked})
        rows.sort(key=lambda r: r["created_at"] or 0, reverse=True)
        return {"chapters": rows, "total_bytes": sum(r["size_bytes"] for r in rows),
                "free_bytes": sum(r["size_bytes"] for r in rows if not r["blocked"])}

    @app.get("/api/batches/kept")             # before /{batch_id}, same reason
    def kept_batches():
        """Finished chapters in no project (kept across restarts and updates), newest first."""
        return {"batches": [b.to_dict(outputs=False) for b in batches.kept()]}

    @app.post("/api/batches/{batch_id}/resume")
    def resume_batch(batch_id: str):
        return {"batch": batches.resume(batch_id).to_dict()}

    @app.get("/api/batches/{batch_id}")
    def get_batch(batch_id: str, summary: bool = False):
        """summary=true: counts only (no per-page list) - polled while a long chapter is cleaned."""
        return {"batch": batches.get(batch_id).to_dict(outputs=not summary)}

    @app.get("/api/batches/{batch_id}/pages/{page_number}")
    def batch_page(batch_id: str, page_number: int, original: bool = False):
        path = batches.page_path(batch_id, page_number, original=original)
        return FileResponse(path, headers={"Cache-Control": "no-store"})

    register_page_tools(app, batches, pipe)
    regions = RegionService(batches, pipe, translator_ref=lambda: getattr(app.state, "translator", None))
    app.state.regions = regions
    regions.memory = TranslationMemory(settings.data_dir / "translation-memory.json")
    register_translate_tools(app, batches, pipe, regions)
    project_store = register_projects(app, settings, batches)
    regions.series_projects = project_store.series_siblings     # Translation Memory shared within a series

    def saved_glossary(project_id: str) -> list:
        """Glossary of another chapter of the series, as saved in its project (shared within the series)."""
        import json
        data = project_store.saved_file(project_id, "scan/glossary.json")
        try:
            found = json.loads(data.decode("utf-8")) if data else []
        except ValueError:
            return []
        return found if isinstance(found, list) else []
    regions.saved_glossary = saved_glossary
    register_translation(app, settings, pipe)
    regions.reader.store = app.state.translate_models     # advanced OCR models (Korean / Japanese / Chinese)
    register_scanner(app, regions)
    app.state.autopilot = AutoPilot(regions)
    register_autopilot(app, app.state.autopilot)
    register_fonts(app, settings.data_dir / "fonts")
    registry = register_plugins(app, settings, runtime)
    register_store(app, settings, registry)

    def settings_changed(values: dict) -> None:
        pipe.idle_unload_seconds = values["idle_unload_seconds"]
        regions.reader.set_engine(values["ocr_engine"])       # frees the other engine's RAM
    regions.reader.set_engine(runtime.get("ocr_engine"))
    regions.ocr_assist_config = lambda: {"provider": runtime.get("ocr_assist_provider"), "model": runtime.get("ocr_assist_model")}
    register_settings(app, runtime, settings_changed)
    register_onboarding(app, settings, runtime, onboarding, settings_changed)
    register_ocr_engines(app, regions.reader, settings)
    register_diagnostics(app, settings, pipe, batches, runtime)
    register_tasks(app, pipe, batches, jobs, app.state.autopilot)
    app.state.updates = register_updates(app, settings, runtime)
    app.state.mobile = register_mobile(app, settings)

    @app.delete("/api/batches/{batch_id}")
    def cancel_batch(batch_id: str):
        return {"batch": batches.cancel(batch_id).to_dict()}

    @app.post("/api/batches/{batch_id}/discard")
    def discard_batch(batch_id: str):
        """Delete a finished or interrupted chapter that is in no project (DELETE above only cancels)."""
        return {"batch": batches.discard_many([batch_id], busy=pilot_busy)[0].to_dict(outputs=False)}

    @app.post("/api/batches/discard")
    async def discard_batches(request: Request):
        """M13b: discard several chapters at once (all checked first; none deleted if one is blocked)."""
        try:
            ids = (await request.json()).get("ids")
        except (ValueError, AttributeError):
            ids = None
        if not isinstance(ids, list) or not ids or len(ids) > 10000 or not all(isinstance(i, str) and i for i in ids):
            raise InvalidOptionsError('Send {"ids": ["<chapter id>", ...]}.')
        def discard() -> dict:
            sizes = {batch_id: batches.disk_size(batches.get(batch_id)) for batch_id in ids}   # 404 before deleting
            gone = batches.discard_many(ids, pilot_busy)
            return {"discarded": [b.id for b in gone], "freed_bytes": sum(sizes[b.id] for b in gone)}
        return await run_in_threadpool(discard)

    @app.get("/api/batches/{batch_id}/result")
    def batch_result(batch_id: str):
        path = batches.result_path(batch_id)
        return FileResponse(path, media_type="application/zip", filename="chapter-cleaned.zip",
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/jobs")
    def list_jobs():
        return {"jobs": [j.to_dict() for j in jobs.list()]}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        return {"job": jobs.get(job_id).to_dict()}

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str):
        return {"job": jobs.delete(job_id).to_dict()}

    @app.get("/api/jobs/{job_id}/{kind}")
    def job_file(job_id: str, kind: str):
        if kind not in {"original", "result", "mask"}:
            raise StarletteHTTPException(404, "Unknown file kind; use original, result or mask.")
        path, media_type = jobs.file_for(job_id, kind)
        return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})

    @app.post("/api/clean")
    async def clean_sync(image: UploadFile = File(...), mask: UploadFile | None = File(None),
                         auto_detect: bool = Form(True), engine: str = Form("auto"),
                         min_confidence: float = Form(0.35), dilate_px: int = Form(6),
                         margin_px: int = Form(48), clean_free_text: bool = Form(True), performance: str = Form("balanced")):
        """Synchronous variant: returns the cleaned PNG directly (best for single small pages)."""
        opts = _options(auto_detect, engine, min_confidence, dilate_px, margin_px, clean_free_text, performance)
        img_bytes = await _read_limited(image, settings.max_upload_bytes)
        mask_bytes = await _read_limited(mask, settings.max_upload_bytes)

        def work():
            img, alpha = decode_image(img_bytes or b"", settings.max_pixels)
            m = decode_mask(mask_bytes, img.shape[:2]) if mask_bytes else None
            res = pipe.run(img, manual_mask=m, options=opts)
            return encode_png(res.image, alpha), res.stats

        png, stats = await run_in_threadpool(work)
        return Response(png, media_type="image/png", headers={"X-Toonix-Stats": json.dumps(stats)})

    # Serve an existing static frontend last so it never shadows /api
    if settings.frontend_dir and settings.frontend_dir.is_dir():
        app.mount("/", StaticFiles(directory=settings.frontend_dir, html=True), name="frontend")
        log.info("Serving frontend from %s", settings.frontend_dir)
    return app
