"""Inpainting backends: LaMa (ONNX) with an OpenCV fallback."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from ..errors import InpaintError, ModelUnavailableError

log = logging.getLogger("toonix.inpaint")


class Inpainter(Protocol):
    name: str

    def inpaint(self, crop_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray: ...


class OpenCVInpainter:
    """Classical inpainting. Fast, no model needed, good on flat/screentone backgrounds only."""

    def __init__(self, method: str = "telea", radius: int = 3):
        self.name = f"opencv-{method}"
        self._flag = cv2.INPAINT_NS if method == "ns" else cv2.INPAINT_TELEA
        self._radius = radius

    def inpaint(self, crop_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
        try:
            return cv2.inpaint(crop_bgr, mask, self._radius, self._flag)
        except cv2.error as exc:
            raise InpaintError(f"OpenCV inpainting failed: {exc}") from exc


class LamaOnnxInpainter:
    """LaMa via onnxruntime (no PyTorch). Expects an export with inputs image[1,3,S,S] RGB 0..1
    and mask[1,1,S,S] 0/1, e.g. the 512x512 'lama_fp32.onnx' builds."""

    name = "lama-onnx"

    def __init__(self, model_path: Path, size: int = 512):
        self.model_path = Path(model_path)
        self.size = size
        self._sess = None
        self._img_name = self._mask_name = ""
        self._lock = threading.Lock()
        self.profile = "balanced"

    def set_profile(self, profile: str) -> None:
        if profile != self.profile:
            self.profile = profile
            self.release()

    def release(self) -> None:
        """Free the ~1 GB model from memory; it reloads automatically on the next cleanup."""
        with self._lock:
            self._sess = None

    @property
    def loaded(self) -> bool:
        return self._sess is not None

    def is_available(self) -> bool:
        return self.model_path.is_file()

    def _session(self):
        if self._sess is not None:
            return self._sess
        with self._lock:
            if self._sess is not None:
                return self._sess
            if not self.model_path.is_file():
                raise ModelUnavailableError(f"LaMa model not found at {self.model_path}")
            try:
                from .runtime import create_session
                sess, providers = create_session(self.model_path, "LaMa inpainter", self.profile)
            except Exception as exc:
                raise ModelUnavailableError(f"Could not load LaMa model: {exc}") from exc
            ins = sess.get_inputs()
            by_mask = [i for i in ins if "mask" in i.name.lower()]
            self._mask_name = (by_mask[0] if by_mask else ins[1]).name
            self._img_name = next(i.name for i in ins if i.name != self._mask_name)
            static = ins[0].shape[2] if len(ins[0].shape) == 4 else None
            if isinstance(static, int):
                self.size = static
            log.info("LaMa loaded: %s (size=%d, providers=%s)", self.model_path.name, self.size, providers)
            self._sess = sess
        return self._sess

    def _run(self, img_bgr: np.ndarray, mask01: np.ndarray) -> np.ndarray:
        sess = self._session()
        x = np.ascontiguousarray(img_bgr[:, :, ::-1].astype(np.float32).transpose(2, 0, 1)[None] / 255.0)
        mk = np.ascontiguousarray(mask01.astype(np.float32)[None, None])
        try:
            out = sess.run(None, {self._img_name: x, self._mask_name: mk})[0]
        except Exception as exc:
            raise InpaintError(f"LaMa inference failed: {exc}") from exc
        out = np.squeeze(out, 0).transpose(1, 2, 0)
        if float(out.max()) <= 1.5:  # some exports return 0..1, others 0..255
            out = out * 255.0
        return np.clip(out, 0, 255).astype(np.uint8)[:, :, ::-1]

    def inpaint(self, crop_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self._session()
        h, w = crop_bgr.shape[:2]
        s = self.size
        hard_mask = mask > 127
        if h <= s and w <= s:
            # Native resolution: pad instead of resizing, so thin letter strokes are never lost
            # by resampling (resampling left grey "ghost" letters behind).
            img = cv2.copyMakeBorder(crop_bgr, 0, s - h, 0, s - w, cv2.BORDER_REFLECT_101 if min(h, w) > 1 else cv2.BORDER_REPLICATE)
            m = np.zeros((s, s), np.float32)
            m[:h, :w] = hard_mask
            out = self._run(img, m)[:h, :w]
        else:
            # Downscale keeping the aspect ratio; any pixel touched by the mask stays masked.
            scale = s / max(h, w)
            nh, nw = max(1, round(h * scale)), max(1, round(w * scale))
            img = cv2.resize(crop_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
            m_small = cv2.resize(hard_mask.astype(np.float32), (nw, nh), interpolation=cv2.INTER_AREA) > 0.01
            m_small = cv2.dilate(m_small.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32)
            img = cv2.copyMakeBorder(img, 0, s - nh, 0, s - nw, cv2.BORDER_REPLICATE)
            m = np.zeros((s, s), np.float32)
            m[:nh, :nw] = m_small
            out = self._run(img, m)[:nh, :nw]
            out = cv2.resize(out, (w, h), interpolation=cv2.INTER_CUBIC)

        hard = hard_mask.astype(np.float32)
        alpha = np.maximum(cv2.GaussianBlur(hard, (0, 0), 1.5), hard)[..., None]  # feathered edge
        blended = crop_bgr.astype(np.float32) * (1 - alpha) + out.astype(np.float32) * alpha
        return np.clip(blended, 0, 255).astype(np.uint8)


PACK_GAP = 12  # px of mirrored context around each region inside a packed atlas


def _shelf_pack(sizes: list[tuple[int, int]], side: int) -> list[list[tuple[int, int, int]]]:
    """Group (h, w) boxes into side x side atlases with a simple shelf packer.
    Returns atlases as lists of (index, x, y)."""
    order = sorted(range(len(sizes)), key=lambda i: -sizes[i][0])
    atlases: list[list[tuple[int, int, int]]] = []
    state: list[list[int]] = []  # per atlas: [shelf_y, shelf_h, cursor_x]
    for index in order:
        h, w = sizes[index]
        placed = False
        for atlas, st in zip(atlases, state):
            shelf_y, shelf_h, cursor_x = st
            if cursor_x + w <= side and h <= shelf_h:
                atlas.append((index, cursor_x, shelf_y)); st[2] += w; placed = True; break
            if shelf_y + shelf_h + h <= side and w <= side:
                st[0], st[1], st[2] = shelf_y + shelf_h, h, w
                atlas.append((index, 0, st[0])); placed = True; break
        if not placed:
            atlases.append([(index, 0, 0)])
            state.append([0, h, w])
    return atlases


def inpaint_packed(inpainter: LamaOnnxInpainter, crops: list[np.ndarray], masks: list[np.ndarray],
                   workers: int = 2) -> list[np.ndarray]:
    """Fast mode: put several small regions side by side in one model input (each keeps a mirrored
    border of its own pixels as context) and run the model passes on `workers` threads at once.
    Regions too large for packing are still processed, also in parallel."""
    from concurrent.futures import ThreadPoolExecutor

    inpainter._session()
    s, g = inpainter.size, PACK_GAP
    results: list[np.ndarray | None] = [None] * len(crops)
    fits = [i for i, c in enumerate(crops) if c.shape[0] + 2 * g <= s and c.shape[1] + 2 * g <= s]
    jobs = [("single", i) for i in range(len(crops)) if i not in fits]
    sizes = [(crops[i].shape[0] + 2 * g, crops[i].shape[1] + 2 * g) for i in fits]
    for atlas in _shelf_pack(sizes, s):
        if len(atlas) == 1:
            jobs.append(("single", fits[atlas[0][0]]))
        else:
            jobs.append(("atlas", [(fits[local], x, y) for local, x, y in atlas]))

    def run_atlas(entries) -> None:
        image = np.zeros((s, s, 3), np.uint8)
        mask = np.zeros((s, s), np.float32)
        filled = np.zeros((s, s), bool)
        placed = []
        for i, x, y in entries:
            crop, hard = crops[i], masks[i] > 127
            h, w = crop.shape[:2]
            border = cv2.BORDER_REFLECT_101 if min(h, w) > 1 else cv2.BORDER_REPLICATE
            image[y:y + h + 2 * g, x:x + w + 2 * g] = cv2.copyMakeBorder(crop, g, g, g, g, border)
            # Mirror the mask too: text touching the crop edge is mirrored into the border, and an
            # unmasked mirrored copy would make the model redraw the lettering instead of removing it.
            mask[y:y + h + 2 * g, x:x + w + 2 * g] = cv2.copyMakeBorder(hard.astype(np.float32), g, g, g, g, border)
            filled[y:y + h + 2 * g, x:x + w + 2 * g] = True
            placed.append((i, x + g, y + g, h, w))
        if (~filled).any():  # neutral background where nothing was placed
            image[~filled] = np.median(image[filled].reshape(-1, 3), axis=0).astype(np.uint8)
        out = inpainter._run(image, mask)
        for i, x, y, h, w in placed:
            crop, hard = crops[i], (masks[i] > 127).astype(np.float32)
            alpha = np.maximum(cv2.GaussianBlur(hard, (0, 0), 1.5), hard)[..., None]
            blended = crop.astype(np.float32) * (1 - alpha) + out[y:y + h, x:x + w].astype(np.float32) * alpha
            results[i] = np.clip(blended, 0, 255).astype(np.uint8)

    def run(job) -> None:
        kind, payload = job
        if kind == "single":
            results[payload] = inpainter.inpaint(crops[payload], masks[payload])
        else:
            run_atlas(payload)

    if workers > 1 and len(jobs) > 1:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="toonix-fast") as pool:
            list(pool.map(run, jobs))   # re-raises the first error
    else:
        for job in jobs:
            run(job)
    return results  # type: ignore[return-value]
