"""Shared region scanner: one detection per page, used by cleaning AND translation.

The bubble/text detector (detector.py, RT-DETR ONNX) finds text boxes and the balloon each one sits
in. This module turns that into *regions*, the unit both modes work on:

    {"id": "r1a2b3c4", "kind": "speech|thought|narration|free", "source": "auto|manual",
     "box": [x0, y0, x1, y1],            balloon outline (free text: the text itself)
     "contour": [[x, y], ...],           balloon shape, simplified
     "text_box": [x0, y0, x1, y1],       union of the lettering (what OCR reads)
     "text_boxes": [[...], ...],         every detected text box (what cleaning masks)
     "area": {"x", "y", "w", "h"},       where translated text fits inside the balloon
     "text", "ocr_confidence", "translation", "lang", "engine",
     "clean": "cleaned|pending|skipped", "translate": "none|read|translated|edited|failed|ignored|review",
     "translate_error": str?, "translation_origin", "translation_at", "provider",
     "history": [{translation, target, engine, model, provider, origin, at}],   oldest first, at most 20
     "proposal": {translation, target, engine, model, provider, origin, instruction, at}?}   pending suggestion
A region cut by the page seam stays WHOLE on the page holding its centre (the owner: box/text_box/contour
may then go below 0 or past the page height). Each other page it touches holds a light piece
{"id", "part_of": <owner id>, "owner_page", "box", "text_box", "clean", "kind", ...}: text, translation and
history live only on the owner; every translate/summary/estimate path ignores pieces (`is_piece`).

Translation states (persisted `translate`) and the chapter-level meaning (Phase 2.3):
    none, read          -> Pending (nothing translated yet)
    (not persisted)     -> In progress: transient, only the client knows it
    translated, edited  -> Translated (edited = written/changed by hand)
    failed              -> Failed (reason in `translate_error`; any older translation is kept)
    ignored             -> Ignored: page/chapter translation skips it; a PATCH with "ignored": false clears it
    review              -> Needs review: a pending `proposal`, or marked by the user
`history` keeps the previous versions of `translation`; a new value (auto, manual, accepted proposal,
restore) pushes the old one. `prev_translation` (version 1 files) is migrated into `history` on load.
Chapter state lives apart in <batch>/scan/chapter.json (see load_chapter).

Shapes and kinds come from OpenCV on the original page (no extra model): the balloon interior is
the colour around the lettering, grown into a connected shape inside the detector's balloon box.
Nearly rectangular shapes are narration boxes; shapes with many scallops on the hull (clouds) are
thought balloons; the rest are speech balloons. Text with no balloon is "free" (SFX, captions).
The kind is a best guess and editable.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

import cv2
import numpy as np

from .project_store import read_text_retry, replace_file
from .detector import BUBBLE_TEXT, FREE_TEXT, TextBox

KINDS = ("speech", "thought", "narration", "free")
CLEAN_STATES = ("cleaned", "pending", "skipped")
TRANSLATE_STATES = ("none", "read", "translated", "edited", "failed", "ignored", "review")
TRANSLATED_STATES = ("translated", "edited", "review")      # states that may hold a valid translation
SCAN_VERSION = 2            # 1 files still load (no field is required); new fields are additive
HISTORY_MAX = 20
HISTORY_ORIGINS = ("auto", "manual", "retranslate", "restore", "ai_suggestion")
WORK_MODES = ("interactive", "auto", None)

COLOUR_TOLERANCE = 30       # Lab distance from the balloon fill that still counts as inside
MAX_CONTOUR_POINTS = 64
AREA_PADDING = 0.08


def new_id() -> str:
    return "r" + uuid.uuid4().hex[:8]


def _rect(values) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = (int(round(float(v))) for v in values)
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _clip(rect, w: int, h: int) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = rect
    return max(0, min(w, x0)), max(0, min(h, y0)), max(0, min(w, x1)), max(0, min(h, y1))


def _union(rects) -> tuple[int, int, int, int]:
    rects = list(rects)
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def is_piece(region: dict) -> bool:
    return bool(region.get("part_of"))


def shift_y(region: dict, dy: int) -> dict:
    """Region with every y coordinate moved by dy (strip -> page coordinates)."""
    r = dict(region)
    for key in ("box", "text_box"):
        r[key] = [region[key][0], region[key][1] + dy, region[key][2], region[key][3] + dy]
    r["text_boxes"] = [[b[0], b[1] + dy, b[2], b[3] + dy] for b in region.get("text_boxes") or []]
    r["contour"] = [[x, y + dy] for x, y in region.get("contour") or []]
    r["area"] = {**region["area"], "y": region["area"]["y"] + dy}
    return r


def seam_piece(owner: dict, owner_page: int, width: int, height: int) -> dict | None:
    """The light copy of an owner region for a neighbouring page of size width x height (owner coordinates
    already relative to that page). None when the owner does not reach the page."""
    x0, y0, x1, y1 = _union([owner["box"], owner["text_box"]])
    box = _clip((x0, y0, x1, y1), width, height)
    if box[3] <= box[1]:
        return None
    t = _clip(owner["text_box"], width, height)
    t = t if t[3] > t[1] else box
    return {"id": new_id(), "part_of": owner["id"], "owner_page": owner_page, "source": "auto", "kind": owner["kind"],
            "detected_kind": owner.get("detected_kind", owner["kind"]), "box": list(box), "text_box": list(t),
            "text_boxes": [list(t)], "contour": [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]],
            "area": {"x": t[0], "y": t[1], "w": max(1, t[2] - t[0]), "h": max(1, t[3] - t[1])},
            "text": "", "ocr_confidence": None, "translation": "", "lang": None, "engine": None,
            "clean": owner["clean"], "translate": "none"}


def iou(a, b) -> float:
    ix0, iy0, ix1, iy1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
    if not inter:
        return 0.0
    area = lambda r: max(1, (r[2] - r[0]) * (r[3] - r[1]))  # noqa: E731
    return inter / (area(a) + area(b) - inter)


# ---- balloon shape ---------------------------------------------------------------------------------
def balloon_shape(image_bgr: np.ndarray, bubble, text_rects) -> tuple[np.ndarray | None, tuple[int, int, int, int]]:
    """-> (filled uint8 mask of the balloon in page coords cropped to `bubble`, crop rect).
    None when the interior cannot be told apart from its surroundings."""
    h, w = image_bgr.shape[:2]
    bx0, by0, bx1, by1 = _clip(bubble, w, h)
    if bx1 - bx0 < 8 or by1 - by0 < 8:
        return None, (bx0, by0, bx1, by1)
    crop = image_bgr[by0:by1, bx0:bx1]
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).astype(np.float32)
    text = np.zeros(crop.shape[:2], np.uint8)
    for r in text_rects:
        tx0, ty0, tx1, ty1 = _clip(r, w, h)
        text[max(0, ty0 - by0):max(0, ty1 - by0), max(0, tx0 - bx0):max(0, tx1 - bx0)] = 255
    if not text.any():
        return None, (bx0, by0, bx1, by1)
    # The fill colour is sampled on a thin ring around the lettering (that is balloon, not art).
    pad = max(4, int(0.06 * min(crop.shape[:2])))
    ring = cv2.dilate(text, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * pad + 1, 2 * pad + 1))) & ~text
    if not ring.any():
        return None, (bx0, by0, bx1, by1)
    samples = lab[ring > 0]
    if float(samples.std(axis=0).mean()) > 14:      # textured surroundings: text over art, no balloon
        return None, (bx0, by0, bx1, by1)
    fill = np.median(samples, axis=0)
    inside = (np.linalg.norm(lab - fill, axis=2) <= COLOUR_TOLERANCE).astype(np.uint8) * 255
    inside = cv2.morphologyEx(inside, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(inside, connectivity=4)
    if count <= 1:
        return None, (bx0, by0, bx1, by1)
    hits = np.bincount(labels[ring > 0].ravel(), minlength=count)
    hits[0] = 0
    best = int(np.argmax(hits))
    if hits[best] < 0.3 * int((ring > 0).sum()):
        return None, (bx0, by0, bx1, by1)
    component = np.where(labels == best, 255, 0).astype(np.uint8) | text      # lettering is part of it
    contours, _ = cv2.findContours(component, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None, (bx0, by0, bx1, by1)
    outline = max(contours, key=cv2.contourArea)
    filled = np.zeros_like(component)
    cv2.drawContours(filled, [outline], -1, 255, thickness=cv2.FILLED)
    if filled.sum() / 255 < 1.15 * (text > 0).sum():
        return None, (bx0, by0, bx1, by1)          # no balloon around the text (art behind it)
    return filled, (bx0, by0, bx1, by1)


def classify_shape(mask: np.ndarray) -> str:
    """speech | thought | narration, from the filled balloon mask."""
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return "speech"
    outline = max(contours, key=cv2.contourArea)
    area = cv2.contourArea(outline)
    x, y, w, h = cv2.boundingRect(outline)
    rectangularity = area / max(1.0, w * h)
    approx = cv2.approxPolyDP(outline, 0.02 * cv2.arcLength(outline, True), True)
    if rectangularity >= 0.9 and len(approx) <= 6:
        return "narration"
    hull = cv2.convexHull(outline, returnPoints=False)
    scallops = 0
    if hull is not None and len(hull) > 3:
        try:
            defects = cv2.convexityDefects(outline, hull)
        except cv2.error:
            defects = None
        if defects is not None:
            depth_min = 0.025 * min(w, h) * 256              # defects depth is fixed-point (x256)
            scallops = int((defects.reshape(-1, 4)[:, 3] >= depth_min).sum())
    if scallops < 6:
        return "speech"
    # Many dents: a cloud (thought) or a jagged/spiky shout balloon (speech). Clouds are made of
    # round bumps, so almost none of the outline is straight; jagged balloons are straight segments.
    # Measured: synthetic cloud 0.07, real jagged balloons 0.47-0.70, ellipses ~0.47.
    pts = outline.reshape(-1, 2).astype(np.float32)
    k = max(3, len(pts) // 120)
    idx = np.arange(len(pts))
    before, after = pts - pts[idx - k], pts[(idx + k) % len(pts)] - pts
    cos = (before * after).sum(1) / (np.linalg.norm(before, axis=1) * np.linalg.norm(after, axis=1) + 1e-6)
    straight = float((cos > 0.995).mean())
    return "thought" if straight < 0.25 else "speech"


def contour_points(mask: np.ndarray, offset: tuple[int, int]) -> list[list[int]]:
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []
    outline = max(contours, key=cv2.contourArea)
    epsilon = 0.004 * cv2.arcLength(outline, True)
    while True:
        approx = cv2.approxPolyDP(outline, epsilon, True)
        if len(approx) <= MAX_CONTOUR_POINTS:
            break
        epsilon *= 1.5
    return [[int(p[0][0]) + offset[0], int(p[0][1]) + offset[1]] for p in approx]


def grow_in_mask(mask: np.ndarray, bbox) -> tuple[int, int, int, int]:
    """Largest rectangle grown from `bbox` (mask coords) that stays inside `mask`, then padded."""
    h, w = mask.shape[:2]
    x0, y0, x1, y1 = _clip(_rect(bbox), w, h)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return x0, y0, x1, y1
    inside = mask > 0
    step = max(2, min(x1 - x0, y1 - y0) // 30)
    grown = True
    while grown:
        grown = False
        if x0 - step >= 0 and inside[y0:y1, x0 - step:x0].mean() >= 0.98:
            x0 -= step; grown = True
        if x1 + step <= w and inside[y0:y1, x1:x1 + step].mean() >= 0.98:
            x1 += step; grown = True
        if y0 - step >= 0 and inside[y0 - step:y0, x0:x1].mean() >= 0.98:
            y0 -= step; grown = True
        if y1 + step <= h and inside[y1:y1 + step, x0:x1].mean() >= 0.98:
            y1 += step; grown = True
    pad_x, pad_y = int((x1 - x0) * AREA_PADDING), int((y1 - y0) * AREA_PADDING)
    return x0 + pad_x, y0 + pad_y, x1 - pad_x, y1 - pad_y


# ---- regions ------------------------------------------------------------------------------------------
def drop_nested_unread(regions: list[dict]) -> list[dict]:
    """Remove duplicate automatic regions left by the removed detection "recovery pass": a second
    region for the SAME balloon (its balloon box >= 80% inside a bigger region's balloon box), or a
    never-read region whose text box sits inside another one. One balloon = one region (the scanner
    groups all text lines of a balloon), so these are always copies. Regions you added or whose text
    or translation you edited are never removed."""
    def cov(a, b):
        ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
        return ix * iy / max(1, (a[2] - a[0]) * (a[3] - a[1]))

    def area(box):
        return (box[2] - box[0]) * (box[3] - box[1])

    def box(r, key):
        return r.get(key) or r.get("text_box") or [0, 0, 0, 0]

    keep = []
    for r in regions:
        auto = r.get("source", "auto") == "auto" and r.get("translate") != "edited" and not r.get("part_of")
        unread = not (r.get("text") or "").strip() and r.get("ocr_confidence") is None and r.get("translate", "none") == "none"
        dup = False
        if auto:
            for o in regions:
                if o is r or o.get("kind") == "free" and r.get("kind") != "free":
                    continue
                same_balloon = r.get("kind") != "free" and area(box(o, "box")) > area(box(r, "box")) and cov(box(r, "box"), box(o, "box")) >= 0.8
                nested_text = unread and area(box(o, "text_box")) > area(box(r, "text_box")) and cov(box(r, "text_box"), box(o, "text_box")) >= 0.5
                if same_balloon or nested_text:
                    dup = True
                    if same_balloon:
                        _absorb(o, r)
                    break
        if not dup:
            keep.append(r)
    return keep


def _absorb(owner: dict, dup: dict) -> None:
    """A second region of the same balloon is dropped, but its lettering must not be: text lines of `dup`
    that `owner` does not cover yet join `owner` (cleaned and read with it). Seen on a spiky balloon with two
    text blocks that the detector reported as two balloons: the first line was cleaned and never read."""
    def covered(t):
        return any(_overlap(t, o) >= 0.5 for o in owner.get("text_boxes") or [owner.get("text_box")] if o)
    extra = [list(t) for t in dup.get("text_boxes") or [dup.get("text_box")] if t and not covered(t)]
    if not extra:
        return
    owner["text_boxes"] = [list(t) for t in owner.get("text_boxes") or [owner["text_box"]]] + extra
    owner["text_box"] = [int(v) for v in _union(owner["text_boxes"])]
    if (owner.get("text") or "").strip() or owner.get("ocr_confidence") is not None:
        owner["stale"] = True                       # read again with the new line (OCR reads stale regions)
    if dup.get("clean") == "pending" and owner.get("clean") == "cleaned":
        owner["clean"] = "pending"                  # the joined line still has to be cleaned


def _overlap(a, b) -> float:
    """Share of box `a` inside box `b`."""
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1, (a[2] - a[0]) * (a[3] - a[1]))


def build_region(image_bgr: np.ndarray, text_rects, *, bubble=None, confidence: float = 1.0, source: str = "auto",
                 kind: str | None = None, region_id: str | None = None) -> dict:
    """One region from its lettering boxes (+ the detector's balloon box when there is one)."""
    h, w = image_bgr.shape[:2]
    text_rects = [_clip(_rect(r), w, h) for r in text_rects]
    text_box = _union(text_rects)
    shape, crop = (None, None)
    if bubble is not None or kind in (None, "speech", "thought", "narration"):
        # A manual region without a detector balloon: search a little around the lettering.
        searched = bubble is None
        if searched:
            tw, th = text_box[2] - text_box[0], text_box[3] - text_box[1]
            mx, my = max(40, tw), max(40, th * 2)
            bubble = (text_box[0] - mx, text_box[1] - my, text_box[2] + mx, text_box[3] + my)
        shape, crop = balloon_shape(image_bgr, _rect(bubble), text_rects)
        if shape is not None and searched:
            # No balloon edge inside the search window: plain background around the text, not a balloon.
            ys, xs = np.nonzero(shape)
            touching = sum(int(v) for v in (xs.min() <= 1, ys.min() <= 1, xs.max() >= shape.shape[1] - 2, ys.max() >= shape.shape[0] - 2))
            if touching >= 3:
                shape = None
    if shape is not None:
        found_kind = classify_shape(shape)
        contour = contour_points(shape, (crop[0], crop[1]))
        xs, ys = [p[0] for p in contour], [p[1] for p in contour]
        box = [min(xs), min(ys), max(xs), max(ys)]
        local = (text_box[0] - crop[0], text_box[1] - crop[1], text_box[2] - crop[0], text_box[3] - crop[1])
        ax0, ay0, ax1, ay1 = grow_in_mask(shape, local)
        area = (ax0 + crop[0], ay0 + crop[1], ax1 + crop[0], ay1 + crop[1])
        if (area[2] - area[0]) < (text_box[2] - text_box[0]) * 0.8:
            area = text_box
    else:
        found_kind = "free"
        pad = max(4, int(0.04 * max(text_box[2] - text_box[0], text_box[3] - text_box[1])))
        box = list(_clip((text_box[0] - pad, text_box[1] - pad, text_box[2] + pad, text_box[3] + pad), w, h))
        contour = [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]]
        area = text_box
    return {
        "id": region_id or new_id(), "kind": kind if kind in KINDS else found_kind, "detected_kind": found_kind,
        "source": source, "box": [int(v) for v in box], "contour": contour,
        "text_box": [int(v) for v in text_box], "text_boxes": [[int(v) for v in r] for r in text_rects],
        "area": {"x": int(area[0]), "y": int(area[1]), "w": max(1, int(area[2] - area[0])), "h": max(1, int(area[3] - area[1]))},
        "confidence": round(float(confidence), 3),
        "text": "", "ocr_confidence": None, "translation": "", "lang": None, "engine": None,
        "clean": "pending", "translate": "none",
    }


def regions_from_boxes(boxes: list[TextBox], image_bgr: np.ndarray) -> list[dict]:
    """Group the detector's text boxes by balloon and build one region per balloon / free text."""
    groups: dict[tuple, list[TextBox]] = {}
    order: list[tuple] = []
    for box in boxes:
        key = ("b", *box.bubble) if box.bubble is not None and box.text == BUBBLE_TEXT else ("t", *box.bbox)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(box)
    regions = []
    for key in order:
        members = groups[key]
        rects = [m.bbox for m in members]
        region = build_region(image_bgr, rects, bubble=members[0].bubble if key[0] == "b" else None,
                              confidence=max(m.confidence for m in members),
                              kind=None if key[0] == "b" else "free")
        if key[0] == "t":                       # detector said: no balloon -> keep "free"
            region["kind"] = region["detected_kind"] = "free"
        regions.append(region)
    return reading_order(regions)


def reading_order(regions: list[dict]) -> list[dict]:
    """Top to bottom; regions on the same row (vertical overlap > 50%) left to right."""
    ordered = sorted(regions, key=lambda r: (r["box"][1], r["box"][0]))
    rows: list[list[dict]] = []
    for region in ordered:
        if rows:
            ref = rows[-1][0]
            overlap = min(ref["box"][3], region["box"][3]) - max(ref["box"][1], region["box"][1])
            if overlap > 0.5 * min(ref["box"][3] - ref["box"][1], region["box"][3] - region["box"][1]):
                rows[-1].append(region)
                continue
        rows.append([region])
    return [r for row in rows for r in sorted(row, key=lambda r: r["box"][0])]


def text_boxes_for_cleaning(regions: list[dict]) -> list[TextBox]:
    """Regions -> detector-style TextBoxes, so cleaning builds exactly the same mask as before."""
    out = []
    for region in regions:
        label = FREE_TEXT if region["kind"] == "free" else BUBBLE_TEXT
        # + the text lines the OCR found (either engine): letters the detector box only grazed are cleaned too
        for x0, y0, x1, y1 in [*(region.get("text_boxes") or [region["text_box"]]), *(region.get("ocr_boxes") or [])]:
            polygon = np.asarray([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.int32)
            out.append(TextBox(polygon, label, float(region.get("confidence") or 1.0)))
    return out


def merge_rescan(old: list[dict], new: list[dict]) -> list[dict]:
    """A new scan replaces the automatic regions but keeps the user's work: manual regions stay,
    and an automatic region that matches an old one keeps its id, texts and states."""
    kept = [r for r in old if r.get("source") == "manual" or r.get("edited") or is_piece(r)]   # the user's boxes win; seam pieces stay

    def covered(region) -> bool:
        tx0, ty0, tx1, ty1 = region["text_box"]
        cx, cy = (tx0 + tx1) / 2, (ty0 + ty1) / 2
        return any(k["box"][0] <= cx <= k["box"][2] and k["box"][1] <= cy <= k["box"][3]
                   or iou(k["text_box"], region["text_box"]) > 0.3 for k in kept)

    new = [r for r in new if not covered(r)]
    old = [r for r in old if r not in kept]
    used = set()

    def same_place(o, region) -> bool:      # IoU >= 0.3, or an old box centre falls inside the new box
        bx0, by0, bx1, by1 = region["box"]
        for b in (o.get("text_box"), o["box"]):
            if b and bx0 <= (b[0] + b[2]) / 2 <= bx1 and by0 <= (b[1] + b[3]) / 2 <= by1:
                return True
        return iou(o["box"], region["box"]) >= 0.3

    for region in new:
        match = max((o for o in old if o.get("source") != "manual" and o["id"] not in used and same_place(o, region)),
                    key=lambda o: iou(o["box"], region["box"]), default=None)
        if match is not None:
            used.add(match["id"])
            for key in ("id", "text", "ocr_confidence", "translation", "translation_target", "translate_error", "translate_error_kind", "translation_origin", "translation_at", "provider", "model", "history", "proposal", "lang", "engine", "translate", "clean"):
                if key in match:
                    region[key] = match[key]
            if match.get("kind") != match.get("detected_kind"):
                region["kind"] = match["kind"]         # the user corrected the kind
    # worked-on auto regions with no match are kept (old coordinates, `rescan_orphan`) for review; not `stale` (= box moved, read OCR again)
    stale = [{**o, "rescan_orphan": True} for o in old if o["id"] not in used and o.get("source") != "manual"
             and any(o.get(k) for k in ("text", "translation", "history", "proposal"))]
    return reading_order(kept + new + stale)


# ---- translation history / proposals ---------------------------------------------------------------------
def _snapshot(region: dict) -> dict:
    return {"translation": region.get("translation") or "", "target": region.get("translation_target"),
            "engine": region.get("engine"), "model": region.get("model"), "provider": region.get("provider"),
            "origin": region.get("translation_origin") or ("manual" if region.get("translate") == "edited" else "auto"),
            "at": region.get("translation_at") or time.time()}


def set_translation(region: dict, value: str, *, origin: str, target=None, engine=None, model=None,
                    provider=None, at=None, merge: bool = False) -> None:
    """Set `translation`; the previous non-empty, different one goes to `history` (max HISTORY_MAX).
    `merge`: the old value replaces without being stacked (successive manual edits become one version)."""
    if origin not in HISTORY_ORIGINS:
        origin = "auto"
    old = (region.get("translation") or "")
    if old.strip() and old != value and not merge:
        history = region.setdefault("history", [])
        history.append(_snapshot(region))
        del history[:-HISTORY_MAX]
    region["translation"] = value
    region["translation_origin"] = origin
    region["translation_at"] = at or time.time()
    if target:
        region["translation_target"] = str(target)
    if engine is not None:
        region["engine"] = engine
    for key, val in (("model", model), ("provider", provider)):
        if val:
            region[key] = val
        else:
            region.pop(key, None)


def derived_state(region: dict) -> str:
    """State implied by the content (used when the user clears `ignored` / `review`)."""
    if region.get("proposal"):
        return "review"
    if (region.get("translation") or "").strip():
        return "edited" if region.get("translation_origin") == "manual" else "translated"
    return "read" if (region.get("text") or "").strip() else "none"


def migrate_region(region: dict) -> None:
    """Version 1 -> 2, in memory: `prev_translation` becomes a history item; bad history is dropped."""
    if region.get("part_of") is not None and not isinstance(region.get("part_of"), str):
        region.pop("part_of"), region.pop("owner_page", None)
    if not isinstance(region.get("history"), list):
        region.pop("history", None)
    else:
        region["history"] = [h for h in region["history"] if isinstance(h, dict) and isinstance(h.get("translation"), str)]
    prev = region.pop("prev_translation", None)
    if isinstance(prev, str) and prev.strip():
        history = region.setdefault("history", [])
        if not any(h.get("translation") == prev for h in history):
            history.insert(0, {"translation": prev, "target": region.get("translation_target"), "engine": region.get("engine"),
                               "model": region.get("model"), "provider": None, "origin": "auto", "at": 0})
            del history[:-HISTORY_MAX]


# ---- chapter state (work mode) -----------------------------------------------------------------------------
def load_chapter(path: Path) -> dict:
    try:
        data = json.loads(read_text_retry(path))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    mode = data.get("work_mode")
    return {"work_mode": mode if mode in WORK_MODES else None,
            "initial_translation_done": bool(data.get("initial_translation_done")), "updated_at": data.get("updated_at")}


def save_chapter(path: Path, **changes) -> dict:
    from .project_store import atomic_write_json
    state = load_chapter(path)
    if "work_mode" in changes:
        if changes["work_mode"] not in WORK_MODES:
            raise ValueError("work_mode must be interactive, auto or null.")
        state["work_mode"] = changes["work_mode"]
    if "initial_translation_done" in changes:
        if not isinstance(changes["initial_translation_done"], bool):
            raise ValueError("initial_translation_done must be true or false.")
        state["initial_translation_done"] = changes["initial_translation_done"]
    state["updated_at"] = time.time()
    atomic_write_json(Path(path), state)
    return state



# ---- storage (one JSON per page, atomic writes) --------------------------------------------------------
class ScanStore:
    def __init__(self) -> None:
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()

    def lock(self, path: Path) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(str(path), threading.RLock())

    @staticmethod
    def load(path: Path) -> dict | None:
        try:
            doc = json.loads(read_text_retry(path))
        except (OSError, ValueError):
            return None
        if not (isinstance(doc, dict) and isinstance(doc.get("regions"), list)):
            return None
        for region in doc["regions"]:
            if isinstance(region, dict):
                migrate_region(region)
        return doc

    @staticmethod
    def save(path: Path, doc: dict) -> dict:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        doc["updated_at"] = time.time()
        doc["version"] = SCAN_VERSION
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        replace_file(tmp, path)
        return doc


def new_scan_doc(page: int, image_bgr: np.ndarray, regions: list[dict], *, detector: str, cleaned: bool) -> dict:
    h, w = image_bgr.shape[:2]
    for region in regions:
        if cleaned:
            region["clean"] = "cleaned"
    return {"version": SCAN_VERSION, "page": page, "width": int(w), "height": int(h), "detector": detector,
            "scanned_at": time.time(), "regions": regions}
