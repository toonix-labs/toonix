"""Text recognition (OCR) for the text boxes found by the balloon detector.

Uses RapidOCR (PaddleOCR models exported to ONNX, shipped inside the `rapidocr` wheel, so no download
and the same ONNX Runtime as the rest of Toonix). Optional: when `rapidocr` is not installed the API says so.

Standard reader (bundled PP-OCRv6 small): every source language except the ones below. Unchanged.
Advanced readers, ONLY when the source language is Korean, Japanese or Chinese (downloaded once, with the
size shown first, from Settings or when first needed; see MODELS in local_mt.py):
  ko            PP-OCRv5 Korean recognizer   (the standard one reads no Hangul at all)
  ja, zh-*      PP-OCRv6 medium recognizer   (better than the small one on CJK)
Both keep the bundled small text detector: the medium detector was measured worse and 3x slower on
balloon crops (scratch benchmark, 128 rendered CJK balloons, 2026-11-11).
"""
from __future__ import annotations

import logging
import threading

import numpy as np

from ..errors import ModelUnavailableError

log = logging.getLogger("toonix.ocr")
PAD = 6
STANDARD = "standard"
# source language -> advanced reader (model id in local_mt.MODELS). Anything else: standard reader.
ADVANCED = {"ko": "ocr-korean", "ja": "ocr-cjk", "zh": "ocr-cjk", "zh-CN": "ocr-cjk", "zh-TW": "ocr-cjk"}


def reader_for(source: str | None) -> str:
    return ADVANCED.get(str(source or "auto"), STANDARD)


# Second, optional engine (Settings -> OCR): EasyOCR (PyTorch, CPU). Installed on demand (toonix/api/ocr_engines.py),
# loaded only while selected; switching engine frees the other one. The default stays RapidOCR (PaddleOCR models).
ENGINES = ("rapidocr", "easyocr")
EASYOCR_LANGS = {"ko": ["ko", "en"], "ja": ["ja", "en"], "zh": ["ch_sim", "en"], "zh-CN": ["ch_sim", "en"],
                 "zh-TW": ["ch_tra", "en"], "es": ["es", "en"], "pt": ["pt", "en"], "pt-BR": ["pt", "en"],
                 "fr": ["fr", "en"], "de": ["de", "en"], "it": ["it", "en"], "id": ["id", "en"]}
ASIAN = ("ko", "ja", "zh", "zh-CN", "zh-TW")


class TextReader:
    name = "rapidocr-onnx"

    def __init__(self, store=None) -> None:
        self._engine = None
        self._advanced: dict[str, object] = {}         # model id -> RapidOCR
        self._lock = threading.RLock()        # re-entrant: _get_advanced() holds it and calls _get()
        self.store = store                              # local_mt.ModelStore (set by the app)
        self.engine = "rapidocr"                        # Settings -> OCR engine
        self._easy = None                               # easyocr.Reader for self._easy_langs
        self._easy_langs: list[str] | None = None
        self._local = threading.local()                 # line boxes of the last read() on this thread

    @staticmethod
    def available() -> bool:
        try:
            import rapidocr  # noqa: F401
        except ImportError:
            return False
        return True

    @staticmethod
    def easyocr_available() -> bool:
        import importlib.util
        try:
            return importlib.util.find_spec("easyocr") is not None
        except (ValueError, ImportError):                # odd module state (e.g. half-installed): not usable
            return False

    def set_engine(self, engine: str) -> None:
        if engine not in ENGINES:
            raise ValueError(f"OCR engine must be one of {list(ENGINES)}")
        if engine != self.engine:
            self.engine = engine
            self.release()                    # never two OCR engines in RAM at once
            import gc
            gc.collect()                      # PyTorch's model goes now, not at some later collection
            log.info("OCR engine: %s", engine)

    def reader_id(self, source: str | None) -> str:
        """What a region records as `ocr_engine`: a different value makes the region be read again."""
        return f"easyocr:{source or 'auto'}" if self.engine == "easyocr" else reader_for(source)

    def last_boxes(self) -> list[list[int]] | None:
        """Text-line boxes [x0, y0, x1, y1] (image coordinates) found by the last read() on this thread."""
        boxes, self._local.boxes = getattr(self._local, "boxes", None), None
        return boxes

    @property
    def loaded(self) -> bool:
        return self._engine is not None or bool(self._advanced) or self._easy is not None

    def release(self, model_id: str | None = None) -> None:
        with self._lock:
            if model_id is None:
                self._engine = None
                self._advanced.clear()
                self._easy = self._easy_langs = None
            else:
                self._advanced.pop(model_id, None)

    def _get_advanced(self, model_id: str):
        from .local_mt import MODELS, ModelNotInstalled
        spec = MODELS[model_id]
        if self.store is None or not self.store.installed(model_id):
            self._advanced.pop(model_id, None)
            raise ModelNotInstalled(spec)
        engine = self._advanced.get(model_id)
        if engine is None:
            with self._lock:
                engine = self._advanced.get(model_id)
                if engine is None:
                    self._get()                                   # import check + quiet loggers
                    from rapidocr import RapidOCR
                    from rapidocr.utils.typings import LangRec, ModelType, OCRVersion
                    path = str(self.store.folder(model_id) / spec.files[0].name)
                    if model_id == "ocr-korean":
                        params = {"Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
                                  "Rec.lang_type": LangRec.KOREAN, "Rec.model_path": path}
                    else:
                        params = {"Rec.ocr_version": OCRVersion.PPOCRV6, "Rec.model_type": ModelType.MEDIUM,
                                  "Rec.model_path": path}
                    engine = self._advanced[model_id] = RapidOCR(params=params)
                    log.info("OCR ready (%s)", model_id)
        return engine

    def _get(self):
        if self._engine is None:
            with self._lock:
                if self._engine is None:
                    try:
                        from rapidocr import RapidOCR
                    except ImportError as exc:
                        raise ModelUnavailableError(
                            "OCR is not installed. Run setup_windows.bat again (or: pip install rapidocr).") from exc
                    for name in ("RapidOCR", "rapidocr"):          # its logger is very chatty at INFO
                        logging.getLogger(name).setLevel(logging.WARNING)
                    self._engine = RapidOCR()
                    log.info("OCR ready (%s)", self.name)
        return self._engine

    def read(self, image_bgr: np.ndarray, bbox: tuple[int, int, int, int], source: str | None = None) -> tuple[str, float]:
        """Text inside one box and its mean confidence. `source` = the source language setting: Korean,
        Japanese and Chinese use the advanced reader (raises local_mt.ModelNotInstalled if not downloaded)."""
        model_id = reader_for(source)
        h, w = image_bgr.shape[:2]
        x0, y0, x1, y1 = bbox
        cx, cy = max(0, x0 - PAD), max(0, y0 - PAD)
        crop = image_bgr[cy:min(h, y1 + PAD), cx:min(w, x1 + PAD)]
        self._local.boxes = None
        if crop.size == 0 or min(crop.shape[:2]) < 6:
            return "", 0.0
        if self.engine == "easyocr":
            result = self._easyocr(np.ascontiguousarray(crop), source)
        # use_cls=False: the 180° text-orientation classifier is not needed for comic lettering;
        # measured on a real chapter: 33 balloons 19.2 s -> 13.5 s, same text.
        elif model_id != STANDARD:
            result = self._get_advanced(model_id)(np.ascontiguousarray(crop), use_cls=False)
        else:
            try:
                result = self._get()(np.ascontiguousarray(crop), use_cls=False)
            except TypeError:                               # older rapidocr without the keyword
                result = self._get()(np.ascontiguousarray(crop))
        boxes = getattr(result, "boxes", None)
        if boxes is not None and len(boxes):                # for the cleaning mask (scanner.text_boxes_for_cleaning)
            self._local.boxes = [[int(np.min(b[:, 0])) + cx, int(np.min(b[:, 1])) + cy,
                                  int(np.max(b[:, 0])) + cx, int(np.max(b[:, 1])) + cy] for b in np.asarray(boxes, dtype=float)]
        if model_id != STANDARD and str(source) in ASIAN:
            return self._read_advanced(result, source)
        texts = list(getattr(result, "txts", None) or [])
        scores = list(getattr(result, "scores", None) or [])
        boxes = getattr(result, "boxes", None)
        if boxes is not None and len(boxes) == len(texts):          # reading order: top, then left
            order = sorted(range(len(texts)), key=lambda i: (float(np.min(boxes[i][:, 1])) // 12, float(np.min(boxes[i][:, 0]))))
            texts = [texts[i] for i in order]
            scores = [scores[i] for i in order] if len(scores) == len(order) else scores
        text = " ".join(t.strip() for t in texts if t and t.strip())
        return text, float(np.mean(scores)) if scores else 0.0

    def _easyocr(self, crop: np.ndarray, source: str | None):
        """EasyOCR on one crop, as RapidOCR's result shape (txts, scores, boxes) so the same reading order applies."""
        from types import SimpleNamespace
        langs = EASYOCR_LANGS.get(str(source or "auto"), ["en"])
        with self._lock:
            if self._easy is None or self._easy_langs != langs:
                try:
                    import easyocr
                except ImportError as exc:
                    raise ModelUnavailableError(
                        "EasyOCR is not installed. Install it in Settings → Cleaning · OCR, or choose RapidOCR.") from exc
                self._easy = None                       # one language set in RAM at a time
                folder = self.store.root / "easyocr" if self.store is not None else None
                if folder is not None:
                    folder.mkdir(parents=True, exist_ok=True)
                log.info("Loading EasyOCR (%s, CPU) - the first use downloads its models", "+".join(langs))
                self._easy = easyocr.Reader(langs, gpu=False, verbose=False,
                                            **({"model_storage_directory": str(folder)} if folder else {}))
                self._easy_langs = langs
            found = self._easy.readtext(crop, detail=1, paragraph=False)    # not thread-safe: serialized
        return SimpleNamespace(txts=[t for _, t, _ in found], scores=[float(s) for _, _, s in found],
                               boxes=np.asarray([b for b, _, _ in found], dtype=float) if found else None)

    @staticmethod
    def _read_advanced(result, source: str | None) -> tuple[str, float]:
        """Reading order for Asian lettering: vertical columns (taller than wide) right to left, else rows
        top to bottom. Chinese/Japanese lines are joined without spaces, Korean ones with a space."""
        texts = list(getattr(result, "txts", None) or [])
        scores = list(getattr(result, "scores", None) or [])
        boxes = getattr(result, "boxes", None)
        if boxes is not None and len(boxes) == len(texts) and len(texts) > 1:
            size = [(float(np.ptp(b[:, 0])), float(np.ptp(b[:, 1]))) for b in boxes]
            vertical = sum(h > w * 1.5 for w, h in size) > len(size) / 2
            if vertical:
                order = sorted(range(len(texts)), key=lambda i: -float(np.mean(boxes[i][:, 0])))
            else:
                order = sorted(range(len(texts)), key=lambda i: (float(np.min(boxes[i][:, 1])) // 12, float(np.min(boxes[i][:, 0]))))
            texts = [texts[i] for i in order]
            scores = [scores[i] for i in order] if len(scores) == len(order) else scores
        sep = " " if str(source) == "ko" else ""
        text = sep.join(t.strip() for t in texts if t and t.strip())
        return text, float(np.mean(scores)) if scores else 0.0
