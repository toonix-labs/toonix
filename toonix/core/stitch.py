"""Lossless vertical stitching of chapter pages into long webtoon strips.

Idea taken from Manga Cleaner Studio's StitchEngine (Apache-2.0), rewritten to stream:
pages are decoded one at a time and a part is written as soon as it is complete, so peak
memory is bounded by one output part instead of the whole chapter.

Grouping modes
  pages  : one output file per N pages
  files  : split the chapter into N files of (almost) equal page count
  height : as many pages per file as fit under `max_height`
`max_height` (> 0) also acts as a guard in the other modes: a group that would get taller
is split into extra parts. A single page taller than the limit is never cut.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator

import cv2
import numpy as np

from ..errors import InvalidOptionsError

MODES = ("pages", "files", "height")
FORMATS = ("png", "jpg")
MAX_PART_PIXELS = 400_000_000  # hard memory guard for one stitched part (~1.2 GB BGR)


@dataclass(frozen=True)
class StitchOptions:
    mode: str = "pages"
    value: int = 10
    max_height: int = 0
    format: str = "png"

    def validate(self) -> "StitchOptions":
        if self.mode not in MODES:
            raise InvalidOptionsError(f"mode must be one of {list(MODES)}")
        if self.format not in FORMATS:
            raise InvalidOptionsError(f"format must be one of {list(FORMATS)}")
        if self.mode in ("pages", "files") and not 1 <= int(self.value) <= 10_000:
            raise InvalidOptionsError("value must be between 1 and 10000")
        if self.mode == "height" and not 1000 <= int(self.max_height) <= 200_000:
            raise InvalidOptionsError("max_height must be between 1000 and 200000 px in height mode")
        if self.max_height and not 1000 <= int(self.max_height) <= 200_000:
            raise InvalidOptionsError("max_height must be 0 (off) or between 1000 and 200000 px")
        return self


def group_pages(count: int, options: StitchOptions) -> list[list[int]]:
    """Split page indexes 0..count-1 into ordered groups (before the height guard)."""
    if count <= 0:
        return []
    indexes = list(range(count))
    if options.mode == "height":
        return [indexes]
    if options.mode == "pages":
        size = max(1, int(options.value))
    else:  # files
        size = max(1, math.ceil(count / max(1, min(int(options.value), count))))
    return [indexes[i:i + size] for i in range(0, count, size)]


def split_by_height(heights: list[int], max_height: int) -> list[list[int]]:
    """Positions inside one group, cut whenever the next page would pass max_height."""
    if max_height <= 0:
        return [list(range(len(heights)))]
    parts: list[list[int]] = []
    current: list[int] = []
    total = 0
    for position, height in enumerate(heights):
        if current and total + height > max_height:
            parts.append(current)
            current, total = [], 0
        current.append(position)
        total += height
    if current:
        parts.append(current)
    return parts


def fit_width(image: np.ndarray, width: int) -> np.ndarray:
    """Match a page to the strip width (Lanczos, aspect ratio kept). Equal widths are untouched."""
    h, w = image.shape[:2]
    if w == width:
        return image
    new_h = max(1, int(round(h * width / float(w))))
    return cv2.resize(image, (width, new_h), interpolation=cv2.INTER_LANCZOS4)


def encode_strip(image: np.ndarray, fmt: str) -> bytes:
    """PNG (lossless) or JPG at quality 100 with 4:4:4 chroma (no colour bleeding on lettering)."""
    if fmt == "jpg":
        params = [int(cv2.IMWRITE_JPEG_QUALITY), 100]
        sampling = getattr(cv2, "IMWRITE_JPEG_SAMPLING_FACTOR", None)
        if sampling is not None:
            params += [int(sampling), int(cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444)]
        ok, buf = cv2.imencode(".jpg", image, params)
        if not ok:  # very old OpenCV builds may reject the sampling flag
            ok, buf = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 100])
    else:
        ok, buf = cv2.imencode(".png", image, [int(cv2.IMWRITE_PNG_COMPRESSION), 3])
    if not ok:
        raise InvalidOptionsError("The stitched image could not be encoded.")
    return buf.tobytes()


def stitch_parts(page_sizes: list[tuple[int, int]], load: Callable[[int], np.ndarray],
                 options: StitchOptions) -> Iterator[tuple[list[int], np.ndarray]]:
    """Yield (page indexes, stitched BGR image) per output file.

    page_sizes: (width, height) of every page, read cheaply up front.
    load(i):    decodes page i as BGR uint8 (called once per page, in order).
    """
    options.validate()
    guard = int(options.max_height)
    for group in group_pages(len(page_sizes), options):
        width = max(page_sizes[i][0] for i in group)
        scaled = [max(1, round(page_sizes[i][1] * width / page_sizes[i][0])) for i in group]
        for part in split_by_height(scaled, guard):
            indexes = [group[p] for p in part]
            height = sum(scaled[p] for p in part)
            if width * height > MAX_PART_PIXELS:
                raise InvalidOptionsError(
                    f"One stitched file would be {width}x{height} px. Use fewer pages per file or a max height.")
            strip = np.empty((height, width, 3), np.uint8)
            y = 0
            for i, p in zip(indexes, part):
                page = fit_width(load(i), width)
                h = min(page.shape[0], height - y)
                strip[y:y + h] = page[:h]
                y += h
            yield indexes, strip[:y]
            del strip


def part_names(prefix: str, count: int, fmt: str) -> Iterable[str]:
    digits = max(3, len(str(count)))
    return (f"{prefix}_{n:0{digits}d}.{fmt}" for n in range(1, count + 1))
