"""Image/mask decoding and encoding. All pixel data is BGR uint8 (OpenCV convention)."""
from __future__ import annotations

import cv2
import numpy as np

from ..errors import InvalidImageError, InvalidMaskError


def sniff_media_type(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


def decode_image(data: bytes, max_pixels: int) -> tuple[np.ndarray, np.ndarray | None]:
    """Return (bgr, alpha-or-None). Raises InvalidImageError on anything unusable."""
    if not data:
        raise InvalidImageError("The uploaded image is empty.")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise InvalidImageError("Could not decode the image. Supported: PNG, JPEG, WebP, BMP.")
    h, w = img.shape[:2]
    if h * w > max_pixels:
        raise InvalidImageError(
            f"Image is {w}x{h} ({h * w / 1e6:.0f} MP); the limit is {max_pixels / 1e6:.0f} MP.",
            details={"width": w, "height": h},
        )
    if img.dtype == np.uint16:
        img = (img // 257).astype(np.uint8)
    elif img.dtype != np.uint8:
        img = np.clip(img, 0, 255).astype(np.uint8)

    alpha = None
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif img.shape[2] == 4:
        alpha = img[:, :, 3].copy()
        img = img[:, :, :3].copy()
    elif img.shape[2] == 2:  # gray + alpha
        alpha = img[:, :, 1].copy()
        img = cv2.cvtColor(img[:, :, 0], cv2.COLOR_GRAY2BGR)
    return np.ascontiguousarray(img), alpha


def encode_png(bgr: np.ndarray, alpha: np.ndarray | None = None, compression: int = 3) -> bytes:
    out = bgr
    if alpha is not None:
        out = np.dstack([bgr, alpha])
    ok, buf = cv2.imencode(".png", out, [cv2.IMWRITE_PNG_COMPRESSION, compression])
    if not ok:
        raise InvalidImageError("Failed to encode the result as PNG.")
    return buf.tobytes()


def decode_mask(data: bytes, shape_hw: tuple[int, int]) -> np.ndarray:
    """Decode a user mask into uint8 {0,255} resized to the image. White/opaque = clean."""
    if not data:
        raise InvalidMaskError("The uploaded mask is empty.")
    m = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if m is None:
        raise InvalidMaskError("Could not decode the mask image.")
    if m.dtype == np.uint16:
        m = (m // 257).astype(np.uint8)
    if m.ndim == 3 and m.shape[2] == 4:
        alpha = m[:, :, 3]
        # Mask drawn on a transparent canvas lives in alpha; otherwise use brightness.
        m = alpha if alpha.min() < 255 else cv2.cvtColor(m[:, :, :3], cv2.COLOR_BGR2GRAY)
    elif m.ndim == 3:
        m = cv2.cvtColor(m, cv2.COLOR_BGR2GRAY) if m.shape[2] == 3 else m[:, :, 0]
    h, w = shape_hw
    if m.shape[:2] != (h, w):
        m = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)
    return np.where(m > 127, 255, 0).astype(np.uint8)


def jpeg_exif_orientation(data: bytes) -> int:
    """EXIF Orientation (1-8) of a JPEG, 1 when absent or unreadable. Reads only the header segments."""
    if data[:2] != b"\xff\xd8":
        return 1
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker, length = data[pos + 1], int.from_bytes(data[pos + 2:pos + 4], "big")
        if marker == 0xE1 and data[pos + 4:pos + 10] == b"Exif\0\0":
            tiff, order = data[pos + 10:pos + 2 + length], "little" if data[pos + 10:pos + 12] == b"II" else "big"
            try:
                ifd = int.from_bytes(tiff[4:8], order)
                for i in range(int.from_bytes(tiff[ifd:ifd + 2], order)):
                    entry = tiff[ifd + 2 + 12 * i:ifd + 14 + 12 * i]
                    if int.from_bytes(entry[:2], order) == 0x0112:
                        return int.from_bytes(entry[8:10], order) or 1
            except (IndexError, ValueError):
                pass
            return 1
        if marker == 0xDA:          # image data: no EXIF after this
            return 1
        pos += 2 + length
    return 1


def normalize_exif_jpeg(data: bytes) -> bytes | None:
    """PNG bytes of a JPEG already turned upright by its EXIF Orientation, or None when it needs no change.
    The browser shows the turned picture, so the server must work on exactly that."""
    if jpeg_exif_orientation(data) == 1:
        return None
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)    # IMREAD_COLOR applies EXIF; UNCHANGED does not
    return None if img is None else encode_png(img)
