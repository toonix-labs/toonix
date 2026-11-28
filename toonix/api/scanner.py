"""Shared region scanner API: one detection per page, used by cleaning and translation.

  GET    /api/batches/{id}/pages/{n}/regions                 regions of the page (scans once if missing)
  POST   /api/batches/{id}/pages/{n}/scan                    scan again (keeps manual regions and texts)
  POST   /api/batches/{id}/scan                              {"pages": [..]?, "force": false} batch scan
  GET    /api/batches/{id}/regions/summary                   per page: regions, to clean, translated
  POST   /api/batches/{id}/pages/{n}/regions                 {"box": [x0,y0,x1,y1], "kind"?} add one
  PATCH  /api/batches/{id}/pages/{n}/regions/{rid}           {"box"?, "kind"?, "text"?, "translation"?, "clean"?}
  DELETE /api/batches/{id}/pages/{n}/regions/{rid}
  POST   /api/batches/{id}/pages/{n}/regions/ocr             {"ids"?, "force"?}   OCR per region
  POST   /api/batches/{id}/pages/{n}/regions/translate       {"ids"?, "engine", "source", "target", "context",
                                                              "as_proposal"?, "only_failed"?, "keep_edited"?, "instruction"?}
  POST   /api/batches/{id}/pages/{n}/regions/{rid}/proposal/accept   proposal -> translation (old one -> history)
  POST   /api/batches/{id}/pages/{n}/regions/{rid}/proposal/reject   drop the proposal, nothing else changes
  POST   /api/batches/{id}/pages/{n}/regions/{rid}/history/restore   {"index": i}  history[i] -> translation
  GET    /api/batches/{id}/chapter-state                     {work_mode, initial_translation_done, updated_at}
  PUT    /api/batches/{id}/chapter-state                     {"work_mode"?, "initial_translation_done"?}
  GET    /api/batches/{id}/typeset                           the plugin's text boxes (scan/typeset.json) or null
  PUT    /api/batches/{id}/typeset                           {"pages": {...}, ...}  replaces it
  POST   /api/batches/{id}/typeset/apply                     {"pages"?: [n]}  letter pages on the server
  POST   /api/batches/{id}/pages/{n}/regions/clean           {"ids"?}  clean regions (default: the pending ones)

Regions live in <batch>/scan/NNN.json (saved with projects). The chapter cleaning pass writes them
from the detection it already ran (BatchManager._store_scan), so translation never detects again.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path

import numpy as np
from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from ..core import chapter_space
from ..core.detector import detect_text
from ..core.imageio import decode_image
from ..core.local_mt import LocalMTError, ModelNotInstalled, RuntimeMissing
from ..core.mask import boxes_to_mask
from ..core.ocr import STANDARD, TextReader, reader_for
from ..core.pipeline import CleanOptions, CleaningPipeline
from ..core.scanner import (CLEAN_STATES, HISTORY_ORIGINS, KINDS, TRANSLATED_STATES, ScanStore, build_region, derived_state,
                            drop_nested_unread, is_piece, load_chapter, merge_rescan, new_scan_doc, reading_order, regions_from_boxes,
                            save_chapter, set_translation, text_boxes_for_cleaning)
from ..core.project_store import read_text_retry
from ..core.style_clone import estimate_style
from ..core.providers import ProviderError
from ..core.translator import CJK as _CJK, LATIN_TARGETS, TranslationError, not_in_target_script
from ..errors import ConflictError, InvalidOptionsError, JobNotFoundError, JobNotReadyError, ModelUnavailableError, ToonixError
from .batches import BatchManager, BatchStatus

log = logging.getLogger("toonix.scanner")
MAX_TEXT = 4000


class RegionNotFoundError(ToonixError):
    code, status = "region_not_found", 404


_PROVIDER_PREFIX = re.compile(r"^\s*(google|mymemory|nvidia|gemini|openai|anthropic|openrouter)\s*:", re.I)


def _has_translation(region: dict) -> bool:
    return region["translate"] in TRANSLATED_STATES and bool((region.get("translation") or "").strip())


def _left_in_source(region: dict, target: str | None) -> bool:
    """Saved as an AI translation, but the engine left the original alphabet (older projects hold these).
    Hand-edited lines are the user's choice and never count."""
    return region["translate"] in ("translated", "review") and not_in_target_script(region.get("translation"), target)


def clear_error(region: dict) -> None:
    region.pop("translate_error", None)
    region.pop("translate_error_kind", None)


# A provider that masks words in its answer (f***, ****, [censored]) changed what the balloon says: not a translation.
_CENSOR = re.compile(r"\w\*{2,}|\*{3,}|\[(?:censored|redacted|censura(?:do)?|removido|omitido)\]|\b(?:CENSORED|REDACTED)\b", re.I)


def censored(value: str, original: str) -> bool:
    return bool(_CENSOR.search(value or "")) and not _CENSOR.search(original or "")


AI_READ = "ai-assist"         # region["ocr_engine"] after the user accepted an AI reading (never auto re-read)
OCR_HELP_CONFIDENCE = 0.7     # below this (or nothing read) the local OCR "had a problem" (same line as the Inspector)
CROP_PAD, CROP_MAX_SIDE = 8, 1024


def needs_ocr_help(region: dict) -> bool:
    """A region the local OCR read badly: nothing found, or low confidence. Hand-typed and AI-accepted text,
    ignored regions and regions never read (the local OCR goes first) are left alone."""
    if is_piece(region) or region.get("ocr_engine") in ("manual", AI_READ) or region.get("translate") == "ignored":
        return False
    confidence = region.get("ocr_confidence")
    if confidence is None:
        return False
    return not (region.get("text") or "").strip() or confidence < OCR_HELP_CONFIDENCE


def _needs_translation(region: dict, target: str) -> bool:
    """Pending for `target`: never translated, failed, original changed, another language, or left untranslated."""
    return (not _has_translation(region) or bool(region.get("translation_stale"))
            or (region.get("translation_target") or "pt-BR") != target or _left_in_source(region, target))


MANUAL_MERGE_SECONDS = 120      # successive manual edits (client debounce) within this window are one version


def valid_translation(value, original: str = "") -> bool:
    """Empty, non-text or provider-error-looking answers are never saved as a translation."""
    if not isinstance(value, str) or not value.strip():
        return False
    if _PROVIDER_PREFIX.match(value) and _PROVIDER_PREFIX.match(original or ""):
        return True          # the balloon itself starts with "Google:" etc.: a faithful translation, not an error
    return not (_PROVIDER_PREFIX.match(value) or "ProviderError" in value)


class RegionService:
    def __init__(self, batches: BatchManager, pipeline: CleaningPipeline, translator_ref=lambda: None) -> None:
        self.batches = batches
        self.pipeline = pipeline
        self.reader = TextReader()
        self.translator_ref = translator_ref
        self.ocr_assist_config = lambda: {}     # {"provider", "model"} from Settings -> OCR (set by the app)
        self.store = ScanStore()
        self.detections = 0                     # detector runs started by this service (tests, logs)
        self._cancel: dict[str, threading.Event] = {}   # per chapter: stop an external-API translation
        self.memory = None                      # TranslationMemory (app.py); None = nothing learned or reused
        self.series_projects = lambda project_id: []   # other projects of the same series (app.py)
        self.saved_glossary = lambda project_id: []    # glossary saved in another project (app.py)
        register = getattr(pipeline, "register_model", None)
        if callable(register):
            register(self.reader)

    # ---- helpers ---------------------------------------------------------------------------------
    def _batch(self, batch_id: str, page: int):
        batch = self.batches.get(batch_id)
        if batch.status is not BatchStatus.done:
            raise JobNotReadyError("The chapter is still being processed.")
        if page < 1 or page > len(batch.outputs):
            raise JobNotFoundError(f"Page {page} was not found in this chapter.")
        return batch

    def _original(self, batch_id: str, page: int) -> np.ndarray:
        image, _ = decode_image(self.batches.page_path(batch_id, page, original=True).read_bytes(),
                                self.batches.settings.max_pixels)
        return image

    def _detect(self, batch, original: np.ndarray) -> list[dict]:
        if self.pipeline.detector is None:
            raise ModelUnavailableError("The speech-balloon detector is not available.")
        options = batch.options or {}
        boxes = detect_text(self.pipeline.detector, original, min_confidence=float(options.get("min_confidence", 0.35)))
        self.detections += 1
        self.pipeline.last_used = time.monotonic()
        regions = regions_from_boxes(boxes, original)
        for region in regions:
            if options.get("scan_only"):
                region["clean"] = "pending"
            elif region["kind"] == "free" and options.get("clean_free_text") is False:
                region["clean"] = "skipped"
            else:
                region["clean"] = "cleaned"
        return regions

    def _with_doc(self, batch_id: str, page: int, change=None, *, scan_if_missing: bool = True) -> dict:
        """Load (and scan once if missing) the page document; `change(doc, original)` edits it under lock."""
        batch = self._batch(batch_id, page)
        path = self.batches.scan_path(batch, page)
        with self.store.lock(path):
            doc = self.store.load(path)
            original = None
            if doc is not None:
                kept = drop_nested_unread(doc["regions"])
                if len(kept) != len(doc["regions"]):
                    log.info("Chapter %s page %d: %d duplicate region(s) removed", batch_id, page, len(doc["regions"]) - len(kept))
                    doc["regions"] = kept
                    self.store.save(path, doc)
                    batch.outputs[page - 1]["regions"] = len(kept)
            if doc is None:
                if not scan_if_missing:
                    return {"page": page, "regions": [], "scanned": False}
                original = self._original(batch_id, page)
                doc = new_scan_doc(page, original, self._detect(batch, original),
                                   detector=getattr(self.pipeline.detector, "name", "detector"), cleaned=False)
                self.store.save(path, doc)
                batch.outputs[page - 1]["regions"] = len(doc["regions"])
                log.info("Chapter %s page %d scanned: %d regions", batch_id, page, len(doc["regions"]))
            if change is not None:
                if original is None:
                    original = self._original(batch_id, page)
                change(doc, original)
                doc["regions"] = reading_order(doc["regions"])
                self.store.save(path, doc)
                batch.outputs[page - 1]["regions"] = len(doc["regions"])
            return doc

    @staticmethod
    def _find(doc: dict, region_id: str) -> dict:
        for region in doc["regions"]:
            if region["id"] == region_id:
                return region
        raise RegionNotFoundError(f"Region {region_id} was not found on this page.")

    @staticmethod
    def _box(value) -> list[int]:
        if not (isinstance(value, list) and len(value) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)):
            raise InvalidOptionsError('Send "box": [x0, y0, x1, y1] in page pixels.')
        x0, y0, x1, y1 = (int(round(v)) for v in value)
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]

    @staticmethod
    def _ids(doc: dict, ids) -> list[dict]:
        regions = [r for r in doc["regions"] if not is_piece(r)]        # seam pieces carry no text of their own
        if ids is None:
            return regions
        if not isinstance(ids, list):
            raise InvalidOptionsError('"ids" must be a list of region ids.')
        wanted = set(map(str, ids))
        return [r for r in regions if r["id"] in wanted]

    # ---- scan --------------------------------------------------------------------------------------
    def regions(self, batch_id: str, page: int, scan: bool = True) -> dict:
        return self._with_doc(batch_id, page, scan_if_missing=scan)

    def _drop_orphan_pieces(self, batch, page: int, regions: list[dict]) -> list[dict]:
        """A seam piece whose owner is gone (or changed id) on its owner page is dropped."""
        owners: dict[int, set] = {}
        def alive(r) -> bool:
            op = r.get("owner_page")
            if op not in owners:
                src = regions if op == page else (self.store.load(self.batches.scan_path(batch, op)) or {}).get("regions", [])                     if isinstance(op, int) else []
                owners[op] = {x["id"] for x in src if not is_piece(x)}
            return r["part_of"] in owners[op]
        return [r for r in regions if not is_piece(r) or alive(r)]

    def rescan(self, batch_id: str, page: int) -> dict:
        batch = self._batch(batch_id, page)
        path = self.batches.scan_path(batch, page)
        with self.store.lock(path):
            old = self.store.load(path)
            original = self._original(batch_id, page)
            fresh = self._detect(batch, original)
            regions = self._drop_orphan_pieces(batch, page, merge_rescan(old["regions"], fresh) if old else fresh)
            doc = new_scan_doc(page, original, regions, detector=getattr(self.pipeline.detector, "name", "detector"),
                               cleaned=False)
            self.store.save(path, doc)
            batch.outputs[page - 1]["regions"] = len(regions)
            return doc

    def scan_chapter(self, batch_id: str, pages=None, force: bool = False) -> dict:
        batch = self.batches.get(batch_id)
        numbers = range(1, len(batch.outputs) + 1) if pages is None else pages
        result = []
        for page in numbers:
            try:
                page = int(page)
                if force:
                    doc = self.rescan(batch_id, page)
                    result.append({"page": page, "regions": len(doc["regions"]), "scanned": True})
                else:
                    had = self.batches.scan_path(self._batch(batch_id, page), page).is_file()
                    doc = self._with_doc(batch_id, page)
                    result.append({"page": page, "regions": len(doc["regions"]), "scanned": not had})
            except ToonixError as exc:
                result.append({"page": page, "error": exc.message})
            except (TypeError, ValueError):
                result.append({"page": page, "error": "Invalid page number."})
        return {"pages": result}

    def summary(self, batch_id: str, target: str | None = None) -> dict:
        """Per-page report: counts per kind, OCR/translation progress and review flags.
        `target`: the language currently selected; translations made for another one count as `outdated`."""
        batch = self.batches.get(batch_id)
        pages = []
        for page in range(1, len(batch.outputs) + 1):
            output = batch.outputs[page - 1]
            doc = self.store.load(self.batches.scan_path(batch, page))
            if doc is not None:
                doc["regions"] = drop_nested_unread(doc["regions"])
            if doc is None:
                pages.append({"page": page, "file": output.get("file"), "scanned": False, "skipped": bool(output.get("skipped")),
                              "has_result": bool(output.get("cleaned")),
                              "regions": 0, "read": 0, "translated": 0, "to_clean": 0, "flags": ["not scanned"]})
                continue
            regions = [r for r in doc["regions"] if not is_piece(r)]
            flags = []
            if not regions:
                flags.append("no regions found")
            unread = [r for r in regions if r.get("ocr_confidence") is not None and not (r.get("text") or "").strip()]
            if unread:
                flags.append(f"{len(unread)} region(s) with no text read")
            low = [r for r in regions if r.get("text") and (r.get("ocr_confidence") or 1) < OCR_HELP_CONFIDENCE
                   and r.get("ocr_engine") not in ("manual", AI_READ)]     # text the user typed or accepted is fine
            if low:
                flags.append(f"{len(low)} low-confidence OCR")
            failed = sum(r["translate"] == "failed" for r in regions)
            if failed:
                flags.append(f"{failed} translation(s) failed")
            refused = sum(r["translate"] == "failed" and r.get("translate_error_kind") == "content_blocked" for r in regions)
            if refused:
                flags.append(f"{refused} refused by a provider's content policy: retry with another model")
            if any(r.get("stale") or r.get("translation_stale") for r in regions):
                flags.append("edited: read or translate again")
            if (target or "pt-BR") in LATIN_TARGETS:
                left = [r for r in regions if r["translate"] in ("translated", "review")
                        and _CJK.search(r.get("translation") or "")]
                if left:
                    flags.append(f"{len(left)} line(s) left untranslated")
            pages.append({"page": page, "file": output.get("file"), "scanned": True, "skipped": bool(output.get("skipped")),
                          "has_result": bool(output.get("cleaned")) or any(_has_translation(r) for r in regions),
                          "regions": len(regions),
                          "kinds": {k: sum(r["kind"] == k for r in regions) for k in KINDS if any(r["kind"] == k for r in regions)},
                          "to_clean": sum(r["clean"] == "pending" for r in regions),
                          "cleaned": sum(r["clean"] == "cleaned" for r in regions),
                          "read": sum(bool((r.get("text") or "").strip()) for r in regions),
                          "to_read": sum(r.get("ocr_confidence") is None and not (r.get("text") or "").strip() for r in regions),
                          # lines the engine left in the original alphabet are failures, not translations
                          "failed": sum(r["translate"] == "failed" or _left_in_source(r, target) for r in regions),
                          "ignored": sum(r["translate"] == "ignored" for r in regions),
                          # failed because a provider's content policy refused them (part of "failed")
                          "blocked": sum(r["translate"] == "failed" and r.get("translate_error_kind") == "content_blocked"
                                         for r in regions),
                          "unread": len(unread),       # OCR ran but read nothing: no translation is possible
                          "ocr_help": sum(needs_ocr_help(r) for r in regions),           # candidates for the AI OCR
                          "ocr_proposals": sum(isinstance(r.get("ocr_proposal"), dict) for r in regions),
                          "review": sum(r["translate"] == "review" for r in regions),
                          "translated": sum(_has_translation(r) and not _left_in_source(r, target) for r in regions),
                          "edited": sum(r["translate"] == "edited" for r in regions),
                          # translations written for another language (missing = pt-BR, the old default)
                          "outdated": 0 if not target else sum(
                              _has_translation(r) and (r.get("translation_target") or "pt-BR") != target
                              for r in regions),
                          "flags": flags})
        return {"pages": pages, "total": len(pages), "flagged": [p["page"] for p in pages if p.get("flags")]}

    def glossary_path(self, batch_id: str) -> Path:
        return self.batches.get(batch_id).dir / "scan" / "glossary.json"

    def project_glossary(self, batch_id: str) -> list[dict]:
        try:
            data = json.loads(self.glossary_path(batch_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return data if isinstance(data, list) else []

    def translation_glossary(self, batch_id: str) -> list[dict]:
        """The chapter's glossary plus the terms of the other chapters of its series (newest project first).
        A term the chapter already has always wins; the series only fills in what is missing."""
        own = self.project_glossary(batch_id)
        seen = {" ".join(str(e.get("source") or "").split()).casefold() for e in own if isinstance(e, dict)}
        merged = list(own)
        for project in self.series_projects(self.batches.get(batch_id).project_id):
            for e in self.saved_glossary(project) or []:
                if not (isinstance(e, dict) and isinstance(e.get("source"), str) and isinstance(e.get("target"), str)):
                    continue
                key = " ".join(e["source"].split()).casefold()
                if key and key not in seen and len(merged) < 2000:
                    seen.add(key)
                    merged.append(e)
        return merged

    def save_project_glossary(self, batch_id: str, entries: list) -> list[dict]:
        from ..core.local_mt import Glossary
        if not isinstance(entries, list) or len(entries) > 2000:
            raise InvalidOptionsError("The glossary must be a list of at most 2000 terms.")
        g = Glossary.__new__(Glossary)
        g._entries, g._compiled, g.version = [], [], 0
        g._set(entries)
        clean = [dict(e) for e in g._entries]
        path = self.glossary_path(batch_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        self.batches._mark_archive_dirty(self.batches.get(batch_id))
        return clean

    def set_skipped(self, batch_id: str, page: int, skipped: bool) -> dict:
        """Remove a page from the processing queue (or put it back). The page itself stays."""
        self._batch(batch_id, page)
        self.batches.get(batch_id).outputs[page - 1]["skipped"] = bool(skipped)
        return {"page": page, "skipped": bool(skipped)}

    # ---- region editor ---------------------------------------------------------------------------
    def add(self, batch_id: str, page: int, body: dict) -> dict:
        box = self._box(body.get("box"))
        kind = body.get("kind")
        if kind is not None and kind not in KINDS:
            raise InvalidOptionsError(f"kind must be one of {list(KINDS)}")
        made = {}

        def change(doc, original):
            h, w = original.shape[:2]
            if box[2] - box[0] < 6 or box[3] - box[1] < 6 or box[2] <= 0 or box[3] <= 0 or box[0] >= w or box[1] >= h:
                raise InvalidOptionsError("The region is too small or outside the page.")
            region = build_region(original, [box], source="manual", kind=kind)
            doc["regions"].append(region)
            made.update(region)

        doc = self._with_doc(batch_id, page, change)
        return {"region": self._find(doc, made["id"]), "regions": doc["regions"]}

    def update(self, batch_id: str, page: int, region_id: str, body: dict) -> dict:
        def change(doc, original):
            region = self._find(doc, region_id)
            if region.get("rescan_orphan") and any(k in body for k in ("text", "translation", "box")):
                region.pop("rescan_orphan")          # the user reviewed it
            if "box" in body:
                box = self._box(body["box"])
                if box != region["text_box"]:
                    old = region["box"]
                    pad_x, pad_y = (old[2] - old[0]) // 8, (old[3] - old[1]) // 8
                    near = old[0] - pad_x <= box[0] and old[1] - pad_y <= box[1] and box[2] <= old[2] + pad_x and box[3] <= old[3] + pad_y
                    hint = (min(old[0], box[0]) - pad_x, min(old[1], box[1]) - pad_y,
                            max(old[2], box[2]) + pad_x, max(old[3], box[3]) + pad_y) if near and region["kind"] != "free" else None
                    rebuilt = build_region(original, [box], source=region["source"], bubble=hint,
                                           kind=body.get("kind") or (region["kind"] if region["kind"] != region.get("detected_kind") else None),
                                           region_id=region["id"])
                    for key in ("kind", "detected_kind", "box", "contour", "text_box", "text_boxes", "area"):
                        region[key] = rebuilt[key]
                    region["edited"] = True
                    if region["clean"] == "cleaned":
                        region["clean"] = "pending"          # the new area has not been cleaned yet
                    if region.get("text"):
                        region["stale"] = True               # the client reads the region again
            if "kind" in body:
                if body["kind"] not in KINDS:
                    raise InvalidOptionsError(f"kind must be one of {list(KINDS)}")
                region["kind"] = body["kind"]
            if "text" in body:
                region["text"] = str(body["text"] or "")[:MAX_TEXT]
                region["stale"] = False
                region["ocr_engine"] = "manual"          # typed by the user: keep it when the source language changes
                if region["translate"] in TRANSLATED_STATES:
                    region["translation_stale"] = True
                elif region["text"] and region["translate"] in ("none", "failed"):
                    region["translate"] = "read"
            if "translation" in body:
                new = str(body["translation"] or "")[:MAX_TEXT]
                recent = region.get("translation_origin") == "manual" and time.time() - (region.get("translation_at") or 0) < MANUAL_MERGE_SECONDS
                set_translation(region, new, origin="manual", target=body.get("target"), engine="manual" if new else None, merge=recent)
                region["translate"] = "edited" if new else ("read" if region.get("text") else "none")
                region["translation_stale"] = False
                self._learn(batch_id, region, "manual", merge=recent)
            if "clean" in body:
                if body["clean"] not in CLEAN_STATES:
                    raise InvalidOptionsError(f"clean must be one of {list(CLEAN_STATES)}")
                region["clean"] = body["clean"]
            if "ignored" in body:
                if body["ignored"]:
                    region["translate"] = "ignored"
                elif region["translate"] == "ignored":
                    region["translate"] = derived_state(region)
            if "review" in body:
                if body["review"] and region["translate"] != "ignored":
                    region["translate"] = "review"
                elif not body["review"] and region["translate"] == "review":
                    region["translate"] = derived_state(region)

        doc = self._with_doc(batch_id, page, change)
        return {"region": self._find(doc, region_id), "regions": doc["regions"]}

    def _learn(self, batch_id: str, region: dict, origin: str, merge: bool = False) -> None:
        """Translation Memory: a human wrote or approved this line's translation."""
        if self.memory is None or is_piece(region) or not (region.get("text") or "").strip():
            return
        try:
            self.memory.record(self.batches.get(batch_id).project_id, region.get("translation_target") or "pt-BR",
                               region["text"], region.get("translation") or "", origin=origin, merge=merge)
        except OSError:
            log.warning("Could not save the translation memory", exc_info=True)

    # ---- proposals / history ------------------------------------------------------------------------
    def accept_proposal(self, batch_id: str, page: int, region_id: str) -> dict:
        def change(doc, original):
            region = self._find(doc, region_id)
            p = region.get("proposal")
            if not isinstance(p, dict) or not valid_translation(p.get("translation")):
                raise InvalidOptionsError("This region has no proposal to accept.")
            set_translation(region, p["translation"], origin=p.get("origin") or "ai_suggestion", target=p.get("target"),
                            engine=p.get("engine"), model=p.get("model"), provider=p.get("provider"), at=p.get("at"))
            region.pop("proposal", None)
            clear_error(region)
            region["translate"] = "translated"
            region["translation_stale"] = False
            self._learn(batch_id, region, "accepted")

        doc = self._with_doc(batch_id, page, change)
        return {"region": self._find(doc, region_id), "regions": doc["regions"]}

    def reject_proposal(self, batch_id: str, page: int, region_id: str) -> dict:
        def change(doc, original):
            region = self._find(doc, region_id)
            if region.pop("proposal", None) is not None and region["translate"] == "review":
                region["translate"] = derived_state(region)

        doc = self._with_doc(batch_id, page, change)
        return {"region": self._find(doc, region_id), "regions": doc["regions"]}

    # ---- OCR assist: an AI model with vision re-reads only the regions the local OCR got wrong -----------------
    # Off unless the user chose a provider + model in Settings -> OCR (that choice is the authorization to send
    # image crops). Only crops of the chosen regions leave the computer, never whole pages. The answer is a
    # PROPOSAL (`ocr_proposal`): the original text changes only when the user accepts it.
    def _ocr_assist_targets(self, batch_id: str, page: int, ids, source: str) -> list[dict]:
        doc = self.ocr(batch_id, page, ids, source=source)            # the local OCR always reads first
        regions = self._ids(doc, ids) if ids else [r for r in doc["regions"] if needs_ocr_help(r)]
        return [r for r in regions if not is_piece(r)]

    def _crop_png(self, batch_id: str, page: int, original: np.ndarray, region: dict) -> tuple[bytes, int, int]:
        import cv2
        image, (x0, y0, x1, y1) = self._region_view(batch_id, page, original, region)
        h, w = image.shape[:2]
        crop = image[max(0, y0 - CROP_PAD):min(h, y1 + CROP_PAD), max(0, x0 - CROP_PAD):min(w, x1 + CROP_PAD)]
        scale = CROP_MAX_SIDE / max(crop.shape[:2])
        if scale < 1:                                                  # keep the letters legible, the request small
            crop = cv2.resize(crop, (max(1, round(crop.shape[1] * scale)), max(1, round(crop.shape[0] * scale))),
                              interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".png", crop)
        if not ok:
            raise InvalidOptionsError("A region could not be prepared for the AI OCR.")
        return buf.tobytes(), crop.shape[1], crop.shape[0]

    def ocr_assist(self, batch_id: str, page: int, body: dict) -> dict:
        cfg = self.ocr_assist_config() or {}
        if not cfg.get("provider") or not cfg.get("model"):
            raise ConflictError("The AI OCR is off: choose a provider and a model with vision in Settings → Cleaning · OCR first.")
        manager = getattr(self.translator_ref(), "external", None)
        if manager is None:
            raise ModelUnavailableError("AI providers are not available on this server.")
        ids = body.get("ids")
        if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)):
            raise InvalidOptionsError('"ids" must be a list of region ids.')
        source = str(body.get("source") or "auto")
        targets = self._ocr_assist_targets(batch_id, page, ids, source)
        original = self._original(batch_id, page)
        crops = [self._crop_png(batch_id, page, original, r) for r in targets]
        if body.get("estimate_only"):
            return {"page": page, "regions": [r["id"] for r in targets],
                    **manager.ocr_estimate(cfg["provider"], cfg["model"], [(w, h) for _, w, h in crops])}
        if not targets:
            return {**self._with_doc(batch_id, page), "proposed": 0, "same": 0, "unanswered": 0}
        result = manager.read_images(cfg["provider"], cfg["model"], [png for png, _, _ in crops], source, tag=batch_id)
        answers = {r["id"]: t for r, t in zip(targets, result["texts"])}
        counts = {"proposed": 0, "same": 0}

        def change(doc, original):
            for region in doc["regions"]:
                text = answers.get(region["id"])
                if text is None:
                    continue
                if text == (region.get("text") or "").strip():
                    counts["same"] += 1                                   # the AI read the same: nothing to decide
                    region.pop("ocr_proposal", None)
                    continue
                region["ocr_proposal"] = {"text": text[:MAX_TEXT], "provider": result["provider"],
                                          "model": result["model"], "at": time.time()}
                counts["proposed"] += 1

        doc = self._with_doc(batch_id, page, change)
        return {**doc, **counts, "unanswered": sum(t is None for t in answers.values()), "usage": result["usage"],
                "provider": result["provider"], "model": result["model"]}

    def ocr_proposal(self, batch_id: str, page: int, region_id: str, accept: bool) -> dict:
        def change(doc, original):
            region = self._find(doc, region_id)
            proposal = region.pop("ocr_proposal", None)
            if not accept:
                return
            if not isinstance(proposal, dict) or not isinstance(proposal.get("text"), str):
                raise InvalidOptionsError("This region has no AI reading to accept.")
            region["text"] = proposal["text"]
            region["ocr_engine"] = AI_READ                 # never replaced by an automatic re-read
            region["stale"] = False
            region.pop("ocr_boxes", None)                  # the local OCR's line boxes belonged to the old reading
            if region["translate"] in TRANSLATED_STATES:
                region["translation_stale"] = True         # the original changed: translate again
            elif region["translate"] in ("none", "read", "failed"):
                region["translate"] = "read" if region["text"] else "none"

        doc = self._with_doc(batch_id, page, change)
        return {"region": self._find(doc, region_id), "regions": doc["regions"]}

    def restore(self, batch_id: str, page: int, region_id: str, index) -> dict:
        """history[index] becomes the translation; the current one goes to the history (undo = restore again)."""
        def change(doc, original):
            region = self._find(doc, region_id)
            history = region.get("history") or []
            if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(history):
                raise InvalidOptionsError(f'"index" must be a number from 0 to {len(history) - 1}.')
            item = dict(history[index])
            set_translation(region, item["translation"], origin="restore", target=item.get("target"), engine=item.get("engine"),
                            model=item.get("model"), provider=item.get("provider"))
            region["translate"] = "edited" if item.get("origin") == "manual" else "translated"
            region["translation_stale"] = False
            clear_error(region)

        doc = self._with_doc(batch_id, page, change)
        return {"region": self._find(doc, region_id), "regions": doc["regions"]}

    # ---- chapter state (interactive/auto mode, initial translation done) -------------------------------
    def chapter_path(self, batch_id: str) -> Path:
        return self.batches.get(batch_id).dir / "scan" / "chapter.json"

    def chapter_state(self, batch_id: str, changes: dict | None = None) -> dict:
        path = self.chapter_path(batch_id)
        if changes is None:
            return load_chapter(path)
        with self.store.lock(path):
            try:
                state = save_chapter(path, **{k: changes[k] for k in ("work_mode", "initial_translation_done") if k in changes})
            except ValueError as exc:
                raise InvalidOptionsError(str(exc)) from exc
        self.batches._mark_archive_dirty(self.batches.get(batch_id))
        return state

    # ---- typeset state (the translation plugin's text boxes; used to live only in localStorage) ---------
    def typeset_path(self, batch_id: str) -> Path:
        return self.batches.get(batch_id).dir / "scan" / "typeset.json"

    def typeset_doc(self, batch_id: str, doc: dict | None = None) -> dict | None:
        """Read (doc=None) or replace the chapter's typeset document. Opaque to the server beyond its shape."""
        path = self.typeset_path(batch_id)
        if doc is None:
            try:
                with self.store.lock(path):
                    found = json.loads(read_text_retry(path))
            except (OSError, ValueError):
                return None
            return found if isinstance(found, dict) else None
        if not isinstance(doc.get("pages"), dict):
            raise InvalidOptionsError("The typeset document needs a \"pages\" object.")
        from ..core.project_store import atomic_write_json
        base = doc.pop("baseSavedAt", None)       # the version the browser loaded; None = no check (server writers)
        with self.store.lock(path):
            current = self.typeset_doc(batch_id) if base is not None else None
            if current and (current.get("savedAt") or 0) > base:
                raise ConflictError("The text boxes were changed on the server (AutoPilot). Reload them.",
                                    details={"savedAt": current.get("savedAt")})
            atomic_write_json(path, doc)
        self.batches._mark_archive_dirty(self.batches.get(batch_id))
        return {"saved": True, "savedAt": doc.get("savedAt")}

    def place_regions(self, batch_id: str, page: int) -> int:
        """Put the page's translated regions into text boxes (Python twin of the plugin's placeOnPage +
        placeBoxes): boxes from regions are rebuilt; a box the user moved keeps its position, every box
        keeps its style; the user's own boxes (not from regions) are never touched. Returns the count."""
        from ..core.text_render import DEFAULT_STYLE
        regions = self.regions(batch_id, page, scan=False).get("regions") or []
        items = [r for r in regions if not is_piece(r) and isinstance(r.get("area"), dict)
                 and (r.get("translation") or "").strip() and r.get("translate") not in ("failed", "ignored")]
        with self.store.lock(self.typeset_path(batch_id)):
            doc = self.typeset_doc(batch_id) or {"pages": {}, "style": dict(DEFAULT_STYLE)}
            doc.setdefault("style", dict(DEFAULT_STYLE))
            pdoc = doc["pages"].setdefault(str(page), {"boxes": [], "lines": [], "applied": False, "dirty": False, "w": 0, "h": 0})
            boxes = [b for b in pdoc.get("boxes") or [] if isinstance(b, dict)]
            previous = {b["lineId"]: b for b in boxes if b.get("ocr") and b.get("lineId")}
            had_region_boxes = len(boxes) != len([b for b in boxes if not b.get("ocr")])
            pdoc["boxes"] = [b for b in boxes if not b.get("ocr")]
            for r in items:
                a = r["area"]
                rect = {k: int(round(float(a[k]))) for k in ("x", "y", "w", "h")}
                old = previous.get(r["id"])
                text = r["translation"].strip()
                if old is None:
                    box = {"id": uuid.uuid4().hex[:8], **rect, "text": text, "placedText": text,
                           "style": {**doc["style"], **(r.get("text_style") or {})}, "ocr": True, "lineId": r["id"]}
                else:
                    # text typed on the box itself (it differs from what was placed last time) is the user's: kept
                    edited = "placedText" in old and old.get("text") != old["placedText"]
                    box = {**old, "text": old["text"] if edited else text, "placedText": text,
                           **({} if old.get("moved") else rect)}
                pdoc["boxes"].append(box)
            if items or had_region_boxes:
                pdoc["dirty"] = True
                doc["savedAt"] = int(time.time() * 1000)
                self.typeset_doc(batch_id, doc)
        return len(items)

    def apply_typeset(self, batch_id: str, pages: list[int] | None = None) -> dict:
        """Letter pages on the server from scan/typeset.json (same drawing as the browser's Apply).
        Default pages: those with unsaved text (`dirty`) or text never applied. Pages left without
        text lose their old lettering. Updates `applied`/`dirty` in the doc so the browser sees it."""
        from ..core.text_render import render_layer
        with self.store.lock(self.typeset_path(batch_id)):     # a browser save in the middle would be lost
            return self._apply_typeset(batch_id, pages, render_layer)

    def _apply_typeset(self, batch_id: str, pages: list[int] | None, render_layer) -> dict:
        doc = self.typeset_doc(batch_id)
        if not doc or not isinstance(doc.get("pages"), dict):
            return {"pages": [], "applied": 0}
        sizes = self.batches.page_sizes(batch_id)
        lay = chapter_space.layout(sizes)
        docs = {int(k): p for k, p in doc["pages"].items()
                if str(k).isdigit() and isinstance(p, dict) and 1 <= int(k) <= len(sizes)}

        def has_text(b):
            return isinstance(b, dict) and str(b.get("text") or "").strip() and all(
                isinstance(b.get(k), (int, float)) for k in ("x", "y", "w", "h"))
        own = {n: [b for b in p.get("boxes") or [] if has_text(b)] for n, p in docs.items()}
        changed = {n for n, p in docs.items()
                   if (n in pages if pages is not None else (p.get("dirty") or (own[n] and not p.get("applied"))))}
        # Boxes may cross a page seam: the pages they reach now, and those that drew them before, are lettered too.
        wanted = set(changed)
        for n in changed:
            wanted.update(chapter_space.spill_targets(lay, own, n))
        wanted.update(n for n, p in docs.items() if set(p.get("spillFrom") or []) & changed)
        report = []
        for number in sorted(wanted):
            page = docs.get(number)
            if page is None:
                page = docs[number] = doc["pages"][str(number)] = {
                    "boxes": [], "lines": [], "applied": False, "dirty": False, "w": 0, "h": 0}
            spill = chapter_space.spill_boxes(lay, own, number)
            page["spillFrom"] = sorted({b["from"] for b in spill})
            boxes = own.get(number, []) + spill
            if not boxes:
                if page.get("applied"):
                    self.batches.typeset_page(batch_id, number, None)
                page.update(applied=False, dirty=False)
                report.append({"page": number, "boxes": 0, "overflow": [], "missing": []})
                continue
            w, h = sizes[number - 1]
            layer, info = render_layer(w, h, boxes, doc.get("style"))
            self.batches.typeset_page(batch_id, number, layer)
            page.update(applied=True, dirty=False, w=w, h=h)
            report.append({"page": number, **info})
        if report:
            doc["savedAt"] = int(time.time() * 1000)            # newer than the browser cache: the editor reloads it
            self.typeset_doc(batch_id, doc)
        return {"pages": report, "applied": sum(1 for r in report if r["boxes"])}

    def delete(self, batch_id: str, page: int, region_id: str) -> dict:
        def change(doc, original):
            self._find(doc, region_id)
            doc["regions"] = [r for r in doc["regions"] if r["id"] != region_id]

        doc = self._with_doc(batch_id, page, change)
        batch = self.batches.get(batch_id)
        for other in range(1, len(batch.outputs) + 1):      # deleting an owner deletes its pieces (one page at a time)
            found = self.store.load(self.batches.scan_path(batch, other)) if other != page else None
            if found and any(r.get("part_of") == region_id for r in found["regions"]):
                self._with_doc(batch_id, other, lambda d, o: d.update(
                    regions=[r for r in d["regions"] if r.get("part_of") != region_id]), scan_if_missing=False)
        return doc

    # ---- OCR / translation / cleaning per region -----------------------------------------------------
    def ocr(self, batch_id: str, page: int, ids=None, force: bool = False, source: str | None = None) -> dict:
        wanted = self.reader.reader_id(source)      # engine (Settings -> OCR) + reader of the source language
        def change(doc, original):
            for region in self._ids(doc, ids):
                if ids is None and region.get("rescan_orphan"):
                    continue                         # unmatched after a rescan: the user decides
                # already read (even when OCR found nothing): don't read it again on every translate,
                # unless the source language now needs another reader (e.g. auto -> Korean). Text typed by
                # hand ("manual") is never replaced except by an explicit re-read (force).
                read_by = region.get("ocr_engine", STANDARD)
                if not force and not region.get("stale") and (region.get("text") or region.get("ocr_confidence") is not None) \
                        and (read_by == wanted or read_by in ("manual", AI_READ)):
                    continue
                text, confidence = self._read(batch_id, page, original, region, source)
                lines = self.reader.last_boxes()
                region["text"] = text
                region["ocr_engine"] = wanted
                region["ocr_confidence"] = round(confidence, 3)
                x0, y0, x1, y1 = region["text_box"]
                # the OCR's own text-line boxes (page coordinates) also go into the cleaning mask
                inside = y0 >= 0 and y1 <= original.shape[0]
                if lines and inside:
                    region["ocr_boxes"] = lines
                else:
                    region.pop("ocr_boxes", None)
                if text and y0 >= 0 and y1 <= original.shape[0]:          # Style Clone: how the original looks
                    region["text_style"] = estimate_style(original, region["text_box"]) or None
                region["stale"] = False
                if region["translate"] in TRANSLATED_STATES:
                    region["translation_stale"] = True
                elif region["translate"] in ("none", "read", "failed"):
                    region["translate"] = "read" if text else "none"
            self.pipeline.last_used = time.monotonic()

        return self._with_doc(batch_id, page, change)

    def _read(self, batch_id: str, page: int, original: np.ndarray, region: dict, source) -> tuple[str, float]:
        """OCR of one region. An owner that passes the page edge is read on the strip of the touched pages."""
        image, box = self._region_view(batch_id, page, original, region)
        return self.reader.read(image, box, source)

    def _region_view(self, batch_id: str, page: int, original: np.ndarray, region: dict):
        """(image, box) holding the region's text: the page itself, or the strip of the pages a seam balloon touches."""
        x0, y0, x1, y1 = region["text_box"]
        h = original.shape[0]
        if y0 >= 0 and y1 <= h:
            return original, (x0, y0, x1, y1)
        lo, hi = (page - 1 if y0 < 0 else page), (page + 1 if y1 > h else page)
        lo, hi = max(1, lo), min(len(self.batches.get(batch_id).outputs), hi)
        cache = {page: original}

        def load(n):
            if n not in cache:
                cache[n] = self._original(batch_id, n)
            return cache[n]

        try:
            lay = chapter_space.layout([(load(n).shape[1], load(n).shape[0]) for n in range(lo, hi + 1)])
            base = lay[page - lo]["offset"]
            g0, g1 = max(0, base + y0), min(chapter_space.total_height(lay), base + y1)
            strip = chapter_space.crop_strip(lambda n: load(lo + n - 1), lay, g0, g1)   # raises if widths differ
        except ValueError:
            return original, (x0, max(0, y0), x1, min(h, y1))
        return strip, (x0, 0, x1, strip.shape[0])

    def translate(self, batch_id: str, page: int, body: dict) -> dict:
        translator = self.translator_ref()
        if translator is None:
            raise ModelUnavailableError("Translation is not available on this server.")
        ids = body.get("ids")
        as_proposal = bool(body.get("as_proposal"))
        target_lang = str(body.get("target") or "pt-BR")
        if body.get("only_failed"):       # retry only what failed; everything else stays as it is
            ids = [r["id"] for r in self._with_doc(batch_id, page)["regions"]
                   if r["translate"] == "failed" or _left_in_source(r, target_lang)]
        # OCR first for regions that were never read (one flow: scan -> read -> translate).
        # The ORIGINAL text (`text`) is never touched here, so any page can be translated again.
        doc = self.ocr(batch_id, page, ids, source=str(body.get("source") or "auto"))
        targets = [r for r in self._ids(doc, ids) if (r.get("text") or "").strip()
                   and not (ids is None and r.get("rescan_orphan"))]
        if body.get("keep_edited") and ids is None:      # page/chapter retranslation: keep hand-written lines
            targets = [r for r in targets if r["translate"] != "edited"]
        if ids is None:                                  # page/chapter translation skips what the user ignored
            targets = [r for r in targets if r["translate"] != "ignored"]
        if body.get("only_pending") and ids is None:     # lines already translated are never sent (or paid) again
            targets = [r for r in targets if _needs_translation(r, target_lang)]
        if not targets:
            return {**doc, "translated": 0, "failed": 0}
        engine = str(body.get("engine") or "online")
        extra = {}
        instruction = " ".join(str(body.get("instruction") or "").split())[:500]
        # Translation Memory first: lines a human already translated this way in this project are reused as is
        # (not for proposals or instructions: those explicitly ask the AI for something new).
        remembered: dict[str, str] = {}
        project = self.batches.get(batch_id).project_id
        if self.memory is not None and not as_proposal and not instruction:
            try:
                hits = self.memory.lookup(project, target_lang, [r["text"] for r in targets],
                                          related=self.series_projects(project))
                remembered = {r["id"]: hit for r, hit in zip(targets, hits) if hit}
            except (OSError, ValueError):                 # memory unreadable right now: translate normally
                log.warning("Translation memory unavailable", exc_info=True)
        all_targets, targets = targets, [r for r in targets if r["id"] not in remembered]
        is_api = engine == "api" or engine.startswith("api:")
        if is_api:
            cancel = body.get("cancel_event")             # AutoPilot's own Stop: never cleared here
            if not isinstance(cancel, threading.Event):
                cancel = self._cancel.setdefault(batch_id, threading.Event())
                cancel.clear()
            extra = {"context_pairs": self._previous_lines(batch_id, page, target_lang), "cancel": cancel,
                     "model": body.get("model") or None, "tag": batch_id}
            if instruction:
                extra["revision"] = {"instruction": instruction, "current": [r.get("translation") or "" for r in targets]}
            if self.memory is not None and targets:
                # lines a human approved in this project / series that share words with these: the model keeps
                # their names and terms (reference only; identical lines were already reused above)
                try:
                    found = self.memory.examples(project, target_lang, [r["text"] for r in targets],
                                                 related=self.series_projects(project))
                except (OSError, ValueError):
                    found = []
                if found:
                    extra["examples"] = found
        try:
            result = {"translations": [], "failed": 0, "engine": "memory"} if not targets else                 translator.translate([r["text"] for r in targets], str(body.get("source") or "auto"),
                                     target_lang, engine, bool(body.get("context", True)),
                                     project_glossary=self.translation_glossary(batch_id), **extra)
        except TranslationError as exc:       # every line failed (network, rate limit...): mark them, don't 5xx the page
            result = {"translations": [None] * len(targets), "failed": len(targets), "warning": str(exc)[:300],
                      "error_code": "provider_error"}
        except ProviderError as exc:          # an API engine refused the whole page: a reported failure, not a 4xx
            if exc.code != "content_blocked":
                raise
            result = {"translations": [None] * len(targets), "failed": len(targets), "warning": exc.message[:300],
                      "error_code": "content_blocked"}
        if instruction and not is_api:
            result["warning"] = result.get("warning") or "Instructions need an AI provider: choose an API engine; the instruction was ignored."
        untouched = {targets[i]["id"] for i in result.get("pending") or []}    # stopped before they were sent
        by_id = {r["id"]: tr for r, tr in zip(targets, result["translations"]) if r["id"] not in untouched}
        reason = (result.get("warning") or "Translation failed.")[:300]
        # what kind of failure (shown to the user, so a policy refusal is never mistaken for a bug or a bad line)
        kind = "content_blocked" if result.get("error_code") == "content_blocked" else (
            "provider_error" if result.get("warning") else "translation_error")
        why: dict[str, tuple[str, str]] = {}           # region id -> (reason, kind) for line-specific failures
        targets = all_targets
        by_id.update(remembered)
        originals = {r["id"]: r.get("text") or "" for r in targets}
        sent = {r["id"]: (r.get("text") or "", r.get("translation") or "") for r in targets}   # to detect edits during the call
        for rid, value in list(by_id.items()):       # an error message or an empty answer is not a translation
            if value is not None and not valid_translation(value, originals[rid]):
                by_id[rid] = None
                result["failed"] = result.get("failed", 0) + 1
                why[rid] = (f"The provider returned an invalid answer: {str(value)[:120]}", "translation_error")
            elif value is not None and not_in_target_script(value, result.get("target") or target_lang):
                by_id[rid] = None
                result["failed"] = result.get("failed", 0) + 1
                why[rid] = (f"The engine answered in the original alphabet (not translated): {value[:120]}", "translation_error")
            elif value is not None and censored(value, originals[rid]):
                # the provider masked words (f***, [censored]): the text is NOT what the balloon says
                by_id[rid] = None
                result["failed"] = result.get("failed", 0) + 1
                why[rid] = (f"The provider censored words in its answer ({value[:120]}). Try another model or provider.",
                            "content_blocked")

        def change(doc, original):
            for region in doc["regions"]:
                if region["id"] not in by_id:
                    continue
                value = by_id[region["id"]]
                text_then, translation_then = sent[region["id"]]
                if (region.get("text") or "") != text_then:
                    continue                    # the source changed while the provider worked: the result is stale
                # edited meanwhile: the manual edit stays, the AI result becomes a proposal
                as_prop = as_proposal or (value is not None and (region.get("translation") or "") != translation_then)
                if value is None:
                    # A failure never erases or moves a valid translation: only the reason is recorded.
                    # (An older translation of another target keeps its translation_target, so it still counts as outdated.)
                    region["translate_error"], region["translate_error_kind"] = why.get(region["id"], (reason, kind))
                    if region["translate"] not in ("ignored", "review") and (
                            not _has_translation(region) or _left_in_source(region, target_lang)):
                        region["translate"] = "failed"
                        region["engine"] = result.get("engine") or engine
                        if result.get("model"):
                            region["model"] = result["model"]
                    continue
                if as_prop:     # the current translation, state and `edited` stay untouched
                    region["proposal"] = {
                        "translation": value, "target": result.get("target") or target_lang,
                        "engine": result.get("engine") or engine, "model": result.get("model"), "provider": result.get("provider"),
                        "origin": body["origin"] if body.get("origin") in HISTORY_ORIGINS else "ai_suggestion",
                        "instruction": str(body.get("instruction") or "")[:MAX_TEXT] or None, "at": time.time()}
                    clear_error(region)
                    if region["translate"] != "ignored":
                        region["translate"] = "review"
                    continue
                had = bool((region.get("translation") or "").strip())
                mem = region["id"] in remembered
                set_translation(region, value, origin="retranslate" if had else "auto", target=result.get("target") or target_lang,
                                engine="memory" if mem else result.get("engine") or engine,
                                model=None if mem else result.get("model"), provider=None if mem else result.get("provider"))
                region["translate"] = "review" if region.get("proposal") else "translated"
                region["translation_stale"] = False
                region["lang"] = result.get("detected")
                clear_error(region)

        doc = self._with_doc(batch_id, page, change)
        return {**doc, "translated": sum(v is not None for v in by_id.values()), "failed": result.get("failed", 0),
                "from_memory": len(remembered),
                "detected": result.get("detected"), "detected_name": result.get("detected_name"),
                "engine": result.get("engine"), "target": result.get("target"), "fallback": result.get("fallback"),
                "provider": result.get("provider"), "model": result.get("model"), "usage": result.get("usage"),
                "cancelled": bool(result.get("cancelled")), "not_sent": len(untouched), "warning": result.get("warning"),
                "error_code": result.get("error_code")}

    def _previous_lines(self, batch_id: str, page: int, target: str, pages_back: int = 2) -> list[tuple[str, str]]:
        """Original + translation of the last lines of the previous pages (same target language), so an
        external model keeps names, pronouns and recurring terms consistent across pages."""
        batch = self.batches.get(batch_id)
        out: list[tuple[str, str]] = []
        for number in range(max(1, page - pages_back), page):
            doc = self.store.load(self.batches.scan_path(batch, number))
            for region in (doc or {}).get("regions", []):
                if not is_piece(region) and (region.get("text") or "").strip() and (region.get("translation") or "").strip() \
                        and region.get("translate") in TRANSLATED_STATES \
                        and (region.get("translation_target") or "pt-BR") == target:
                    out.append((region["text"], region["translation"]))
        return out[-12:]

    def cancel_translation(self, batch_id: str) -> dict:
        self.batches.get(batch_id)
        event = self._cancel.get(batch_id)
        if event is not None:
            event.set()
        return {"cancelled": event is not None}

    def estimate(self, batch_id: str, body: dict) -> dict:
        """Size (and cost, when a price is known) of translating pages with an external provider."""
        translator = self.translator_ref()
        if translator is None or getattr(translator, "external", None) is None:
            raise ModelUnavailableError("External translation providers are not available.")
        batch = self.batches.get(batch_id)
        pages = body.get("pages") or list(range(1, len(batch.outputs) + 1))
        texts, regions, unread = [], 0, 0
        for number in pages:
            try:
                doc = self.store.load(self.batches.scan_path(batch, int(number)))
            except (TypeError, ValueError):
                continue
            for region in (doc or {}).get("regions", []):
                if is_piece(region) or body.get("keep_edited") and region.get("translate") == "edited":
                    continue
                regions += 1
                text = (region.get("text") or "").strip()
                if text:
                    texts.append(text)
                elif region.get("ocr_confidence") is None:
                    unread += 1
        engine = str(body.get("engine") or "api")
        result = translator.external.estimate(engine if engine.startswith("api") else "api", texts, body.get("model"))
        return {**result, "pages": len(pages), "regions": regions, "unread": unread}

    def reclean(self, batch_id: str, page: int, body: dict | None = None) -> dict:
        """Run the automatic cleaning of ONE page again, from its ORIGINAL pixels and with the options given
        now. It is a normal edit (undo/redo work), it can be repeated any number of times, and it also
        rescues a page that failed the first time. Manual regions and translations are kept."""
        batch = self._batch(batch_id, page)
        opts = _clean_options(batch, body or {})
        self.batches.make_editable(batch_id, page)
        original = self._original(batch_id, page)
        holder = {}

        def edit(orig, orig_alpha, current, current_alpha):
            res = self.pipeline.run(orig, options=opts)                 # always from the original, never from old results
            holder["res"] = res
            base_path = self.batches.text_base_path(batch, page)
            if base_path.is_file():                                      # text-free copy follows (text is applied again later)
                self.batches._write_page(base_path, res.image, current_alpha)
            return res.image, current_alpha

        self.batches.edit_page(batch_id, page, edit, "cleaned again (automatic)", sync_text_base=False)
        res = holder["res"]
        batch.outputs[page - 1]["typeset"] = False
        # a page that failed in the chapter run is now cleaned: it leaves the error list ("Retry failed pages")
        name = batch.outputs[page - 1].get("file")
        before = len(batch.errors)
        batch.errors = [e for e in batch.errors
                        if not (e.get("page") == page or (e.get("page") is None and e.get("file") == name))]
        if len(batch.errors) < before:
            batch.outputs[page - 1]["cleaned"] = True
            batch.succeeded += 1
            if not batch.errors and batch.message.startswith("Chapter cleaned with"):
                batch.message = "Chapter cleaned"
            if batch.stats:
                batch.stats.update({"succeeded": batch.succeeded, "failed": len(batch.errors)})
            self.batches._mark_archive_dirty(batch)          # the ZIP's report.json lists the failed pages
        fresh = regions_from_boxes(res.boxes, original)
        for region in fresh:
            region["clean"] = "skipped" if region["kind"] == "free" and not opts.clean_free_text else "cleaned"
        path = self.batches.scan_path(batch, page)
        with self.store.lock(path):
            old = self.store.load(path)
            regions = self._drop_orphan_pieces(batch, page, merge_rescan(old["regions"], fresh) if old else fresh)
            for region in regions:
                if region["clean"] == "pending" and region.get("source") != "manual":
                    region["clean"] = "cleaned"
            doc = new_scan_doc(page, original, regions, detector=getattr(self.pipeline.detector, "name", "detector"), cleaned=False)
            self.store.save(path, doc)
            batch.outputs[page - 1]["regions"] = len(regions)
        return {**doc, "stats": res.stats, "batch": batch.to_dict(), "history": self.batches.page_history(batch, page)}

    def restore_unread(self, batch_id: str, page: int) -> int:
        """Smart Clean safety: a free-text region (outside balloons) that was cleaned but where OCR read no text
        at all is most likely art the detector took for text (measured on a real chapter: a roof was smeared)
        or lettering OCR cannot read (a stylised title logo). Its original pixels come back; the region keeps
        its "no text read" flag so the Page Inspector still shows it. Returns how many regions were restored."""
        doc = self._with_doc(batch_id, page)
        chosen = [r for r in doc["regions"] if r["kind"] == "free" and not is_piece(r) and r.get("clean") == "cleaned"
                  and r.get("source", "auto") == "auto" and r.get("ocr_confidence") is not None
                  and not (r.get("text") or "").strip()]
        if not chosen:
            return 0
        batch = self._batch(batch_id, page)
        pad = int((batch.options or {}).get("dilate_px", 6)) + 4
        others = [t for r in doc["regions"] if r not in chosen and r.get("clean") == "cleaned"
                  for t in r.get("text_boxes") or [r["text_box"]]]

        def edit(original, original_alpha, current, current_alpha):
            if current.shape[:2] != original.shape[:2]:
                raise InvalidOptionsError("The page size changed; its regions cannot be restored.")
            h, w = original.shape[:2]
            mask = np.zeros((h, w), bool)
            for r in chosen:
                for x0, y0, x1, y1 in r.get("text_boxes") or [r["text_box"]]:
                    mask[max(0, y0 - pad):min(h, y1 + pad), max(0, x0 - pad):min(w, x1 + pad)] = True
            for x0, y0, x1, y1 in others:                # never bring back text another region cleaned
                mask[max(0, y0 - pad):min(h, y1 + pad), max(0, x0 - pad):min(w, x1 + pad)] = False
            out = current.copy()
            out[mask] = original[mask]
            return out, current_alpha

        self.batches.edit_page(batch_id, page, edit, f"restored {len(chosen)} unreadable area(s)")
        done = {r["id"] for r in chosen}

        def change(doc, original):
            for region in doc["regions"]:
                if region["id"] in done:
                    region["clean"] = "skipped"
                    region["restored"] = True
        self._with_doc(batch_id, page, change)
        return len(chosen)

    def clean(self, batch_id: str, page: int, ids=None) -> dict:
        batch = self._batch(batch_id, page)
        doc = self._with_doc(batch_id, page)
        chosen = self._ids(doc, ids) if ids is not None else [r for r in doc["regions"] if r["clean"] == "pending"]
        chosen = [r for r in chosen if r["clean"] != "skipped" or ids is not None]
        if not chosen:
            return {**doc, "cleaned": 0}
        options = batch.options or {}
        dilate = int(options.get("dilate_px", 6))
        boxes = text_boxes_for_cleaning(chosen)

        def edit(original, original_alpha, current, current_alpha):
            # Same mask as the automatic pass (ink segmented on the ORIGINAL lettering), applied to
            # the current page so earlier repairs and cleaned balloons around it are kept.
            mask = boxes_to_mask(original.shape[:2], boxes, dilate, original)
            if not mask.any():
                return current, current_alpha
            if current.shape[:2] != original.shape[:2]:
                raise InvalidOptionsError("The page size changed; it cannot be cleaned from its regions.")
            result = self.pipeline.run(current, manual_mask=mask, options=CleanOptions(auto_detect=False, engine="auto"))
            return result.image, current_alpha

        self.batches.edit_page(batch_id, page, edit, f"cleaned {len(chosen)} region(s)")
        done = {r["id"] for r in chosen}

        def change(doc, original):
            for region in doc["regions"]:
                if region["id"] in done:
                    region["clean"] = "cleaned"

        doc = self._with_doc(batch_id, page, change)
        return {**doc, "cleaned": len(done), "batch": self.batches.get(batch_id).to_dict()}


def _clean_options(batch, body: dict, scan_only: bool = False) -> CleanOptions:
    """Options of a new automatic pass: the chapter's own, overridden by what the request sends."""
    fields = ("engine", "min_confidence", "dilate_px", "margin_px", "clean_free_text", "performance")
    merged = {k: v for k, v in (batch.options or {}).items() if k in fields}
    merged.update({k: body[k] for k in fields if body.get(k) is not None})
    try:
        return CleanOptions(auto_detect=True, scan_only=scan_only, **merged)
    except TypeError as exc:
        raise InvalidOptionsError(str(exc)) from exc


async def _body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        body = None
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise InvalidOptionsError("Send a JSON object.")
    return body


TYPESET_MAX_BYTES = 32 * 1024 * 1024   # text boxes only, no images: a long chapter is a few MB


def register_scanner(app: FastAPI, service: RegionService) -> None:
    from .translation import ModelNotInstalledError, TranslationUnavailableError
    from .translate_providers import ProviderApiError
    from ..core.providers import ProviderError

    base = "/api/batches/{batch_id}/pages/{page}"

    @app.get(base + "/regions")
    async def get_regions(batch_id: str, page: int, scan: bool = True):
        return await run_in_threadpool(service.regions, batch_id, page, scan)

    @app.post(base + "/scan")
    async def rescan(batch_id: str, page: int):
        return await run_in_threadpool(service.rescan, batch_id, page)

    @app.post("/api/batches/{batch_id}/scan")
    async def scan_chapter(batch_id: str, request: Request):
        body = await _body(request)
        pages = body.get("pages")
        if pages is not None and not isinstance(pages, list):
            raise InvalidOptionsError('"pages" must be a list of page numbers.')
        return await run_in_threadpool(service.scan_chapter, batch_id, pages, bool(body.get("force")))

    @app.get("/api/batches/{batch_id}/regions/summary")
    async def summary(batch_id: str, target: str | None = None):
        return await run_in_threadpool(service.summary, batch_id, target)

    @app.post(base + "/skip")
    async def skip_page(batch_id: str, page: int, request: Request):
        body = await _body(request)
        return await run_in_threadpool(service.set_skipped, batch_id, page, body.get("skipped", True))

    # ---- chapter (project) glossary: wins over the global one, saved with the project ----------------
    @app.get("/api/batches/{batch_id}/glossary")
    async def get_project_glossary(batch_id: str):
        service.batches.get(batch_id)
        return {"entries": service.project_glossary(batch_id)}

    @app.put("/api/batches/{batch_id}/glossary")
    async def put_project_glossary(batch_id: str, request: Request):
        body = await _body(request)
        return {"entries": await run_in_threadpool(service.save_project_glossary, batch_id, body.get("entries"))}

    @app.post("/api/batches/{batch_id}/glossary/import")
    async def import_project_glossary(batch_id: str, request: Request, filename: str = "", merge: bool = True):
        from .translation import merge_glossary, parse_glossary
        data = await request.body()
        try:
            incoming = parse_glossary(data, filename)
        except ValueError as exc:
            raise InvalidOptionsError(str(exc)) from exc
        entries, added, skipped = merge_glossary(service.project_glossary(batch_id) if merge else [], incoming)
        return {"entries": await run_in_threadpool(service.save_project_glossary, batch_id, entries),
                "added": added, "skipped": skipped}

    @app.get("/api/batches/{batch_id}/glossary/export")
    async def export_project_glossary(batch_id: str, format: str = "json"):
        from .translation import glossary_response
        service.batches.get(batch_id)
        return glossary_response(service.project_glossary(batch_id), format, "toonix-project-glossary")

    @app.delete(base)
    async def delete_page(batch_id: str, page: int):
        """Permanently delete one page (original, cleaned copy, regions, history) from the chapter."""
        batch = await run_in_threadpool(service.batches.delete_page, batch_id, page)
        return {"batch": batch.to_dict()}

    @app.post(base + "/regions")
    async def add_region(batch_id: str, page: int, request: Request):
        return await run_in_threadpool(service.add, batch_id, page, await _body(request))

    @app.patch(base + "/regions/{region_id}")
    async def update_region(batch_id: str, page: int, region_id: str, request: Request):
        return await run_in_threadpool(service.update, batch_id, page, region_id, await _body(request))

    @app.post(base + "/regions/{region_id}/proposal/accept")
    async def accept_proposal(batch_id: str, page: int, region_id: str):
        return await run_in_threadpool(service.accept_proposal, batch_id, page, region_id)

    @app.post(base + "/regions/{region_id}/proposal/reject")
    async def reject_proposal(batch_id: str, page: int, region_id: str):
        return await run_in_threadpool(service.reject_proposal, batch_id, page, region_id)

    @app.post(base + "/regions/{region_id}/history/restore")
    async def restore_translation(batch_id: str, page: int, region_id: str, request: Request):
        return await run_in_threadpool(service.restore, batch_id, page, region_id, (await _body(request)).get("index"))

    @app.get("/api/batches/{batch_id}/chapter-state")
    async def get_chapter_state(batch_id: str):
        return await run_in_threadpool(service.chapter_state, batch_id)

    @app.put("/api/batches/{batch_id}/chapter-state")
    async def put_chapter_state(batch_id: str, request: Request):
        return await run_in_threadpool(service.chapter_state, batch_id, await _body(request))

    @app.get("/api/batches/{batch_id}/typeset")
    async def get_typeset(batch_id: str):
        return {"doc": await run_in_threadpool(service.typeset_doc, batch_id)}

    @app.put("/api/batches/{batch_id}/typeset")
    async def put_typeset(batch_id: str, request: Request):
        if int(request.headers.get("content-length") or 0) > TYPESET_MAX_BYTES:
            raise InvalidOptionsError("The typeset document is too large.")
        return await run_in_threadpool(service.typeset_doc, batch_id, await _body(request))

    # ---- Translation Memory (toonix/core/translation_memory.py) ------------------------------------
    def memory():
        if service.memory is None:
            raise ModelUnavailableError("The translation memory is not available.")
        return service.memory

    @app.get("/api/translation-memory")
    async def list_memory(project: str | None = None, target: str | None = None, q: str | None = None):
        """project: a project id, "none" (chapters outside projects) or omitted (all)."""
        scope = ... if project is None else (None if project == "none" else project)
        return {"entries": await run_in_threadpool(memory().list, scope, target, q)}

    @app.patch("/api/translation-memory/{entry_id}")
    async def edit_memory(entry_id: str, request: Request):
        body = await _body(request)
        if "approved" in body and not isinstance(body["approved"], bool):
            raise InvalidOptionsError("approved must be true or false.")
        try:
            entry = await run_in_threadpool(lambda: memory().update(entry_id, translation=body.get("translation"),
                                                                    approved=body.get("approved")))
        except KeyError:
            raise JobNotFoundError("This memory entry was not found.") from None
        except ValueError as exc:
            raise InvalidOptionsError(str(exc)) from None
        return {"entry": entry}

    @app.delete("/api/translation-memory/{entry_id}")
    async def delete_memory(entry_id: str):
        try:
            return {"deleted": await run_in_threadpool(memory().delete, entry_id)}
        except KeyError:
            raise JobNotFoundError("This memory entry was not found.") from None

    @app.post("/api/batches/{batch_id}/typeset/apply")
    async def apply_typeset(batch_id: str, request: Request):
        pages = (await _body(request)).get("pages")
        if pages is not None and not (isinstance(pages, list) and all(isinstance(n, int) for n in pages)):
            raise InvalidOptionsError("pages must be a list of page numbers.")
        return await run_in_threadpool(service.apply_typeset, batch_id, pages)

    @app.delete(base + "/regions/{region_id}")
    async def delete_region(batch_id: str, page: int, region_id: str):
        return await run_in_threadpool(service.delete, batch_id, page, region_id)

    def not_installed(exc: ModelNotInstalled, engine=None) -> ModelNotInstalledError:
        return ModelNotInstalledError(str(exc), details={"engine": engine, "model": {
            "id": exc.spec.id, "label": exc.spec.label, "download_bytes": exc.spec.download_bytes,
            "disk_mb": exc.spec.disk_mb, "kind": exc.spec.engine}})

    @app.post(base + "/regions/ocr")
    async def ocr_regions(batch_id: str, page: int, request: Request):
        body = await _body(request)
        try:
            return await run_in_threadpool(service.ocr, batch_id, page, body.get("ids"), bool(body.get("force")),
                                           body.get("source"))
        except ModelNotInstalled as exc:
            raise not_installed(exc) from exc

    @app.post(base + "/regions/ocr-assist")
    async def ocr_assist(batch_id: str, page: int, request: Request):
        body = await _body(request)
        try:
            return await run_in_threadpool(service.ocr_assist, batch_id, page, body)
        except ProviderError as exc:
            raise ProviderApiError(exc) from exc
        except ModelNotInstalled as exc:
            raise not_installed(exc) from exc

    @app.post(base + "/regions/{region_id}/ocr-proposal/{action}")
    async def ocr_proposal(batch_id: str, page: int, region_id: str, action: str):
        if action not in ("accept", "reject"):
            raise InvalidOptionsError('Use "accept" or "reject".')
        return await run_in_threadpool(service.ocr_proposal, batch_id, page, region_id, action == "accept")

    @app.post("/api/batches/{batch_id}/translate/estimate")
    async def translate_estimate(batch_id: str, request: Request):
        try:
            return await run_in_threadpool(service.estimate, batch_id, await _body(request))
        except ProviderError as exc:
            raise ProviderApiError(exc) from exc

    @app.post("/api/batches/{batch_id}/translate/cancel")
    async def translate_cancel(batch_id: str):
        return service.cancel_translation(batch_id)

    @app.post(base + "/regions/translate")
    async def translate_regions(batch_id: str, page: int, request: Request):
        body = await _body(request)
        try:
            return await run_in_threadpool(service.translate, batch_id, page, body)
        except ProviderError as exc:
            raise ProviderApiError(exc) from exc
        except ModelNotInstalled as exc:
            raise not_installed(exc, body.get("engine")) from exc
        except RuntimeMissing as exc:
            raise TranslationUnavailableError(str(exc)) from exc
        except ValueError as exc:
            raise InvalidOptionsError(str(exc)) from exc
        except (TranslationError, LocalMTError) as exc:
            raise TranslationUnavailableError(str(exc)) from exc

    @app.post(base + "/reclean")
    async def reclean_page(batch_id: str, page: int, request: Request):
        return await run_in_threadpool(service.reclean, batch_id, page, await _body(request))

    @app.post(base + "/regions/clean")
    async def clean_regions(batch_id: str, page: int, request: Request):
        body = await _body(request)
        return await run_in_threadpool(service.clean, batch_id, page, body.get("ids"))
