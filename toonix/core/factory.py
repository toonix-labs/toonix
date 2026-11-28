"""Builds the default pipeline from Settings, degrading gracefully when models are missing."""
from __future__ import annotations

import logging

from ..config import Settings
from .detector import ComicBubbleDetector
from .inpaint import LamaOnnxInpainter, OpenCVInpainter
from .pipeline import CleaningPipeline

log = logging.getLogger("toonix.factory")


def build_pipeline(settings: Settings) -> CleaningPipeline:
    detector = ComicBubbleDetector(settings.bubble_model)
    if not detector.is_model_cached():
        log.info("Speech-balloon detector will download on first automatic cleanup: %s", settings.bubble_model)

    lama = LamaOnnxInpainter(settings.lama_model)
    if not lama.is_available():
        log.warning("LaMa model not found at %s: using OpenCV inpainting (lower quality).",
                    settings.lama_model)
    return CleaningPipeline(detector, lama, OpenCVInpainter())
