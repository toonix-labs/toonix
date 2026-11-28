"""Rasterise brush strokes ({"size": px, "points": [[x, y], ...]}) into a binary mask.

A stroke with "shape": "polygon" is a closed lasso: its inside is filled (size is optional)."""
from __future__ import annotations

import cv2
import numpy as np

from ..errors import InvalidMaskError

MAX_STROKES = 1000
MAX_POINTS_PER_STROKE = 100_000
MAX_POINTS_TOTAL = 200_000


def strokes_to_mask(strokes: list[dict], shape_hw: tuple[int, int], label: str = "brush") -> np.ndarray:
    """Return a uint8 {0,255} mask. Raises InvalidMaskError on malformed or oversized input."""
    if not isinstance(strokes, list) or len(strokes) > MAX_STROKES:
        raise InvalidMaskError(f"The {label} data is invalid or too large.")
    height, width = shape_hw
    mask = np.zeros((height, width), dtype=np.uint8)
    point_total = 0
    limit = 10 * max(height, width)
    for stroke in strokes:
        if not isinstance(stroke, dict):
            raise InvalidMaskError(f"The {label} data is invalid.")
        points = stroke.get("points")
        polygon = stroke.get("shape") == "polygon"
        size = stroke.get("size", 1 if polygon else None)
        if not isinstance(points, list) or not points or len(points) > MAX_POINTS_PER_STROKE:
            raise InvalidMaskError(f"The {label} path is invalid.")
        point_total += len(points)
        if point_total > MAX_POINTS_TOTAL:
            raise InvalidMaskError(f"The {label} data is too large.")
        if isinstance(size, bool) or not isinstance(size, (int, float)) or not 1 <= size <= 1000:
            raise InvalidMaskError(f"The {label} size is invalid.")

        path: list[tuple[int, int]] = []
        for point in points:
            if (not isinstance(point, (list, tuple)) or len(point) != 2
                    or any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not np.isfinite(value) for value in point)):
                raise InvalidMaskError(f"The {label} coordinates are invalid.")
            # No clamping to the page: cv2 clips off-page drawing; clamping painted a line on the edge.
            if abs(point[0]) > limit or abs(point[1]) > limit:
                raise InvalidMaskError(f"The {label} coordinates are out of range.")
            path.append((int(round(point[0])), int(round(point[1]))))

        thickness = max(1, int(round(size)))
        radius = max(1, thickness // 2)
        if polygon:
            if len(path) < 3:
                raise InvalidMaskError(f"The {label} selection needs at least 3 points.")
            contour = np.array(path, dtype=np.int32).reshape(-1, 1, 2)
            cv2.fillPoly(mask, [contour], 255, lineType=cv2.LINE_8)
            cv2.polylines(mask, [contour], True, 255, thickness, lineType=cv2.LINE_8)
            continue
        if len(path) == 1:
            cv2.circle(mask, path[0], radius, 255, -1, lineType=cv2.LINE_8)
        else:
            for start, end in zip(path, path[1:]):
                cv2.line(mask, start, end, 255, thickness, lineType=cv2.LINE_8)
            cv2.circle(mask, path[0], radius, 255, -1, lineType=cv2.LINE_8)
            cv2.circle(mask, path[-1], radius, 255, -1, lineType=cv2.LINE_8)
    return mask
