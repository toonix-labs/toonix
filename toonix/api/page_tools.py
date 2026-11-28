"""Page editing endpoints for chapter pages (repair, AI reconstruction, paint, undo/redo)
and the stitched-strip export.

Kept separate from the core API: `create_app` only calls `register_page_tools(...)`.
All edits go through `BatchManager.edit_page`, which stores the previous version for undo,
writes the page and rebuilds the chapter ZIP.
"""
from __future__ import annotations

import json
import math
import re
import zipfile

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..core import chapter_space
from ..core.pipeline import CleanOptions, CleaningPipeline
from ..core.stitch import StitchOptions, encode_strip, stitch_parts
from ..core.restore import restore_pixels
from ..core.strokes import strokes_to_mask
from ..errors import InvalidMaskError, InvalidOptionsError, JobNotFoundError
from .batches import BatchManager


async def _body(request: Request):
    try:
        return await request.json()
    except Exception:
        return None


async def _strokes(request: Request) -> list[dict]:
    body = await _body(request)
    strokes = body.get("strokes") if isinstance(body, dict) else None
    if not isinstance(strokes, list) or not strokes:
        raise InvalidMaskError('Send {"strokes": [{"size": px, "points": [[x, y], ...]}]}.')
    return strokes


def _strokes_span(strokes: list[dict]) -> tuple[float, float]:
    """Global [y0, y1) covered by the strokes, padded by the brush radius."""
    ys = []
    for s in strokes:
        pts = s.get("points") if isinstance(s, dict) else None
        size = s.get("size", 1) if isinstance(s, dict) else None
        if (not isinstance(pts, list) or not pts or isinstance(size, bool) or not isinstance(size, (int, float))
                or any(not isinstance(p, (list, tuple)) or len(p) != 2 or isinstance(p[1], bool)
                       or not isinstance(p[1], (int, float)) for p in pts)):
            raise InvalidMaskError("The brush data is invalid.")
        if not all(math.isfinite(p[1]) and (not isinstance(p[0], (int, float)) or math.isfinite(p[0])) for p in pts):
            raise InvalidOptionsError("Brush points must be finite numbers.")
        ys += [p[1] - size / 2 - 1 for p in pts] + [p[1] + size / 2 + 1 for p in pts]
    return min(ys), max(ys)


_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def parse_color(value) -> tuple[int, int, int]:
    """'#rrggbb' -> BGR tuple."""
    match = _HEX.match(str(value or "").strip())
    if not match:
        raise InvalidMaskError("Send a colour as #rrggbb.")
    rgb = int(match.group(1), 16)
    return rgb & 0xFF, (rgb >> 8) & 0xFF, (rgb >> 16) & 0xFF


def paint_image(image, mask, color_bgr):
    """Manual cleaner: fill the painted area with one flat colour (no AI, instant)."""
    if not mask.any():
        raise InvalidMaskError("Paint over the area to fill first.")
    out = image.copy()
    out[mask > 0] = np.array(color_bgr, np.uint8)
    return out


def reconstruct_image(pipeline: CleaningPipeline, image, mask):
    """Local AI reconstruction: regenerate only the masked pixels from their surroundings (LaMa,
    OpenCV fallback). No text detection is involved, so anything painted is removed."""
    if not mask.any():
        raise InvalidMaskError("Paint over the object you want to remove first.")
    result = pipeline.run(image, manual_mask=mask, options=CleanOptions(auto_detect=False, engine="auto"))
    return result.image


def register_page_tools(app: FastAPI, batches: BatchManager, pipeline: CleaningPipeline) -> None:
    def page_response(batch, page_number: int) -> dict:
        return {"batch": batch.to_dict(), "history": batches.page_history(batch, page_number),
                "redo": batches.page_history(batch, page_number, redo=True)}

    @app.get("/api/batches/{batch_id}/pages/{page_number}/history")
    async def page_history(batch_id: str, page_number: int):
        """How many edits of this page can be undone / redone (the editor restores its Undo/Redo from it)."""
        batch = batches.get(batch_id)
        if page_number < 1 or page_number > len(batch.outputs):
            raise JobNotFoundError(f"Page {page_number} was not found in this chapter.")
        return {"undo": batches.page_history(batch, page_number), "redo": batches.page_history(batch, page_number, redo=True)}

    @app.post("/api/batches/{batch_id}/pages/{page_number}/restore")
    async def restore_batch_page(batch_id: str, page_number: int, request: Request):
        """Repair brush: copy the original pixels back under the strokes (full-resolution coords)."""
        strokes = await _strokes(request)
        batch = await run_in_threadpool(batches.restore_page, batch_id, page_number, strokes)
        return page_response(batch, page_number)

    @app.post("/api/batches/{batch_id}/pages/{page_number}/reconstruct")
    async def reconstruct_batch_page(batch_id: str, page_number: int, request: Request):
        """AI reconstruction: remove whatever is painted (objects, watermarks, leftovers)."""
        strokes = await _strokes(request)

        def edit(original, original_alpha, current, current_alpha):
            mask = strokes_to_mask(strokes, current.shape[:2], "reconstruction brush")
            return reconstruct_image(pipeline, current, mask), current_alpha

        batch = await run_in_threadpool(
            batches.edit_page, batch_id, page_number, edit, f"AI reconstruction ({len(strokes)} strokes)")
        return page_response(batch, page_number)

    @app.post("/api/batches/{batch_id}/pages/{page_number}/paint")
    async def paint_batch_page(batch_id: str, page_number: int, request: Request):
        """Manual cleaner brush: fill strokes with a flat colour (e.g. the balloon white)."""
        body = await _body(request)
        color = parse_color(body.get("color") if isinstance(body, dict) else None)
        strokes = await _strokes(request)

        def edit(original, original_alpha, current, current_alpha):
            mask = strokes_to_mask(strokes, current.shape[:2], "paint brush")
            return paint_image(current, mask, color), current_alpha

        batch = await run_in_threadpool(
            batches.edit_page, batch_id, page_number, edit, f"painted ({len(strokes)} strokes)")
        return page_response(batch, page_number)

    @app.post("/api/batches/{batch_id}/span/{op}")
    async def span_edit(batch_id: str, op: str, request: Request):
        """Continuous-page brush: strokes in chapter-global coordinates (y = page offset + local y),
        optional y0/y1 (global). op = restore | reconstruct | paint (paint also takes `color`)."""
        if op not in ("restore", "reconstruct", "paint"):
            raise JobNotFoundError(f"Unknown span operation '{op}'.")
        body = await _body(request)
        strokes = await _strokes(request)
        color = parse_color(body.get("color")) if op == "paint" else None
        y0, y1 = body.get("y0"), body.get("y1")
        if y0 is None or y1 is None:
            y0, y1 = _strokes_span(strokes)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (y0, y1)):
            raise InvalidOptionsError("y0 and y1 must be finite numbers.")
        reach = _strokes_span(strokes)          # never load more than the strokes can touch
        y0, y1 = max(y0, reach[0]), min(y1, reach[1])

        def edit(original, original_alpha, current, current_alpha, wy0):
            local = [{**s, "points": [[p[0], p[1] - wy0] for p in s["points"]]} for s in strokes]
            if op == "restore":
                return restore_pixels(original, original_alpha, current, current_alpha, local)
            mask = strokes_to_mask(local, current.shape[:2], f"{op} brush")
            if op == "paint":
                return paint_image(current, mask, color), current_alpha
            return reconstruct_image(pipeline, current, mask), current_alpha

        batch, pages = await run_in_threadpool(
            batches.edit_span, batch_id, math.floor(y0), math.ceil(y1), edit, f"span {op} ({len(strokes)} strokes)")
        if op == "restore":
            for n in pages:
                batch.outputs[n - 1]["restored"] = True
        return {"pages": pages, "history": {n: batches.page_history(batch, n) for n in pages},
                "redo": {n: batches.page_history(batch, n, redo=True) for n in pages}}

    @app.post("/api/batches/{batch_id}/pages/{page_number}/undo")
    async def undo_batch_page(batch_id: str, page_number: int):
        batch = await run_in_threadpool(batches.undo_page, batch_id, page_number)
        return page_response(batch, page_number)

    @app.post("/api/batches/{batch_id}/pages/{page_number}/redo")
    async def redo_batch_page(batch_id: str, page_number: int):
        batch = await run_in_threadpool(batches.redo_page, batch_id, page_number)
        return page_response(batch, page_number)

    @app.get("/api/batches/{batch_id}/layout")
    async def chapter_layout(batch_id: str):
        """Continuous-page layout (global offsets + same-width segments), from the image headers only."""
        sizes = await run_in_threadpool(batches.page_sizes, batch_id)
        lay = chapter_space.layout(sizes)
        return {"pages": lay, "total_height": chapter_space.total_height(lay)}

    @app.get("/api/batches/{batch_id}/stitched")
    async def stitched_chapter(batch_id: str, mode: str = "pages", value: int = 10,
                               max_height: int = 0, format: str = "png"):
        """Download the cleaned chapter joined into long vertical strips (ZIP)."""
        options = StitchOptions(mode=mode, value=value, max_height=max_height, format=format.lower()).validate()
        path = await run_in_threadpool(_build_stitched, batches, batch_id, options)
        return FileResponse(path, media_type="application/zip", filename="chapter-stitched.zip")


def _build_stitched(batches: BatchManager, batch_id: str, options: StitchOptions):
    """Streamed: only one strip is in memory at a time; each is written straight into the ZIP."""
    batch = batches.get(batch_id)
    sizes = batches.page_sizes(batch_id)
    if not sizes:
        raise InvalidOptionsError("This chapter has no pages.")
    target = batch.dir / "chapter-stitched.zip"
    tmp = target.with_name(target.name + ".tmp")
    parts = []
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
        for indexes, strip in stitch_parts(sizes, lambda i: batches.load_page(batch_id, i + 1), options):
            name = f"strip_{len(parts) + 1:03d}.{options.format}"
            zf.writestr(name, encode_strip(strip, options.format))
            parts.append({"file": name, "pages": [i + 1 for i in indexes],
                          "width": int(strip.shape[1]), "height": int(strip.shape[0])})
        zf.writestr("stitch.json", json.dumps({"options": options.__dict__, "parts": parts}, indent=2))
    tmp.replace(target)
    return target
