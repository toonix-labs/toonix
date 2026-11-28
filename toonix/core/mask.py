"""Mask building and region-of-interest extraction."""
from __future__ import annotations

import cv2
import numpy as np

from .detector import FREE_TEXT, TextBox

ROI = tuple[int, int, int, int]  # x0, y0, x1, y1 (exclusive end)
FILL_DISTANCE = 38.0      # Lab distance from the balloon fill that counts as lettering
FILL_MAX_SPREAD = 22.0    # border noisier than this = not a uniform fill (art/gradient): skip


def _differs_from_fill(crop_bgr: np.ndarray) -> np.ndarray:
    """Pixels whose colour is clearly different from the fill sampled on the box border."""
    h, w = crop_bgr.shape[:2]
    out = np.zeros((h, w), np.uint8)
    if h < 6 or w < 6:
        return out
    lab = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    ring = np.concatenate([lab[:2].reshape(-1, 3), lab[-2:].reshape(-1, 3),
                           lab[:, :2].reshape(-1, 3), lab[:, -2:].reshape(-1, 3)])
    fill = np.median(ring, axis=0)
    # Ignore border pixels that are themselves lettering (tight boxes clip letters).
    near = ring[np.linalg.norm(ring - fill, axis=1) < FILL_DISTANCE]
    if len(near) < len(ring) * 0.6 or float(near.std(axis=0).max()) > FILL_MAX_SPREAD:
        return out
    distance = np.linalg.norm(lab - fill, axis=2)
    out[distance > FILL_DISTANCE] = 255
    return out


def _segment_ink(crop_bgr: np.ndarray, polygon: np.ndarray, dilate_px: int) -> np.ndarray:
    """Return a tight mask of letter strokes inside one detected text region."""
    h, w = crop_bgr.shape[:2]
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    shortest = min(h, w)
    if shortest < 3:
        return np.zeros((h, w), np.uint8)

    block = min(31, max(7, int(shortest * 0.45) | 1))
    if block > shortest:
        block = shortest if shortest % 2 else shortest - 1
    if block < 3:
        return np.zeros((h, w), np.uint8)

    # Most comic lettering is dark on a light balloon; some speech effects use
    # light lettering on dark backgrounds, so choose the local foreground side.
    threshold_type = cv2.THRESH_BINARY if float(np.median(gray)) < 128 else cv2.THRESH_BINARY_INV
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, threshold_type, block, 7
    )

    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    ink = np.zeros((h, w), np.uint8)
    max_area = min(1400, max(160, int(h * w * 0.10)))
    max_width = max(36, min(350, int(w * 0.70)))
    max_height = max(36, min(130, int(h * 0.70)))
    for component in range(1, count):
        x, y, cw, ch, area = (int(value) for value in stats[component])
        if area < 3 or area > max_area or cw > max_width or ch > max_height:
            continue
        ink[labels == component] = 255

    # Adaptive thresholding only sees thin strokes: big or bold lettering ("DIE!", shouts,
    # thick brush fonts) is wider than the threshold window and its components exceed the
    # size limits above. Add every pixel whose colour clearly differs from the balloon fill,
    # estimated from the border of the detected text box, so any size/weight/colour of
    # lettering is removed while the fill colour itself is never masked.
    ink = cv2.bitwise_or(ink, _differs_from_fill(crop_bgr))

    bounds = np.zeros((h, w), np.uint8)
    cv2.fillPoly(bounds, [polygon.astype(np.int32)], 255)
    ink = cv2.bitwise_and(ink, bounds)

    # Honour the user's "mask expansion" so anti-aliased letter edges are covered too;
    # a 2 px cap here left grey ghost outlines of the lettering after inpainting.
    radius = max(0, int(dilate_px))
    if radius and ink.any():
        kernel = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1)
        )
        ink = cv2.dilate(ink, kernel)
    return ink


def _free_text_mask(mask: np.ndarray, box: TextBox, dilate_px: int, image_bgr: np.ndarray | None) -> None:
    """Captions/sound effects outside balloons.

    On a flat background (plain panel gutter, caption box) only the letter strokes are masked so
    the background stays untouched. Over artwork, stylised letters (outlines, fills, shadows) cannot
    be separated from the drawing reliably, so the padded region is regenerated from its context.
    """
    h, w = mask.shape[:2]
    x0, y0, x1, y1 = box.bbox
    pad = max(2, int(dilate_px))
    bx0, by0, bx1, by1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad + 1), min(h, y1 + pad + 1)
    if image_bgr is not None and bx1 > bx0 + 2 and by1 > by0 + 2:
        crop = image_bgr[by0:by1, bx0:bx1]
        polygon = box.polygon.copy()
        polygon[:, 0] -= bx0
        polygon[:, 1] -= by0
        ink = _segment_ink(crop, polygon, dilate_px)
        if ink.any():
            letters = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
            background = crop[letters == 0]
            if background.size and float(background.reshape(-1, 3).std(axis=0).max()) < 14.0:
                mask[by0:by1, bx0:bx1] = cv2.bitwise_or(mask[by0:by1, bx0:bx1], ink)
                return
    mask[by0:by1, bx0:bx1] = 255


def boxes_to_mask(
    shape_hw: tuple[int, int], boxes: list[TextBox], dilate_px: int,
    image_bgr: np.ndarray | None = None,
) -> np.ndarray:
    mask = np.zeros(shape_hw, np.uint8)
    for b in boxes:
        if b.text == FREE_TEXT:
            _free_text_mask(mask, b, dilate_px, image_bgr)
            continue
        if image_bgr is None:
            cv2.fillPoly(mask, [b.polygon.astype(np.int32)], 255)
            continue

        x0, y0, x1, y1 = b.bbox
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(shape_hw[1], x1 + 1), min(shape_hw[0], y1 + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        polygon = b.polygon.copy()
        polygon[:, 0] -= x0
        polygon[:, 1] -= y0
        crop = image_bgr[y0:y1, x0:x1]
        ink = _segment_ink(crop, polygon, dilate_px)
        mask[y0:y1, x0:x1] = cv2.bitwise_or(mask[y0:y1, x0:x1], ink)

    if image_bgr is None and dilate_px > 0 and mask.any():
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dilate_px + 1, 2 * dilate_px + 1))
        mask = cv2.dilate(mask, k)
    return mask


def combine_masks(*masks: np.ndarray | None) -> np.ndarray | None:
    present = [m for m in masks if m is not None]
    if not present:
        return None
    out = present[0].copy()
    for m in present[1:]:
        out = cv2.bitwise_or(out, m)
    return out


def find_rois(mask: np.ndarray, margin: int, merge_px: int = 24) -> list[ROI]:
    """Group nearby mask pixels into rectangles (top-to-bottom), padded with context."""
    h, w = mask.shape[:2]
    grouped = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * merge_px + 1, 2 * merge_px + 1)))
    n, _, stats, _ = cv2.connectedComponentsWithStats((grouped > 0).astype(np.uint8), connectivity=8)
    rois: list[ROI] = []
    for i in range(1, n):
        x, y, bw, bh = (int(v) for v in stats[i][:4])
        rois.append((max(0, x - margin), max(0, y - margin), min(w, x + bw + margin), min(h, y + bh + margin)))
    return sorted(rois, key=lambda r: (r[1], r[0]))
