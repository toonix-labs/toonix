"""Local chapter jobs: any number of pages stored on disk, cleaned one group at a time, packaged by streaming.

State lives in `<batch>/state.json`; a chapter cut short by a crash/restart comes back as `interrupted` and
`resume()` cleans only the pages not finished yet. Originals in `inputs/` are never written after upload.
Retention (M12b3d): a restart, an update or a crash never deletes a chapter. Finished chapters come back as `done`,
failed ones and cancelled ones with cleaned pages as `interrupted`; folders that cannot be identified are left on
disk untouched. Only a user discard (DELETE) or a cancelled chapter with no cleaned page (after the TTL) is removed."""
from __future__ import annotations

import gc
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import BinaryIO

import cv2
import numpy as np
import psutil

from ..config import Settings
from ..core.imageio import decode_image, encode_png, normalize_exif_jpeg
from ..core.mask import find_rois
from ..core.pipeline import CleanOptions, CleaningPipeline
from ..core.restore import restore_pixels
from ..core import chapter_space
from ..core.project_store import atomic_write, read_text_retry, replace_file
from ..core.scanner import ScanStore, new_scan_doc, reading_order, regions_from_boxes, seam_piece, shift_y
from ..core.detector import TextBox
from ..errors import CancelledError, ConflictError, InvalidImageError, InvalidMaskError, InvalidOptionsError, JobNotFoundError, JobNotReadyError, PayloadTooLargeError, QueueFullError, ToonixError

log = logging.getLogger("toonix.batches")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
# Keep joined arrays below a predictable memory ceiling; larger chapters are split
# into overlapping chunks so each output page still has its neighboring context.
STITCH_PIXEL_BUDGET = 100_000_000
# shortcut: rough peak RAM per joined pixel (image + mask + result + tiles); measure and tune if it proves off.
BYTES_PER_PIXEL_PEAK = 48
RAM_LOW_FRACTION = 0.05      # never start a group with less than this share of total RAM free
_OOM_MARKERS = ("bad_alloc", "failed to allocate", "out of memory", "insufficient memory", "memory allocation")


def _is_oom(exc: BaseException) -> bool:
    """MemoryError, or an allocation failure reported by onnxruntime / OpenCV (recognised by message)."""
    return isinstance(exc, MemoryError) or any(m in str(exc).lower() for m in _OOM_MARKERS)


class BatchStatus(str, Enum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"
    interrupted = "interrupted"   # server stopped/crashed mid-run: resumable, not final

    @property
    def final(self) -> bool:
        return self in {BatchStatus.done, BatchStatus.failed, BatchStatus.cancelled}


@dataclass(frozen=True)
class BatchInput:
    source: Path
    original_name: str
    output_name: str


@dataclass
class Batch:
    id: str
    dir: Path
    inputs: list[BatchInput]
    options: dict
    status: BatchStatus = BatchStatus.queued
    progress: float = 0.0
    processed: int = 0
    succeeded: int = 0
    message: str = "Queued"
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    errors: list[dict] = field(default_factory=list)
    outputs: list[dict[str, str | bool]] = field(default_factory=list)
    stats: dict | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    active: tuple[int, int] | None = None   # pages (0-based start, end) being cleaned right now
    project_id: str | None = None          # project this chapter belongs to (projects.py)
    touched_at: float = field(default_factory=time.time)
    state_saved_at: float = 0.0
    # Serialises edits/undo/redo/delete of THIS chapter. It used to be the manager-wide lock, which
    # `get()` also takes, so one slow AI reconstruction froze every other request of the app.
    edit_lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def to_dict(self, outputs: bool = True) -> dict:
        """outputs=False: the light form polled while a long chapter runs (no per-page list)."""
        total = len(self.inputs)
        running = self.status is BatchStatus.running
        in_progress = 0
        if running and self.active:
            in_progress = max(0, self.active[1] - max(self.active[0], self.processed))
        data = {
            "id": self.id,
            "status": self.status.value,
            "progress": round(self.progress, 3),
            "processed": self.processed,
            "total": total,
            "succeeded": self.succeeded,
            "failed": len(self.errors),
            "in_progress": in_progress,
            "queued": 0 if self.status.final else max(0, total - self.processed - in_progress),
            "message": self.message,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "errors": self.errors,
            "stats": self.stats,
            "project_id": self.project_id,
            "name": (self.options or {}).get("chapter_name") or "",
            "single_page": bool((self.options or {}).get("single_page")),    # cleaned on its own (M12b3e)
        }
        if outputs:
            data["outputs"] = self.outputs
        return data


class BatchManager:
    """Joins neighboring chapter pages for cleanup, then splits them at exact original heights."""

    def __init__(self, pipeline: CleaningPipeline, settings: Settings):
        self.pipeline = pipeline
        self.settings = settings
        self.root = settings.jobs_dir / "batches"
        self.root.mkdir(parents=True, exist_ok=True)
        self._batches: dict[str, Batch] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="toonix-batch")
        self._closing = False
        self.ram_wait_seconds = 10.0
        self._ram_released: set[str] = set()      # chapters whose models were already unloaded for low RAM
        for trash in self.root.glob(".discard-*"):  # discards the user confirmed, cut short by a crash
            shutil.rmtree(trash, ignore_errors=True)
        self._load_saved()

    def submit(self, uploads: list[tuple[str, BinaryIO]], options: CleanOptions, chapter_name: str = "") -> Batch:
        if not uploads:
            raise InvalidImageError("Choose at least one page for the chapter.")
        if self.settings.max_batch_pages and len(uploads) > self.settings.max_batch_pages:
            raise InvalidImageError(
                f"A chapter can contain up to {self.settings.max_batch_pages} pages.",
                details={"max_pages": self.settings.max_batch_pages},
            )
        self._purge_expired()
        with self._lock:
            active = sum(1 for batch in self._batches.values()
                         if not batch.status.final and batch.status is not BatchStatus.interrupted)
            if active >= self.settings.max_queue:
                raise QueueFullError("Too many active chapter jobs. Try again shortly.")

        batch_id = uuid.uuid4().hex[:16]
        batch_dir = self.root / batch_id
        inputs_dir = batch_dir / "inputs"
        inputs_dir.mkdir(parents=True, exist_ok=False)
        inputs: list[BatchInput] = []
        total_bytes = 0
        width = max(3, len(str(len(uploads))))   # zero-padding grows with the chapter: the ZIP stays in page order
        try:
            for index, (original_name, stream) in enumerate(uploads, start=1):
                name = self._basename(original_name)
                suffix = Path(name).suffix.lower()
                if suffix not in IMAGE_EXTENSIONS:
                    raise InvalidImageError(f"Unsupported page file: {name}")
                source = inputs_dir / f"{index:0{width}d}{suffix}"
                page_bytes = 0
                stream.seek(0)
                with source.open("wb") as target:
                    while chunk := stream.read(1024 * 1024):
                        page_bytes += len(chunk)
                        total_bytes += len(chunk)
                        if page_bytes > self.settings.max_upload_bytes:
                            raise PayloadTooLargeError(
                                f"{name} exceeds the {self.settings.max_upload_mb} MB per-page limit."
                            )
                        if self.settings.max_batch_upload_mb and total_bytes > self.settings.max_batch_upload_mb * 1024 * 1024:
                            raise PayloadTooLargeError(
                                f"The chapter exceeds the {self.settings.max_batch_upload_mb} MB total limit."
                            )
                        target.write(chunk)
                if page_bytes == 0:
                    raise InvalidImageError(f"The page file is empty: {name}")
                if suffix in (".jpg", ".jpeg") and (upright := normalize_exif_jpeg(source.read_bytes())) is not None:
                    source.unlink()                      # new chapters only: inputs/ keeps the picture as the browser shows it
                    source = source.with_suffix(".png")
                    source.write_bytes(upright)
                stem = Path(name).stem or f"page-{index:0{width}d}"
                stem = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", stem).strip(" .")[:100] or f"page-{index:0{width}d}"
                inputs.append(BatchInput(source, name, f"{index:0{width}d}_{stem}.png"))
        except Exception:
            shutil.rmtree(batch_dir, ignore_errors=True)
            raise

        batch_options = options.__dict__.copy()
        chapter_name = str(chapter_name or "").strip()
        if len(chapter_name) > 200:
            raise InvalidImageError("Chapter name must be 200 characters or fewer.")
        if chapter_name:
            batch_options["chapter_name"] = chapter_name
        batch = Batch(batch_id, batch_dir, inputs, batch_options)
        batch.outputs = [
            {"file": item.original_name, "input": item.source.name, "output": item.output_name,
             "cleaned": False}
            for item in inputs
        ]
        with self._lock:
            self._batches[batch.id] = batch
        self._save_state(batch, force=True)
        self._pool.submit(self._run, batch, options)
        log.info("Chapter %s queued (%d pages, %d MB)", batch.id, len(inputs), total_bytes // (1024 * 1024))
        return batch

    @staticmethod
    def _basename(value: str) -> str:
        # Browsers may include a directory path when a whole folder is selected.
        return value.replace("\\", "/").rsplit("/", 1)[-1].strip() or "page"

    def get(self, batch_id: str) -> Batch:
        with self._lock:
            batch = self._batches.get(batch_id)
        if batch is None:
            raise JobNotFoundError(f"Chapter job {batch_id} not found (it may have expired).")
        batch.touched_at = time.time()      # a chapter in use never expires under the user
        return batch

    def adopt(self, batch_dir: Path, outputs: list[dict], options: dict, stats: dict | None,
              project_id: str | None = None) -> Batch:
        """Register an already finished chapter folder (e.g. a project being reopened) as a done batch."""
        batch_id = batch_dir.name
        inputs = [BatchInput(batch_dir / "inputs" / Path(o["input"]).name, str(o.get("file") or o["input"]),
                             Path(o["output"]).name) for o in outputs]
        missing = [str(item.source.name) for item in inputs if not item.source.is_file()]
        if missing:
            raise InvalidImageError(f"The project is missing original pages: {', '.join(missing[:5])}")
        (batch_dir / "output").mkdir(exist_ok=True)
        batch = Batch(batch_id, batch_dir, inputs, dict(options or {}), status=BatchStatus.done, progress=1.0,
                      processed=len(inputs), succeeded=sum(1 for o in outputs if o.get("cleaned")),
                      message="Chapter opened from project", outputs=[dict(o) for o in outputs], stats=stats,
                      project_id=project_id)
        batch.finished_at = time.time()
        self._mark_archive_dirty(batch)
        with self._lock:
            self._batches[batch.id] = batch
        self._save_state(batch, force=True)
        return batch

    def keep_single(self, original: Path, media_type: str, result: Path, options: dict, stats: dict | None,
                    name: str = "page") -> Batch:
        """A page cleaned on its own becomes a finished chapter of one page (M12b3e): kept, offered and saved in
        projects exactly like any chapter. Copies the original and the result; the job folder is not touched."""
        ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(media_type, ".png")
        name = self._basename(name)
        stem = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", Path(name).stem).strip(" .")[:100] or "page"
        folder = self.new_batch_dir()
        try:
            (folder / "inputs").mkdir()
            (folder / "output").mkdir()
            shutil.copyfile(original, folder / "inputs" / f"001{ext}")
            shutil.copyfile(result, folder / "output" / f"001_{stem}.png")
            outputs = [{"file": name, "input": f"001{ext}", "output": f"001_{stem}.png", "cleaned": True}]
            batch = self.adopt(folder, outputs, {**options, "chapter_name": stem, "single_page": True}, stats)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        batch.message = "Page kept"
        return batch

    def new_batch_dir(self) -> Path:
        path = self.root / uuid.uuid4().hex[:16]
        path.mkdir(parents=True)
        return path

    def cancel(self, batch_id: str) -> Batch:
        batch = self.get(batch_id)
        batch.cancel.set()
        if batch.status is BatchStatus.queued:
            self._finish(batch, BatchStatus.cancelled, "Cancelled")
        return batch

    # ---- crash recovery -------------------------------------------------------------------------
    def _save_state(self, batch: Batch, force: bool = False, status: BatchStatus | None = None) -> None:
        """Atomic `state.json`, throttled to ~1 write/s while pages complete (1000 pages = a big list)."""
        now = time.time()
        if not force and now - batch.state_saved_at < 1.0:
            return
        batch.state_saved_at = now
        doc = {"id": batch.id, "status": (status or batch.status).value, "options": batch.options,
               "inputs": [[str(i.source.name), i.original_name, i.output_name] for i in batch.inputs],
               "outputs": batch.outputs, "errors": batch.errors, "created_at": batch.created_at,
               "project_id": batch.project_id, "stats": batch.stats, "finished_at": batch.finished_at}
        try:
            path = batch.dir / "state.json"
            tmp = path.with_name("state.json.tmp")
            tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            replace_file(tmp, path)
        except OSError as exc:
            log.warning("Chapter %s: state not saved: %s", batch.id, exc)

    def _load_saved(self) -> None:
        """Bring back every chapter of the previous run; never delete a folder here (M12b3d).

        queued/running/interrupted/failed, and cancelled with cleaned pages -> `interrupted` (resumable);
        done -> `done` (openable, kept); cancelled with nothing cleaned -> `cancelled` (removed after the TTL).
        No/unreadable state.json or missing originals: the folder is left as it is and only logged.
        """
        unknown = []
        for folder in sorted(p for p in self.root.iterdir() if p.is_dir() and not p.name.startswith(".")):
            try:
                doc = json.loads(read_text_retry(folder / "state.json"))
                status = BatchStatus(doc["status"])
                inputs = [BatchInput(folder / "inputs" / Path(name).name, original, output)
                          for name, original, output in doc["inputs"]]
                outputs = list(doc["outputs"])
                if not inputs or len(outputs) != len(inputs) or not all(i.source.is_file() for i in inputs):
                    raise ValueError("originals missing")
                batch = Batch(folder.name, folder, inputs, dict(doc["options"]), outputs=outputs,
                              errors=list(doc.get("errors") or []), created_at=doc.get("created_at") or time.time(),
                              project_id=doc.get("project_id"), stats=doc.get("stats"))
            except (OSError, ValueError, KeyError, TypeError):
                unknown.append(folder.name)                     # in doubt, keep it: never deleted automatically
                continue
            batch.succeeded = sum(1 for o in batch.outputs if o.get("cleaned"))
            batch.processed = sum(1 for i in range(len(inputs)) if self._page_done(batch, i))
            batch.finished_at = doc.get("finished_at") or folder.stat().st_mtime
            if status is BatchStatus.done:
                (folder / "output").mkdir(exist_ok=True)
                self._mark_archive_dirty(batch)                 # the ZIP may predate the last edits
                batch.status, batch.progress, batch.processed = BatchStatus.done, 1.0, len(inputs)
                batch.message = "Kept from the last session"
            elif status is BatchStatus.cancelled and batch.succeeded == 0:
                batch.status, batch.progress, batch.message = BatchStatus.cancelled, 0.0, "Cancelled"
            else:
                batch.status, batch.finished_at = BatchStatus.interrupted, None
                batch.progress = batch.processed / len(inputs)
                batch.message = f"Interrupted at page {batch.processed}/{len(inputs)}: resume to finish"
            self._batches[batch.id] = batch
            log.info("Chapter %s kept from the last run as %s (%d/%d pages)", batch.id, batch.status.value,
                     batch.processed, len(inputs))
        if unknown:
            log.warning("%d chapter folder(s) without a readable state were left untouched in %s: %s",
                        len(unknown), self.root, ", ".join(unknown[:10]))

    @staticmethod
    def _page_done(batch: Batch, index: int) -> bool:
        return bool(batch.outputs[index].get("cleaned")) or any(e.get("page") == index + 1 for e in batch.errors)

    def resume(self, batch_id: str) -> Batch:
        """Queue an interrupted chapter again; pages already cleaned (or failed) are not redone."""
        batch = self.get(batch_id)
        # options also hold chapter metadata (chapter_name, single_page): only CleanOptions' own fields go back in
        options = CleanOptions(**{k: v for k, v in batch.options.items() if k in CleanOptions.__dataclass_fields__})
        with self._lock:                            # two simultaneous POSTs must not queue the chapter twice
            if batch.status is not BatchStatus.interrupted:
                raise JobNotReadyError(f"Chapter job is {batch.status.value}; only an interrupted chapter can resume.")
            batch.status = BatchStatus.queued
        batch.cancel.clear()
        batch.finished_at = None
        batch.message = "Resuming"
        self._save_state(batch, force=True)
        self._pool.submit(self._run, batch, options)
        return batch

    def interrupted(self) -> list[Batch]:
        with self._lock:
            return [b for b in self._batches.values() if b.status is BatchStatus.interrupted]

    def kept(self) -> list[Batch]:
        """Finished chapters that belong to no project (e.g. the app closed before saving one), newest first."""
        with self._lock:
            done = [b for b in self._batches.values() if b.status is BatchStatus.done and b.project_id is None]
        return sorted(done, key=lambda b: b.finished_at or 0, reverse=True)

    def all(self) -> list[Batch]:
        """Every chapter this run knows about (task list)."""
        with self._lock:
            return list(self._batches.values())

    def status_counts(self) -> dict[str, int]:
        """How many chapters are in each state (diagnostics report)."""
        with self._lock:
            return dict(Counter(b.status.value for b in self._batches.values()))

    # ---- memory guard ---------------------------------------------------------------------------
    @staticmethod
    def _ram() -> tuple[int, int]:
        vm = psutil.virtual_memory()
        return vm.available, vm.total

    def _ram_guard(self, batch: Batch, pixels: int, released: bool = False) -> None:
        """Before a group: if free RAM is under its estimated peak (or a slice of total RAM), unload the AI
        models (loaded ones only, once per chapter) and wait a little for memory to come back. If RAM is still
        short afterwards it moves on without waiting again: the run itself retries on OOM.
        `released`: the caller has just unloaded them (OOM retry), so only the wait is needed."""
        available, total = self._ram()
        need = max(min(pixels * BYTES_PER_PIXEL_PEAK, total // 2), int(total * RAM_LOW_FRACTION))
        if available >= need:
            return
        if not released:
            if batch.id in self._ram_released or not self.pipeline.models_loaded():
                return
            self._ram_released.add(batch.id)
            log.warning("Chapter %s: low RAM (%d MB free, ~%d MB needed): unloading models", batch.id,
                        available >> 20, need >> 20)
            self.pipeline.release_models(force=True)
            gc.collect()
        deadline = time.monotonic() + self.ram_wait_seconds
        while self._ram()[0] < need and time.monotonic() < deadline and not batch.cancel.is_set():
            batch.message = "Waiting for free memory"
            time.sleep(0.5)

    def _clean(self, batch: Batch, image: np.ndarray, pixels: int, **kwargs):
        """pipeline.run with the RAM guard; one retry after unloading models if memory ran out."""
        self._ram_guard(batch, pixels)
        try:
            return self.pipeline.run(image, **kwargs)
        except Exception as exc:
            if not _is_oom(exc) or batch.cancel.is_set():
                raise
            log.warning("Chapter %s: out of memory (%s); unloading models and retrying once", batch.id, exc)
            self.pipeline.release_models(force=True)
            gc.collect()
            self._ram_guard(batch, pixels, released=True)
            return self.pipeline.run(image, **kwargs)

    def discard(self, batch_id: str) -> Batch:
        """The user throws a chapter away: the only way a kept chapter leaves the disk (M12b3d)."""
        return self.discard_many([batch_id])[0]

    @staticmethod
    def _discard_block(batch: Batch) -> str | None:
        if batch.project_id is not None:
            return "project"
        if not (batch.status.final or batch.status is BatchStatus.interrupted):
            return "processing"
        return None

    def discard_many(self, batch_ids: list[str], busy=lambda batch_id: False) -> list[Batch]:
        """Delete chapters the user picked (M13b). Checked all or nothing: refused for a chapter of a project,
        one being processed (or `busy`, e.g. AutoPilot), and while one of them is being edited. A folder held
        open by another program stops the deletion there and is kept (ConflictError lists what went). The folder is
        renamed to `.discard-<id>` first (atomic, same volume; skipped by _load_saved) so a crash mid-delete
        never leaves a half chapter that comes back; leftovers are removed at the next start."""
        ids = list(dict.fromkeys(batch_ids))
        batches = [self.get(batch_id) for batch_id in ids]       # unknown id -> 404, nothing deleted
        taken, moved, failure = [], [], None
        try:
            for b in batches:                                   # no edit/undo of these chapters meanwhile
                if not b.edit_lock.acquire(timeout=10):
                    raise ConflictError("A chapter is being edited; try again in a moment.")
                taken.append(b.edit_lock)
            with self._lock:
                blocked = {b.id: self._discard_block(b) or ("processing" if busy(b.id) else None) for b in batches}
                blocked = {k: v for k, v in blocked.items() if v}
                if blocked:
                    if "project" in blocked.values():
                        raise ConflictError("A chapter belongs to a project; delete the project instead.",
                                            details={"blocked": blocked})
                    raise JobNotReadyError("A chapter is still being processed; cancel it first.",
                                           details={"blocked": blocked})
                previous = {b.id: b.status for b in batches}
                for b in batches:                               # resume() refuses them from here on
                    b.status = BatchStatus.cancelled
                    self._batches.pop(b.id, None)
            for b in batches:
                trash = self.root / f".discard-{b.id}"
                try:
                    b.dir.rename(trash)
                except FileNotFoundError:
                    moved.append((b, None))                     # already gone from the disk
                    continue
                except OSError as exc:                          # e.g. a file held open on Windows
                    failure = exc
                    break
                moved.append((b, trash))
            if failure is not None:                             # keep this one and the rest exactly as they were
                done = {b.id for b, _ in moved}
                with self._lock:
                    for b in batches:
                        if b.id not in done:
                            b.status = previous[b.id]
                            self._batches[b.id] = b
        finally:
            for lock in taken:
                lock.release()
        for b, trash in moved:
            b.cancel.set()
            if trash is not None:
                shutil.rmtree(trash, ignore_errors=True)
        if failure is not None:
            log.warning("Chapter discard stopped: %s", failure)
            raise ConflictError("A chapter folder is in use by another program; it was kept. Close it and try "
                                "again.", details={"discarded": [b.id for b, _ in moved]}) from failure
        return batches

    @staticmethod
    def disk_size(batch: Batch) -> int:
        """Bytes the chapter folder takes (originals, cleaned pages, ZIP, undo history)."""
        total = 0
        for root, _dirs, files in os.walk(batch.dir):
            for name in files:
                try:
                    total += os.stat(os.path.join(root, name)).st_size
                except OSError:
                    pass                                        # removed while counting
        return total

    def result_path(self, batch_id: str) -> Path:
        batch = self.get(batch_id)
        if batch.status is not BatchStatus.done:
            raise JobNotReadyError(f"Chapter job is {batch.status.value}; result not available.")
        self._ensure_archive(batch)
        path = batch.dir / "chapter-cleaned.zip"
        if not path.is_file():
            raise JobNotReadyError("The chapter archive is not ready.")
        return path

    def page_path(self, batch_id: str, page_number: int, original: bool = False) -> Path:
        batch = self.get(batch_id)
        if batch.status is not BatchStatus.done:
            raise JobNotReadyError(f"Chapter job is {batch.status.value}; previews are not ready.")
        if page_number < 1 or page_number > len(batch.outputs):
            raise JobNotFoundError(f"Cleaned page {page_number} was not found in this chapter.")
        output = batch.outputs[page_number - 1]
        use_original = original or not output["cleaned"]
        folder = "inputs" if use_original else "output"
        filename = output["input"] if use_original else output["output"]
        path = batch.dir / folder / Path(filename)
        if not path.is_file():
            raise JobNotReadyError("The cleaned page preview is not available.")
        return path

    MAX_PAGE_HISTORY = 20

    def edit_page(self, batch_id: str, page_number: int, edit, label: str, *,
                  sync_text_base: bool = True) -> Batch:
        """Apply `edit(original, original_alpha, current, current_alpha) -> (image, alpha)` to one
        cleaned page, keep the previous version for undo, save it and rebuild the chapter ZIP.

        When the page has typeset text, the text-free copy (text base) gets the same edit, so a later
        "apply text" redraws the translation on top of the repaired page instead of losing the repair."""
        batch = self.get(batch_id)
        if batch.status is not BatchStatus.done:
            raise JobNotReadyError(f"Chapter job is {batch.status.value}; pages cannot be edited yet.")
        if page_number < 1 or page_number > len(batch.outputs):
            raise JobNotFoundError(f"Page {page_number} was not found in this chapter.")
        output = batch.outputs[page_number - 1]
        if not output["cleaned"]:
            raise InvalidImageError("This page was left original; there is nothing to edit.")
        original_path = batch.dir / "inputs" / Path(output["input"])
        current_path = batch.dir / "output" / Path(output["output"])
        with batch.edit_lock:
            original, original_alpha = decode_image(original_path.read_bytes(), self.settings.max_pixels)
            previous_bytes = current_path.read_bytes()
            base_path = self.text_base_path(batch, page_number)
            base_before = base_path.read_bytes() if base_path.is_file() else None   # undo restores it too
            current, current_alpha = decode_image(previous_bytes, self.settings.max_pixels)
            image, alpha = edit(original, original_alpha, current, current_alpha)
            self._save_edit(batch, page_number, current_path, previous_bytes, base_before, image, alpha)
            if sync_text_base and base_path.is_file():
                try:
                    base, base_alpha = decode_image(base_path.read_bytes(), self.settings.max_pixels)
                    self._write_page(base_path, *edit(original, original_alpha, base, base_alpha))
                except Exception as exc:  # never lose the main edit because of the copy
                    log.warning("Chapter %s page %d: text base not updated: %s", batch.id, page_number, exc)
            output["edits"] = int(output.get("edits", 0)) + 1
            self._mark_archive_dirty(batch)
        log.info("Chapter %s page %d: %s", batch.id, page_number, label)
        return batch

    def _save_edit(self, batch: Batch, page_number: int, current_path: Path, previous_bytes: bytes,
                   base_before: bytes | None, image: np.ndarray, alpha: np.ndarray | None) -> None:
        """History push + redo clear + atomic write: the part of an edit shared by page and span edits."""
        self._push_history(batch, page_number, current_path.suffix, previous_bytes, base=base_before)
        self._clear_redo(batch, page_number)   # a new edit invalidates the redo chain
        self._write_page(current_path, image, alpha)

    SPAN_MARGIN = 256

    def edit_span(self, batch_id: str, y0: int, y1: int, edit, label: str, *, margin: int | None = None):
        """Edit global rows [y0, y1) of the continuous chapter. Only a window [y0-margin, y1+margin],
        clamped to the same-width segment, is loaded. `edit(original, original_alpha, current,
        current_alpha, window_y0) -> (image, alpha)` works on that window; only pages touched by
        [y0, y1) are written (+1 history entry each) and, like edit_page, so is their text-free base
        copy when they have one. Returns (batch, [pages written])."""
        batch = self.get(batch_id)
        if batch.status is not BatchStatus.done:
            raise JobNotReadyError(f"Chapter job is {batch.status.value}; pages cannot be edited yet.")
        margin = self.SPAN_MARGIN if margin is None else margin
        with batch.edit_lock:
            lay = chapter_space.layout(self.page_sizes(batch_id))
            y0, y1 = max(0, int(y0)), min(chapter_space.total_height(lay), int(y1))
            try:
                touched = chapter_space.pages_in(lay, y0, y1)
                seg = [e for e in lay if e["segment"] == lay[touched[0] - 1]["segment"]]
                wy0, wy1 = max(seg[0]["offset"], y0 - margin), min(seg[-1]["offset"] + seg[-1]["h"], y1 + margin)
                rows = chapter_space.split_rows(lay, wy0, wy1)
            except ValueError as exc:
                raise InvalidOptionsError(str(exc)) from exc
            cache: dict[int, tuple] = {}

            def page(n):
                if n not in cache:
                    output = batch.outputs[n - 1]
                    if not output["cleaned"] and n in touched:
                        raise InvalidImageError(f"Page {n} was left original; there is nothing to edit.")
                    if output["cleaned"]:
                        cur_path = batch.dir / "output" / Path(output["output"])
                        data = cur_path.read_bytes()
                        cur, cur_a = decode_image(data, self.settings.max_pixels)
                    org, org_a = decode_image((batch.dir / "inputs" / Path(output["input"])).read_bytes(),
                                              self.settings.max_pixels)
                    if not output["cleaned"]:      # context-only page: the original is the context, never written
                        cur, cur_a, cur_path, data = org, org_a, None, None
                    if org.shape[:2] != cur.shape[:2]:
                        raise InvalidMaskError(f"Page {n}: original and cleaned dimensions do not match.")
                    cache[n] = (org, org_a, cur, cur_a, cur_path, data)
                return cache[n]

            def alpha_of(n, k):
                a = page(n)[k]
                return np.full(page(n)[k - 1].shape[:2], 255, np.uint8) if a is None else a

            def strip(k, alpha=False):
                load = (lambda n: alpha_of(n, k + 1)) if alpha else (lambda n: page(n)[k])
                return chapter_space.crop_strip(load, lay, wy0, wy1)

            org, cur = strip(0), strip(2)
            has_alpha = any(page(n)[1] is not None or page(n)[3] is not None for n, *_ in rows)
            image, alpha = edit(org, strip(0, True) if has_alpha else None, cur,
                                strip(2, True) if has_alpha else None, wy0)
            bases: dict[int, tuple] = {}
            for n in touched:
                base_path = self.text_base_path(batch, n)
                if base_path.is_file():
                    bases[n] = (*decode_image(base_path.read_bytes(), self.settings.max_pixels), base_path)
            base_out = None
            if bases:   # same edit on the text-free copies (pages without one contribute their current pixels)
                try:
                    def base_page(n):
                        return bases[n][0] if n in bases else page(n)[2]
                    def base_alpha(n):
                        a = bases[n][1] if n in bases else page(n)[3]
                        return np.full(base_page(n).shape[:2], 255, np.uint8) if a is None else a
                    b_img = chapter_space.crop_strip(base_page, lay, wy0, wy1)
                    b_alpha = chapter_space.crop_strip(base_alpha, lay, wy0, wy1) if has_alpha else None
                    base_out = edit(org, strip(0, True) if has_alpha else None, b_img, b_alpha, wy0)
                except Exception as exc:  # never lose the main edit because of the copy
                    log.warning("Chapter %s: text bases not updated: %s", batch.id, exc)
            written = []
            for n, a, b, sa, sb in rows:
                if n not in touched:
                    continue
                _, _, page_cur, cur_a, cur_path, data = page(n)
                base_path = self.text_base_path(batch, n)
                new_img = page_cur.copy()
                new_img[a:b] = image[sa:sb]
                new_a = None
                if alpha is not None:
                    new_a = np.full(page_cur.shape[:2], 255, np.uint8) if cur_a is None else cur_a.copy()
                    new_a[a:b] = alpha[sa:sb]
                self._save_edit(batch, n, cur_path, data, base_path.read_bytes() if base_path.is_file() else None,
                                new_img, new_a)
                if n in bases and base_out is not None:
                    b_page, b_page_a, _ = bases[n]
                    nb = b_page.copy()
                    nb[a:b] = base_out[0][sa:sb]
                    nba = None
                    if base_out[1] is not None:
                        nba = np.full(nb.shape[:2], 255, np.uint8) if b_page_a is None else b_page_a.copy()
                        nba[a:b] = base_out[1][sa:sb]
                    self._write_page(base_path, nb, nba)
                batch.outputs[n - 1]["edits"] = int(batch.outputs[n - 1].get("edits", 0)) + 1
                written.append(n)
            self._mark_archive_dirty(batch)
        log.info("Chapter %s pages %s: %s", batch.id, written, label)
        return batch, written

    def make_editable(self, batch_id: str, page_number: int) -> Batch:
        """A page that could not be cleaned (or was left original) has no cleaned copy, so no tool could
        touch it. Give it one (a PNG copy of the original, which is also what Undo returns to)."""
        batch = self.get(batch_id)
        if batch.status is not BatchStatus.done:
            raise JobNotReadyError(f"Chapter job is {batch.status.value}; pages cannot be edited yet.")
        if page_number < 1 or page_number > len(batch.outputs):
            raise JobNotFoundError(f"Page {page_number} was not found in this chapter.")
        with batch.edit_lock:
            output, item = batch.outputs[page_number - 1], batch.inputs[page_number - 1]
            if output.get("cleaned"):
                return batch
            image, alpha = decode_image(item.source.read_bytes(), self.settings.max_pixels)
            target = batch.dir / "output" / item.output_name
            target.parent.mkdir(exist_ok=True)
            old = batch.dir / "output" / Path(output["output"]).name
            self._write_page(target, image, alpha)
            if old != target:
                old.unlink(missing_ok=True)
            output["output"] = item.output_name
            output["cleaned"] = True
            batch.succeeded += 1
            batch.errors = [e for e in batch.errors if e.get("file") != item.original_name]
            self._mark_archive_dirty(batch)
        return batch

    def undo_page(self, batch_id: str, page_number: int) -> Batch:
        """Put back the page version saved before the last edit."""
        batch = self.get(batch_id)
        if page_number < 1 or page_number > len(batch.outputs):
            raise JobNotFoundError(f"Page {page_number} was not found in this chapter.")
        output = batch.outputs[page_number - 1]
        with batch.edit_lock:
            history = self._history_dir(batch, page_number)
            versions = sorted(history.glob("*.bak"), key=lambda path: int(path.stem)) if history.is_dir() else []
            if not versions:
                raise JobNotReadyError("There is nothing to undo on this page.")
            latest = versions[-1]
            current_path = batch.dir / "output" / Path(output["output"])
            base_path = self.text_base_path(batch, page_number)
            self._push_history(batch, page_number, current_path.suffix, current_path.read_bytes(), redo=True,
                               base=base_path.read_bytes() if base_path.is_file() else None)
            tmp = current_path.with_name(current_path.name + ".tmp")
            tmp.write_bytes(latest.read_bytes())
            tmp.replace(current_path)
            self._restore_text_base(batch, page_number, latest, output)
            latest.unlink()
            latest.with_suffix(".base").unlink(missing_ok=True)
            output["edits"] = max(0, int(output.get("edits", 0)) - 1)
            output["restored"] = output["edits"] > 0
            self._mark_archive_dirty(batch)
        log.info("Chapter %s page %d: undo", batch.id, page_number)
        return batch

    def redo_page(self, batch_id: str, page_number: int) -> Batch:
        """Re-apply the edit removed by the last undo (any new edit clears the redo chain)."""
        batch = self.get(batch_id)
        if page_number < 1 or page_number > len(batch.outputs):
            raise JobNotFoundError(f"Page {page_number} was not found in this chapter.")
        output = batch.outputs[page_number - 1]
        with batch.edit_lock:
            redo = self._history_dir(batch, page_number, redo=True)
            versions = sorted(redo.glob("*.bak"), key=lambda path: int(path.stem)) if redo.is_dir() else []
            if not versions:
                raise JobNotReadyError("There is nothing to redo on this page.")
            latest = versions[-1]
            current_path = batch.dir / "output" / Path(output["output"])
            base_path = self.text_base_path(batch, page_number)
            self._push_history(batch, page_number, current_path.suffix, current_path.read_bytes(),
                               base=base_path.read_bytes() if base_path.is_file() else None)
            tmp = current_path.with_name(current_path.name + ".tmp")
            tmp.write_bytes(latest.read_bytes())
            tmp.replace(current_path)
            self._restore_text_base(batch, page_number, latest, output)
            latest.unlink()
            latest.with_suffix(".base").unlink(missing_ok=True)
            output["edits"] = int(output.get("edits", 0)) + 1
            output["restored"] = True
            self._mark_archive_dirty(batch)
        log.info("Chapter %s page %d: redo", batch.id, page_number)
        return batch

    # ---- translation / typesetting --------------------------------------------------------------
    def delete_page(self, batch_id: str, page_number: int) -> Batch:
        """Remove a page for good: its files and its entry; later pages are renumbered."""
        batch = self.get(batch_id)
        if batch.status is not BatchStatus.done:
            raise JobNotReadyError("The chapter is still being processed.")
        if page_number < 1 or page_number > len(batch.outputs):
            raise JobNotFoundError(f"Page {page_number} was not found in this chapter.")
        if len(batch.outputs) == 1:
            raise InvalidImageError("A chapter needs at least one page; delete the chapter instead.")
        with batch.edit_lock:
            output = batch.outputs[page_number - 1]
            for path in (batch.dir / "inputs" / Path(output["input"]).name, batch.dir / "output" / Path(output["output"]).name,
                         self.text_base_path(batch, page_number), self.scan_path(batch, page_number)):
                path.unlink(missing_ok=True)
            for folder in (self._history_dir(batch, page_number), self._history_dir(batch, page_number, redo=True)):
                shutil.rmtree(folder, ignore_errors=True)
            total = len(batch.outputs)
            for number in range(page_number + 1, total + 1):      # numbered per-page files shift down
                for old, new in ((self.text_base_path(batch, number), self.text_base_path(batch, number - 1)),
                                 (self.scan_path(batch, number), self.scan_path(batch, number - 1)),
                                 (self._history_dir(batch, number), self._history_dir(batch, number - 1)),
                                 (self._history_dir(batch, number, True), self._history_dir(batch, number - 1, True))):
                    if old.exists():
                        old.replace(new)
            del batch.outputs[page_number - 1]
            del batch.inputs[page_number - 1]
            self._fix_pieces_after_delete(batch, page_number, total - 1)
            if output.get("cleaned"):
                batch.succeeded = max(0, batch.succeeded - 1)
            batch.stats = {**(batch.stats or {}), "total": len(batch.outputs), "succeeded": batch.succeeded}
            self._mark_archive_dirty(batch)
            self._save_state(batch, force=True)                 # a restart must not see the removed page
        log.info("Chapter %s: page %d deleted", batch.id, page_number)
        return batch

    @staticmethod
    def scan_path(batch: Batch, page_number: int) -> Path:
        """Regions of one page found by the shared scanner (core/scanner.py)."""
        return batch.dir / "scan" / f"{page_number:03d}.json"

    def _fix_pieces_after_delete(self, batch: Batch, deleted: int, pages: int) -> None:
        """Seam pieces point at their owner's page: drop the deleted owner's pieces, shift the later ones."""
        for n in range(1, pages + 1):
            path = self.scan_path(batch, n)
            doc = ScanStore.load(path)
            if not doc:
                continue
            regions = [r for r in doc["regions"] if not (r.get("part_of") and r.get("owner_page") == deleted)]
            for r in regions:
                if r.get("part_of") and isinstance(r.get("owner_page"), int) and r["owner_page"] > deleted:
                    r["owner_page"] -= 1
            if regions != doc["regions"] or any(r.get("part_of") for r in regions):
                ScanStore.save(path, {**doc, "regions": regions})

    @staticmethod
    def _group_regions(boxes: list, joined: np.ndarray, row_ranges: dict, raw_start: int, core_start: int,
                       core_end: int) -> dict[int, list[dict]]:
        """Regions built on the joined strip. A region cut by a page seam stays whole on the page holding its
        centre (local coordinates, may pass the page edge); each other core page it reaches gets a light piece.
        shortcut: pieces only go to pages of this group's core; a seam between two groups gets none."""
        lay = chapter_space.layout([(joined.shape[1], row_ranges[i][1] - row_ranges[i][0])
                                    for i in range(raw_start, raw_start + len(row_ranges))])
        out: dict[int, list[dict]] = {i: [] for i in range(core_start, core_end)}
        for region in regions_from_boxes(boxes, joined):
            cy = min(max((region["text_box"][1] + region["text_box"][3]) // 2, 0), joined.shape[0] - 1)
            owner = chapter_space.page_of(lay, cy)
            if raw_start + owner - 1 not in out:
                continue
            local = shift_y(region, -lay[owner - 1]["offset"])
            out[raw_start + owner - 1].append(local)
            for e in lay:
                if e["page"] != owner and raw_start + e["page"] - 1 in out:
                    piece = seam_piece(shift_y(region, -e["offset"]), raw_start + owner, e["w"], e["h"])
                    if piece is not None:
                        out[raw_start + e["page"] - 1].append(piece)
        return {i: reading_order(r) for i, r in out.items()}

    def _store_scan(self, batch: Batch, index: int, boxes: list, original: np.ndarray, options: CleanOptions,
                    regions: list[dict] | None = None) -> None:
        """Keep what the cleaning pass detected, so translation never runs the detector again."""
        try:
            if regions is None:
                regions = regions_from_boxes(boxes, original)
            for region in regions:
                if options.scan_only:
                    region["clean"] = "pending"
                elif region["kind"] == "free" and not options.clean_free_text:
                    region["clean"] = "skipped"
                else:
                    region["clean"] = "cleaned"
            doc = new_scan_doc(index + 1, original, regions, detector=getattr(self.pipeline.detector, "name", "detector"),
                               cleaned=False)
            ScanStore.save(self.scan_path(batch, index + 1), doc)
            batch.outputs[index]["regions"] = len(regions)
        except Exception as exc:                # never fail a chapter because of the region file
            log.warning("Chapter %s page %d: regions not stored: %s", batch.id, index + 1, exc)

    @staticmethod
    def text_base_path(batch: Batch, page_number: int) -> Path:
        """Copy of the page without typeset text (PNG), created the first time text is applied."""
        return batch.dir / "textbase" / f"{page_number:03d}.png"

    def text_base(self, batch_id: str, page_number: int) -> Path:
        """Text-free version of a page: the saved base, or the current page if no text was applied."""
        batch = self.get(batch_id)
        base = self.text_base_path(batch, page_number)
        return base if base.is_file() else self.page_path(batch_id, page_number)

    def typeset_page(self, batch_id: str, page_number: int, layer_rgba: np.ndarray | None) -> Batch:
        """Draw a transparent text layer (same size as the page) over the text-free base.
        `None` removes the text (the page goes back to its text-free base)."""
        batch = self.get(batch_id)
        if page_number < 1 or page_number > len(batch.outputs):
            raise JobNotFoundError(f"Page {page_number} was not found in this chapter.")
        base_path = self.text_base_path(batch, page_number)

        def edit(original, original_alpha, current, current_alpha):
            if base_path.is_file():
                base, base_alpha = decode_image(base_path.read_bytes(), self.settings.max_pixels)
            else:
                base, base_alpha = current, current_alpha
                base_path.parent.mkdir(parents=True, exist_ok=True)
                self._write_page(base_path, base, base_alpha)
            if layer_rgba is None:
                return base, base_alpha
            if layer_rgba.shape[:2] != base.shape[:2]:
                raise InvalidImageError(
                    f"The text layer is {layer_rgba.shape[1]}x{layer_rgba.shape[0]}; the page is "
                    f"{base.shape[1]}x{base.shape[0]}.")
            a = layer_rgba[:, :, 3:4].astype(np.float32) / 255.0
            out = base.astype(np.float32) * (1 - a) + layer_rgba[:, :, :3].astype(np.float32) * a
            alpha = None if base_alpha is None else np.maximum(base_alpha, layer_rgba[:, :, 3])
            return np.clip(out + 0.5, 0, 255).astype(np.uint8), alpha

        label = "text removed" if layer_rgba is None else "translation typeset"
        batch = self.edit_page(batch_id, page_number, edit, label, sync_text_base=False)
        batch.outputs[page_number - 1]["typeset"] = layer_rgba is not None
        if layer_rgba is None:
            base_path.unlink(missing_ok=True)
        return batch

    def page_history(self, batch: Batch, page_number: int, redo: bool = False) -> int:
        history = self._history_dir(batch, page_number, redo)
        return len(list(history.glob("*.bak"))) if history.is_dir() else 0

    @staticmethod
    def _history_dir(batch: Batch, page_number: int, redo: bool = False) -> Path:
        return batch.dir / ("redo" if redo else "history") / f"{page_number:03d}"

    def _clear_redo(self, batch: Batch, page_number: int) -> None:
        redo = self._history_dir(batch, page_number, redo=True)
        if redo.is_dir():
            for path in redo.glob("*.bak"):
                path.unlink(missing_ok=True)
                path.with_suffix(".base").unlink(missing_ok=True)

    # ---- chapter ZIP: built lazily (on the first download) and kept as a cache until the next edit ----
    @staticmethod
    def _mark_archive_dirty(batch: Batch) -> None:
        (batch.dir / "archive.dirty").touch()

    def _ensure_archive(self, batch: Batch) -> None:
        flag, archive = batch.dir / "archive.dirty", batch.dir / "chapter-cleaned.zip"
        if flag.exists() or not archive.is_file():
            with batch.edit_lock:
                if flag.exists() or not archive.is_file():
                    self._rebuild_archive(batch)
                    flag.unlink(missing_ok=True)

    def page_sizes(self, batch_id: str) -> list[tuple[int, int]]:
        """(width, height) of every current page, read from the PNG/JPEG header when possible."""
        sizes = []
        batch = self.get(batch_id)
        for number in range(1, len(batch.outputs) + 1):
            path = self.page_path(batch_id, number)
            size = _header_size(path)
            if size is None:
                image, _ = decode_image(path.read_bytes(), self.settings.max_pixels)
                size = (image.shape[1], image.shape[0])
            sizes.append(size)
        return sizes

    def load_page(self, batch_id: str, page_number: int) -> np.ndarray:
        """Current (cleaned + edited) page as BGR; transparency is flattened onto white."""
        image, alpha = decode_image(self.page_path(batch_id, page_number).read_bytes(), self.settings.max_pixels)
        if alpha is not None and alpha.min() < 255:
            a = (alpha.astype(np.float32) / 255.0)[..., None]
            image = (image.astype(np.float32) * a + 255.0 * (1 - a)).astype(np.uint8)
        return image

    def _push_history(self, batch: Batch, page_number: int, suffix: str, data: bytes, redo: bool = False,
                      base: bytes | None = None) -> None:
        """Keep a page version for undo/redo. `base` = the text-free copy at that moment (a sibling
        `.base` file; none = the page had no typeset text then)."""
        history = self._history_dir(batch, page_number, redo)
        history.mkdir(parents=True, exist_ok=True)
        versions = sorted(history.glob("*.bak"), key=lambda path: int(path.stem))
        next_index = int(versions[-1].stem) + 1 if versions else 1
        (history / f"{next_index}.bak").write_bytes(data)
        if base is not None:
            (history / f"{next_index}.base").write_bytes(base)
        for old in versions[: max(0, len(versions) + 1 - self.MAX_PAGE_HISTORY)]:
            old.unlink(missing_ok=True)
            old.with_suffix(".base").unlink(missing_ok=True)

    def _restore_text_base(self, batch: Batch, page_number: int, version: Path, output: dict) -> None:
        """Undo/redo must bring back the matching text-free copy, otherwise applying text again would
        resurrect (or lose) a cleaning that was undone."""
        base_path = self.text_base_path(batch, page_number)
        saved = version.with_suffix(".base")
        if saved.is_file():
            base_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = base_path.with_name(base_path.name + ".tmp")
            tmp.write_bytes(saved.read_bytes())
            tmp.replace(base_path)
        else:
            base_path.unlink(missing_ok=True)
        output["typeset"] = saved.is_file()

    @staticmethod
    def _write_page(path: Path, image: np.ndarray, alpha: np.ndarray | None) -> None:
        if path.suffix.lower() == ".png":
            data = encode_png(image, alpha)
        else:
            ok, buf = cv2.imencode(path.suffix.lower(), image)
            if not ok:
                raise InvalidImageError("The edited page could not be encoded.")
            data = buf.tobytes()
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)

    def restore_page(self, batch_id: str, page_number: int, strokes: list[dict]) -> Batch:
        """Copy original pixels back onto a cleaned page and rebuild the chapter archive."""
        def edit(original, original_alpha, current, current_alpha):
            return restore_pixels(original, original_alpha, current, current_alpha, strokes)

        batch = self.edit_page(batch_id, page_number, edit, f"repaired ({len(strokes or [])} strokes)")
        batch.outputs[page_number - 1]["restored"] = True
        return batch

    @staticmethod
    def _rebuild_archive(batch: Batch) -> None:
        archive = batch.dir / "chapter-cleaned.zip"
        output_dir = batch.dir / "output"
        report_file = batch.dir / "report.json"
        report = None
        if report_file.is_file():
            try:
                report = report_file.read_bytes()
            except OSError:
                report = None
        if report is None and archive.is_file():                # chapters from before report.json: it lives in the ZIP
            try:
                with zipfile.ZipFile(archive) as zf:
                    report = zf.read("report.json")
            except (KeyError, zipfile.BadZipFile):
                report = None
        if report is not None:
            # The report is written when the chapter ends; "clean again" can rescue failed pages later.
            try:
                doc = json.loads(report)
                doc.update({"succeeded": batch.succeeded, "failed": len(batch.errors), "errors": batch.errors})
                report = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")
            except (ValueError, AttributeError):
                pass                                            # unreadable report: kept as it was
        tmp = archive.with_name(archive.name + ".tmp")
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
                page_paths = (path for path in output_dir.iterdir() if path.suffix.lower() in IMAGE_EXTENSIONS)
                for path in sorted(page_paths, key=lambda item: item.name):
                    zf.write(path, path.name)
                if report is not None:
                    zf.writestr("report.json", report)
            # Windows: a download still reading the old ZIP blocks the replace ("Access denied"); retried ~4 s.
            replace_file(tmp, archive)
        except PermissionError as exc:
            raise ConflictError("The chapter ZIP is still being downloaded. Try again in a moment.") from exc
        finally:
            tmp.unlink(missing_ok=True)                         # failed build or replace: the old ZIP stays as it was

    def shutdown(self) -> None:
        self._closing = True        # a stop is not a user cancel: unfinished chapters stay resumable
        for batch in list(self._batches.values()):
            batch.cancel.set()                                  # every chapter is written, done ones too (edits)
            self._save_state(batch, force=True, status=None if batch.status.final else BatchStatus.interrupted)
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _purge_expired(self) -> None:
        cutoff = time.time() - self.settings.job_ttl_seconds
        with self._lock:
            # only what the user stopped and that produced nothing; finished and resumable work is kept
            stale = [b for b in self._batches.values()
                     if b.status is BatchStatus.cancelled and b.succeeded == 0 and b.project_id is None
                     and max(b.finished_at or 0, b.touched_at) < cutoff]
            for batch in stale:
                self._batches.pop(batch.id, None)
        for batch in stale:
            shutil.rmtree(batch.dir, ignore_errors=True)

    def _run(self, batch: Batch, options: CleanOptions) -> None:
        try:
            self._process(batch, options)
        except Exception:
            log.exception("Chapter %s could not finish", batch.id)
            self._finish(batch, BatchStatus.failed, "Chapter processing failed. See the local log for details.")

    def _process(self, batch: Batch, options: CleanOptions) -> None:
        if batch.cancel.is_set():
            self._finish(batch, BatchStatus.cancelled, "Cancelled")
            return
        batch.status = BatchStatus.running
        batch.message = "Preparing joined chapter pages"
        output_dir = batch.dir / "output"
        output_dir.mkdir(exist_ok=True)
        page_stats: list[dict | None] = [None] * len(batch.inputs)
        shapes = [self._image_shape(item) for item in batch.inputs]
        # join_pages=False: every page is its own group (same path, so the split/resume/report logic is shared)
        groups = (self._stitch_groups(shapes) if options.join_pages
                  else [(i, i + 1, i, i + 1) for i in range(len(shapes))])
        processed = 0
        done = {i for i in range(len(batch.inputs)) if self._page_done(batch, i)}   # non-empty only on resume
        self._save_state(batch, force=True)

        for group_index, (raw_start, raw_end, core_start, core_end) in enumerate(groups):
            if batch.cancel.is_set():
                self._finish(batch, BatchStatus.cancelled, "Cancelled")
                return

            if all(i in done for i in range(core_start, core_end)):
                processed = batch.processed = max(batch.processed, core_end)
                continue
            batch.active = (core_start, core_end)
            frames: list[np.ndarray] = []
            alphas: dict[int, np.ndarray | None] = {}
            row_ranges: dict[int, tuple[int, int]] = {}
            current_y = 0
            try:
                for index in range(raw_start, raw_end):
                    image, alpha = decode_image(
                        batch.inputs[index].source.read_bytes(), self.settings.max_pixels
                    )
                    page_height = image.shape[0]
                    row_ranges[index] = (current_y, current_y + page_height)
                    current_y += page_height
                    frames.append(image)
                    alphas[index] = alpha

                joined = np.concatenate(frames, axis=0)
                frames.clear()
                batch.message = f"Cleaning joined pages {raw_start + 1}-{raw_end}"
                result = self._clean(
                    batch, joined, joined.shape[0] * joined.shape[1],
                    options=options,
                    cancel=batch.cancel,
                    page_segments=[row_ranges[index] for index in range(raw_start, raw_end)],
                    progress=lambda fraction, message: self._stitched_progress(
                        batch, processed, core_end - core_start, fraction, message,
                        raw_start, raw_end,
                    ),
                )
            except CancelledError:
                self._finish(batch, BatchStatus.cancelled, "Cancelled")
                return
            except Exception as exc:
                log.warning(
                    "Chapter %s stitched group %d (%d-%d) failed; retrying its pages separately: %s",
                    batch.id, group_index + 1, raw_start + 1, raw_end, exc,
                )
                frames.clear()
                batch.progress = processed / max(1, len(batch.inputs))
                if not self._process_individually(
                    batch, options, output_dir, range(core_start, core_end), page_stats, done
                ):
                    return
                processed = core_end
                continue

            joined_height = joined.shape[0]
            group_regions = self._group_regions(result.boxes, joined, row_ranges, raw_start, core_start, core_end)
            for index in range(core_start, core_end):
                if batch.cancel.is_set():
                    self._finish(batch, BatchStatus.cancelled, "Cancelled")
                    return
                if index in done:
                    batch.processed = max(batch.processed, index + 1)
                    continue
                item = batch.inputs[index]
                y0, y1 = row_ranges[index]
                page_image = result.image[y0:y1]
                try:
                    (output_dir / item.output_name).write_bytes(
                        encode_png(page_image, alphas[index])
                    )
                    page_mask = result.mask[y0:y1]
                    page_boxes = [
                        box for box in result.boxes
                        if y0 <= (box.bbox[1] + box.bbox[3]) // 2 < y1
                    ]
                    self._store_scan(batch, index, [], joined[y0:y1], options, regions=group_regions[index])
                    page_rois = len(find_rois(page_mask, options.margin_px)) if page_mask.any() else 0
                    height, width = page_image.shape[:2]
                    stats = {
                        "width": width,
                        "height": height,
                        "boxes": len(page_boxes),
                        "rois": page_rois,
                        "engine": result.stats["engine"],
                        "fallbacks": 0,
                        "duration_ms": int(result.stats["duration_ms"] * height / max(1, joined_height)),
                        "stitch_group": group_index + 1,
                        "joined_pages": raw_end - raw_start,
                    }
                    if not page_mask.any():
                        stats["note"] = "nothing to clean"
                    page_stats[index] = {"file": item.original_name, **stats}
                    batch.outputs[index]["cleaned"] = True
                    batch.succeeded += 1
                except Exception as exc:
                    self._preserve_failed_page(batch, index, item, output_dir, exc)
                    page_stats[index] = {
                        "file": item.original_name,
                        "error": "Page output could not be saved.",
                        "preserved_original": True,
                    }
                batch.processed = index + 1
                batch.progress = batch.processed / len(batch.inputs)
                self._save_state(batch)

            del joined, result
            batch.active = None
            processed = core_end

        if batch.cancel.is_set():
            self._finish(batch, BatchStatus.cancelled, "Cancelled")
            return
        if batch.succeeded == 0:
            batch.stats = {"total": len(batch.inputs), "succeeded": 0, "failed": len(batch.errors)}
            self._finish(batch, BatchStatus.failed, "No pages could be cleaned.")
            return

        report = {
            "total": len(batch.inputs),
            "succeeded": batch.succeeded,
            "failed": len(batch.errors),
            "pages": [item for item in page_stats if item is not None],
            "errors": batch.errors,
            "stitching": {
                "enabled": options.join_pages,
                "groups": len(groups),
                "pixel_budget": STITCH_PIXEL_BUDGET,
                "split_at_original_page_heights": True,
                "different_widths_processed_separately": True,
            },
        }
        # No ZIP here (it would double the chapter on disk): it is built on the first download, from output/ + this file.
        atomic_write(batch.dir / "report.json", json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"))
        batch.stats = {
            "total": len(batch.inputs), "succeeded": batch.succeeded,
            "failed": len(batch.errors), "stitched_groups": len(groups),
        }
        if options.scan_only:
            message = "Chapter scanned: review the regions, then clean and translate them (Plugins → Regions)"
        else:
            message = "Chapter cleaned" if not batch.errors else f"Chapter cleaned with {len(batch.errors)} original page(s)"
        self._finish(batch, BatchStatus.done, message)

    @staticmethod
    def _image_shape(item: BatchInput) -> tuple[int, int] | None:
        size = _header_size(item.source)       # PNG/JPEG: header only, no pixels in RAM
        if size is not None:
            return size[1], size[0]
        try:
            encoded = item.source.read_bytes()
            image = cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
            if image is None:
                return None
            height, width = image.shape[:2]
            return height, width
        except (OSError, cv2.error):
            return None

    @staticmethod
    def _stitch_groups(
        shapes: list[tuple[int, int] | None], pixel_budget: int = STITCH_PIXEL_BUDGET,
    ) -> list[tuple[int, int, int, int]]:
        """Return (joined start/end, output start/end) ranges with one-page context at seams."""
        groups: list[tuple[int, int, int, int]] = []
        index = 0
        while index < len(shapes):
            shape = shapes[index]
            if shape is None:
                groups.append((index, index + 1, index, index + 1))
                index += 1
                continue

            width = shape[1]
            run_end = index + 1
            while run_end < len(shapes) and shapes[run_end] is not None and shapes[run_end][1] == width:
                run_end += 1
            pixel_prefix = [0]
            for page_shape in shapes[index:run_end]:
                assert page_shape is not None
                pixel_prefix.append(pixel_prefix[-1] + page_shape[0] * page_shape[1])

            core_start = index
            while core_start < run_end:
                raw_start = max(index, core_start - 1)
                core_end = core_start
                selected: tuple[int, int, int, int] | None = None
                while core_end < run_end:
                    candidate_end = core_end + 1
                    raw_end = min(run_end, candidate_end + (1 if candidate_end < run_end else 0))
                    raw_pixels = pixel_prefix[raw_end - index] - pixel_prefix[raw_start - index]
                    if raw_pixels > pixel_budget:
                        if core_end == core_start:
                            # A single page is too large to join with context; clean it alone.
                            selected = (core_start, core_start + 1, core_start, core_start + 1)
                        break
                    selected = (raw_start, raw_end, core_start, candidate_end)
                    core_end = candidate_end

                if selected is None:
                    selected = (core_start, core_start + 1, core_start, core_start + 1)
                groups.append(selected)
                core_start = selected[3]
            index = run_end
        return groups

    def _process_individually(
        self, batch: Batch, options: CleanOptions, output_dir: Path,
        indexes: range, page_stats: list[dict | None], done: set[int] = frozenset(),
    ) -> bool:
        """Safe fallback if a joined chunk cannot be processed."""
        for index in indexes:
            if batch.cancel.is_set():
                self._finish(batch, BatchStatus.cancelled, "Cancelled")
                return False
            if index in done:
                continue
            item = batch.inputs[index]
            batch.active = (index, index + 1)
            batch.message = f"Retrying page {index + 1} separately"
            try:
                image, alpha = decode_image(item.source.read_bytes(), self.settings.max_pixels)
                result = self._clean(
                    batch, image, image.shape[0] * image.shape[1], options=options, cancel=batch.cancel,
                    progress=lambda fraction, message, page=index: self._progress(batch, page, fraction, message),
                )
                (output_dir / item.output_name).write_bytes(encode_png(result.image, alpha))
                self._store_scan(batch, index, result.boxes, image, options)
                page_stats[index] = {"file": item.original_name, **result.stats, "joined_pages": 1}
                batch.outputs[index]["cleaned"] = True
                batch.succeeded += 1
            except CancelledError:
                self._finish(batch, BatchStatus.cancelled, "Cancelled")
                return False
            except Exception as exc:
                self._preserve_failed_page(batch, index, item, output_dir, exc)
                page_stats[index] = {
                    "file": item.original_name,
                    "error": "This page could not be cleaned.",
                    "preserved_original": True,
                }
            batch.processed = index + 1
            batch.progress = batch.processed / len(batch.inputs)
            self._save_state(batch)
        return True

    @staticmethod
    def _preserve_failed_page(
        batch: Batch, index: int, item: BatchInput, output_dir: Path, exc: Exception,
    ) -> None:
        fallback_name = Path(item.output_name).with_suffix(item.source.suffix.lower()).name
        try:
            shutil.copyfile(item.source, output_dir / fallback_name)
            batch.outputs[index]["output"] = fallback_name
        except OSError:
            log.exception("Could not preserve original page %s in chapter %s", item.original_name, batch.id)
        if isinstance(exc, ToonixError):
            code, message = exc.code, exc.message
        elif _is_oom(exc):
            code, message = "out_of_memory", "Not enough memory to clean this page (original kept). Close other apps and use Retry."
        else:
            code, message = "page_failed", "This page could not be cleaned."
            log.exception("Chapter %s page %s crashed: %s", batch.id, item.original_name, exc)
        batch.errors.append({"page": index + 1, "file": item.original_name, "code": code, "message": message})
        log.warning("Chapter %s page %s failed: %s", batch.id, item.original_name, message)

    @staticmethod
    def _stitched_progress(
        batch: Batch, completed_before: int, core_count: int, fraction: float,
        message: str, raw_start: int, raw_end: int,
    ) -> None:
        batch.progress = min(
            0.995,
            (completed_before + fraction * core_count) / max(1, len(batch.inputs)),
        )
        batch.message = f"Cleaning joined pages {raw_start + 1}-{raw_end} · {message}"

    @staticmethod
    def _progress(batch: Batch, page_index: int, fraction: float, message: str) -> None:
        batch.progress = min(0.995, (page_index + fraction) / len(batch.inputs))
        batch.message = f"Page {page_index + 1}/{len(batch.inputs)} · {message}"

    def _finish(self, batch: Batch, status: BatchStatus, message: str) -> None:
        if self._closing and status is BatchStatus.cancelled:
            status, message = BatchStatus.interrupted, "Interrupted by shutdown: resume to finish"
        batch.active = None
        batch.message = message
        batch.finished_at = time.time()
        batch.status = status
        self._save_state(batch, force=True)


def _header_size(path: Path) -> tuple[int, int] | None:
    """Read (width, height) from a PNG or JPEG header without decoding the pixels."""
    try:
        with path.open("rb") as fh:
            head = fh.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
            if head[:2] != b"\xff\xd8":
                return None
            fh.seek(2)
            while True:
                marker = fh.read(2)
                if len(marker) < 2 or marker[0] != 0xFF:
                    return None
                length = int.from_bytes(fh.read(2), "big")
                if marker[1] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    data = fh.read(5)
                    return int.from_bytes(data[3:5], "big"), int.from_bytes(data[1:3], "big")
                fh.seek(length - 2, 1)
    except OSError:
        return None
