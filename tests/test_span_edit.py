import time

import numpy as np
import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient

from tests.helpers import FakeDetector
from toonix.api import batches as batches_mod
from toonix.api.app import create_app
from toonix.config import Settings
from toonix.core.imageio import encode_png
from toonix.core.inpaint import OpenCVInpainter
from toonix.core.pipeline import CleaningPipeline

H = 900


def _client(tmp_path, widths):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", max_upload_mb=8)
    c = TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(FakeDetector(), None, OpenCVInpainter())))
    rng = np.random.default_rng(1)
    pages = [rng.integers(0, 256, (H, w, 3), dtype=np.uint8) for w in widths]
    files = [("files", (f"{i + 1:02d}.png", encode_png(im), "image/png")) for i, im in enumerate(pages)]
    bid = c.post("/api/batches", files=files).json()["batch"]["id"]
    for _ in range(200):
        if c.get(f"/api/batches/{bid}").json()["batch"]["status"] in {"done", "failed"}:
            break
        time.sleep(0.05)
    return c, bid


def _page(c, bid, n):
    return c.get(f"/api/batches/{bid}/pages/{n}").content


def _stroke(y):
    return {"strokes": [{"size": 40, "points": [[50, y - 30], [50, y + 30]]}], "color": "#ff0000"}


def test_span_paint_across_seam_and_undo(tmp_path):
    c, bid = _client(tmp_path, [100] * 3)
    with c:
        before = [_page(c, bid, n) for n in (1, 2, 3)]
        r = c.post(f"/api/batches/{bid}/span/paint", json=_stroke(H))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["pages"] == [1, 2] and body["history"] == {"1": 1, "2": 1}
        after = [_page(c, bid, n) for n in (1, 2, 3)]
        assert after[2] == before[2] and after[0] != before[0] and after[1] != before[1]
        from toonix.core.imageio import decode_image
        a1, a2 = decode_image(after[0], 10**9)[0], decode_image(after[1], 10**9)[0]
        b1, b2 = decode_image(before[0], 10**9)[0], decode_image(before[1], 10**9)[0]
        diff = np.concatenate([(a1 != b1).any(2), (a2 != b2).any(2)])
        ys, xs = np.nonzero(diff)
        assert ys.min() >= H - 55 and ys.max() <= H + 55 and xs.min() >= 25 and xs.max() <= 75
        assert (a1[diff[:H]] == (0, 0, 255)).all()
        for n in (1, 2):
            assert c.post(f"/api/batches/{bid}/pages/{n}/undo").status_code == 200
        assert [_page(c, bid, n) for n in (1, 2, 3)] == before


def test_span_different_widths_422(tmp_path):
    c, bid = _client(tmp_path, [100, 100, 120])
    with c:
        r = c.post(f"/api/batches/{bid}/span/paint", json=_stroke(2 * H))
        assert r.status_code == 422, r.text


def test_span_window_is_limited(tmp_path, monkeypatch):
    c, bid = _client(tmp_path, [100] * 3)
    with c:
        page3 = [_page(c, bid, 3)]
        seen = []
        real = batches_mod.decode_image
        monkeypatch.setattr(batches_mod, "decode_image", lambda data, *a, **k: (seen.append(data), real(data, *a, **k))[1])
        assert c.post(f"/api/batches/{bid}/span/paint", json=_stroke(H)).status_code == 200
        assert seen and page3[0] not in seen
        seen.clear()
        assert c.post(f"/api/batches/{bid}/span/restore", json=_stroke(H)).status_code == 200
        assert seen and page3[0] not in seen


def test_span_updates_text_base_and_undo_restores_both(tmp_path):
    from toonix.core.imageio import decode_image
    c, bid = _client(tmp_path, [100] * 3)
    with c:
        mgr = c.app.state.batches if hasattr(c.app.state, "batches") else None
        batch = mgr.get(bid)
        # pages 1 and 2 get a text base (a copy of the page)
        for n in (1, 1, 2):   # page 1: undo the typeset, then the span
            base = mgr.text_base_path(batch, n)
            base.parent.mkdir(parents=True, exist_ok=True)
            base.write_bytes(_page(c, bid, n))
        base_before = [mgr.text_base_path(batch, n).read_bytes() for n in (1, 2)]
        page_before = [_page(c, bid, n) for n in (1, 2)]
        assert c.post(f"/api/batches/{bid}/span/paint", json=_stroke(H)).status_code == 200
        bases = [decode_image(mgr.text_base_path(batch, n).read_bytes(), 10**9)[0] for n in (1, 2)]
        assert (bases[0][H - 20:, 40:60] == (0, 0, 255)).all() and (bases[1][:20, 40:60] == (0, 0, 255)).all()
        layer = np.zeros((H, 100, 4), np.uint8)   # empty text layer: "apply text" must keep the repair
        mgr.typeset_page(bid, 1, layer)
        assert (decode_image(_page(c, bid, 1), 10**9)[0][H - 20:, 40:60] == (0, 0, 255)).all()
        for n in (1, 1, 2):   # page 1: undo the typeset, then the span
            assert c.post(f"/api/batches/{bid}/pages/{n}/undo").status_code == 200
        assert [mgr.text_base_path(batch, n).read_bytes() for n in (1, 2)] == base_before
        assert [_page(c, bid, n) for n in (1, 2)] == page_before
