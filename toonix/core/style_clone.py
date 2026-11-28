"""Toonix Style Clone: estimate how the ORIGINAL lettering looks, so the translation is drawn alike.

From the original page and a region's text box, returns a typeset style fragment (text-render keys):
  color        fill colour of the letters
  stroke, strokeWidth   outline colour/width when the letters have an outline (e.g. white text, black edge)
  size         font size in px that matches the original line height (used as the auto-fit maximum)
Only measured values are returned; anything unclear is left out and the chapter style applies.

How: background = median of the crop border; ink = pixels far from it (Lab). Fill = median of the ink core
(eroded), rim = ink minus core. A rim colour that is just a blend of fill and background is anti-aliasing,
not an outline; a rim off that line (or beyond its ends) is an outline. Size = median height of the ink rows'
runs (one run per text line) / CAP_RATIO.
"""
from __future__ import annotations

import cv2
import numpy as np

INK_DISTANCE = 45.0        # Lab distance from the background that counts as lettering
OUTLINE_OFF_LINE = 28.0    # rim farther than this from the fill-background blend line = a real outline
CAP_RATIO = 0.74           # glyph height of a caps line / font size (Comic Neue, Anime Ace-like fonts)
MIN_INK = 40


def _hex(bgr) -> str:
    b, g, r = (int(round(float(v))) for v in bgr)
    return f"#{r:02x}{g:02x}{b:02x}"


def _lab(pixels_bgr: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(pixels_bgr.reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)


def estimate_style(image_bgr: np.ndarray, box) -> dict:
    h, w = image_bgr.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in box)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < 6 or y1 - y0 < 6:
        return {}
    crop = image_bgr[y0:y1, x0:x1]
    lab = _lab(crop).reshape(crop.shape[0], crop.shape[1], 3)
    border = np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])
    bg = np.median(border, axis=0)
    ink = np.linalg.norm(lab - bg, axis=2) > INK_DISTANCE
    if ink.sum() < MIN_INK:
        return {}
    ink_u8 = ink.astype(np.uint8)
    core = cv2.erode(ink_u8, np.ones((3, 3), np.uint8)).astype(bool)
    rim = ink & ~core
    if core.sum() < MIN_INK // 2:
        core, rim = ink, np.zeros_like(ink)
    pixels = crop.reshape(-1, 3)
    fill_bgr = np.median(pixels[core.reshape(-1)], axis=0)
    style: dict = {"color": _hex(fill_bgr)}

    if rim.sum() >= MIN_INK:
        fill, rim_lab = np.median(lab[core], axis=0), np.median(lab[rim], axis=0)
        line = bg - fill
        length = float(np.linalg.norm(line))
        if length > 1:
            t = float(np.dot(rim_lab - fill, line) / (length * length))
            off = float(np.linalg.norm(rim_lab - (fill + t * line)))
            if off > OUTLINE_OFF_LINE or t < -0.25 or t > 1.25:
                rim_bgr = np.median(pixels[rim.reshape(-1)], axis=0)
                # the fill: ink pixels clearly unlike the outline (the blend between both is left out)
                far = np.linalg.norm(lab - rim_lab, axis=2)
                inside = ink & (far > 0.6 * float(far[ink].max()))
                # outline width = how deep the fill sits inside the letters (distance to the background)
                # (the outline itself may be close to a dark background, so letters = ink + outline-coloured pixels)
                # closing: the grey blend between fill and outline belongs to neither colour but is inside the letters
                letters = cv2.morphologyEx((ink | (np.linalg.norm(lab - rim_lab, axis=2) < OUTLINE_OFF_LINE)).astype(np.uint8),
                                           cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
                depth = cv2.distanceTransform(letters, cv2.DIST_L2, 3)
                width = int(np.clip(round(float(np.percentile(depth[inside], 10)) - 0.5), 1, 8)) if inside.any() else 2
                style.update(stroke=_hex(rim_bgr), strokeWidth=width)
                if inside.sum() >= MIN_INK // 2:
                    style["color"] = _hex(np.median(pixels[inside.reshape(-1)], axis=0))

    rows = ink.mean(axis=1) > 0.01
    runs, start = [], None
    for i, on in enumerate(np.append(rows, False)):
        if on and start is None:
            start = i
        elif not on and start is not None:
            if i - start >= 4:
                runs.append(i - start)
            start = None
    if runs:
        style["size"] = int(np.clip(round(float(np.median(runs)) / CAP_RATIO), 10, 120))
    return style
