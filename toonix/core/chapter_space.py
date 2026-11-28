"""Global vertical coordinates for a chapter: y_global = offset[page] + y_local (x stays local).

Pure functions over a list of (w, h) page sizes. Pages are 1-based. A "segment" is a run of
neighbouring pages with equal width; no operation crosses a segment boundary.
"""
from __future__ import annotations

from bisect import bisect_right

import numpy as np


def layout(sizes):
    """[{page, w, h, offset, segment}] from [(w, h), ...]."""
    out, offset, segment, prev_w = [], 0, -1, None
    for i, (w, h) in enumerate(sizes, 1):
        if w <= 0 or h <= 0:
            raise ValueError(f"page {i}: invalid size {w}x{h}")
        # same-width rule copied from ChapterBatches._stitch_groups (toonix/api/batches.py)
        if w != prev_w:
            segment += 1
        out.append({"page": i, "w": w, "h": h, "offset": offset, "segment": segment})
        offset += h
        prev_w = w
    return out


def total_height(lay):
    return lay[-1]["offset"] + lay[-1]["h"] if lay else 0


def _check_y(lay, y):
    if not 0 <= y < total_height(lay):
        raise ValueError(f"y_global {y} outside chapter [0, {total_height(lay)})")


def page_of(lay, y_global):
    _check_y(lay, y_global)
    return lay[bisect_right(lay, y_global, key=lambda e: e["offset"]) - 1]["page"]


def to_local(lay, y_global):
    page = page_of(lay, y_global)
    return page, y_global - lay[page - 1]["offset"]


def to_global(lay, page, y_local):
    if not 1 <= page <= len(lay):
        raise ValueError(f"page {page} outside 1..{len(lay)}")
    entry = lay[page - 1]
    if not 0 <= y_local <= entry["h"]:  # == h allowed: exclusive end of a range
        raise ValueError(f"y_local {y_local} outside page {page} height {entry['h']}")
    return entry["offset"] + y_local


def _range(lay, y0, y1):
    """Validated list of layout entries touched by [y0, y1)."""
    if y1 <= y0:
        raise ValueError(f"empty or inverted range [{y0}, {y1})")
    _check_y(lay, y0)
    if y1 > total_height(lay):
        raise ValueError(f"y1 {y1} outside chapter (height {total_height(lay)})")
    first, last = page_of(lay, y0), page_of(lay, y1 - 1)
    entries = lay[first - 1:last]
    if len({e["segment"] for e in entries}) > 1:
        raise ValueError(f"range [{y0}, {y1}) crosses segments (pages {first}-{last}, different widths)")
    return entries


def pages_in(lay, y0, y1):
    return [e["page"] for e in _range(lay, y0, y1)]


def split_rows(lay, y0, y1):
    """[(page, local_y0, local_y1, strip_y0, strip_y1)]; strip_* are relative to y0."""
    rows = []
    for e in _range(lay, y0, y1):
        a, b = max(y0, e["offset"]), min(y1, e["offset"] + e["h"])
        rows.append((e["page"], a - e["offset"], b - e["offset"], a - y0, b - y0))
    return rows


def crop_strip(load, lay, y0, y1):
    """Image of global rows [y0, y1); load(page) is called only for touched pages."""
    parts = [load(p)[a:b] for p, a, b, _, _ in split_rows(lay, y0, y1)]
    return parts[0].copy() if len(parts) == 1 else np.concatenate(parts, axis=0)


# ---- text boxes crossing a seam (twin of spillBoxes/spillTargets in store/plugins/translation/typesetter.js) ----
def spill_boxes(lay, pages, number):
    """Copies of OTHER pages' boxes that reach page `number`, in its coordinates (same segment only).
    `pages` maps page number -> list of boxes {x, y, w, h, ...} in their owner's local coordinates."""
    if not 1 <= number <= len(lay):
        return []
    me, out = lay[number - 1], []
    for owner, boxes in pages.items():
        if owner == number or not 1 <= owner <= len(lay) or lay[owner - 1]["segment"] != me["segment"]:
            continue
        dy = lay[owner - 1]["offset"] - me["offset"]
        for box in boxes:
            y = box["y"] + dy
            if y < me["h"] and y + box["h"] > 0:
                out.append({**box, "y": y, "from": owner})
    return out


def spill_targets(lay, pages, number):
    """Pages (other than the owner) that the boxes of page `number` reach."""
    if not 1 <= number <= len(lay):
        return []
    e, out = lay[number - 1], set()
    for box in pages.get(number, []):
        y0 = e["offset"] + box["y"]
        y1 = y0 + box["h"]
        out.update(o["page"] for o in lay if o["page"] != number and o["segment"] == e["segment"]
                   and o["offset"] < y1 and o["offset"] + o["h"] > y0)
    return sorted(out)