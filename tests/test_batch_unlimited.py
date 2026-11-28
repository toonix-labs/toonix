"""Chapters with any number of pages: no fixed page/size cap, Starlette's 1000-file form limit lifted,
names that stay in page order past 999, live counts, a bad page in the middle, retry of failed pages."""
import functools
import io
import json
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from toonix.api.app import create_app
from toonix.config import Settings
from toonix.core.detector import BUBBLE_TEXT, TextBox
from toonix.core.imageio import encode_png
from toonix.core.inpaint import OpenCVInpainter
from toonix.core.pipeline import CleaningPipeline


class Detector:
    """One text box per page; raises when a page painted with the `fail_value` gray is in the image."""
    name = "test"

    def __init__(self):
        self.fail_value = None

    def detect(self, image):
        if self.fail_value is not None and bool((image[:, :, 0] == self.fail_value).any()):
            raise RuntimeError("detector exploded on this page")
        return [TextBox(np.array([[4, 4], [20, 4], [20, 12], [4, 12]], np.int32), BUBBLE_TEXT, 0.9, None)]


def page(h=40, w=32, value=200):
    img = np.full((h, w, 3), value, np.uint8)
    cv2.putText(img, "A", (5, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.3, (0, 0, 0), 1)
    return encode_png(img)


@pytest.fixture
def client(tmp_path):
    det = Detector()
    c = TestClient(base_url="http://127.0.0.1", app=create_app(Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs"),
                              CleaningPipeline(det, None, OpenCVInpainter())))
    with c:
        yield c, det


def wait(c, bid, timeout=300):
    end = time.time() + timeout
    while time.time() < end:
        b = c.get(f"/api/batches/{bid}?summary=1").json()["batch"]
        if b["status"] in {"done", "failed", "cancelled"}:
            return c.get(f"/api/batches/{bid}").json()["batch"]
        time.sleep(0.05)
    raise AssertionError("chapter did not finish")


def test_defaults_have_no_page_or_chapter_size_cap(tmp_path, monkeypatch):
    monkeypatch.delenv("TOONIX_MAX_BATCH_PAGES", raising=False)
    monkeypatch.delenv("TOONIX_MAX_BATCH_UPLOAD_MB", raising=False)
    s = Settings.from_env()
    assert s.max_batch_pages == 0 and s.max_batch_upload_mb == 0          # 0 = no limit
    monkeypatch.setenv("TOONIX_MAX_BATCH_PAGES", "5000")                 # an explicit cap is honoured, not clamped to 100
    assert Settings.from_env().max_batch_pages == 5000


def test_more_than_1000_pages_in_one_upload_keep_their_order(client):
    c, _ = client
    n = 1100                                                               # > Starlette's default max_files (1000)
    files = [("files", (f"p{i}.png", page(h=40 + i % 3), "image/png")) for i in range(1, n + 1)]
    r = c.post("/api/batches", files=files, data={"auto_detect": "true", "engine": "opencv"})
    assert r.status_code == 202, r.text
    batch = wait(c, r.json()["batch"]["id"])
    assert batch["status"] == "done" and batch["total"] == n and batch["succeeded"] == n
    assert batch["queued"] == 0 and batch["in_progress"] == 0
    names = [o["output"] for o in batch["outputs"]]
    assert names[0] == "0001_p1.png" and names[-1] == "1100_p1100.png"   # padding grows with the chapter
    assert names == sorted(names)                                           # name order == page order
    with zipfile.ZipFile(io.BytesIO(c.get(f"/api/batches/{batch['id']}/result").content)) as zf:
        pages = [x for x in zf.namelist() if x.endswith(".png")]
    assert pages == names


def test_bad_page_in_the_middle_does_not_stop_the_queue_and_can_be_retried(client):
    c, det = client
    files = [("files", (f"{i:02}.png", page(h=50), "image/png")) for i in range(1, 11)]
    files[4] = ("files", ("05.png", b"this is not an image", "image/png"))           # corrupt file
    files[7] = ("files", ("08.png", page(h=50, value=13), "image/png"))              # detector fails on it
    det.fail_value = 13
    r = c.post("/api/batches", files=files, data={"auto_detect": "true", "engine": "opencv"})
    batch = wait(c, r.json()["batch"]["id"])
    assert batch["status"] == "done" and batch["succeeded"] == 8 and batch["failed"] == 2
    assert sorted(e["page"] for e in batch["errors"]) == [5, 8]
    light = c.get(f"/api/batches/{batch['id']}?summary=1").json()["batch"]
    assert "outputs" not in light and light["failed"] == 2                            # light polling form
    det.fail_value = None                                                             # the cause is gone: retry page 8
    res = c.post(f"/api/batches/{batch['id']}/pages/8/reclean", json={})
    assert res.status_code == 200, res.text
    after = c.get(f"/api/batches/{batch['id']}").json()["batch"]
    assert [e["page"] for e in after["errors"]] == [5] and after["succeeded"] == 9
    assert after["outputs"][7]["cleaned"] is True
    assert c.post(f"/api/batches/{batch['id']}/pages/5/reclean", json={}).status_code >= 400   # still corrupt
    assert [e["page"] for e in c.get(f"/api/batches/{batch['id']}").json()["batch"]["errors"]] == [5]


def test_explicit_cap_still_works_when_configured(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", max_batch_pages=3)
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(Detector(), None, OpenCVInpainter()))) as c:
        files = [("files", (f"{i}.png", page(), "image/png")) for i in range(4)]
        r = c.post("/api/batches", files=files)
        assert r.status_code == 413 and r.json()["error"]["details"]["max_pages"] == 3


# ---- memory guard, isolated failures, cancel, resume after a crash ------------------------------------
from toonix.api.batches import BatchManager, BatchStatus
from toonix.core.pipeline import CleanOptions


def make_manager(tmp_path, widths=(32, 34, 36, 38, 40), marked=None):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    pipe = CleaningPipeline(Detector(), None, OpenCVInpainter())
    mgr = BatchManager(pipe, settings)
    mgr.ram_wait_seconds = 0
    mgr._ram = staticmethod(lambda: (8 << 30, 16 << 30))      # plenty of RAM unless a test lowers it
    uploads = [(f"{i}.png", io.BytesIO(page(w=w, value=13 if i == marked else 200))) for i, w in enumerate(widths, 1)]
    return mgr, pipe, settings, uploads


def wait_status(mgr, bid, wanted, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if mgr.get(bid).status in wanted:
            return mgr.get(bid)
        time.sleep(0.02)
    raise AssertionError(f"stuck at {mgr.get(bid).status}")


FINAL = {BatchStatus.done, BatchStatus.failed, BatchStatus.cancelled, BatchStatus.interrupted}


def test_memory_error_retries_once_then_isolates_only_that_page(tmp_path, monkeypatch):
    mgr, pipe, _, uploads = make_manager(tmp_path, marked=3)
    real, released, calls = pipe.run, [], {"flaky": 0}
    monkeypatch.setattr(pipe, "release_models", lambda force=False: released.append(force) or True)

    def run(image, **kw):
        if (image[:, :, 0] == 13).any():
            raise MemoryError()                                  # page 3: always out of memory
        if image.shape[1] == 38:                                 # page 4: only the first attempt fails
            calls["flaky"] += 1
            if calls["flaky"] == 1:
                raise RuntimeError("onnxruntime: Failed to allocate memory for requested buffer")
        return real(image, **kw)

    monkeypatch.setattr(pipe, "run", run)
    batch = mgr.submit(uploads, CleanOptions(engine="opencv"))
    batch = wait_status(mgr, batch.id, FINAL)
    assert batch.status is BatchStatus.done and batch.succeeded == 4
    assert [(e["page"], e["code"]) for e in batch.errors] == [(3, "out_of_memory")]
    assert calls["flaky"] == 2 and released and all(released)    # page 4 recovered on the retry
    assert batch.outputs[2]["cleaned"] is False and batch.outputs[3]["cleaned"] is True


def test_low_ram_unloads_models_before_cleaning_and_still_finishes(tmp_path, monkeypatch):
    mgr, pipe, _, uploads = make_manager(tmp_path)
    released = []
    monkeypatch.setattr(pipe, "release_models", lambda force=False: released.append(force) or True)
    monkeypatch.setattr(pipe, "models_loaded", lambda: True)
    mgr._ram = staticmethod(lambda: (1 << 20, 16 << 30))         # 1 MB free
    batch = wait_status(mgr, mgr.submit(uploads, CleanOptions(engine="opencv")).id, FINAL)
    assert batch.status is BatchStatus.done and batch.succeeded == 5
    assert released == [True]                                    # once per chapter, not once per group


def test_cancel_stops_the_chapter_and_keeps_pages_already_done(tmp_path, monkeypatch):
    mgr, pipe, _, uploads = make_manager(tmp_path)
    real, state = pipe.run, {"n": 0, "id": None}

    def run(image, **kw):
        state["n"] += 1
        if state["n"] == 3:
            mgr.cancel(state["id"])
        return real(image, **kw)

    monkeypatch.setattr(pipe, "run", run)
    batch = mgr.submit(uploads, CleanOptions(engine="opencv"))
    state["id"] = batch.id
    batch = wait_status(mgr, batch.id, FINAL)
    assert batch.status is BatchStatus.cancelled and 0 < batch.succeeded < 5


def test_chapter_resumes_after_a_crash_without_redoing_finished_pages(tmp_path, monkeypatch):
    mgr, pipe, settings, uploads = make_manager(tmp_path)
    originals = {n: bytes(s.getbuffer()) for n, s in uploads}
    real, state = pipe.run, {"n": 0}

    def crash(image, **kw):
        state["n"] += 1
        if state["n"] == 3:
            mgr._save_state(mgr.get(bid), force=True)            # what the last throttled save would hold
            raise SystemExit                                      # the process dies here
        return real(image, **kw)

    monkeypatch.setattr(pipe, "run", crash)
    bid = mgr.submit(uploads, CleanOptions(engine="opencv")).id
    time.sleep(1.0)
    mgr._pool.shutdown(wait=False)

    seen = []                                                     # "restart": new manager over the same folder
    pipe2 = CleaningPipeline(Detector(), None, OpenCVInpainter())
    monkeypatch.setattr(pipe2, "run", lambda image, **kw: seen.append(image.shape[1]) or real(image, **kw))
    mgr2 = BatchManager(pipe2, settings)
    mgr2.ram_wait_seconds = 0
    mgr2._ram = staticmethod(lambda: (8 << 30, 16 << 30))
    batch = mgr2.get(bid)
    assert batch.status is BatchStatus.interrupted and batch.processed == 2 and batch.succeeded == 2
    assert [b.id for b in mgr2.interrupted()] == [bid]
    mgr2.resume(bid)
    batch = wait_status(mgr2, bid, FINAL)
    assert batch.status is BatchStatus.done and batch.succeeded == 5
    assert seen == [36, 38, 40]                                   # only the three unfinished pages ran
    for item in batch.inputs:                                     # originals untouched
        assert item.source.read_bytes() == originals[item.original_name]
    with pytest.raises(Exception):
        mgr2.resume(bid)                                          # no longer interrupted


def test_interrupted_list_route_is_not_taken_for_a_batch_id(client):
    c, _ = client
    r = c.get("/api/batches/interrupted")
    assert r.status_code == 200 and r.json() == {"batches": []}
    assert c.post("/api/batches/does-not-exist/resume").status_code == 404


def test_chapter_zip_is_built_on_first_download_and_kept_as_cache(client, tmp_path):
    """M13b item 3: no ZIP when the chapter finishes (it doubled the disk); the download builds it from output/ +
    report.json, later downloads reuse it, an edit makes it stale, and older chapters keep the report from their ZIP."""
    c, _ = client
    r = c.post("/api/batches", files=[("files", (f"p{i}.png", page(), "image/png")) for i in (1, 2)],
               data={"auto_detect": "true", "engine": "opencv"})
    batch = wait(c, r.json()["batch"]["id"])
    assert batch["status"] == "done"
    folder = next(p for p in (tmp_path / "data").rglob(batch["id"]) if p.is_dir())
    archive, report = folder / "chapter-cleaned.zip", folder / "report.json"
    assert not archive.exists() and report.is_file()

    def download():
        res = c.get(f"/api/batches/{batch['id']}/result")
        assert res.status_code == 200
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            return sorted(zf.namelist()), zf.read("report.json")

    names, first_report = download()
    assert names == sorted([o["output"] for o in batch["outputs"]] + ["report.json"])
    assert first_report == report.read_bytes() and archive.is_file()
    built = archive.stat().st_mtime_ns
    time.sleep(0.05)
    download()
    assert archive.stat().st_mtime_ns == built                               # cache: not rebuilt

    stroke = {"strokes": [{"size": 6, "points": [[8, 8]]}]}
    assert c.post(f"/api/batches/{batch['id']}/pages/1/restore", json=stroke).status_code == 200
    assert download()[1] == first_report and archive.stat().st_mtime_ns != built   # edited: rebuilt, report kept

    report.unlink()                                                          # a chapter from before report.json
    assert c.post(f"/api/batches/{batch['id']}/pages/1/restore", json=stroke).status_code == 200
    assert download()[1] == first_report


def _done_chapter(c, tmp_path):
    r = c.post("/api/batches", files=[("files", (f"p{i}.png", page(), "image/png")) for i in (1, 2)],
               data={"auto_detect": "true", "engine": "opencv"})
    batch = wait(c, r.json()["batch"]["id"])
    assert batch["status"] == "done"
    return batch["id"], next(p for p in (tmp_path / "data").rglob(batch["id"]) if p.is_dir())


STROKE = {"strokes": [{"size": 6, "points": [[8, 8]]}]}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows refuses to replace a file another handle is reading")
def test_zip_rebuild_waits_for_a_download_still_reading_the_old_zip(client, tmp_path):
    c, _ = client
    bid, folder = _done_chapter(c, tmp_path)
    archive = folder / "chapter-cleaned.zip"
    old = c.get(f"/api/batches/{bid}/result").content
    reader = open(archive, "rb")                          # what a FileResponse still streaming holds
    assert c.post(f"/api/batches/{bid}/pages/1/restore", json=STROKE).status_code == 200
    threading.Timer(0.3, reader.close).start()            # that download ends while the rebuild is retrying
    res = c.get(f"/api/batches/{bid}/result")
    assert res.status_code == 200 and res.content != old and res.content == archive.read_bytes()
    assert not (folder / "archive.dirty").exists() and not (folder / "chapter-cleaned.zip.tmp").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows refuses to replace a file another handle is reading")
def test_zip_rebuild_blocked_by_a_long_download_keeps_the_old_zip_and_stays_pending(client, tmp_path, monkeypatch):
    import toonix.api.batches as batches_module
    monkeypatch.setattr(batches_module, "replace_file", functools.partial(batches_module.replace_file, attempts=3))
    c, _ = client
    bid, folder = _done_chapter(c, tmp_path)
    archive, flag, tmp = folder / "chapter-cleaned.zip", folder / "archive.dirty", folder / "chapter-cleaned.zip.tmp"
    old = c.get(f"/api/batches/{bid}/result").content
    with open(archive, "rb"):
        assert c.post(f"/api/batches/{bid}/pages/1/restore", json=STROKE).status_code == 200
        res = c.get(f"/api/batches/{bid}/result")
        assert res.status_code == 409 and res.json()["error"]["code"] == "conflict"
        assert flag.exists() and not tmp.exists()       # still pending, no leftover the size of the chapter
    assert archive.read_bytes() == old                    # the old ZIP was not touched
    res = c.get(f"/api/batches/{bid}/result")             # download finished: the next one rebuilds
    assert res.status_code == 200 and res.content != old and not flag.exists()


def test_two_simultaneous_first_downloads_get_the_same_zip(client, tmp_path):
    c, _ = client
    bid, folder = _done_chapter(c, tmp_path)
    assert not (folder / "chapter-cleaned.zip").exists()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: c.get(f"/api/batches/{bid}/result"), range(2)))
    assert [r.status_code for r in results] == [200, 200] and results[0].content == results[1].content
    with zipfile.ZipFile(io.BytesIO(results[0].content)) as zf:
        assert zf.testzip() is None and "report.json" in zf.namelist()
    assert not (folder / "chapter-cleaned.zip.tmp").exists()


def test_zip_report_follows_a_failed_page_rescued_by_clean_again(client):
    c, det = client
    det.fail_value = 13
    files = [("files", ("01.png", page(), "image/png")), ("files", ("02.png", page(value=13), "image/png"))]
    bid = c.post("/api/batches", files=files, data={"auto_detect": "true", "engine": "opencv"}).json()["batch"]["id"]
    assert wait(c, bid)["status"] == "done"

    def report():
        with zipfile.ZipFile(io.BytesIO(c.get(f"/api/batches/{bid}/result").content)) as zf:
            return json.loads(zf.read("report.json"))

    before = report()
    assert (before["succeeded"], before["failed"], [e["page"] for e in before["errors"]]) == (1, 1, [2])
    det.fail_value = None
    assert c.post(f"/api/batches/{bid}/pages/2/reclean", json={}).status_code == 200
    after = report()
    assert (after["succeeded"], after["failed"], after["errors"]) == (2, 0, [])
    assert after["total"] == 2 and after["stitching"] == before["stitching"]      # the rest of the report is kept
