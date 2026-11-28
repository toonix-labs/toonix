"""Restore brushed regions by copying pixels from the untouched source image."""
from __future__ import annotations

import numpy as np

from ..errors import InvalidMaskError
from .strokes import strokes_to_mask


def restore_pixels(
    original: np.ndarray,
    original_alpha: np.ndarray | None,
    cleaned: np.ndarray,
    cleaned_alpha: np.ndarray | None,
    strokes: list[dict],
) -> tuple[np.ndarray, np.ndarray | None]:
    """Copy exact original pixels along brush strokes onto a cleaned image."""
    if original.shape[:2] != cleaned.shape[:2]:
        raise InvalidMaskError("Original and cleaned page dimensions do not match.")
    height, width = cleaned.shape[:2]
    mask = strokes_to_mask(strokes, (height, width), "restoration brush")

    if not mask.any():
        return cleaned.copy(), None if cleaned_alpha is None else cleaned_alpha.copy()

    restored = cleaned.copy()
    selected = mask > 0
    restored[selected] = original[selected]

    if original_alpha is None and cleaned_alpha is None:
        restored_alpha = None
    else:
        restored_alpha = (cleaned_alpha.copy() if cleaned_alpha is not None
                          else np.full((height, width), 255, dtype=np.uint8))
        if original_alpha is not None:
            restored_alpha[selected] = original_alpha[selected]
    return restored, restored_alpha
