"""Toonix AutoPilot (toonix/api/autopilot.py): one action translates, cleans, places and letters a chapter."""
import time

from .test_scanner import run_batch, setup  # noqa: F401  (setup = shared fixture)


def _wait(c, bid):
    for _ in range(400):
        state = c.get(f"/api/batches/{bid}/autopilot").json()
        if state["status"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError("AutoPilot did not finish")


def test_autopilot_letters_the_whole_chapter_and_resumes_without_redoing(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)                       # nothing cleaned yet
    before = [c.get(f"/api/batches/{bid}/pages/{n}").content for n in (1, 2)]
    assert c.get(f"/api/batches/{bid}/autopilot").json()["status"] == "idle"
    assert c.post(f"/api/batches/{bid}/autopilot", json={}).status_code == 422          # no engine
    started = c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online", "target": "pt-BR"})
    assert started.status_code == 200
    state = _wait(c, bid)
    assert state["status"] == "done" and state["progress"] == {"pages": 2, "done": 2, "failed": 0, "warnings": 0}
    for n in ("1", "2"):
        assert state["pages"][n] == {"translate": "done", "clean": "done", "place": "done", "letter": "done"}
    regions = c.get(f"/api/batches/{bid}/pages/1/regions").json()["regions"]
    assert all(r["translate"] == "translated" and r["clean"] == "cleaned" for r in regions if r.get("text"))
    doc = c.get(f"/api/batches/{bid}/typeset").json()["doc"]
    boxes = doc["pages"]["1"]["boxes"]
    assert boxes and all(b["ocr"] and b["text"].startswith("PT[") for b in boxes) and doc["pages"]["1"]["applied"]
    after = [c.get(f"/api/batches/{bid}/pages/{n}").content for n in (1, 2)]
    assert after[0] != before[0] and after[1] != before[1]
    calls = len(reads)
    again = c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online", "target": "pt-BR"}).json()
    assert _wait(c, bid)["status"] == "done" and len(reads) == calls and again["progress"]["done"] == 2   # nothing redone
    assert c.get(f"/api/batches/{bid}/pages/1").content == after[0]


def test_one_bad_page_does_not_stop_the_chapter_and_provider_refusal_stops_it(setup, monkeypatch):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    real = c.app.state.regions.clean

    def clean(batch_id, page, ids=None):
        if page == 1:
            raise RuntimeError("disk on fire")
        return real(batch_id, page, ids)
    monkeypatch.setattr(c.app.state.regions, "clean", clean)
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online"})
    state = _wait(c, bid)
    assert state["status"] == "done" and state["progress"]["failed"] == 1 and state["progress"]["done"] == 1
    assert state["pages"]["1"]["clean"] == "failed" and state["pages"]["1"]["letter"] == "skipped"
    assert "disk on fire" in state["pages"]["1"]["error"]
    assert state["pages"]["2"]["letter"] == "done"

    bid2, _ = run_batch(c, scan_only=True)
    monkeypatch.setattr(c.app.state.regions, "translate",
                        lambda b, p, body: {"regions": [], "translated": 0, "failed": 2, "warning": "bad key",
                                            "error_code": "auth_failed"})
    c.post(f"/api/batches/{bid2}/autopilot", json={"engine": "api:auto"})
    state = _wait(c, bid2)
    assert state["status"] == "cancelled" and state["error"] == "bad key"
    assert state["pages"]["1"]["translate"] == "failed" and state["pages"]["2"]["translate"] == "pending"


def test_browser_save_cannot_overwrite_autopilot_boxes(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    url = f"/api/batches/{bid}/typeset"
    assert c.put(url, json={"pages": {}, "savedAt": 100, "baseSavedAt": 0}).status_code == 200
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online"})
    _wait(c, bid)
    stale = c.put(url, json={"pages": {}, "savedAt": 10 ** 13, "baseSavedAt": 100})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "conflict"
    assert c.get(url).json()["doc"]["pages"]["1"]["boxes"]                      # AutoPilot's boxes survive


def test_inspector_shows_only_pages_that_need_a_human(setup, monkeypatch):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    real = c.app.state.regions.translate

    def translate(batch_id, page, body):                      # page 2: the provider fails every line
        if page == 2:
            from toonix.core import translator as mt
            monkeypatch.setitem(mt.PROVIDERS, "google", lambda *a: (_ for _ in ()).throw(mt.TranslationError("down")))
            monkeypatch.setitem(mt.PROVIDERS, "mymemory", lambda *a: (_ for _ in ()).throw(mt.TranslationError("down")))
            c.app.state.translator._cache.clear()               # page 1 had the same lines: no cached answer
        return real(batch_id, page, body)
    monkeypatch.setattr(c.app.state.regions, "translate", translate)
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online"})
    state = _wait(c, bid)
    ins = state["inspection"]
    assert ins["counts"]["approved"] == 1 and ins["to_review"] == [2]
    page2 = ins["pages"][1]
    assert page2["level"] == "attention" and any("translation(s) failed" in i for i in page2["issues"])
    assert ins["pages"][0] == {"page": 1, "level": "approved", "issues": []}


def test_style_clone_reaches_the_placed_boxes(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online"})
    assert _wait(c, bid)["status"] == "done"
    regions = {r["text"]: r for r in c.get(f"/api/batches/{bid}/pages/1/regions").json()["regions"] if r.get("text")}
    boxes = {b["lineId"]: b for b in c.get(f"/api/batches/{bid}/typeset").json()["doc"]["pages"]["1"]["boxes"]}
    bam = boxes[regions["BAM"]["id"]]["style"]["color"]
    r, g, b = (int(bam[i:i + 2], 16) for i in (1, 3, 5))
    assert r > 150 and g < 90 and b < 90                       # red lettering in the original -> red translation
    hello = regions["HELLO THERE!"]["text_style"]
    assert hello["color"] < "#404040" and hello.get("size")    # dark text, measured size



def test_reading_the_state_never_breaks_a_write(setup):
    """Windows: os.replace fails ("Access denied") while another thread reads the file; the run then ended
    "interrupted" at random. Reads and writes of autopilot.json must not overlap."""
    import threading
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    pilot, stop, errors = c.app.state.autopilot, threading.Event(), []

    def poll():
        while not stop.is_set():
            pilot._load(bid)
    reader = threading.Thread(target=poll)
    reader.start()
    try:
        for i in range(1500):
            pilot._save(bid, {"status": "running", "pages": {}, "pad": "x" * 2000, "i": i})
    except OSError as exc:
        errors.append(exc)
    finally:
        stop.set()
        reader.join()
    assert not errors


def test_review_fixes_resume_keeps_warnings_and_hand_work(setup, monkeypatch):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    pilot, regions = c.app.state.autopilot, c.app.state.regions
    real_apply = regions.apply_typeset
    monkeypatch.setattr(regions, "apply_typeset", lambda b, p: {**real_apply(b, p), "pages": [
        {"page": p[0], "boxes": 1, "overflow": ["x"], "missing": []}]})
    pilot.start(bid, {"engine": "online"})
    while pilot.running(bid):
        time.sleep(0.02)
    assert all(p["level"] == "warning" for p in pilot.status(bid)["inspection"]["pages"])
    # hand work on page 1: a region translated by hand, a box whose text was typed on the box
    regs = {r["text"]: r for r in c.get(f"/api/batches/{bid}/pages/1/regions").json()["regions"] if r.get("text")}
    c.patch(f"/api/batches/{bid}/pages/1/regions/{regs['BAM']['id']}", json={"translation": "POW!"})
    doc = c.get(f"/api/batches/{bid}/typeset").json()["doc"]
    hello_box = next(b for b in doc["pages"]["1"]["boxes"] if b["lineId"] == regs["HELLO THERE!"]["id"])
    hello_box["text"] = "Oi, gente!"
    c.put(f"/api/batches/{bid}/typeset", json=doc)
    pilot.start(bid, {"engine": "online"})                      # resume: nothing left to do
    while pilot.running(bid):
        time.sleep(0.02)
    assert all(p["level"] == "warning" for p in pilot.status(bid)["inspection"]["pages"])   # warnings survive a resume
    pilot.start(bid, {"engine": "online", "restart": True})     # full redo
    while pilot.running(bid):
        time.sleep(0.02)
    after = {r["text"]: r for r in c.get(f"/api/batches/{bid}/pages/1/regions").json()["regions"] if r.get("text")}
    assert after["BAM"]["translation"] == "POW!" and after["BAM"]["translate"] == "edited"   # keep_edited
    boxes = c.get(f"/api/batches/{bid}/typeset").json()["doc"]["pages"]["1"]["boxes"]
    assert next(b for b in boxes if b["lineId"] == regs["HELLO THERE!"]["id"])["text"] == "Oi, gente!"


def test_locked_state_file_does_not_reset_the_run(setup, monkeypatch):
    from toonix.api import autopilot as ap
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    pilot = c.app.state.autopilot
    pilot.start(bid, {"engine": "online"})
    while pilot.running(bid):
        time.sleep(0.02)

    def locked(path, attempts=40):
        raise PermissionError(13, "Acesso negado")
    monkeypatch.setattr(ap, "read_text_retry", locked)
    try:
        pilot.status(bid)
        raise AssertionError("a locked state file must raise, not look like a chapter never processed")
    except PermissionError:
        pass


def test_unreadable_free_text_is_restored_not_left_smeared(setup):
    """Real chapter: a "free text" detection on a roof (no text) was inpainted and smeared the art. Free-text
    regions with nothing readable get their original pixels back; the Inspector still lists them."""
    import cv2
    import numpy as np
    from .test_scanner import SFX
    c, det, reads = setup
    c.app.state.regions.reader.read = lambda image, bbox, source=None: (("HELLO THERE!", 0.97) if bbox[1] < 400 else ("", 0.0))
    bid, _ = run_batch(c, scan_only=False)                      # the chapter pass cleans the SFX too
    dec = lambda b: cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)   # noqa: E731
    x0, y0, x1, y1 = SFX
    original = dec(c.get(f"/api/batches/{bid}/pages/1?original=true").content)[y0:y1, x0:x1]
    assert np.abs(dec(c.get(f"/api/batches/{bid}/pages/1").content)[y0:y1, x0:x1].astype(int) - original).max() > 40
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online"})
    state = _wait(c, bid)
    assert state["pages"]["1"]["clean"] == "warning"
    after = dec(c.get(f"/api/batches/{bid}/pages/1").content)[y0:y1, x0:x1]
    assert np.abs(after.astype(int) - original).max() <= 2          # art (here: the SFX) back as it was
    page1 = state["inspection"]["pages"][0]
    assert page1["level"] == "attention" and any("kept as in the original" in i for i in page1["issues"])
    sfx = next(r for r in c.get(f"/api/batches/{bid}/pages/1/regions").json()["regions"] if r["kind"] == "free")
    assert sfx["clean"] == "skipped" and sfx["restored"] is True


def test_inspector_flags_lines_the_engine_left_in_the_original_script(setup, monkeypatch):
    from toonix.core import translator as mt
    c, det, reads = setup
    echo = lambda text, s, t: (("Olá 你好!" if text.upper().startswith("HELLO") else f"PT[{text}]"), "en")
    monkeypatch.setitem(mt.PROVIDERS, "google", echo)
    monkeypatch.setitem(mt.PROVIDERS, "mymemory", echo)       # no engine translates it: the line must not pass as done
    bid, _ = run_batch(c, scan_only=True)
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online"})
    page1 = _wait(c, bid)["inspection"]["pages"][0]
    regs = c.get(f"/api/batches/{bid}/pages/1/regions").json()["regions"]
    # the echo is never saved as a translation: the line is a failure (retry-able) and the page needs attention
    assert page1["level"] == "attention" and "1 translation(s) failed" in page1["issues"], [(r.get("text"), r.get("translation"), r["translate"]) for r in regs]
    assert {r["text"]: r["translate"] for r in regs}["HELLO THERE!"] == "failed"


def test_review_mode_takes_checked_pages_off_the_list(setup, monkeypatch):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    real = c.app.state.regions.translate

    def translate(batch_id, page, body):                      # page 2 needs a human (same failure as above)
        if page == 2:
            from toonix.core import translator as mt
            monkeypatch.setitem(mt.PROVIDERS, "google", lambda *a: (_ for _ in ()).throw(mt.TranslationError("down")))
            monkeypatch.setitem(mt.PROVIDERS, "mymemory", lambda *a: (_ for _ in ()).throw(mt.TranslationError("down")))
            c.app.state.translator._cache.clear()
        return real(batch_id, page, body)
    monkeypatch.setattr(c.app.state.regions, "translate", translate)
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online"})
    assert _wait(c, bid)["inspection"]["to_review"] == [2]
    url = f"/api/batches/{bid}/autopilot/review"

    ins = c.post(url, json={"page": 2}).json()["inspection"]
    assert ins["to_review"] == [] and ins["counts"]["reviewed"] == 1
    assert ins["pages"][1]["reviewed"] is True and ins["pages"][1]["level"] == "attention"   # issues stay visible
    assert c.get(f"/api/batches/{bid}/autopilot").json()["inspection"]["to_review"] == []     # saved on the server

    ins = c.post(url, json={"page": 2, "reviewed": False}).json()["inspection"]
    assert ins["to_review"] == [2] and ins["counts"]["reviewed"] == 0 and "reviewed" not in ins["pages"][1]

    assert c.post(url, json={"page": "x"}).status_code == 422
    assert c.post(url, json={"page": 99}).status_code == 422
    assert c.post(url, json=[2]).status_code == 422

    c.post(url, json={"page": 2})
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online", "restart": True})
    assert "reviewed" not in _wait(c, bid)["pages"]["2"]                 # a new run needs a new look


def test_overlapping_boxes_count_only_real_collisions():
    from toonix.api.autopilot import overlapping
    box = lambda x, y, w=100, h=50, text="hi": {"x": x, "y": y, "w": w, "h": h, "text": text}
    assert overlapping([box(0, 0), box(50, 0)]) == 2                          # half of each box: collide
    assert overlapping([box(0, 0), box(95, 45)]) == 0                         # corners touching: fine
    assert overlapping([box(0, 0), box(100, 0), box(0, 50)]) == 0             # side by side: fine
    assert overlapping([box(0, 0), box(10, 10, text=" ")]) == 0               # an empty box draws nothing
    assert overlapping([box(0, 0), {"x": "0", "y": 0, "w": 9, "h": 9, "text": "x"}, None]) == 0   # bad entries skipped
    assert overlapping([box(0, 0, 300, 300), box(10, 10, 20, 20)]) == 2        # small box inside a big one


def test_inspector_warns_when_text_boxes_overlap(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    mine = [{"id": "a", "x": 5, "y": 5, "w": 60, "h": 30, "text": "one"}, {"id": "b", "x": 20, "y": 10, "w": 60, "h": 30, "text": "two"}]
    assert c.put(f"/api/batches/{bid}/typeset", json={"pages": {"1": {"boxes": mine}}, "savedAt": 1}).status_code == 200
    c.post(f"/api/batches/{bid}/autopilot", json={"engine": "online"})
    pages = {p["page"]: p for p in _wait(c, bid)["inspection"]["pages"]}
    assert any(i.endswith("text box(es) overlap another") for i in pages[1]["issues"]) and pages[1]["level"] != "approved"
    assert not any("overlap" in i for i in pages[2]["issues"])
