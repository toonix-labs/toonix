"""Cleaning pipeline: detect text -> build mask -> inpaint per region. No web/UI code in here."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import cv2
import numpy as np

from ..errors import (CancelledError, DetectionError, InpaintError, InvalidMaskError,
                      InvalidOptionsError, ModelUnavailableError, ToonixError)
from .detector import FREE_TEXT, TextBox, TextDetector, detect_text
from .inpaint import Inpainter, LamaOnnxInpainter, OpenCVInpainter, inpaint_packed
from .runtime import PROFILES, profile_settings, set_process_priority, trim_memory
from .mask import boxes_to_mask, combine_masks, find_rois

log = logging.getLogger("toonix.pipeline")
ProgressFn = Callable[[float, str], None]
ENGINES = {"auto", "lama", "opencv"}
MANUAL_DILATE_PX = 2  # swallow anti-aliased brush fringes so they do not bleed into the fill


@dataclass(frozen=True)
class CleanOptions:
    auto_detect: bool = True
    engine: str = "auto"
    min_confidence: float = 0.35
    dilate_px: int = 6
    margin_px: int = 48
    clean_free_text: bool = True  # also remove sound effects / captions drawn over the art
    performance: str = "balanced"  # eco | balanced | fast (CPU use while cleaning)
    scan_only: bool = False  # detect the regions (shared scanner) but do not clean yet
    # Chapters: True = neighbouring same-width pages are joined for detection and cleaning (context across the
    # seams), then split back into the original files; False = every page alone (its own borders only).
    join_pages: bool = True

    def __post_init__(self):
        if self.engine not in ENGINES:
            raise InvalidOptionsError(f"engine must be one of {sorted(ENGINES)}")
        if not 0.0 <= self.min_confidence <= 1.0:
            raise InvalidOptionsError("min_confidence must be between 0 and 1")
        if not 0 <= self.dilate_px <= 64:
            raise InvalidOptionsError("dilate_px must be between 0 and 64")
        if not 8 <= self.margin_px <= 512:
            raise InvalidOptionsError("margin_px must be between 8 and 512")
        if self.performance not in PROFILES:
            raise InvalidOptionsError(f"performance must be one of {list(PROFILES)}")


@dataclass
class CleanResult:
    image: np.ndarray
    mask: np.ndarray
    boxes: list[TextBox] = field(default_factory=list)
    stats: dict = field(default_factory=dict)


class CleaningPipeline:
    def __init__(self, detector: TextDetector | None, lama: Inpainter | None = None,
                 fallback: Inpainter | None = None):
        self.detector = detector
        self.lama = lama
        self.fallback: Inpainter = fallback or OpenCVInpainter()
        self._activity = threading.Lock()
        self._active_runs = 0
        self._extra_models: list = []   # e.g. the OCR reader: freed together with the AI models
        self.profile = "balanced"   # profile the loaded models were built with
        self.last_used = time.monotonic()
        self._reaper: threading.Thread | None = None
        self._stop_reaper = threading.Event()
        # Cleaning gate: automatic balloon cleaning waits at its next checkpoint while paused.
        # A pause is a lease that expires, so a closed browser can never leave cleaning stuck.
        self._pause_until = 0.0
        self._gate = threading.Condition()
        # Keep-alive lease: while the user has an AI tool selected the models stay loaded, so the
        # next stroke does not pay the ~25 s LaMa reload. Expires on its own (closed browser).
        self._keep_until = 0.0
        self._warming: threading.Thread | None = None

    # ---- pause / resume automatic cleaning (e.g. while the translation screen is open) -----
    def pause_cleaning(self, lease_seconds: float = 90.0) -> None:
        with self._gate:
            self._pause_until = time.monotonic() + max(5.0, float(lease_seconds))
        log.info("Automatic cleaning paused (lease %.0fs)", lease_seconds)

    def resume_cleaning(self) -> None:
        with self._gate:
            was_paused = self.cleaning_paused
            self._pause_until = 0.0
            self._gate.notify_all()
        if was_paused:
            log.info("Automatic cleaning resumed")

    @property
    def cleaning_paused(self) -> bool:
        return time.monotonic() < self._pause_until

    def _wait_if_paused(self, cancel: threading.Event | None) -> None:
        """Checkpoint: blocks (using no CPU) while cleaning is paused; returns early on cancel."""
        with self._gate:
            while self.cleaning_paused:
                if cancel is not None and cancel.is_set():
                    return
                self._gate.wait(timeout=min(1.0, max(0.05, self._pause_until - time.monotonic())))
                self.last_used = time.monotonic()   # paused work is not "idle": keep the models

    # ---- performance profile & idle memory release ---------------------------------------
    def _apply_profile(self, profile: str) -> None:
        if self._active_runs > 1 and profile != self.profile:
            profile = self.profile   # never rebuild models under a job that is still running
        self.profile = profile
        for model in (self.detector, self.lama):
            setter = getattr(model, "set_profile", None)
            if callable(setter):
                setter(profile)
        set_process_priority(profile_settings(profile)["priority"])

    def _begin(self, profile: str) -> None:
        with self._activity:
            self._active_runs += 1
            self._apply_profile(profile)
            self.last_used = time.monotonic()

    def _end(self) -> None:
        with self._activity:
            self._active_runs -= 1
            self.last_used = time.monotonic()
            if self._active_runs == 0:
                set_process_priority("normal")

    def register_model(self, model) -> None:
        """Let another lazily loaded model (with .loaded/.release()) be freed when idle."""
        self._extra_models.append(model)

    def models_loaded(self) -> bool:
        return any(getattr(model, "loaded", False) for model in (self.detector, self.lama, *self._extra_models))

    # ---- warm-up / keep-alive (AI tools in the editor) ------------------------------------------
    @property
    def models_loading(self) -> bool:
        return self._warming is not None and self._warming.is_alive()

    def keep_alive(self, seconds: float) -> None:
        self._keep_until = max(self._keep_until, time.monotonic() + max(0.0, min(float(seconds), 1800.0)))
        self.last_used = time.monotonic()

    def warm(self, which: tuple[str, ...] = ("lama",), keep_seconds: float = 0.0) -> dict:
        """Load the models in a background thread (returns at once). Used when the user picks an
        AI tool, so the model is ready when the stroke ends instead of loading after it."""
        if keep_seconds:
            self.keep_alive(keep_seconds)
        targets = [m for name, m in (("lama", self.lama), ("detector", self.detector))
                   if name in which and m is not None and not getattr(m, "loaded", True)]
        if targets and not self.models_loading:
            def load() -> None:
                for model in targets:
                    try:
                        getter = getattr(model, "_session", None) or getattr(model, "_get_session", None)
                        if callable(getter):
                            getter()
                    except Exception as exc:          # reported again by the real run
                        log.warning("Warm-up of %s failed: %s", getattr(model, "name", model), exc)
                self.last_used = time.monotonic()
            self._warming = threading.Thread(target=load, daemon=True, name="toonix-warmup")
            self._warming.start()
        return {"loading": self.models_loading, "loaded": self.models_loaded()}

    def release_models(self, force: bool = False) -> bool:
        """Unload the AI models when nothing is running. Returns True if memory was freed.
        Without `force` (idle reaper) a live keep-alive lease or a warm-up keeps them."""
        if not force and (time.monotonic() < self._keep_until or self.models_loading):
            return False
        with self._activity:
            if self._active_runs or not self.models_loaded():
                return False
            for model in (self.detector, self.lama, *self._extra_models):
                release = getattr(model, "release", None)
                if callable(release):
                    release()
        trim_memory()
        log.info("AI models unloaded after inactivity (they reload automatically on the next cleanup)")
        return True

    idle_unload_seconds = 0   # 0 = never free the models automatically (changed from Settings)

    def start_idle_reaper(self, idle_seconds: int, check_every: float = 15.0) -> None:
        """Background thread: free the models after `idle_unload_seconds` without any work.
        The value can be changed at runtime; 0 disables it (the thread then just sleeps)."""
        self.idle_unload_seconds = max(0, int(idle_seconds))
        if self._reaper is not None:
            return

        def loop() -> None:
            while not self._stop_reaper.wait(check_every):
                idle = self.idle_unload_seconds
                if idle > 0 and time.monotonic() - self.last_used >= idle and self.models_loaded():
                    self.release_models()

        self._reaper = threading.Thread(target=loop, daemon=True, name="toonix-idle-reaper")
        self._reaper.start()

    def stop_idle_reaper(self) -> None:
        self._stop_reaper.set()

    def describe(self) -> dict:
        from .runtime import describe as describe_runtime
        lama_ok = bool(self.lama and getattr(self.lama, "is_available", lambda: True)())
        bubble_detector = getattr(self.detector, "name", None) == "comic-bubble-onnx"
        bubble_cached = bool(getattr(self.detector, "is_model_cached", lambda: True)()) if self.detector else False
        return {
            "ocr": {"available": self.detector is not None, "engine": getattr(self.detector, "name", None)},
            "bubble_detection": {"available": bubble_detector, "model_cached": bubble_cached,
                                 "classes": ["bubble", "text_bubble", "text_free"] if bubble_detector else []},
            "inpaint": {"lama_available": lama_ok, "fallback": self.fallback.name,
                        "default": self.lama.name if lama_ok else self.fallback.name},
            "device": describe_runtime(),
        }

    def _pick_engine(self, requested: str) -> Inpainter:
        lama_ok = bool(self.lama and getattr(self.lama, "is_available", lambda: True)())
        if requested == "opencv":
            return self.fallback
        if requested == "lama" and not lama_ok:
            raise ModelUnavailableError("engine='lama' requested but the LaMa model is not installed.")
        return self.lama if lama_ok else self.fallback  # type: ignore[return-value]

    def run(self, image: np.ndarray, *, manual_mask: np.ndarray | None = None,
            options: CleanOptions | None = None, progress: ProgressFn | None = None,
            cancel: threading.Event | None = None,
            page_segments: list[tuple[int, int]] | None = None) -> CleanResult:
        opts = options or CleanOptions()
        # The speed profile applies to automatic balloon cleaning. Manual-only runs (AI
        # reconstruction brush) keep whatever is loaded, so they never trigger a model reload.
        self._begin(opts.performance if opts.auto_detect else self.profile)
        try:
            return self._run(image, manual_mask=manual_mask, opts=opts, progress=progress,
                             cancel=cancel, page_segments=page_segments)
        finally:
            self._end()

    def _inpaint_packed(self, result, mask, rois, inpainter, stats, report, cancel) -> set:
        """Fast mode: run non-overlapping regions together through one model pass."""
        chosen: list[tuple[int, int, int, int]] = []
        for roi in rois:
            x0, y0, x1, y1 = roi
            if all(x1 <= a0 or a1 <= x0 or y1 <= b0 or b1 <= y0 for a0, b0, a1, b1 in chosen):
                chosen.append(roi)
        if len(chosen) < 2:
            return set()
        if cancel is not None and cancel.is_set():
            raise CancelledError("Job cancelled.")
        crops = [result[y0:y1, x0:x1].copy() for x0, y0, x1, y1 in chosen]
        masks = [np.ascontiguousarray(mask[y0:y1, x0:x1]) for x0, y0, x1, y1 in chosen]
        try:
            outputs = inpaint_packed(inpainter, crops, masks,
                                     workers=profile_settings(stats["performance"])["workers"])
        except Exception as exc:
            log.warning("Packed inpainting failed (%s); processing regions one by one", exc)
            return set()
        for (x0, y0, x1, y1), out in zip(chosen, outputs):
            result[y0:y1, x0:x1] = out
        stats["packed_regions"] = len(chosen)
        report(0.7, f"Cleaned {len(chosen)} regions together (fast mode)")
        return set(chosen)

    def _run(self, image: np.ndarray, *, manual_mask, opts: CleanOptions, progress,
             cancel, page_segments) -> CleanResult:
        user_report: ProgressFn = progress or (lambda f, m: None)
        if opts.auto_detect:
            # Every progress step (detector tile, cleaned region) is a pause checkpoint.
            def report(fraction: float, message: str) -> None:
                if self.cleaning_paused:
                    user_report(fraction, "Paused while the translation screen is open")
                    self._wait_if_paused(cancel)
                    if cancel is not None and cancel.is_set():
                        raise CancelledError("Job cancelled.")
                user_report(fraction, message)
            report(0.0, "Starting")
        else:
            report = user_report
        t0 = time.perf_counter()
        h, w = image.shape[:2]
        if manual_mask is not None and manual_mask.shape[:2] != (h, w):
            raise InvalidMaskError("Mask size does not match the image.")
        inpainter = self._pick_engine(opts.engine)

        boxes: list[TextBox] = []
        auto_mask = None
        if opts.auto_detect:
            try:
                if self.detector is None:
                    raise ModelUnavailableError("No OCR engine is available (pip install easyocr).")
                boxes = detect_text(self.detector, image, min_confidence=opts.min_confidence,
                                    progress=lambda f, m: report(0.4 * f, m),
                                    page_segments=page_segments)
                # Every detected box is returned (the shared region scanner keeps captions for
                # translation); only the ones to clean go into the mask.
                clean_boxes = boxes if opts.clean_free_text else [b for b in boxes if b.text != FREE_TEXT]
                auto_mask = None if opts.scan_only else boxes_to_mask((h, w), clean_boxes, opts.dilate_px, image)
            except ToonixError as exc:
                if manual_mask is None:
                    raise
                log.warning("Auto-detect skipped, using manual mask only: %s", exc.message)
            except Exception as exc:
                if manual_mask is None:
                    raise DetectionError(f"Text detection failed: {exc}") from exc
                log.warning("Auto-detect crashed, using manual mask only: %s", exc)

        if manual_mask is not None and manual_mask.any():
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * MANUAL_DILATE_PX + 1,) * 2)
            manual_mask = cv2.dilate(manual_mask, k)
        mask = combine_masks(auto_mask, manual_mask)
        result = image.copy()
        cleaned_boxes = boxes if opts.clean_free_text else [b for b in boxes if b.text != FREE_TEXT]
        stats = {"width": w, "height": h, "boxes": len(cleaned_boxes),
                 "free_text": sum(1 for b in cleaned_boxes if b.text == FREE_TEXT), "rois": 0,
                 "engine": inpainter.name, "fallbacks": 0}
        if opts.scan_only and opts.auto_detect:
            stats["note"] = "scanned only"
            stats["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            report(1.0, "Scanned")
            return CleanResult(result, np.zeros((h, w), np.uint8), boxes, stats)
        if mask is None or not mask.any():
            stats["note"] = "nothing to clean"
            stats["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            report(1.0, "Nothing to clean")
            return CleanResult(result, np.zeros((h, w), np.uint8), boxes, stats)

        rois = find_rois(mask, opts.margin_px)
        stats["rois"] = len(rois)
        stats["performance"] = opts.performance
        if (profile_settings(opts.performance)["pack"] and isinstance(inpainter, LamaOnnxInpainter)
                and len(rois) > 1):
            packed = self._inpaint_packed(result, mask, rois, inpainter, stats, report, cancel)
            rois = [roi for roi in rois if roi not in packed]
        for i, (x0, y0, x1, y1) in enumerate(rois):
            if cancel is not None and cancel.is_set():
                raise CancelledError("Job cancelled.")
            crop = result[y0:y1, x0:x1].copy()
            m = np.ascontiguousarray(mask[y0:y1, x0:x1])
            try:
                out = inpainter.inpaint(crop, m)
            except Exception as exc:
                if inpainter is self.fallback:
                    raise InpaintError(f"Inpainting failed: {exc}") from exc
                log.warning("%s failed on ROI %s (%s); using %s", inpainter.name,
                            (x0, y0, x1, y1), exc, self.fallback.name)
                stats["fallbacks"] += 1
                out = self.fallback.inpaint(crop, m)
            result[y0:y1, x0:x1] = out
            report(0.4 + 0.6 * (i + 1) / len(rois), f"Cleaning region {i + 1}/{len(rois)}")

        stats["duration_ms"] = int((time.perf_counter() - t0) * 1000)
        log.info("Cleaned %dx%d: %d boxes, %d regions, engine=%s, %d fallbacks, %d ms", w, h,
                 len(boxes), stats["rois"], inpainter.name, stats["fallbacks"], stats["duration_ms"])
        return CleanResult(result, mask, boxes, stats)
