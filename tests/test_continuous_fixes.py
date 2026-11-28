"""Fixes from the independent review of the continuous-page feature."""
import numpy as np

from tests.test_span_edit import H, _client
from toonix.core.scanner import ScanStore


def _base(bid, n):
    return f"/api/batches/{bid}/pages/{n}"


def _manual(c, bid, n, box=(10, 10, 80, 60)):
    r = c.post(_base(bid, n) + "/regions", json={"box": list(box)})
    assert r.status_code == 200, r.text
    return r.json()


def _edit_scan(c, bid, n, fn):
    mgr = c.app.state.batches
    path = mgr.scan_path(mgr.get(bid), n)
    doc = ScanStore.load(path)
    fn(doc)
    ScanStore.save(path, doc)


def _scan(c, bid, n):
    mgr = c.app.state.batches
    return ScanStore.load(mgr.scan_path(mgr.get(bid), n))


def test_rescan_orphan_survives_auto_ocr_and_is_cleared_by_patch(tmp_path):
    c, bid = _client(tmp_path, [100] * 2)
    with c:
        _manual(c, bid, 1)
        def mark(doc):
            r = doc["regions"][0]
            r.update(text="HI", translation="OI", rescan_orphan=True, ocr_engine="manual", translate="done", stale=False)
        _edit_scan(c, bid, 1, mark)
        c.post(_base(bid, 1) + "/regions/ocr", json={})
        r = _scan(c, bid, 1)["regions"][0]
        assert r["text"] == "HI" and r["translation"] == "OI" and r["rescan_orphan"]
        rid = r["id"]
        assert c.patch(_base(bid, 1) + f"/regions/{rid}", json={"translation": "OI2"}).status_code == 200
        assert "rescan_orphan" not in _scan(c, bid, 1)["regions"][0]


def test_span_ignores_unclean_context_page(tmp_path):
    c, bid = _client(tmp_path, [100] * 3)
    with c:
        c.app.state.batches.get(bid).outputs[2]["cleaned"] = False
        r = c.post(f"/api/batches/{bid}/span/paint", json={
            "strokes": [{"size": 10, "points": [[50, 2 * H - 60], [50, 2 * H - 20]]}],
            "y0": H - 10, "y1": 2 * H - 10, "color": "#ff0000"})
        assert r.status_code == 200 and r.json()["pages"] == [2]


def test_span_touched_unclean_page_still_fails(tmp_path):
    c, bid = _client(tmp_path, [100] * 2)
    with c:
        c.app.state.batches.get(bid).outputs[1]["cleaned"] = False
        r = c.post(f"/api/batches/{bid}/span/paint", json={
            "strokes": [{"size": 10, "points": [[50, H + 20], [50, H + 40]]}], "color": "#ff0000"})
        assert r.status_code == 400


def test_span_nan_is_422(tmp_path):
    c, bid = _client(tmp_path, [100] * 2)
    hdr = {"content-type": "application/json"}
    with c:
        for v in ("NaN", "Infinity", "-Infinity"):
            body = '{"strokes":[{"size":10,"points":[[50,%d]]}],"y0":%s,"y1":%d,"color":"#ff0000"}' % (H, v, H + 5)
            assert c.post(f"/api/batches/{bid}/span/paint", content=body, headers=hdr).status_code == 422
            body = '{"strokes":[{"size":10,"points":[[50,%s]]}],"color":"#ff0000"}' % v
            assert c.post(f"/api/batches/{bid}/span/paint", content=body, headers=hdr).status_code == 422


def test_span_range_clamped_to_strokes(tmp_path):
    c, bid = _client(tmp_path, [100] * 3)
    with c:
        r = c.post(f"/api/batches/{bid}/span/paint", json={
            "strokes": [{"size": 10, "points": [[50, 50], [50, 70]]}],
            "y0": -10**9, "y1": 10**9, "color": "#ff0000"})
        assert r.status_code == 200 and r.json()["pages"] == [1]


def test_delete_page_fixes_piece_owner_page(tmp_path):
    c, bid = _client(tmp_path, [100] * 4)
    with c:
        for n in (1, 2, 3, 4):
            _manual(c, bid, n)
        owner3 = _scan(c, bid, 3)["regions"][0]["id"]
        owner2 = _scan(c, bid, 2)["regions"][0]["id"]
        piece = lambda pid, owner, op: {**_scan(c, bid, 1)["regions"][0], "id": pid, "part_of": owner, "owner_page": op}
        _edit_scan(c, bid, 4, lambda d: d["regions"].extend([piece("p3", owner3, 3), piece("p2", owner2, 2)]))
        assert c.delete(f"/api/batches/{bid}/pages/2").status_code == 200
        regions = _scan(c, bid, 3)["regions"]          # old page 4
        pieces = {r["id"]: r for r in regions if r.get("part_of")}
        assert "p2" not in pieces and pieces["p3"]["owner_page"] == 2


def test_rescan_drops_orphan_pieces(tmp_path):
    c, bid = _client(tmp_path, [100] * 2)
    with c:
        _manual(c, bid, 1)
        _manual(c, bid, 2)
        owner = _scan(c, bid, 1)["regions"][0]["id"]
        base = _scan(c, bid, 2)["regions"][0]
        def add(doc):
            doc["regions"] += [{**base, "id": "ok", "part_of": owner, "owner_page": 1},
                               {**base, "id": "gone", "part_of": "nope", "owner_page": 1}]
        _edit_scan(c, bid, 2, add)
        assert c.post(_base(bid, 2) + "/scan").status_code == 200
        ids = {r["id"] for r in _scan(c, bid, 2)["regions"]}
        assert "ok" in ids and "gone" not in ids
