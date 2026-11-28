"""Image/coordinate integrity between the cleaner, the region scan and what the editor shows.
Each test here reproduces a defect measured on 2026-11-11 (they fail until it is fixed)."""
import io
import json
import time

import cv2
import numpy as np
import pytest

pytest.importorskip("PIL")
from PIL import Image, ImageOps  # noqa: E402

from toonix.api.batches import BatchManager, BatchStatus  # noqa: E402
from toonix.config import Settings  # noqa: E402
from toonix.core.detector import BUBBLE_TEXT, TextBox  # noqa: E402
from toonix.core.inpaint import OpenCVInpainter  # noqa: E402
from toonix.core.pipeline import CleaningPipeline, CleanOptions  # noqa: E402
from toonix.core.scanner import merge_rescan  # noqa: E402


class BlackDetector:
    """Every pure-black blob is one text box, at its exact pixel position."""
    name = "black"

    def detect(self, image):
        mask = (image[:, :, :3].max(axis=2) < 10).astype(np.uint8)
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        out = []
        for x, y, w, h, _ in stats[1:count]:
            out.append(TextBox(np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], np.int32), BUBBLE_TEXT, 0.9, None))
        return out


def _encode(img_bgr, fmt, **kw):
    buf = io.BytesIO()
    Image.fromarray(img_bgr[:, :, ::-1]).save(buf, fmt, **kw)
    return buf.getvalue()


def _run(tmp_path, uploads):
    mgr = BatchManager(CleaningPipeline(BlackDetector(), None, OpenCVInpainter()),
                       Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs"))
    mgr.ram_wait_seconds = 0
    mgr._ram = staticmethod(lambda: (8 << 30, 16 << 30))
    batch = mgr.submit([(name, io.BytesIO(data)) for name, data in uploads], CleanOptions(engine="opencv"))
    end = time.time() + 60
    while mgr.get(batch.id).status not in (BatchStatus.done, BatchStatus.failed) and time.time() < end:
        time.sleep(0.05)
    assert mgr.get(batch.id).status is BatchStatus.done
    return mgr, mgr.get(batch.id)


def test_exif_rotated_jpeg_original_and_cleaned_show_with_the_same_size(tmp_path):
    """A JPEG with EXIF Orientation=6 is shown rotated by the browser (original view, Repair, typesetter
    canvas = naturalWidth x naturalHeight), but the server decodes it without rotation (IMREAD_UNCHANGED)
    and writes an unrotated PNG + regions. Original 300x400 on screen vs cleaned 400x300."""
    img = np.full((300, 400, 3), 200, np.uint8)
    img[130:170, 50:150] = 0
    exif = Image.Exif()
    exif[0x0112] = 6
    mgr, batch = _run(tmp_path, [("photo.jpg", _encode(img, "JPEG", quality=100, exif=exif.tobytes()))])
    original_on_screen = ImageOps.exif_transpose(Image.open(mgr.page_path(batch.id, 1, original=True))).size
    cleaned_on_screen = ImageOps.exif_transpose(Image.open(mgr.page_path(batch.id, 1))).size
    doc = json.loads(mgr.scan_path(batch, 1).read_text(encoding="utf-8"))
    assert cleaned_on_screen == original_on_screen, (original_on_screen, cleaned_on_screen)
    assert (doc["width"], doc["height"]) == original_on_screen          # regions in the frame the user sees


def test_text_cut_by_the_page_seam_keeps_a_region_on_both_pages(tmp_path):
    """Lettering sliced by the page cut (common in webtoon uploads) is cleaned on BOTH pages of the joined
    image, but the region goes only to the page holding its centre: page 2 gets erased pixels and no
    region (nothing to translate/typeset there; page 1's text_box is clipped to half the letters)."""
    p1 = np.full((600, 400, 3), 200, np.uint8)
    p1[570:600, 50:150] = 0
    p2 = np.full((600, 400, 3), 200, np.uint8)
    p2[0:20, 50:150] = 0
    mgr, batch = _run(tmp_path, [("1.png", _encode(p1, "PNG")), ("2.png", _encode(p2, "PNG"))])
    cleaned2 = cv2.imread(str(mgr.page_path(batch.id, 2)))
    assert np.abs(cleaned2.astype(int) - p2.astype(int)).max() > 0         # page 2 pixels were cleaned...
    regions2 = json.loads(mgr.scan_path(batch, 2).read_text(encoding="utf-8"))["regions"]
    assert any(r["text_box"][1] < 20 for r in regions2), regions2          # ...so page 2 must know that region


def _auto(rid, box, **extra):
    return {"id": rid, "source": "auto", "kind": "speech", "detected_kind": "speech", "box": list(box),
            "text_box": list(box), "contour": [], "text": "", "translation": "", "translate": "none", **extra}


def test_rescan_does_not_drop_a_translated_region_when_the_detector_box_moves():
    """merge_rescan keeps id/text/translation only when IoU(box) >= 0.6. A real detector run on the single
    page (rescan / Clean page again) vs on the joined chapter can shift a small balloon by a few pixels;
    the old region and its translation are then discarded silently."""
    old = [_auto("r_old", (100, 100, 200, 140), text="HELLO", translation="OLA", translate="translated")]
    new = [_auto("r_new", (130, 100, 230, 140))]                           # same balloon, 30 px right: IoU 0.54
    merged = merge_rescan(old, new)
    assert any(r.get("translation") == "OLA" for r in merged), merged
