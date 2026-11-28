"""Translation endpoints for chapter pages (kept apart from the core API).

  GET    /api/batches/{id}/pages/{n}/text-areas   detected balloons/captions where text can go
  GET    /api/batches/{id}/pages/{n}/ocr          text read from the ORIGINAL page, same order as text-areas
  (both come from the shared region scanner, api/scanner.py: no second detection)
  POST   /api/batches/{id}/pages/{n}/ocr/box      {"box": [x0, y0, x1, y1]} re-read one box the user
                                                  drew or adjusted (manual correction of the AI boxes)
  GET    /api/batches/{id}/pages/{n}/text-base    the page without typeset text (for editing)
  POST   /api/batches/{id}/pages/{n}/typeset      body: transparent PNG text layer, page size
  DELETE /api/batches/{id}/pages/{n}/typeset      remove the typeset text again

Text is laid out and rendered in the browser (what you see is exactly what gets saved); the server
only composites the layer over the text-free base, so re-applying a corrected translation never
stacks two texts on top of each other. Every change goes through BatchManager.edit_page (undo).
"""
from __future__ import annotations

import time

import cv2
import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..core.imageio import decode_image
from ..core.local_mt import ModelNotInstalled
from ..core.ocr import TextReader
from ..core.pipeline import CleaningPipeline
from ..errors import InvalidImageError, InvalidOptionsError
from .batches import BatchManager

MAX_LAYER_BYTES = 120 * 1024 * 1024


def _decode_layer(data: bytes, max_pixels: int) -> np.ndarray:
    if not data:
        raise InvalidImageError("Send the text layer as a PNG.")
    if len(data) > MAX_LAYER_BYTES:
        raise InvalidImageError("The text layer is too large.")
    layer = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if layer is None or layer.ndim != 3 or layer.shape[2] != 4:
        raise InvalidImageError("The text layer must be a transparent (RGBA) PNG.")
    if layer.shape[0] * layer.shape[1] > max_pixels:
        raise InvalidImageError("The text layer is larger than the page limit.")
    return layer


def register_translate_tools(app: FastAPI, batches: BatchManager, pipeline: CleaningPipeline, regions) -> None:
    reader: TextReader = regions.reader          # one OCR engine for the whole app

    def areas_for(batch_id: str, page_number: int) -> list[dict]:
        """Where text can go = the area of every region of the shared scan (no new detection)."""
        doc = regions.regions(batch_id, page_number)
        return [{**r["area"], "kind": "free" if r["kind"] == "free" else "balloon", "region_kind": r["kind"],
                 "id": r["id"], "text_box": r["text_box"], "confidence": r.get("confidence", 1.0)}
                for r in doc["regions"] if not r.get("part_of")]

    def not_installed(exc):
        from .translation import ModelNotInstalledError
        return ModelNotInstalledError(str(exc), details={"model": {
            "id": exc.spec.id, "label": exc.spec.label, "download_bytes": exc.spec.download_bytes,
            "disk_mb": exc.spec.disk_mb, "kind": exc.spec.engine}})

    def ocr_for(batch_id: str, page_number: int, source: str | None = None) -> list[dict]:
        try:
            doc = regions.ocr(batch_id, page_number, source=source)
        except ModelNotInstalled as exc:
            raise not_installed(exc) from exc
        return [{"index": i, "id": r["id"], "kind": "free" if r["kind"] == "free" else "balloon", "text": r.get("text") or "",
                 "confidence": r.get("ocr_confidence") or 0.0, "text_box": r["text_box"]}
                for i, r in enumerate(doc["regions"]) if not r.get("part_of")]

    def ocr_box(batch_id: str, page_number: int, box: object, source: str | None = None) -> dict:
        if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box)):
            raise InvalidOptionsError('Send {"box": [x0, y0, x1, y1]} in page pixels.')
        original, _ = decode_image(batches.page_path(batch_id, page_number, original=True).read_bytes(),
                                   batches.settings.max_pixels)
        h, w = original.shape[:2]
        x0, y0, x1, y1 = (int(round(v)) for v in box)
        x0, x1 = sorted((max(0, min(w, x0)), max(0, min(w, x1))))
        y0, y1 = sorted((max(0, min(h, y0)), max(0, min(h, y1))))
        if x1 - x0 < 6 or y1 - y0 < 6:
            raise InvalidOptionsError("The box is too small to read.")
        if (x1 - x0) * (y1 - y0) > 4096 * 4096:
            raise InvalidOptionsError("The box is too large; draw it around one balloon.")
        try:
            text, confidence = reader.read(original, (x0, y0, x1, y1), source)
        except ModelNotInstalled as exc:
            raise not_installed(exc) from exc
        pipeline.last_used = time.monotonic()
        return {"text": text, "confidence": round(confidence, 3), "text_box": [x0, y0, x1, y1]}

    @app.post("/api/batches/{batch_id}/pages/{page_number}/ocr/box")
    async def page_ocr_box(batch_id: str, page_number: int, request: Request):
        try:
            body = await request.json()
        except Exception:
            body = None
        box = body.get("box") if isinstance(body, dict) else None
        source = body.get("source") if isinstance(body, dict) else None
        return await run_in_threadpool(ocr_box, batch_id, page_number, box, source)

    @app.get("/api/ocr/status")
    def ocr_status():
        return {"available": TextReader.available(), "engine": reader.name, "loaded": reader.loaded}

    @app.get("/api/batches/{batch_id}/pages/{page_number}/ocr")
    async def page_ocr(batch_id: str, page_number: int, source: str | None = None):
        lines = await run_in_threadpool(ocr_for, batch_id, page_number, source)
        return {"page": page_number, "lines": lines}

    @app.get("/api/batches/{batch_id}/pages/{page_number}/text-areas")
    async def page_text_areas(batch_id: str, page_number: int):
        areas = await run_in_threadpool(areas_for, batch_id, page_number)
        return {"page": page_number, "areas": areas}

    @app.get("/api/batches/{batch_id}/pages/{page_number}/text-base")
    async def page_text_base(batch_id: str, page_number: int):
        path = await run_in_threadpool(batches.text_base, batch_id, page_number)
        return FileResponse(path, headers={"Cache-Control": "no-store"})

    @app.post("/api/batches/{batch_id}/pages/{page_number}/typeset")
    async def typeset_page(batch_id: str, page_number: int, request: Request):
        layer = _decode_layer(await request.body(), batches.settings.max_pixels)
        batch = await run_in_threadpool(batches.typeset_page, batch_id, page_number, layer)
        return {"batch": batch.to_dict(), "history": batches.page_history(batch, page_number)}

    @app.delete("/api/batches/{batch_id}/pages/{page_number}/typeset")
    async def remove_typeset(batch_id: str, page_number: int):
        batch = await run_in_threadpool(batches.typeset_page, batch_id, page_number, None)
        return {"batch": batch.to_dict(), "history": batches.page_history(batch, page_number)}
