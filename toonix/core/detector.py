"""Text and speech-balloon detection engines behind a small interface."""
from __future__ import annotations

import hashlib
import importlib.util
import logging
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

import cv2
import numpy as np

from ..errors import DetectionError, ModelUnavailableError

log = logging.getLogger("toonix.detector")
ProgressFn = Callable[[float, str], None]
BUBBLE_TEXT = "speech-balloon text"
FREE_TEXT = "free text"  # sound effects and captions drawn directly over the art


@dataclass(frozen=True)
class TextBox:
    polygon: np.ndarray  # (N,2) int32 in full-image coordinates
    text: str
    confidence: float
    # The speech balloon this text sits in (x0, y0, x1, y1), when the detector found one. Used by
    # the shared region scanner (core/scanner.py); cleaning only needs the polygon.
    bubble: tuple[int, int, int, int] | None = None

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        xs, ys = self.polygon[:, 0], self.polygon[:, 1]
        return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


class TextDetector(Protocol):
    name: str

    def detect(self, image_bgr: np.ndarray) -> list[TextBox]: ...


class ComicBubbleDetector:
    """Local RT-DETR detector that conservatively matches text to larger bubble boxes."""

    name = "comic-bubble-onnx"
    model_url = "https://huggingface.co/ogkalu/comic-text-and-bubble-detector/resolve/main/detector-v4-s_int8.onnx?download=true"
    model_sha256 = "5fe9e4f576e49d4e7e8b0e029d6d3cdc252abd4694113e1cae120e62c931ea79"
    model_size_bytes = 11_120_765
    input_size = 640
    bubble_class = 0
    text_classes = (1, 2)
    bubble_min_confidence = 0.3
    bubble_text_inset = 0.03
    max_text_to_bubble_area = 0.9
    page_band_width_ratio = 0.94
    page_band_height_ratio = 0.2

    def __init__(self, model_path: Path):
        self.model_path = Path(model_path)
        self._session = None
        self._lock = threading.Lock()
        self._providers: list[str] = []
        self.profile = "balanced"

    def set_profile(self, profile: str) -> None:
        """Change CPU threads/behaviour; the model reloads with the new settings on next use."""
        if profile != self.profile:
            self.profile = profile
            self.release()

    def release(self) -> None:
        """Free the model from memory (it reloads automatically when needed)."""
        with self._lock:
            self._session = None

    @property
    def loaded(self) -> bool:
        return self._session is not None

    def is_model_cached(self) -> bool:
        return self.model_path.is_file()

    def tile_parameters(self, image_bgr: np.ndarray) -> tuple[int, int]:
        """Use overlapping full-width slices for very tall webtoon pages."""
        height, width = image_bgr.shape[:2]
        if height / max(1, width) > 3.5:
            tile_h = max(1, int(width * 3.0))
            return tile_h, max(1, int(tile_h * 0.2))
        return max(1, height), 0

    def _download_model(self) -> None:
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.model_path.with_suffix(self.model_path.suffix + ".download")
        digest = hashlib.sha256()
        total = 0
        request = urllib.request.Request(self.model_url, headers={"User-Agent": "Toonix/0.2"})
        try:
            with urllib.request.urlopen(request, timeout=45) as response, partial.open("wb") as target:
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > 20 * 1024 * 1024:
                        raise ModelUnavailableError("The comic detector download exceeded its expected size.")
                    digest.update(chunk)
                    target.write(chunk)
            if total != self.model_size_bytes or digest.hexdigest() != self.model_sha256:
                raise ModelUnavailableError("The downloaded comic detector failed its integrity check.")
            partial.replace(self.model_path)
            log.info("Downloaded local comic bubble detector (%d MB)", total // (1024 * 1024))
        except ModelUnavailableError:
            partial.unlink(missing_ok=True)
            raise
        except (OSError, urllib.error.URLError) as exc:
            partial.unlink(missing_ok=True)
            raise ModelUnavailableError(
                f"Could not download the local speech-bubble detector. Check the internet connection or set TOONIX_BUBBLE_MODEL: {exc}"
            ) from exc

    def _get_session(self):
        if self._session is not None:
            return self._session
        with self._lock:
            if self._session is not None:
                return self._session
            if not self.model_path.is_file():
                log.info("Downloading the speech-bubble detector for first use")
                self._download_model()
            try:
                from .runtime import create_session
                session, self._providers = create_session(self.model_path, "Text detector", self.profile)
            except Exception as exc:
                raise ModelUnavailableError(f"Could not load the local speech-bubble detector: {exc}") from exc
            inputs = {item.name for item in session.get_inputs()}
            if "images" not in inputs or "orig_target_sizes" not in inputs:
                raise ModelUnavailableError("The speech-bubble model has unexpected inputs.")
            outputs = {item.name for item in session.get_outputs()}
            if not {"labels", "boxes", "scores"}.issubset(outputs):
                raise ModelUnavailableError("The speech-bubble model has unexpected outputs.")
            self._session = session
            log.info("Speech-bubble detector ready (providers=%s)", self._providers)
            return session

    def detect(self, image_bgr: np.ndarray) -> list[TextBox]:
        return self._detect(image_bgr, None)

    def detect_with_page_segments(
        self, image_bgr: np.ndarray, page_segments: list[tuple[int, int]],
    ) -> list[TextBox]:
        """Detect text while retaining original page edges inside a joined chapter image."""
        return self._detect(image_bgr, page_segments)

    def _detect(
        self, image_bgr: np.ndarray, page_segments: list[tuple[int, int]] | None,
    ) -> list[TextBox]:
        session = self._get_session()
        height, width = image_bgr.shape[:2]
        resized = cv2.resize(image_bgr, (self.input_size, self.input_size), interpolation=cv2.INTER_AREA if max(height, width) > self.input_size else cv2.INTER_CUBIC)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        tensor = np.ascontiguousarray(rgb.astype(np.float32).transpose(2, 0, 1)[None] / 255.0)
        original_size = np.asarray([[width, height]], dtype=np.int64)
        try:
            outputs = session.run(
                ["labels", "boxes", "scores"],
                {"images": tensor, "orig_target_sizes": original_size},
            )
        except Exception as exc:
            raise DetectionError(f"Speech-bubble detection failed: {exc}") from exc

        labels = np.asarray(outputs[0]).reshape(-1)
        boxes = np.asarray(outputs[1]).reshape(-1, 4)
        scores = np.asarray(outputs[2]).reshape(-1)
        bubble_boxes: list[tuple[int, int, int, int]] = []
        text_boxes: list[tuple[tuple[int, int, int, int], float]] = []
        for label, box, score in zip(labels, boxes, scores):
            x0, y0, x1, y1 = (int(round(float(value))) for value in box[:4])
            x0, x1 = max(0, min(width, x0)), max(0, min(width, x1))
            y0, y1 = max(0, min(height, y0)), max(0, min(height, y1))
            if x1 <= x0 or y1 <= y0:
                continue
            label_id = int(label)
            if label_id == self.bubble_class and float(score) >= self.bubble_min_confidence:
                box_width, box_height = x1 - x0, y1 - y0
                page_band = (
                    box_width / max(1, width) >= self.page_band_width_ratio
                    and box_height / max(1, height) <= self.page_band_height_ratio
                    and (y0 <= height * 0.04 or y1 >= height * 0.96)
                )
                if not page_band and page_segments:
                    page_band = any(
                        box_width / max(1, width) >= self.page_band_width_ratio
                        and box_height / max(1, page_end - page_start) <= self.page_band_height_ratio
                        and page_start - 2 <= y0 and y1 <= page_end + 2
                        and (y0 <= page_start + (page_end - page_start) * 0.04
                             or y1 >= page_end - (page_end - page_start) * 0.04)
                        for page_start, page_end in page_segments
                        if page_end > page_start
                    )
                if page_band:
                    # A full-width header/footer is usually a banner or panel, not a
                    # speech balloon. It can otherwise make nearby free text appear
                    # to be inside a bubble.
                    continue
                bubble_boxes.append((x0, y0, x1, y1))
                continue
            if label_id not in self.text_classes:
                continue
            text_boxes.append(((x0, y0, x1, y1), float(score)))

        found: list[TextBox] = []
        for (x0, y0, x1, y1), score in text_boxes:
            def inset_inside_bubble(bubble_rect: tuple[int, int, int, int]) -> bool:
                bx0, by0, bx1, by1 = bubble_rect
                if bx0 <= 2:
                    bx0 = 0
                if by0 <= 2:
                    by0 = 0
                if bx1 >= width - 2:
                    bx1 = width
                if by1 >= height - 2:
                    by1 = height
                bubble_width, bubble_height = bx1 - bx0, by1 - by0
                pad_x = max(2, int(round(bubble_width * self.bubble_text_inset)))
                pad_y = max(2, int(round(bubble_height * self.bubble_text_inset)))
                left_pad = 0 if bx0 <= 2 else pad_x
                top_pad = 0 if by0 <= 2 else pad_y
                right_pad = 0 if bx1 >= width - 2 else pad_x
                bottom_pad = 0 if by1 >= height - 2 else pad_y
                contained = (bx0 + left_pad <= x0 and by0 + top_pad <= y0
                             and bx1 - right_pad >= x1 and by1 - bottom_pad >= y1)
                text_area = (x1 - x0) * (y1 - y0)
                bubble_area = bubble_width * bubble_height
                return contained and text_area / max(1, bubble_area) <= self.max_text_to_bubble_area

            containing = [bubble_rect for bubble_rect in bubble_boxes if inset_inside_bubble(bubble_rect)]
            belongs_to_bubble = bool(containing)
            bubble = min(containing, key=lambda r: (r[2] - r[0]) * (r[3] - r[1])) if containing else None
            polygon = np.asarray([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.int32)
            # Text outside balloons (sound effects, captions over art) is reported as FREE_TEXT;
            # the pipeline decides whether to clean it (CleanOptions.clean_free_text).
            found.append(TextBox(polygon, BUBBLE_TEXT if belongs_to_bubble else FREE_TEXT, score, bubble))
        return found


def tile_ranges(height: int, tile_h: int, overlap: int) -> list[tuple[int, int]]:
    """Vertical slices covering `height`, overlapping so text on a seam is seen whole once."""
    if tile_h <= overlap:
        raise ValueError("tile_h must be larger than overlap")
    if height <= tile_h:
        return [(0, height)]
    out, y = [], 0
    while True:
        y1 = min(y + tile_h, height)
        out.append((y, y1))
        if y1 >= height:
            return out
        y += tile_h - overlap


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ix0, iy0, ix1, iy1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
    if inter == 0:
        return 0.0
    area = lambda r: max(1, (r[2] - r[0]) * (r[3] - r[1]))  # noqa: E731
    return inter / (area(a) + area(b) - inter)


def dedupe_boxes(boxes: list[TextBox], iou_threshold: float = 0.4) -> list[TextBox]:
    kept: list[TextBox] = []
    for box in sorted(boxes, key=lambda b: -b.confidence):
        if all(_iou(box.bbox, k.bbox) < iou_threshold for k in kept):
            kept.append(box)
    return sorted(kept, key=lambda b: (b.bbox[1], b.bbox[0]))


def detect_text(detector: TextDetector, image: np.ndarray, *, min_confidence: float = 0.35,
                tile_h: int = 1600, overlap: int = 160,
                progress: ProgressFn | None = None,
                page_segments: list[tuple[int, int]] | None = None) -> list[TextBox]:
    """Run the detector over tall pages in overlapping tiles and merge the result."""
    tile_parameters = getattr(detector, "tile_parameters", None)
    if callable(tile_parameters):
        tile_h, overlap = tile_parameters(image)
    h = image.shape[0]
    tiles = tile_ranges(h, tile_h, overlap)
    found: list[TextBox] = []
    for i, (y0, y1) in enumerate(tiles):
        try:
            tile = np.ascontiguousarray(image[y0:y1])
            detect_with_segments = getattr(detector, "detect_with_page_segments", None)
            if page_segments is not None and callable(detect_with_segments):
                local_segments = [
                    (page_start - y0, page_end - y0)
                    for page_start, page_end in page_segments
                    if page_start < y1 and page_end > y0
                ]
                tile_boxes = detect_with_segments(tile, local_segments)
            else:
                tile_boxes = detector.detect(tile)
        except Exception as exc:  # one bad tile shouldn't kill the whole page
            log.warning("Detection failed on tile %d/%d (y=%d..%d): %s", i + 1, len(tiles), y0, y1, exc)
            if i == len(tiles) - 1 and not found:
                raise DetectionError(f"Text detection failed: {exc}") from exc
            continue
        for b in tile_boxes:
            if b.confidence < min_confidence:
                continue
            shifted = b.polygon.copy()
            shifted[:, 1] += y0
            bubble = None if b.bubble is None else (b.bubble[0], b.bubble[1] + y0, b.bubble[2], b.bubble[3] + y0)
            found.append(TextBox(shifted, b.text, b.confidence, bubble))
        if progress:
            progress((i + 1) / len(tiles), f"Finding text ({i + 1}/{len(tiles)})")
    return dedupe_boxes(found)


class EasyOCRDetector:
    """EasyOCR wrapper. The reader is created lazily and calls are serialized (not thread-safe)."""

    name = "easyocr"

    def __init__(self, langs: tuple[str, ...] = ("ko", "en"), gpu: bool | None = None):
        self.langs = list(langs)
        self.gpu = gpu
        self._reader = None
        self._lock = threading.Lock()

    @staticmethod
    def is_installed() -> bool:
        return importlib.util.find_spec("easyocr") is not None

    def _get_reader(self):
        if self._reader is not None:
            return self._reader
        try:
            import easyocr
        except ImportError as exc:
            raise ModelUnavailableError("EasyOCR is not installed. Run: pip install easyocr") from exc
        gpu = self.gpu
        if gpu is None:
            try:
                import torch
                gpu = bool(torch.cuda.is_available())
            except Exception:
                gpu = False
        try:
            log.info("Loading EasyOCR (langs=%s, gpu=%s) - first run downloads models", self.langs, gpu)
            self._reader = easyocr.Reader(self.langs, gpu=gpu, verbose=False)
        except Exception as exc:
            raise ModelUnavailableError(f"Could not start EasyOCR: {exc}") from exc
        return self._reader

    def detect(self, image_bgr: np.ndarray) -> list[TextBox]:
        with self._lock:
            reader = self._get_reader()
            raw = reader.readtext(image_bgr, detail=1, paragraph=False)
        boxes = []
        for pts, text, conf in raw:
            poly = np.asarray(pts, dtype=np.float32).round().astype(np.int32).reshape(-1, 2)
            boxes.append(TextBox(poly, str(text), float(conf)))
        return boxes
