"""Server-side text rendering: the Python twin of store/plugins/translation/text-render.js.

Draws the translation plugin's text boxes (scan/typeset.json) into a transparent layer the size of the
page, so a chapter can be lettered without a browser tab (AutoPilot). Same layout rules as the browser:
greedy word wrap, manual line breaks kept, over-long words split, autoFit = binary search of the largest
size that fits, stroke under fill, vertically centred. Boxes and sizes are in page pixels.

Fonts: the bundled ones in client/fonts, plus fonts the user imported (synced to <data_dir>/fonts by the
plugin, toonix/api/fonts.py). A font the server does not have is reported in `missing` and drawn with the default.
"""
from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

FONTS_DIR = Path(__file__).resolve().parents[2] / "client" / "fonts"
ITALIC_SKEW = 0.25                          # synthetic oblique, as Chrome/Skia draw italic without an italic file
USER_FONTS_DIR: Path | None = None          # <data_dir>/fonts, set by toonix/api/fonts.py (fonts the user imported)
DEFAULT_STYLE = {"font": "Comic Neue", "size": 34, "autoFit": True, "bold": True, "italic": False, "uppercase": False,
                 "color": "#111111", "stroke": "#ffffff", "strokeWidth": 0, "align": "center", "lineHeight": 1.15}
# family -> {weight: file}; mirrors BUNDLED_FONTS in font-library.js
BUNDLED = {
    "Comic Neue": {400: "ComicNeue-Regular.ttf", 700: "ComicNeue-Bold.ttf"},
    "Patrick Hand": {400: "PatrickHand-Regular.ttf"},
    "Kalam": {400: "Kalam-Regular.ttf", 700: "Kalam-Bold.ttf"},
    "Gochi Hand": {400: "GochiHand-Regular.ttf"},
    "Bangers": {400: "Bangers-Regular.ttf"},
    "Luckiest Guy": {400: "LuckiestGuy-Regular.ttf"},
    "Bubblegum Sans": {400: "BubblegumSans-Regular.ttf"},
    "Permanent Marker": {400: "PermanentMarker-Regular.ttf"},
}


def safe_family(family: str) -> str:
    """File name of an imported font family ("" when nothing usable is left)."""
    return re.sub(r"[^\w .-]+", "_", str(family or "")).strip(" .")[:100]


def user_font(family: str) -> Path | None:
    name = safe_family(family)
    if USER_FONTS_DIR is None or family in BUNDLED or not name:
        return None
    path = Path(USER_FONTS_DIR) / f"{name}.font"
    return path if path.is_file() else None


def font_file(family: str, bold: bool) -> tuple[Path, bool]:
    """(file, faux_bold). Imported font -> its file; unknown family -> Comic Neue.
    faux_bold: bold asked but the family has no bold file."""
    imported = user_font(family)
    if imported is not None:
        return imported, bold
    files = BUNDLED.get(family) or BUNDLED["Comic Neue"]
    if bold and 700 in files:
        return FONTS_DIR / files[700], False
    return FONTS_DIR / files[400], bold


@lru_cache(maxsize=16)
def _font_bytes(path: str) -> bytes:
    return Path(path).read_bytes()


@lru_cache(maxsize=256)
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    # from bytes, not from the path: FreeType would keep the file open and Windows could then not replace or
    # delete an imported font
    return ImageFont.truetype(io.BytesIO(_font_bytes(path)), max(1, size))


def clear_font_cache() -> None:
    _font.cache_clear()
    _font_bytes.cache_clear()


def _break_word(font, word: str, width: float) -> list[str]:
    parts, current = [], ""
    for char in word:
        if current and font.getlength(current + char) > width:
            parts.append(current)
            current = char
        else:
            current += char
    if current:
        parts.append(current)
    return parts


def wrap_text(font, text: str, width: float) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        line = ""
        for word in words:
            candidate = f"{line} {word}" if line else word
            if font.getlength(candidate) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            if font.getlength(word) <= width:
                line = word
            else:
                pieces = _break_word(font, word, width)
                lines.extend(pieces[:-1])
                line = pieces[-1] if pieces else ""
        lines.append(line)
    return lines


def layout_text(box: dict, style: dict) -> tuple[int, list[str], bool]:
    """(size, lines, fits). With autoFit, style["size"] is the largest size used."""
    text = str(box.get("text") or "")
    if style.get("uppercase"):
        text = text.upper()
    inset = float(style.get("strokeWidth") or 0)
    width = max(4.0, float(box["w"]) - inset * 2)
    height = max(4.0, float(box["h"]) - inset * 2)
    path, _ = font_file(style["font"], bool(style.get("bold")))
    line_height = float(style.get("lineHeight") or 1.15)

    def measure(size: int):
        font = _font(str(path), size)
        lines = wrap_text(font, text, width)
        widest = max([font.getlength(line) for line in lines] or [0])
        return size, lines, len(lines) * size * line_height <= height and widest <= width + 0.5

    if not style.get("autoFit"):
        return measure(max(1, round(float(style.get("size") or 34))))
    low, high = 6, max(6, round(float(style.get("size") or 34)))
    best = measure(low)
    while low <= high:
        mid = (low + high) >> 1
        attempt = measure(mid)
        if attempt[2]:
            best, low = attempt, mid + 1
        else:
            high = mid - 1
    return best


def _rgba(color, fallback: str) -> tuple[int, int, int, int]:
    try:
        rgb = ImageColor.getrgb(str(color))
    except ValueError:
        rgb = ImageColor.getrgb(fallback)
    return (*rgb[:3], 255) if len(rgb) == 3 else tuple(rgb)


def render_layer(width: int, height: int, boxes: list[dict], base_style: dict | None = None) -> tuple[np.ndarray, dict]:
    """BGRA uint8 layer (cv2 order, what BatchManager.typeset_page takes) and a report
    {"boxes": drawn, "overflow": [box ids whose text does not fit even at 6 px], "missing": [unknown font families]}."""
    image = Image.new("RGBA", (int(width), int(height)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    report = {"boxes": 0, "overflow": [], "missing": []}
    for box in boxes:
        style = {**DEFAULT_STYLE, **(base_style or {}), **(box.get("style") or {})}
        if not str(box.get("text") or "").strip() or not all(k in box for k in ("x", "y", "w", "h")):
            continue
        if style["font"] not in BUNDLED and user_font(style["font"]) is None and style["font"] not in report["missing"]:
            report["missing"].append(style["font"])
        size, lines, fits = layout_text(box, style)
        if not fits:
            report["overflow"].append(box.get("id"))
        path, faux_bold = font_file(style["font"], bool(style.get("bold")))
        font = _font(str(path), size)
        step = size * float(style.get("lineHeight") or 1.15)
        inset = float(style.get("strokeWidth") or 0)
        x0, y0, w, h = (float(box[k]) for k in ("x", "y", "w", "h"))
        align = style.get("align") if style.get("align") in ("left", "right") else "center"
        x = x0 + inset if align == "left" else x0 + w - inset if align == "right" else x0 + w / 2
        anchor = {"left": "lm", "right": "rm", "center": "mm"}[align]
        y = y0 + (h - len(lines) * step) / 2 + step / 2
        fill = _rgba(style.get("color"), DEFAULT_STYLE["color"])
        stroke = round(inset)
        extra = max(1, round(size * 0.03)) if faux_bold else 0   # the browser synthesizes bold the same way (thicker glyphs)
        italic = bool(style.get("italic"))
        for line in lines:
            # italic: drawn on its own layer and slanted around the line's middle, like the browser's synthetic
            # oblique (Skia skews by 1/4); upright fonts have no italic file here, same as in the browser
            if italic:                                      # a layer the size of the box (+ margin), not of the page
                m = int(size * 2 + stroke + extra)
                ox, oy = max(0, int(x0) - m), max(0, int(y0) - m)
                ow = min(image.size[0], int(x0 + w) + m) - ox
                oh = min(image.size[1], int(y0 + h) + m) - oy
                target, tx, ty = Image.new("RGBA", (max(1, ow), max(1, oh)), (0, 0, 0, 0)), x - ox, y - oy
            else:
                target, tx, ty = image, x, y
            pen = ImageDraw.Draw(target) if italic else draw
            if stroke > 0:
                pen.text((tx, ty), line, font=font, anchor=anchor, fill=_rgba(style.get("stroke"), "#ffffff"),
                         stroke_width=stroke + extra, stroke_fill=_rgba(style.get("stroke"), "#ffffff"))
            pen.text((tx, ty), line, font=font, anchor=anchor, fill=fill, stroke_width=extra, stroke_fill=fill)
            if italic:
                k = ITALIC_SKEW
                slanted = target.transform(target.size, Image.Transform.AFFINE, (1, k, -k * ty, 0, 1, 0),
                                           resample=Image.Resampling.BICUBIC)
                image.alpha_composite(slanted, dest=(ox, oy))
            y += step
        report["boxes"] += 1
    rgba = np.asarray(image)
    return np.ascontiguousarray(rgba[:, :, [2, 1, 0, 3]]), report
