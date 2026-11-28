import time

import numpy as np
import pytest

from toonix.core import chapter_space as cs

SIZES = [(10, 5), (10, 7), (20, 4), (20, 6), (10, 3)]


def test_roundtrip_edges():
    lay = cs.layout(SIZES)
    total = cs.total_height(lay)
    assert total == 25
    for y in range(total):
        page, yl = cs.to_local(lay, y)
        assert 0 <= yl < lay[page - 1]["h"]
        assert cs.to_global(lay, page, yl) == y
    assert cs.to_local(lay, 0) == (1, 0)
    assert cs.to_local(lay, 4) == (1, 4) and cs.to_local(lay, 5) == (2, 0)
    assert cs.to_local(lay, total - 1) == (5, 2)
    with pytest.raises(ValueError):
        cs.page_of(lay, total)
    with pytest.raises(ValueError):
        cs.page_of(lay, -1)


def test_segments():
    assert [e["segment"] for e in cs.layout(SIZES)] == [0, 0, 1, 1, 2]


def test_cross_segment_error_and_pages_in():
    lay = cs.layout(SIZES)
    assert cs.pages_in(lay, 3, 10) == [1, 2]
    with pytest.raises(ValueError, match="crosses segments"):
        cs.pages_in(lay, 10, 13)
    for bad in [(5, 5), (6, 2), (0, 26), (30, 31)]:
        with pytest.raises(ValueError):
            cs.pages_in(lay, *bad)


def test_split_and_crop_exact():
    rng = np.random.default_rng(0)
    imgs = {p: rng.integers(0, 255, (h, 8, 3), dtype=np.uint8) for p, h in [(1, 5), (2, 7), (3, 4)]}
    lay = cs.layout([(8, 5), (8, 7), (8, 4)])
    full = np.concatenate([imgs[1], imgs[2], imgs[3]])
    loaded = []

    def load(p):
        loaded.append(p)
        return imgs[p]

    strip = cs.crop_strip(load, lay, 3, 13)
    assert np.array_equal(strip, full[3:13])
    assert loaded == [1, 2, 3]
    rows = cs.split_rows(lay, 3, 13)
    assert rows == [(1, 3, 5, 0, 2), (2, 0, 7, 2, 9), (3, 0, 1, 9, 10)]
    for p, a, b, s0, s1 in rows:
        assert np.array_equal(imgs[p][a:b], strip[s0:s1])
    loaded.clear()
    cs.crop_strip(load, lay, 6, 9)
    assert loaded == [2]


def test_layout_1000_pages_fast():
    t = time.perf_counter()
    lay = cs.layout([(800, 1200)] * 1000)
    assert time.perf_counter() - t < 1
    assert cs.page_of(lay, 1200 * 1000 - 1) == 1000


def test_layout_route(tmp_path):
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from tests.helpers import FakeDetector, make_page
    from toonix.api.app import create_app
    from toonix.config import Settings
    from toonix.core.imageio import encode_png
    from toonix.core.inpaint import OpenCVInpainter
    from toonix.core.pipeline import CleaningPipeline

    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", max_upload_mb=2)
    pipe = CleaningPipeline(FakeDetector(), None, OpenCVInpainter())
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipe)) as c:
        pages = [make_page(), make_page(), np.full((30, 40, 3), 255, np.uint8)]
        files = [("files", (f"{i + 1:02d}.png", encode_png(im), "image/png")) for i, im in enumerate(pages)]
        bid = c.post("/api/batches", files=files).json()["batch"]["id"]
        for _ in range(200):
            if c.get(f"/api/batches/{bid}").json()["batch"]["status"] in {"done", "failed"}:
                break
            time.sleep(0.05)
        body = c.get(f"/api/batches/{bid}/layout").json()
        h = pages[0].shape[0]
        assert [(e["offset"], e["segment"]) for e in body["pages"]] == [(0, 0), (h, 0), (2 * h, 1)]
        assert body["total_height"] == 2 * h + 30
        assert c.get("/api/batches/nope/layout").status_code == 404
