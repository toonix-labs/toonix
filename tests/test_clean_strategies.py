"""Continuous chapter: cleaning strategies (joined pages vs one page at a time) and splitting back into files."""
import zipfile
import io

import cv2
import numpy as np
import pytest

pytest.importorskip("fastapi")

from .test_scanner import setup  # noqa: F401  (setup = shared fixture)
from toonix.core.imageio import encode_png


def _page(seed, h):
    rng = np.random.default_rng(seed)
    img = np.full((h, 400, 3), 230, np.uint8)
    img[:, :, 0] = rng.integers(200, 255, (h, 400))                # texture: a lost or duplicated row is visible
    cv2.putText(img, "HELLO", (60, h // 2), cv2.FONT_HERSHEY_DUPLEX, 2, (20, 20, 20), 5)
    return img


def _run(c, join):
    pages = [_page(i, h) for i, h in enumerate((600, 450, 700))]
    files = [("files", (f"{i}.png", encode_png(p), "image/png")) for i, p in enumerate(pages, 1)]
    bid = c.post("/api/batches", files=files, data={"join_pages": str(join).lower()}).json()["batch"]["id"]
    for _ in range(600):
        batch = c.get(f"/api/batches/{bid}").json()["batch"]
        if batch["status"] in ("done", "failed"):
            break
        import time
        time.sleep(0.05)
    assert batch["status"] == "done", batch
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/batches/{bid}/result").content))
    report = __import__("json").loads(z.read("report.json"))
    out = [cv2.imdecode(np.frombuffer(z.read(n), np.uint8), cv2.IMREAD_COLOR) for n in sorted(z.namelist()) if n.endswith(".png")]
    return pages, out, report


@pytest.mark.parametrize("join", [True, False])
def test_both_strategies_give_back_the_original_files(setup, join):
    c, det, reads = setup
    pages, out, report = _run(c, join)
    assert [p.shape for p in out] == [p.shape for p in pages]          # same order, sizes; nothing lost or duplicated
    assert report["stitching"]["enabled"] is join
    assert report["stitching"]["groups"] == (1 if join else 3)
    for original, cleaned in zip(pages, out):
        changed = (np.abs(original.astype(int) - cleaned).sum(2) > 40)
        assert changed.mean() < 0.2                                       # only text areas change