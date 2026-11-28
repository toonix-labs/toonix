"""M13b item 1: list stored chapters with their size and discard one or several, safely.
Never a chapter of a project or one being processed; checked all or nothing; a crash mid-delete leaves nothing
that comes back; projects stay intact."""
import hashlib
import io
import json
import os
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_batch_unlimited import FINAL, make_manager, page, wait_status, Detector
from tests.test_chapter_retention import restart, settled
from toonix.api.app import create_app
from toonix.api.batches import BatchStatus
from toonix.config import Settings
from toonix.core.inpaint import OpenCVInpainter
from toonix.core.pipeline import CleaningPipeline, CleanOptions
from toonix.errors import ConflictError, JobNotReadyError


def folder_bytes(folder):
    return sum(p.stat().st_size for p in Path(folder).rglob("*") if p.is_file())


def tree_hash(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def chapters(mgr, n):
    out = []
    for i in range(n):
        uploads = [(f"{k}.png", io.BytesIO(page(h=40 + i, w=32 + k))) for k in range(1, 3)]
        b = wait_status(mgr, mgr.submit(uploads, CleanOptions(engine="opencv")).id, FINAL)
        settled(mgr, b.id)
        out.append(b)
    return out


# ---- manager ---------------------------------------------------------------------------------------------
def test_discard_many_deletes_only_the_picked_chapters(tmp_path):
    mgr, _, settings, _ = make_manager(tmp_path)
    a, b, c = chapters(mgr, 3)
    keep = tree_hash(c.dir)
    assert mgr.disk_size(a) == folder_bytes(a.dir) > 0
    mgr.discard_many([a.id, b.id, a.id])                         # repeated id is harmless
    assert not a.dir.exists() and not b.dir.exists()
    assert [x.id for x in mgr.all()] == [c.id] and tree_hash(c.dir) == keep
    assert not list(mgr.root.glob(".discard-*"))
    mgr.shutdown()
    assert [x.id for x in restart(settings).all()] == [c.id]     # nothing comes back after a restart


def test_one_blocked_chapter_stops_the_whole_discard(tmp_path):
    mgr, _, _, _ = make_manager(tmp_path)
    a, b = chapters(mgr, 2)
    b.project_id = "proj"
    before = {x.id: tree_hash(x.dir) for x in (a, b)}
    with pytest.raises(ConflictError) as err:
        mgr.discard_many([a.id, b.id])
    assert err.value.details["blocked"] == {b.id: "project"}
    assert {x.id: tree_hash(x.dir) for x in (a, b)} == before and len(mgr.all()) == 2
    with pytest.raises(JobNotReadyError):                        # e.g. AutoPilot running on it
        mgr.discard_many([a.id], busy=lambda bid: bid == a.id)
    assert a.dir.is_dir() and mgr.get(a.id).status is BatchStatus.done


def test_a_chapter_being_cleaned_cannot_be_discarded(tmp_path, monkeypatch):
    mgr, pipe, _, uploads = make_manager(tmp_path)
    gate, real = threading.Event(), pipe.run
    monkeypatch.setattr(pipe, "run", lambda image, **kw: gate.wait(30) and real(image, **kw))
    running = mgr.submit(uploads, CleanOptions(engine="opencv"))
    wait_status(mgr, running.id, {BatchStatus.running})
    try:
        with pytest.raises(JobNotReadyError) as err:
            mgr.discard_many([running.id])
        assert err.value.details["blocked"] == {running.id: "processing"}
        assert running.dir.is_dir()
    finally:
        gate.set()
    assert wait_status(mgr, running.id, FINAL).status is BatchStatus.done


def test_discarded_interrupted_chapter_cannot_be_resumed(tmp_path):
    mgr, _, _, _ = make_manager(tmp_path)
    (a,) = chapters(mgr, 1)
    a.status = BatchStatus.interrupted
    mgr.discard_many([a.id])
    with pytest.raises(Exception):
        mgr.resume(a.id)
    assert not a.dir.exists()


def test_folder_in_use_is_kept_and_the_rest_is_reported(tmp_path, monkeypatch):
    mgr, _, _, _ = make_manager(tmp_path)
    a, b = chapters(mgr, 2)
    real = Path.rename

    def rename(self, target):
        if self == b.dir:
            raise PermissionError("in use")                     # what Windows does with a file held open
        return real(self, target)
    monkeypatch.setattr(Path, "rename", rename)
    keep = tree_hash(b.dir)
    with pytest.raises(ConflictError) as err:
        mgr.discard_many([a.id, b.id])
    assert err.value.details["discarded"] == [a.id]
    assert not a.dir.exists() and tree_hash(b.dir) == keep
    assert mgr.get(b.id).status is BatchStatus.done             # back exactly as it was, still usable
    assert [x.id for x in mgr.all()] == [b.id]


def test_a_crash_mid_delete_is_finished_at_the_next_start(tmp_path):
    mgr, _, settings, _ = make_manager(tmp_path)
    a, b = chapters(mgr, 2)
    mgr.shutdown()
    a.dir.rename(mgr.root / f".discard-{a.id}")                 # renamed, then the process died
    other = mgr.root / "legacyfolder"                           # unknown folders are still never deleted
    other.mkdir()
    (other / "x.png").write_bytes(page())
    again = restart(settings)
    assert [x.id for x in again.all()] == [b.id]
    assert not (mgr.root / f".discard-{a.id}").exists() and other.is_dir()


# ---- API --------------------------------------------------------------------------------------------------
@pytest.fixture
def api(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    app = create_app(settings, CleaningPipeline(Detector(), None, OpenCVInpainter()))
    with TestClient(base_url="http://127.0.0.1", app=app) as c:
        yield c, settings, app


def clean(c, n=2):
    files = [("files", (f"{i}.png", page(), "image/png")) for i in range(n)]
    bid = c.post("/api/batches", files=files).json()["batch"]["id"]
    end = time.time() + 60
    while c.get(f"/api/batches/{bid}?summary=1").json()["batch"]["status"] != "done" and time.time() < end:
        time.sleep(0.05)
    return bid


def test_storage_lists_sizes_and_what_can_be_freed(api):
    c, settings, _ = api
    loose, owned = clean(c), clean(c, 3)
    pid = c.post("/api/projects", json={"name": "Cap 1"}).json()["project"]["id"]
    assert c.post(f"/api/projects/{pid}/save", json={"batch_id": owned, "client": {}}).status_code == 200
    body = c.get("/api/batches/storage").json()
    rows = {r["id"]: r for r in body["chapters"]}
    root = settings.jobs_dir / "batches"
    assert rows[loose]["size_bytes"] == folder_bytes(root / loose) and rows[loose]["blocked"] is None
    assert rows[owned]["blocked"] == "project" and rows[owned]["project_id"] == pid
    assert rows[loose]["created_at"] and rows[loose]["total"] == 2 and "name" in rows[loose]
    assert body["total_bytes"] == rows[loose]["size_bytes"] + rows[owned]["size_bytes"]
    assert body["free_bytes"] == rows[loose]["size_bytes"]


def test_bulk_discard_frees_the_reported_space_and_keeps_projects(api):
    c, settings, _ = api
    a, b, owned = clean(c), clean(c), clean(c)
    pid = c.post("/api/projects", json={"name": "Cap 1"}).json()["project"]["id"]
    c.post(f"/api/projects/{pid}/save", json={"batch_id": owned, "client": {}})
    root, projects = settings.jobs_dir / "batches", settings.data_dir / "projects"
    project_before, owned_before = tree_hash(projects / pid), tree_hash(root / owned)
    expected = folder_bytes(root / a) + folder_bytes(root / b)

    r = c.post("/api/batches/discard", json={"ids": [a, owned]})          # one in a project: nothing deleted
    assert r.status_code == 409 and r.json()["error"]["details"]["blocked"] == {owned: "project"}
    assert (root / a).is_dir()

    r = c.post("/api/batches/discard", json={"ids": [a, b]})
    assert r.status_code == 200 and sorted(r.json()["discarded"]) == sorted([a, b])
    assert r.json()["freed_bytes"] == expected
    assert not (root / a).exists() and not (root / b).exists()
    assert tree_hash(projects / pid) == project_before and tree_hash(root / owned) == owned_before
    assert c.post(f"/api/projects/{pid}/open").json()["batch"]["id"] == owned      # project still opens
    assert [r["id"] for r in c.get("/api/batches/storage").json()["chapters"]] == [owned]


def test_bulk_discard_refuses_bad_input_and_busy_chapters(api, monkeypatch):
    c, settings, app = api
    a = clean(c)
    for body in ({}, {"ids": []}, {"ids": "x"}, {"ids": [1]}):
        assert c.post("/api/batches/discard", json=body).status_code == 422
    assert c.post("/api/batches/discard", json={"ids": [a, "nope"]}).status_code == 404
    monkeypatch.setattr(app.state.autopilot, "running", lambda bid: bid == a)
    assert c.get("/api/batches/storage").json()["chapters"][0]["blocked"] == "processing"
    assert c.post("/api/batches/discard", json={"ids": [a]}).status_code == 409
    assert c.post(f"/api/batches/{a}/discard").status_code == 409
    assert (settings.jobs_dir / "batches" / a).is_dir()


def test_discard_racing_a_project_save_never_commits_a_version_without_pages(api, monkeypatch):
    """Review M13b: the discard lands right after the save looked the chapter up (two tabs, same instant)."""
    c, settings, app = api
    first, bid = clean(c), clean(c)
    pid = c.post("/api/projects", json={"name": "Cap 1"}).json()["project"]["id"]
    assert c.post(f"/api/projects/{pid}/save", json={"batch_id": first, "client": {}}).status_code == 200
    c.post(f"/api/projects/{pid}/save", json={"batch_id": first, "client": {"x": 1}})
    mgr, real_get, raced = app.state.batches, app.state.batches.get, []

    def get(batch_id):
        batch = real_get(batch_id)
        if batch_id == bid and not raced:
            raced.append(1)
            mgr.discard_many([bid])
        return batch
    monkeypatch.setattr(mgr, "get", get)
    other = c.post("/api/projects", json={"name": "Cap 2"}).json()["project"]["id"]
    r = c.post(f"/api/projects/{other}/save", json={"batch_id": bid, "client": {}})
    assert raced and r.status_code != 200
    assert c.get(f"/api/projects/{other}/versions").json()["versions"] == []      # nothing committed
    assert not (settings.jobs_dir / "batches" / bid).exists()                    # the confirmed discard won


def test_discard_between_the_save_check_and_the_project_link_is_blocked(api):
    """Review M13b: the discard runs right after the save checked `project_id` and before it set it (the narrowest
    window). Without a lock the save then copies a folder that is gone and commits a version without pages."""
    c, settings, app = api
    bid = clean(c)
    mgr = app.state.batches
    batch, state = mgr.get(bid), {"reads": 0, "discard": None}

    class Racing(type(batch)):
        @property
        def project_id(self):
            value = self.__dict__["project_id"]
            if state["discard"] is None and threading.current_thread().name != "racer":
                state["reads"] += 1
                if state["reads"] == 1:                      # save's own check: let a discard run right now
                    t = threading.Thread(target=lambda: state.update(discard=_try(mgr.discard_many, [bid])),
                                         name="racer")
                    state["thread"] = t
                    t.start()
                    t.join(0.5)                      # with the fix it waits for the lock: let the save go on
            return value

        @project_id.setter
        def project_id(self, value):
            self.__dict__["project_id"] = value
    batch.__class__ = Racing
    pid = c.post("/api/projects", json={"name": "Cap"}).json()["project"]["id"]
    r = c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": {}})
    state["thread"].join(10)
    batch.__class__ = Racing.__mro__[1]
    versions = c.get(f"/api/projects/{pid}/versions").json()["versions"]
    if r.status_code == 200:                                 # the save won: pages copied, the discard refused
        latest = sorted((settings.data_dir / "projects" / pid / "versions").glob("*.json"))[-1]
        files = json.loads(latest.read_text(encoding="utf-8"))["chapter"]["files"]
        assert state["discard"] == "ConflictError", (state, len(files))
        assert files and (settings.jobs_dir / "batches" / bid).is_dir()
    else:                                                    # the discard won: nothing committed
        assert versions == [] and not (settings.jobs_dir / "batches" / bid).exists()


def _try(fn, *args):
    try:
        fn(*args)
        return "ok"
    except Exception as exc:
        return type(exc).__name__
