"""Projects (.wcu storage, autosave, versions, recovery) and the translation endpoint."""
import io
import json
import time
import zipfile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from tests.helpers import FakeDetector, make_page  # noqa: E402
from toonix.api.app import create_app  # noqa: E402
from toonix.config import Settings  # noqa: E402
from toonix.core import translator as mt  # noqa: E402
from toonix.core.imageio import encode_png  # noqa: E402
from toonix.core.inpaint import OpenCVInpainter  # noqa: E402
from toonix.core.pipeline import CleaningPipeline  # noqa: E402
from toonix.core.project_store import ProjectStore  # noqa: E402


def _app(data):
    settings = Settings(data_dir=data, log_dir=data.parent / "logs", max_upload_mb=2)
    return TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(FakeDetector(), None, OpenCVInpainter())))


@pytest.fixture
def data(tmp_path):
    return tmp_path / "data"


def _done_batch(c, pages=2):
    files = [("files", (f"{i + 1:02d}.png", encode_png(make_page()), "image/png")) for i in range(pages)]
    bid = c.post("/api/batches", files=files).json()["batch"]["id"]
    for _ in range(300):
        batch = c.get(f"/api/batches/{bid}").json()["batch"]
        if batch["status"] in {"done", "failed"}:
            break
        time.sleep(0.05)
    assert batch["status"] == "done", batch
    return bid


def test_project_save_reopen_after_restart_and_versions(data):
    client_state = {"local": {"toonix-text-{batch}": "{\"pages\": {}}"}, "view": {"page": 1}}
    with _app(data) as c:
        pid = c.post("/api/projects", json={"name": "Cap 1"}).json()["project"]["id"]
        bid = _done_batch(c)
        first = c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": client_state, "reason": "autosave"}).json()
        assert first["saved"] and first["version"] == 1
        again = c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": client_state}).json()
        assert again["saved"] is False and again["version"] == 1          # nothing changed: no new version
        listed = c.get("/api/projects").json()["projects"][0]
        assert listed["name"] == "Cap 1" and listed["pages"] == 2 and listed["thumb"]
        assert c.get(listed["thumb"]).headers["content-type"] == "image/jpeg"
        page_v1 = c.get(f"/api/batches/{bid}/pages/1").content
        # an edit + save makes version 2
        r = c.post(f"/api/batches/{bid}/pages/1/paint", json={"strokes": [{"size": 30, "points": [[50, 50], [120, 60]]}], "color": "#ff0000"})
        assert r.status_code == 200, r.text
        assert c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": client_state}).json()["version"] == 2
        page_v2 = c.get(f"/api/batches/{bid}/pages/1").content
        assert page_v1 != page_v2

    # "Restart": a new server with the same data folder. The chapter kept on disk is reused (M12b3d).
    with _app(data) as c:
        opened = c.post(f"/api/projects/{pid}/open").json()
        assert opened["version"] == 2 and opened["client"] == client_state
        new_bid = opened["batch"]["id"]
        assert new_bid == bid and opened["batch"]["project_id"] == pid
        assert c.get(f"/api/batches/{new_bid}/pages/1").content == page_v2
        assert c.get(f"/api/batches/{new_bid}/pages/1?original=true").status_code == 200
        assert c.get(f"/api/batches/{new_bid}/result").status_code == 200            # ZIP is rebuilt
        # backups: restore version 1 -> becomes version 3, nothing deleted
        versions = c.get(f"/api/projects/{pid}/versions").json()["versions"]
        assert [v["version"] for v in versions] == [2, 1]
        assert c.post(f"/api/projects/{pid}/versions/1/restore").json()["project"]["current_version"] == 3
        reopened = c.post(f"/api/projects/{pid}/open").json()
        assert c.get(f"/api/batches/{reopened['batch']['id']}/pages/1").content == page_v1

    with _app(data) as c:                       # and after another restart the restored version is what opens
        reopened = c.post(f"/api/projects/{pid}/open").json()
        assert reopened["version"] == 3 and reopened["batch"]["id"] != bid
        assert c.get(f"/api/batches/{reopened['batch']['id']}/pages/1").content == page_v1
        assert [b["id"] for b in c.get("/api/batches/kept").json()["batches"]] == [bid]   # old copy: kept, discardable


def test_damaged_last_version_falls_back_to_previous(data):
    with _app(data) as c:
        pid = c.post("/api/projects", json={"name": "x"}).json()["project"]["id"]
        bid = _done_batch(c, pages=1)
        c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": {"a": 1}})
        c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": {"a": 2}})
    folder = data / "projects" / pid
    (folder / "versions" / "000002.json").write_text("{ half written", encoding="utf-8")   # crash mid-save
    (folder / "blobs" / ".x.tmp").write_bytes(b"partial")
    store = ProjectStore(data / "projects")
    assert not (folder / "blobs" / ".x.tmp").exists()                    # temp leftovers cleaned
    number, manifest = store.load_version(pid)
    assert number == 1 and manifest["client"] == {"a": 1}


def test_concurrent_save_is_refused(tmp_path):
    from toonix.core.project_store import ProjectBusyError
    store = ProjectStore(tmp_path / "projects")
    pid = store.create("x")["id"]
    lock = store._lock(pid)
    lock.acquire()                        # a save is running
    try:
        with pytest.raises(ProjectBusyError):
            store.save(pid, chapter_dir=None, chapter=None, client={"a": 1})
    finally:
        lock.release()
    assert store.save(pid, chapter_dir=None, chapter=None, client={"a": 1})["saved"] is True


def test_rename_duplicate_export_import_delete(data):
    with _app(data) as c:
        pid = c.post("/api/projects", json={"name": "Original"}).json()["project"]["id"]
        bid = _done_batch(c)
        c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": {"k": "v"}})
        assert c.post(f"/api/projects/{pid}/rename", json={"name": "  Renomeado  "}).json()["project"]["name"] == "Renomeado"
        assert c.post(f"/api/projects/{pid}/rename", json={"name": " "}).status_code == 400
        dup = c.post(f"/api/projects/{pid}/duplicate", json={}).json()["project"]
        assert dup["name"] == "Renomeado (copy)" and dup["pages"] == 2
        wcu = c.get(f"/api/projects/{pid}/export")
        assert wcu.status_code == 200 and "Renomeado.wcu" in wcu.headers["content-disposition"]
        head = json.loads(zipfile.ZipFile(io.BytesIO(wcu.content)).read("project.wcu.json"))
        assert head["format"] == "toonix-wcu" and head["manifest"]["client"] == {"k": "v"}
        imported = c.post("/api/projects/import", content=wcu.content).json()["project"]
        opened = c.post(f"/api/projects/{imported['id']}/open").json()
        assert c.get(f"/api/batches/{opened['batch']['id']}/pages/2").content == c.get(f"/api/batches/{bid}/pages/2").content
        # a tampered .wcu is rejected and leaves nothing behind
        bad = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(wcu.content)) as src, zipfile.ZipFile(bad, "w") as dst:
            for item in src.infolist():
                data_ = src.read(item)
                dst.writestr(item, data_ + b"x" if item.filename.startswith("blobs/") else data_)
        count = len(c.get("/api/projects").json()["projects"])
        assert c.post("/api/projects/import", content=bad.getvalue()).status_code == 400
        assert len(c.get("/api/projects").json()["projects"]) == count
        assert c.post("/api/projects/import", content=b"not a zip").status_code == 400
        assert c.delete(f"/api/projects/{dup['id']}").status_code == 200
        assert c.get(f"/api/projects/{dup['id']}").status_code == 404


def test_session_recovery_flag(data):
    with _app(data) as c:
        pid = c.post("/api/projects", json={"name": "s"}).json()["project"]["id"]
        assert c.get("/api/projects/session").json()["recover"] is False
        c.post("/api/projects/session", json={"project_id": pid})
    with _app(data) as c:                       # restarted without a clean close (crash / power loss)
        s = c.get("/api/projects/session").json()
        assert s["recover"] is True and s["project"]["id"] == pid
        c.post("/api/projects/session/close")
        assert c.get("/api/projects/session").json()["recover"] is False


def test_translate_endpoint_and_failure(data, monkeypatch):
    calls = []

    def provider(text, source, target):
        calls.append(text)
        return f"[{target}] {text}", "en"
    monkeypatch.setitem(mt.PROVIDERS, "google", provider)
    with _app(data) as c:
        r = c.post("/api/translate", json={"texts": ["WHERE ARE YOU GOING?", ""], "source": "auto", "target": "pt-BR"}).json()
        assert r["translations"] == ["[PT-BR] WHERE ARE YOU GOING?", ""] and r["detected"] == "en"
        assert calls == ["Where are you going?"]                      # ALL CAPS sent in sentence case
        assert c.post("/api/translate", json={"texts": ["x"], "target": "xx"}).status_code == 422

        def down(*args):
            raise mt.TranslationError("No connection")
        monkeypatch.setitem(mt.PROVIDERS, "google", down)
        monkeypatch.setitem(mt.PROVIDERS, "mymemory", down)
        r = c.post("/api/translate", json={"texts": ["new text"], "target": "pt-BR"})
        assert r.status_code == 503 and "connection" in r.json()["error"]["message"].lower()


def test_atomic_write_survives_a_reader_on_windows(tmp_path):
    """os.replace fails ("Access denied") on Windows while another thread reads the file: writes and the
    retrying read must both succeed (scan docs, autopilot.json, typeset.json, projects)."""
    import json as _json
    import threading as _threading
    from toonix.core.project_store import atomic_write_json, read_text_retry
    path = tmp_path / "doc.json"
    atomic_write_json(path, {"i": 0})
    stop, errors = _threading.Event(), []

    def reader():
        while not stop.is_set():
            try:
                _json.loads(read_text_retry(path))
            except (OSError, ValueError) as exc:
                errors.append(exc)
    thread = _threading.Thread(target=reader)
    thread.start()
    try:
        for i in range(1500):
            atomic_write_json(path, {"i": i, "pad": "x" * 2000})
    finally:
        stop.set()
        thread.join()
    assert not errors and _json.loads(path.read_text())["i"] == 1499


def test_series_travels_in_the_wcu_file(tmp_path):
    from toonix.core.project_store import ProjectStore
    store = ProjectStore(tmp_path / "projects")
    p = store.create("ch1")
    store.set_series(p["id"], "Solo Hunter")
    out = store.export_wcu(p["id"], tmp_path / "ch1.wcu")
    again = store.import_wcu(out.read_bytes())
    assert again["series"] == "Solo Hunter" and store.series_siblings(again["id"]) == [p["id"]]
    plain = store.import_wcu(store.export_wcu(store.create("solo")["id"], tmp_path / "solo.wcu").read_bytes())
    assert "series" not in plain and store.series_siblings(plain["id"]) == []
