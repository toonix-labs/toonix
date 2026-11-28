import io
import time
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from tests.helpers import FakeDetector, make_page  # noqa: E402
from toonix.api.app import create_app  # noqa: E402
from toonix.api.tasks import collect  # noqa: E402
from toonix.config import Settings  # noqa: E402
from toonix.core.imageio import encode_png  # noqa: E402
from toonix.core.inpaint import OpenCVInpainter  # noqa: E402
from toonix.core.local_mt import Download  # noqa: E402
from toonix.core.pipeline import CleaningPipeline  # noqa: E402


def _batch(id_, status, t):
    return NS(id=id_, status=NS(value=status), progress=0.5, message="m", created_at=t, inputs=[1, 2], processed=1,
              project_id="p1" if id_ == "c" else None, options={"chapter_name": "Ch 1"} if id_ == "q" else {})


def test_states_are_translated_to_one_vocabulary():
    batches = NS(all=lambda: [_batch("q", "queued", 1), _batch("r", "running", 2), _batch("i", "interrupted", 3),
                              _batch("c", "cancelled", 4)])
    jobs = NS(list=lambda: [NS(id="j", status=NS(value="failed"), progress=1, message="x", created_at=5)])
    pilot = NS(active=lambda: ["r"], status=lambda bid: {"progress": {"done": 1, "pages": 4}, "started_at": 6})
    models = NS(downloads=lambda: {"argos": Download(state="verifying", done=5, total=10, started=7)})
    tasks = {t["id"]: t for t in collect(NS(cleaning_paused=False), batches, jobs, pilot, models)}
    assert {k: t["state"] for k, t in tasks.items()} == {
        "q": "waiting", "r": "running", "i": "recovery_needed", "c": "cancelled", "j": "failed",
        "autopilot-r": "running", "model-argos": "preparing"}
    assert tasks["autopilot-r"]["progress"] == 0.25 and tasks["model-argos"]["progress"] == 0.5
    assert tasks["c"]["project_id"] == "p1" and tasks["q"]["project_id"] is None   # Discard only outside projects
    assert tasks["q"]["name"] == "Ch 1" and tasks["r"]["name"] == ""              # chapter name shown in Tasks
    paused = {t["id"]: t["state"] for t in collect(NS(cleaning_paused=True), batches, jobs, pilot, None)}
    assert paused["r"] == "paused" and paused["q"] == "waiting"


def test_tasks_route_lists_a_real_chapter(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    pipe = CleaningPipeline(FakeDetector(), None, OpenCVInpainter())
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipe)) as client:
        assert client.get("/api/tasks").json() == {"tasks": []}
        files = [("files", (f"p{i}.png", io.BytesIO(encode_png(make_page())), "image/png")) for i in range(2)]
        batch_id = client.post("/api/batches", files=files,
                               data={"engine": "opencv", "chapter_name": "  My chapter  "}).json()["batch"]["id"]
        for _ in range(100):
            tasks = client.get("/api/tasks").json()["tasks"]
            if tasks and tasks[0]["state"] in {"done", "failed"}:
                break
            time.sleep(0.05)
    assert tasks[0]["id"] == batch_id and tasks[0]["kind"] == "chapter_clean"
    assert tasks[0]["state"] == "done" and tasks[0]["total"] == 2 and tasks[0]["project_id"] is None
    assert tasks[0]["name"] == "My chapter"                  # the name sent by the cleaner (trimmed) reaches Tasks


def test_chapter_name_over_200_characters_is_rejected(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    pipe = CleaningPipeline(FakeDetector(), None, OpenCVInpainter())
    files = [("files", ("p1.png", io.BytesIO(encode_png(make_page())), "image/png"))]
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipe)) as client:
        r = client.post("/api/batches", files=files, data={"engine": "opencv", "chapter_name": "x" * 201})
        assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_options"   # InvalidOptionsError
        assert client.get("/api/tasks").json() == {"tasks": []}                          # nothing was queued
