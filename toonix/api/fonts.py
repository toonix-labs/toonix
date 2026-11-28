"""Fonts the user imported in the browser, kept on the server too, so AutoPilot letters with them.

Before this, an imported font (e.g. CC Wild Words) lived only in the browser (IndexedDB) and the server drew
those boxes with the default font. Files: <data_dir>/fonts/<family>.font (format detected from the content).

Routes:
  GET    /api/fonts                  {"fonts": [family, ...]}
  PUT    /api/fonts/{family}         raw font bytes (.ttf/.otf/.woff; whatever FreeType reads)
  DELETE /api/fonts/{family}
"""
from __future__ import annotations

import io
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from ..core import text_render
from ..core.project_store import atomic_write
from ..errors import InvalidOptionsError, JobNotFoundError, PayloadTooLargeError

MAX_FONT_BYTES = 20 * 1024 * 1024        # same limit as the browser import (font-library.js)


def safe_family(family: str) -> str:
    name = text_render.safe_family(family)
    if not name:
        raise InvalidOptionsError("Give the font a name.")
    return name


def register_fonts(app: FastAPI, fonts_dir: Path) -> None:
    fonts_dir = Path(fonts_dir)
    text_render.USER_FONTS_DIR = fonts_dir

    def listing() -> list[str]:
        return sorted(p.stem for p in fonts_dir.glob("*.font")) if fonts_dir.is_dir() else []

    def save(family: str, data: bytes) -> dict:
        name = safe_family(family)
        try:
            from PIL import ImageFont
            ImageFont.truetype(io.BytesIO(data), 20)          # refuse anything the renderer cannot use
        except Exception:
            raise InvalidOptionsError("This font cannot be used on the server; import it as .ttf or .otf.") from None
        atomic_write(fonts_dir / f"{name}.font", data)
        text_render.clear_font_cache()                       # a replaced file must not be drawn from the cache
        return {"family": name, "saved": True}

    def delete(family: str) -> dict:
        path = fonts_dir / f"{safe_family(family)}.font"
        if not path.is_file():
            raise JobNotFoundError("This font is not on the server.")
        path.unlink()
        text_render.clear_font_cache()
        return {"deleted": True}

    @app.get("/api/fonts")
    async def list_fonts():
        return {"fonts": await run_in_threadpool(listing)}

    @app.put("/api/fonts/{family}")
    async def put_font(family: str, request: Request):
        if int(request.headers.get("content-length") or 0) > MAX_FONT_BYTES:
            raise PayloadTooLargeError("This font file is too large (max 20 MB).")
        data = await request.body()
        if not data:
            raise InvalidOptionsError("Send the font file.")
        if len(data) > MAX_FONT_BYTES:
            raise PayloadTooLargeError("This font file is too large (max 20 MB).")
        return await run_in_threadpool(save, family, data)

    @app.delete("/api/fonts/{family}")
    async def delete_font(family: str):
        return await run_in_threadpool(delete, family)
