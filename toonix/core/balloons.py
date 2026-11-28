"""Where translated text can go: the detected text areas grown to the free space of their balloon.

The cleaned page has a flat balloon interior where the lettering was, so starting from the original
text box we grow a rectangle side by side while the new edge is still balloon colour. That gives the
largest readable area inside oval, jagged or rectangular balloons without needing a bubble mask.
"""
from __future__ import annotations

import cv2
import numpy as np

from .detector import BUBBLE_TEXT, TextBox

COLOR_TOLERANCE = 26     # max Lab distance from the balloon fill to count as "inside"
EDGE_INSIDE = 0.97       # share of a new edge that must be balloon fill to keep growing
MAX_GROW = 1.6           # never grow a side by more than this multiple of the text size
PADDING = 0.06           # breathing room left inside the balloon on every side


def _fill_colour(lab: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
    patch = lab[y0:y1, x0:x1].reshape(-1, 3)
    return np.median(patch, axis=0)


def grow_inside(cleaned_bgr: np.ndarray, bbox: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Largest rectangle around `bbox` whose edges stay on the balloon fill of the cleaned page."""
    h, w = cleaned_bgr.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in bbox)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return x0, y0, x1, y1
    lab = cv2.cvtColor(cleaned_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    fill = _fill_colour(lab, x0, y0, x1, y1)
    inside = np.linalg.norm(lab - fill, axis=2) <= COLOR_TOLERANCE
    if inside[y0:y1, x0:x1].mean() < 0.85:      # not a flat balloon (text over art): keep the box
        return x0, y0, x1, y1
    bw, bh = x1 - x0, y1 - y0
    limit = (max(0, x0 - int(bw * MAX_GROW)), max(0, y0 - int(bh * MAX_GROW)),
             min(w, x1 + int(bw * MAX_GROW)), min(h, y1 + int(bh * MAX_GROW)))
    step = max(2, min(bw, bh) // 40)
    grown = True
    while grown:
        grown = False
        if x0 - step >= limit[0] and inside[y0:y1, x0 - step:x0].mean() >= EDGE_INSIDE:
            x0 -= step; grown = True
        if x1 + step <= limit[2] and inside[y0:y1, x1:x1 + step].mean() >= EDGE_INSIDE:
            x1 += step; grown = True
        if y0 - step >= limit[1] and inside[y0 - step:y0, x0:x1].mean() >= EDGE_INSIDE:
            y0 -= step; grown = True
        if y1 + step <= limit[3] and inside[y1:y1 + step, x0:x1].mean() >= EDGE_INSIDE:
            y1 += step; grown = True
    pad_x, pad_y = int((x1 - x0) * PADDING), int((y1 - y0) * PADDING)
    return x0 + pad_x, y0 + pad_y, x1 - pad_x, y1 - pad_y


def reading_order(boxes: list[dict]) -> list[dict]:
    """Top to bottom; boxes on the same row (vertical overlap > 50%) left to right."""
    ordered = sorted(boxes, key=lambda b: (b["y"], b["x"]))
    rows: list[list[dict]] = []
    for box in ordered:
        if rows:
            ref = rows[-1][0]
            overlap = min(ref["y"] + ref["h"], box["y"] + box["h"]) - max(ref["y"], box["y"])
            if overlap > 0.5 * min(ref["h"], box["h"]):
                rows[-1].append(box)
                continue
        rows.append([box])
    return [box for row in rows for box in sorted(row, key=lambda b: b["x"])]


def text_areas(text_boxes: list[TextBox], cleaned_bgr: np.ndarray) -> list[dict]:
    """JSON-ready areas: {x, y, w, h, kind: balloon|free, text_box: [x0, y0, x1, y1]}."""
    areas = []
    for box in text_boxes:
        x0, y0, x1, y1 = grow_inside(cleaned_bgr, box.bbox)
        areas.append({
            "x": x0, "y": y0, "w": max(1, x1 - x0), "h": max(1, y1 - y0),
            "kind": "balloon" if box.text == BUBBLE_TEXT else "free",
            "text_box": list(box.bbox), "confidence": round(float(box.confidence), 3),
        })
    return reading_order(areas)
