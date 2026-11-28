"""M12b3d: chapters survive a normal close, an update restart and a crash; only an explicit discard (or a cancelled
chapter that produced nothing) is removed; folders that cannot be identified are never deleted."""
import dataclasses
import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient

from tests.test_batch_unlimited import Detector, FINAL, make_manager, page, wait_status
from toonix.api.app import create_app
from toonix.api.batches import BatchManager, BatchStatus
from toonix.config import Settings
from toonix.core.inpaint import OpenCVInpainter
from toonix.core.pipeline import CleaningPipeline, CleanOptions


def restart(settings):
    """A new manager over the same folder: what the next start of Toonix sees."""
    mgr = BatchManager(CleaningPipeline(Detector(), None, OpenCVInpainter()), settings)
    mgr.ram_wait_seconds = 0
    mgr._ram = staticmethod(lambda: (8 << 30, 16 << 30))
    return mgr


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file() and p.name not in ("archive.dirty",)}


def settled(mgr, bid, timeout=10):
    """The status is set in memory just before state.json is written: wait for the file before a "restart"
    (on Windows reading a file while os.replace swaps it fails, and the folder is then only left untouched)."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            if json.loads((mgr.root / bid / "state.json").read_text(encoding="utf-8"))["status"] == mgr.get(bid).status.value:
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.02)
    raise AssertionError("state.json not written")


def finished(tmp_path):
    mgr, _, settings, uploads = make_manager(tmp_path)
    batch = wait_status(mgr, mgr.submit(uploads, CleanOptions(engine="opencv")).id, FINAL)
    settled(mgr, batch.id)
    assert batch.status is BatchStatus.done
    return mgr, settings, batch


def test_done_chapter_survives_a_normal_close(tmp_path):
    mgr, settings, batch = finished(tmp_path)
    cleaned = mgr.page_path(batch.id, 2).read_bytes()
    mgr.shutdown()
    again = restart(settings).get(batch.id)
    assert again.status is BatchStatus.done and again.succeeded == 5 and again.processed == 5
    assert again.outputs == batch.outputs and again.project_id is None
    assert restart(settings).page_path(batch.id, 2).read_bytes() == cleaned


def test_done_chapter_survives_an_update_or_a_kill_without_shutdown(tmp_path):
    mgr, settings, batch = finished(tmp_path)
    before = snapshot(batch.dir)
    mgr._pool.shutdown(wait=False)                               # process killed: no shutdown() at all
    mgr2 = restart(settings)
    assert [b.id for b in mgr2.kept()] == [batch.id]
    assert mgr2.result_path(batch.id).is_file()                  # the ZIP is rebuilt from the kept pages
    assert {k: v for k, v in snapshot(batch.dir).items() if k in before} == before


def test_restart_while_a_chapter_runs_keeps_partial_pages_and_resumes(tmp_path, monkeypatch):
    mgr, pipe, settings, uploads = make_manager(tmp_path)
    real, state = pipe.run, {"n": 0}

    def slow(image, **kw):
        state["n"] += 1
        if state["n"] == 3:
            mgr.shutdown()                                       # the updater closes Toonix mid-chapter
        return real(image, **kw)

    monkeypatch.setattr(pipe, "run", slow)
    bid = mgr.submit(uploads, CleanOptions(engine="opencv")).id
    end = time.time() + 30
    while json.loads((mgr.root / bid / "state.json").read_text())["status"] != "interrupted" and time.time() < end:
        time.sleep(0.02)
    time.sleep(0.3)
    mgr2 = restart(settings)
    batch = mgr2.get(bid)
    assert batch.status is BatchStatus.interrupted and 2 <= batch.processed < 5
    done_pages = [o["output"] for o in batch.outputs if o["cleaned"]]
    assert all((batch.dir / "output" / name).is_file() for name in done_pages)
    mgr2.resume(bid)
    assert wait_status(mgr2, bid, FINAL).status is BatchStatus.done


def test_failed_chapter_comes_back_resumable(tmp_path, monkeypatch):
    mgr, _, settings, uploads = make_manager(tmp_path)
    monkeypatch.setattr(mgr, "_process", lambda batch, options: (_ for _ in ()).throw(RuntimeError("boom")))
    bid = mgr.submit(uploads, CleanOptions(engine="opencv")).id
    assert wait_status(mgr, bid, FINAL).status is BatchStatus.failed
    settled(mgr, bid)
    mgr2 = restart(settings)
    assert mgr2.get(bid).status is BatchStatus.interrupted
    mgr2.resume(bid)
    assert wait_status(mgr2, bid, FINAL).status is BatchStatus.done


def test_named_chapter_can_be_resumed(tmp_path, monkeypatch):
    """M13d: chapter_name lives in batch.options but is not a CleanOptions field; resume must still work."""
    mgr, _, settings, uploads = make_manager(tmp_path)
    monkeypatch.setattr(mgr, "_process", lambda batch, options: (_ for _ in ()).throw(RuntimeError("boom")))
    bid = mgr.submit(uploads, CleanOptions(engine="opencv"), "My chapter").id
    assert wait_status(mgr, bid, FINAL).status is BatchStatus.failed
    settled(mgr, bid)
    mgr2 = restart(settings)
    assert mgr2.get(bid).status is BatchStatus.interrupted
    mgr2.resume(bid)
    assert wait_status(mgr2, bid, FINAL).status is BatchStatus.done
    assert mgr2.get(bid).options["chapter_name"] == "My chapter"      # the name survives the resume


def test_recovered_chapter_is_never_duplicated(tmp_path):
    mgr, settings, batch = finished(tmp_path)
    mgr.shutdown()
    folders = sorted(p.name for p in mgr.root.iterdir())
    mgr2 = restart(settings)
    mgr2.shutdown()
    mgr3 = restart(settings)
    assert [b.id for b in mgr3.all()] == [batch.id] and [b.id for b in mgr3.kept()] == [batch.id]
    assert sorted(p.name for p in mgr3.root.iterdir()) == folders
    with pytest.raises(Exception):
        mgr3.resume(batch.id)                                    # done: nothing to redo
    mgr3.get(batch.id).project_id = "p1"                         # saved into a project: no longer offered
    mgr3.shutdown()
    mgr4 = restart(settings)
    assert mgr4.kept() == [] and mgr4.get(batch.id).project_id == "p1"


def test_cleanup_keeps_recoverable_work_and_drops_only_empty_cancelled(tmp_path, monkeypatch):
    mgr, settings, done = finished(tmp_path)
    mgr.settings = dataclasses.replace(settings, job_ttl_seconds=0)
    _, _, _, uploads = make_manager(tmp_path / "x")
    empty = mgr.submit(uploads, CleanOptions(engine="opencv"))
    mgr.cancel(empty.id)
    empty = wait_status(mgr, empty.id, FINAL)
    if empty.status is not BatchStatus.cancelled or empty.succeeded:
        pytest.skip("the chapter finished before the cancel arrived")
    for b in mgr.all():
        b.touched_at = b.finished_at = 0
    mgr._purge_expired()
    assert done.dir.is_dir() and mgr.get(done.id).status is BatchStatus.done
    assert not empty.dir.exists()


def test_discarded_chapter_is_removed_for_good(tmp_path):
    mgr, settings, batch = finished(tmp_path)
    mgr.get(batch.id).project_id = "p1"
    with pytest.raises(Exception):
        mgr.discard(batch.id)                                    # project chapters go with their project
    assert batch.dir.is_dir()
    mgr.get(batch.id).project_id = None
    mgr.discard(batch.id)
    assert not batch.dir.exists()
    mgr.shutdown()
    assert restart(settings).all() == []


def test_unknown_or_damaged_folders_are_never_deleted(tmp_path):
    mgr, settings, batch = finished(tmp_path)
    mgr.shutdown()
    root = mgr.root
    no_state = root / "legacyfolder"
    (no_state / "inputs").mkdir(parents=True)
    (no_state / "inputs" / "001.png").write_bytes(page())
    broken = root / "brokenstate"
    broken.mkdir()
    (broken / "state.json").write_text("{not json", encoding="utf-8")
    (batch.dir / "inputs" / batch.inputs[0].source.name).rename(root / "moved-away.png")   # an original went missing
    before = {f: snapshot(root / f) for f in ("legacyfolder", "brokenstate", batch.id)}
    mgr2 = restart(settings)
    assert mgr2.all() == []                                      # nothing loaded from them...
    assert {f: snapshot(root / f) for f in before} == before     # ...and nothing deleted or changed


def test_deleted_page_stays_deleted_after_a_crash(tmp_path):
    mgr, settings, batch = finished(tmp_path)
    mgr.delete_page(batch.id, 2)
    mgr._pool.shutdown(wait=False)                               # crash right after the edit
    again = restart(settings).get(batch.id)
    assert again.status is BatchStatus.done and len(again.inputs) == len(again.outputs) == 4


def test_project_copy_is_kept_with_its_project(tmp_path):
    mgr, settings, batch = finished(tmp_path)
    target = mgr.new_batch_dir()
    for sub in ("inputs", "output"):
        (target / sub).mkdir()
        for p in (batch.dir / sub).iterdir():
            (target / sub / p.name).write_bytes(p.read_bytes())
    mgr.adopt(target, batch.outputs, batch.options, batch.stats, project_id="proj")
    mgr._pool.shutdown(wait=False)
    again = restart(settings).get(target.name)
    assert again.status is BatchStatus.done and again.project_id == "proj"


def test_kept_route_lists_finished_chapters_after_a_restart(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    pipeline = lambda: CleaningPipeline(Detector(), None, OpenCVInpainter())   # noqa: E731
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:
        files = [("files", (f"{i}.png", page(), "image/png")) for i in range(2)]
        bid = c.post("/api/batches", files=files).json()["batch"]["id"]
        end = time.time() + 60
        while c.get(f"/api/batches/{bid}?summary=1").json()["batch"]["status"] != "done" and time.time() < end:
            time.sleep(0.05)
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:
        assert [b["id"] for b in c.get("/api/batches/kept").json()["batches"]] == [bid]
        assert c.get(f"/api/batches/{bid}").json()["batch"]["status"] == "done"
        assert c.delete(f"/api/batches/{bid}").status_code == 200      # DELETE only cancels: still kept
        assert [b["id"] for b in c.get("/api/batches/kept").json()["batches"]] == [bid]
        assert c.post(f"/api/batches/{bid}/discard").status_code == 200
        assert c.get("/api/batches/kept").json()["batches"] == []
        assert not (settings.jobs_dir / "batches" / bid).exists()


def test_project_link_survives_a_crash_and_a_deleted_project_gives_the_chapter_back(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    pipeline = lambda: CleaningPipeline(Detector(), None, OpenCVInpainter())   # noqa: E731
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:
        files = [("files", (f"{i}.png", page(), "image/png")) for i in range(2)]
        bid = c.post("/api/batches", files=files).json()["batch"]["id"]
        end = time.time() + 60
        while c.get(f"/api/batches/{bid}?summary=1").json()["batch"]["status"] != "done" and time.time() < end:
            time.sleep(0.05)
        pid = c.post("/api/projects", json={"name": "Cap 1"}).json()["project"]["id"]
        assert c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": {}}).status_code == 200
    state = json.loads((settings.jobs_dir / "batches" / bid / "state.json").read_text(encoding="utf-8"))
    assert state["project_id"] == pid
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:
        assert c.get("/api/batches/kept").json()["batches"] == []           # in a project: never offered twice
        opened = c.post(f"/api/projects/{pid}/open").json()
        assert opened["batch"]["id"] == bid                                 # the kept copy, not a new one
        assert len(list((settings.jobs_dir / "batches").iterdir())) == 1
        assert c.delete(f"/api/projects/{pid}").status_code == 200
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:
        assert [b["id"] for b in c.get("/api/batches/kept").json()["batches"]] == [bid]


# ---- M12b3e1: a page cleaned on its own is kept as a chapter of one page -------------------------------------
def clean_single(c, replaces="", name="minha página.png"):
    data = {"replaces": replaces} if replaces else {}
    job = c.post("/api/jobs", files={"image": (name, page(h=60), "image/png")}, data=data).json()["job"]
    end = time.time() + 60
    while job["status"] not in ("done", "failed", "cancelled") and time.time() < end:
        time.sleep(0.05)
        job = c.get(f"/api/jobs/{job['id']}").json()["job"]
    assert job["status"] == "done", job
    return job


def test_single_page_is_kept_as_a_one_page_chapter_across_restarts(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    pipeline = lambda: CleaningPipeline(Detector(), None, OpenCVInpainter())   # noqa: E731
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:
        job = clean_single(c)
        bid = job["batch_id"]
        result = c.get(f"/api/jobs/{job['id']}/result").content
        batch = c.get(f"/api/batches/{bid}").json()["batch"]
        assert batch["status"] == "done" and batch["total"] == 1 and batch["outputs"][0]["file"] == "minha página.png"
        assert c.get(f"/api/batches/{bid}/pages/1").content == result
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:   # restart
        assert [b["id"] for b in c.get("/api/batches/kept").json()["batches"]] == [bid]
        assert c.get(f"/api/batches/{bid}/pages/1").content == result
        assert c.get(f"/api/batches/{bid}/pages/1?original=true").status_code == 200


def test_cleaning_the_same_page_again_replaces_its_chapter_without_duplicates(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(Detector(), None, OpenCVInpainter()))) as c:
        first = clean_single(c)["batch_id"]
        second = clean_single(c, replaces=first)["batch_id"]
        assert second != first
        assert [b["id"] for b in c.get("/api/batches/kept").json()["batches"]] == [second]
        assert not (settings.jobs_dir / "batches" / first).exists()
        pid = c.post("/api/projects", json={"name": "p"}).json()["project"]["id"]       # saved in a project:
        assert c.post(f"/api/projects/{pid}/save", json={"batch_id": second, "client": {}}).status_code == 200
        third = clean_single(c, replaces=second)["batch_id"]                             # never replaced
        assert (settings.jobs_dir / "batches" / second).is_dir()
        assert [b["id"] for b in c.get("/api/batches/kept").json()["batches"]] == [third]


def test_a_failure_to_keep_the_page_still_returns_the_result(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(Detector(), None, OpenCVInpainter()))) as c:
        monkeypatch.setattr(BatchManager, "keep_single", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
        job = clean_single(c)
        assert job["batch_id"] is None and c.get(f"/api/jobs/{job['id']}/result").status_code == 200
        assert list((settings.jobs_dir / "batches").iterdir()) == []


# ---- M12b3e2: every repair stroke is one saved server edit that survives a restart, with its undo ------------
def test_saved_repairs_survive_a_restart_with_their_undo_history(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    pipeline = lambda: CleaningPipeline(Detector(), None, OpenCVInpainter())   # noqa: E731
    stroke = lambda x: {"strokes": [{"size": 10, "points": [[x, 8], [x + 6, 10]]}]}   # over the cleaned "A"  # noqa: E731
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:
        bid = clean_single(c)["batch_id"]
        ai_only = c.get(f"/api/batches/{bid}/pages/1").content
        assert c.post(f"/api/batches/{bid}/pages/1/restore", json=stroke(4)).status_code == 200
        one = c.get(f"/api/batches/{bid}/pages/1").content
        assert c.post(f"/api/batches/{bid}/pages/1/restore", json=stroke(12)).status_code == 200
        two = c.get(f"/api/batches/{bid}/pages/1").content
        assert ai_only != one != two
    # hard stop: no shutdown hook is needed for saved repairs (they are files + history on disk)
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipeline())) as c:
        assert [b["id"] for b in c.get("/api/batches/kept").json()["batches"]] == [bid]
        assert c.get(f"/api/batches/{bid}/pages/1").content == two                  # both repairs are there
        assert c.get(f"/api/batches/{bid}/pages/1/history").json()["undo"] == 2     # one step per stroke
        assert c.post(f"/api/batches/{bid}/pages/1/undo").status_code == 200
        assert c.get(f"/api/batches/{bid}/pages/1").content == one
        assert c.post(f"/api/batches/{bid}/pages/1/undo").status_code == 200
        assert c.get(f"/api/batches/{bid}/pages/1").content == ai_only
        assert c.post(f"/api/batches/{bid}/pages/1/redo").status_code == 200
        assert c.get(f"/api/batches/{bid}/pages/1").content == one
        assert len(list((settings.jobs_dir / "batches").iterdir())) == 1            # no duplicate pages
