"""In-process job manager: upload -> background worker -> files on disk, with TTL cleanup.

A job is only the computation. M12b3e: when a page is cleaned, `on_done` (set by the app) keeps it as a chapter of
one page (BatchManager.keep_single), so the work survives a restart like any chapter; `batch_id` points to it."""
from __future__ import annotations

import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import numpy as np

from ..config import Settings
from ..core.imageio import decode_image, decode_mask, encode_png, sniff_media_type
from ..core.pipeline import CleanOptions, CleaningPipeline
from ..errors import CancelledError, JobNotFoundError, JobNotReadyError, QueueFullError, ToonixError

log = logging.getLogger("toonix.jobs")


class JobStatus(str, Enum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"

    @property
    def final(self) -> bool:
        return self in {JobStatus.done, JobStatus.failed, JobStatus.cancelled}


@dataclass
class Job:
    id: str
    dir: Path
    options: dict
    status: JobStatus = JobStatus.queued
    progress: float = 0.0
    message: str = "Queued"
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    error: dict | None = None
    stats: dict | None = None
    original_type: str = "application/octet-stream"
    name: str = "page"
    replaces: str | None = None             # chapter of an earlier cleanup of this same page (superseded)
    batch_id: str | None = None             # the kept chapter of one page (M12b3e)
    cancel: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "status": self.status.value, "progress": round(self.progress, 3),
            "message": self.message, "created_at": self.created_at, "finished_at": self.finished_at,
            "error": self.error, "stats": self.stats, "options": self.options, "batch_id": self.batch_id,
        }


class JobManager:
    def __init__(self, pipeline: CleaningPipeline, settings: Settings):
        self.pipeline = pipeline
        self.settings = settings
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=settings.workers, thread_name_prefix="toonix-job")
        self.on_done = None                 # job -> chapter id; failures only log (the result is still returned)
        settings.jobs_dir.mkdir(parents=True, exist_ok=True)
        for leftover in settings.jobs_dir.iterdir():           # leftovers from a previous run, except chapters:
            if leftover.name != "batches":                     # BatchManager decides which of those are resumable
                shutil.rmtree(leftover, ignore_errors=True) if leftover.is_dir() else leftover.unlink(missing_ok=True)

    # ---- public API -------------------------------------------------------------------
    def submit(self, image_bytes: bytes, mask_bytes: bytes | None, options: CleanOptions,
               name: str = "page", replaces: str | None = None) -> Job:
        self._purge_expired()
        with self._lock:
            active = sum(1 for j in self._jobs.values() if not j.status.final)
            if active >= self.settings.max_queue:
                raise QueueFullError(f"Too many active jobs ({active}). Try again shortly.")
        image, alpha = decode_image(image_bytes, self.settings.max_pixels)  # validate up front
        mask = decode_mask(mask_bytes, image.shape[:2]) if mask_bytes else None

        job = Job(id=uuid.uuid4().hex[:16], dir=self.settings.jobs_dir / "pending",
                  options=options.__dict__.copy(), name=name or "page", replaces=replaces or None)
        job.dir = self.settings.jobs_dir / job.id
        job.dir.mkdir(parents=True, exist_ok=True)
        (job.dir / "original").write_bytes(image_bytes)
        job.original_type = sniff_media_type(image_bytes)
        with self._lock:
            self._jobs[job.id] = job
        self._pool.submit(self._run, job, image, alpha, mask, options)
        log.info("Job %s queued (%dx%d, manual_mask=%s)", job.id, image.shape[1], image.shape[0], mask is not None)
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise JobNotFoundError(f"Job {job_id} not found (it may have expired).")
        return job

    def list(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def file_for(self, job_id: str, kind: str) -> tuple[Path, str]:
        job = self.get(job_id)
        if kind == "original":
            return job.dir / "original", job.original_type
        if job.status is not JobStatus.done:
            raise JobNotReadyError(f"Job is {job.status.value}; result not available.")
        return job.dir / f"{kind}.png", "image/png"

    def delete(self, job_id: str) -> Job:
        job = self.get(job_id)
        job.cancel.set()
        if job.status.final:
            with self._lock:
                self._jobs.pop(job_id, None)
            shutil.rmtree(job.dir, ignore_errors=True)
        return job

    def shutdown(self) -> None:
        for j in self.list():
            j.cancel.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ---- internals --------------------------------------------------------------------
    def _purge_expired(self) -> None:
        cutoff = time.time() - self.settings.job_ttl_seconds
        with self._lock:
            stale = [j for j in self._jobs.values() if j.status.final and (j.finished_at or 0) < cutoff]
            for j in stale:
                self._jobs.pop(j.id, None)
        for j in stale:
            shutil.rmtree(j.dir, ignore_errors=True)
        if stale:
            log.info("Purged %d expired job(s)", len(stale))

    def _run(self, job: Job, image: np.ndarray, alpha, mask, options: CleanOptions) -> None:
        def on_progress(frac: float, msg: str) -> None:
            job.progress, job.message = min(0.99, frac), msg

        if job.cancel.is_set():
            self._finish(job, JobStatus.cancelled, message="Cancelled")
            return
        job.status, job.message = JobStatus.running, "Starting"
        try:
            res = self.pipeline.run(image, manual_mask=mask, options=options,
                                    progress=on_progress, cancel=job.cancel)
            (job.dir / "result.png").write_bytes(encode_png(res.image, alpha))
            (job.dir / "mask.png").write_bytes(encode_png(np.dstack([res.mask] * 3)))
            job.stats = res.stats
            if self.on_done is not None:
                try:
                    job.batch_id = self.on_done(job)
                except Exception:
                    log.exception("Job %s: the cleaned page could not be kept as a chapter", job.id)
            self._finish(job, JobStatus.done, message="Done", progress=1.0)
        except CancelledError:
            self._finish(job, JobStatus.cancelled, message="Cancelled")
        except ToonixError as exc:
            log.warning("Job %s failed: %s (%s)", job.id, exc.message, exc.code)
            self._finish(job, JobStatus.failed, message=exc.message,
                         error={"code": exc.code, "message": exc.message})
        except Exception:
            log.exception("Job %s crashed", job.id)
            self._finish(job, JobStatus.failed, message="Internal error",
                         error={"code": "internal_error", "message": "Unexpected error; see server log."})

    @staticmethod
    def _finish(job: Job, status: JobStatus, *, message: str, progress: float | None = None,
                error: dict | None = None) -> None:
        job.error = error
        if progress is not None:
            job.progress = progress
        job.message = message
        job.finished_at = time.time()
        job.status = status  # last, so readers never see 'done' before files exist
