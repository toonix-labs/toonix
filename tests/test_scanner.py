"""Shared region scanner: one detection feeds cleaning and translation."""
import io
import time
import zipfile

import cv2
import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from toonix.api.app import create_app  # noqa: E402
from toonix.config import Settings  # noqa: E402
from toonix.core import translator as mt  # noqa: E402
from toonix.core.detector import BUBBLE_TEXT, FREE_TEXT, TextBox  # noqa: E402
from toonix.core.imageio import encode_png  # noqa: E402
from toonix.core.inpaint import OpenCVInpainter  # noqa: E402
from toonix.core.pipeline import CleaningPipeline  # noqa: E402
from toonix.core.scanner import build_region, classify_shape, merge_rescan, regions_from_boxes  # noqa: E402

BALLOON = (60, 120, 340, 300)          # detector balloon box
LETTERS = (110, 185, 290, 240)         # lettering inside it
SFX = (60, 420, 330, 500)


def balloon_page():
    rng = np.random.default_rng(3)
    img = rng.integers(70, 190, (600, 400, 3)).astype(np.uint8)            # textured art
    cv2.ellipse(img, (200, 210), (135, 85), 0, 0, 360, (255, 255, 255), -1)
    cv2.ellipse(img, (200, 210), (135, 85), 0, 0, 360, (0, 0, 0), 3)
    cv2.putText(img, "HELLO", (115, 228), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(img, "BAM", (70, 490), cv2.FONT_HERSHEY_DUPLEX, 2.6, (20, 20, 220), 7)
    return img


def box(rect, label, bubble=None):
    x0, y0, x1, y1 = rect
    return TextBox(np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.int32), label, 0.9, bubble)


class CountingDetector:
    name = "counting"

    def __init__(self):
        self.calls = 0

    def detect(self, image):
        """The same balloon + SFX on every 600 px page of the (possibly joined) image."""
        self.calls += 1
        out = []
        for top in range(0, image.shape[0] - 599, 600):
            shift = lambda r: (r[0], r[1] + top, r[2], r[3] + top)  # noqa: E731
            out += [box(shift(LETTERS), BUBBLE_TEXT, shift(BALLOON)), box(shift(SFX), FREE_TEXT)]
        return out


@pytest.fixture
def setup(tmp_path, monkeypatch):
    det = CountingDetector()
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    client = TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(det, None, OpenCVInpainter())))
    reads = []

    def fake_read(image, bbox, source=None):
        reads.append(tuple(bbox))
        return ("HELLO THERE!" if bbox[1] < 400 else "BAM"), 0.97
    client.app.state.regions.reader.read = fake_read
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: (f"PT[{text}]", "en"))
    monkeypatch.setitem(mt.PROVIDERS, "mymemory", lambda text, s, t: (f"PT[{text}]", "en"))
    with client:
        yield client, det, reads


def run_batch(c, scan_only):
    files = [("files", (f"{i}.png", encode_png(balloon_page()), "image/png")) for i in (1, 2)]
    bid = c.post("/api/batches", files=files, data={"scan_only": str(scan_only).lower()}).json()["batch"]["id"]
    for _ in range(300):
        batch = c.get(f"/api/batches/{bid}").json()["batch"]
        if batch["status"] in {"done", "failed"}:
            return bid, batch
        time.sleep(0.05)
    raise AssertionError("batch did not finish")


def test_shapes_and_kinds():
    img = balloon_page()
    regions = regions_from_boxes([box(LETTERS, BUBBLE_TEXT, BALLOON), box(SFX, FREE_TEXT)], img)
    speech, sfx = regions
    assert speech["kind"] == "speech" and sfx["kind"] == "free"
    assert speech["id"] != sfx["id"] and speech["id"].startswith("r")
    x0, y0, x1, y1 = speech["box"]
    assert 60 <= x0 <= 75 and 120 <= y0 <= 135 and 325 <= x1 <= 340 and 285 <= y1 <= 300     # follows the ellipse
    a = speech["area"]
    assert a["x"] <= LETTERS[0] + 5 and a["x"] + a["w"] >= LETTERS[2] - 5                     # room for the text
    rect = np.zeros((200, 300), np.uint8); cv2.rectangle(rect, (20, 20), (280, 180), 255, -1)
    assert classify_shape(rect) == "narration"


def test_scan_only_then_translate_and_clean_with_one_detection(setup):
    c, det, reads = setup
    bid, batch = run_batch(c, scan_only=True)
    assert batch["status"] == "done"
    detections_after_batch = det.calls
    original = c.get(f"/api/batches/{bid}/pages/1?original=true").content
    page = c.get(f"/api/batches/{bid}/pages/1").content
    decode = lambda b: cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)  # noqa: E731
    assert np.array_equal(decode(original), decode(page))                    # scan only: nothing cleaned

    doc = c.get(f"/api/batches/{bid}/pages/1/regions").json()
    assert [r["kind"] for r in doc["regions"]] == ["speech", "free"]
    assert all(r["clean"] == "pending" and r["translate"] == "none" for r in doc["regions"])
    # translation side: old endpoints + region translation reuse the same scan
    areas = c.get(f"/api/batches/{bid}/pages/1/text-areas").json()["areas"]
    assert [a["id"] for a in areas] == [r["id"] for r in doc["regions"]]
    r = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "online", "target": "pt-BR"}).json()
    assert [x["translation"] for x in r["regions"]] == ["PT[HELLO THERE!]", "PT[BAM]"]
    assert all(x["translate"] == "translated" for x in r["regions"]) and r["translated"] == 2
    assert len(reads) == 2                                                    # OCR once per region
    lines = c.get(f"/api/batches/{bid}/pages/1/ocr").json()["lines"]
    assert [l["text"] for l in lines] == ["HELLO THERE!", "BAM"] and len(reads) == 2    # cached, no re-read
    # cleaning side: only the speech balloon
    speech_id = doc["regions"][0]["id"]
    r = c.post(f"/api/batches/{bid}/pages/1/regions/clean", json={"ids": [speech_id]}).json()
    assert r["cleaned"] == 1 and [x["clean"] for x in r["regions"]] == ["cleaned", "pending"]
    cleaned = decode(c.get(f"/api/batches/{bid}/pages/1").content)
    before = decode(original)
    x0, y0, x1, y1 = LETTERS
    assert (cleaned[y0:y1, x0:x1] < 60).sum() < (before[y0:y1, x0:x1] < 60).sum() * 0.1   # letters removed
    assert np.array_equal(cleaned[420:500, 60:330], before[420:500, 60:330])             # SFX untouched
    r = c.post(f"/api/batches/{bid}/pages/1/regions/clean", json={}).json()               # the rest (pending)
    assert r["cleaned"] == 1 and all(x["clean"] == "cleaned" for x in r["regions"])
    assert c.post(f"/api/batches/{bid}/pages/1/undo").status_code == 200                 # regular undo works
    assert det.calls == detections_after_batch                                            # never detected again


def test_normal_cleaning_stores_regions_as_cleaned(setup):
    c, det, _ = setup
    bid, _ = run_batch(c, scan_only=False)
    calls = det.calls
    doc = c.get(f"/api/batches/{bid}/pages/2/regions").json()
    assert [r["clean"] for r in doc["regions"]] == ["cleaned", "cleaned"]
    assert c.get(f"/api/batches/{bid}/regions/summary").json()["pages"][1]["regions"] == 2
    assert det.calls == calls


def test_region_editor_and_rescan_keeps_user_work(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    base = f"/api/batches/{bid}/pages/1"
    doc = c.get(base + "/regions").json()
    rid = doc["regions"][0]["id"]
    # manual region, kind, text and translation edits
    added = c.post(base + "/regions", json={"box": [150, 520, 260, 560], "kind": "narration"}).json()["region"]
    assert added["source"] == "manual" and added["kind"] == "narration"
    assert c.post(base + "/regions", json={"box": [1, 1, 3, 3]}).status_code == 422
    r = c.patch(base + f"/regions/{rid}", json={"text": "Hi!", "translation": "Oi!", "kind": "thought"}).json()["region"]
    assert (r["text"], r["translation"], r["translate"], r["kind"]) == ("Hi!", "Oi!", "edited", "thought")
    moved = c.patch(base + f"/regions/{rid}", json={"box": [115, 190, 285, 238]}).json()["region"]
    assert moved["text_box"] == [115, 190, 285, 238] and moved["stale"] is True and moved["kind"] == "thought"
    c.post(base + "/regions/ocr", json={"ids": [rid]})                     # stale -> read again
    assert reads[-1] == (115, 190, 285, 238)
    assert c.patch(base + "/regions/nope", json={"text": "x"}).status_code == 404
    assert c.patch(base + f"/regions/{rid}", json={"kind": "blob"}).status_code == 422
    # rescan: detector runs again, manual region and texts survive
    calls = det.calls
    after = c.post(base + "/scan").json()["regions"]
    assert det.calls == calls + 1
    ids = [x["id"] for x in after]
    assert rid in ids and added["id"] in ids and len(after) == 3
    assert next(x for x in after if x["id"] == rid)["translation"] == "Oi!"
    assert c.delete(base + f"/regions/{added['id']}").status_code == 200
    assert len(c.get(base + "/regions").json()["regions"]) == 2
    # batch scan of the whole chapter (already scanned -> nothing detected again)
    calls = det.calls
    res = c.post(f"/api/batches/{bid}/scan", json={}).json()["pages"]
    assert [p["scanned"] for p in res] == [False, False] and det.calls == calls


def test_regions_saved_with_projects(setup):
    c, det, _ = setup
    bid, _ = run_batch(c, scan_only=True)
    c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "online"})
    pid = c.post("/api/projects", json={"name": "scan"}).json()["project"]["id"]
    assert c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": {}}).json()["saved"]
    wcu = c.get(f"/api/projects/{pid}/export").content
    names = zipfile.ZipFile(io.BytesIO(wcu)).read("project.wcu.json").decode()
    assert "scan/001.json" in names
    calls = det.calls
    c.post(f"/api/projects/{pid}/rename", json={"name": "scan2"})
    opened = c.post(f"/api/projects/{pid}/open").json()
    # reopening an open project keeps the live chapter; force a new one by importing the .wcu
    imported = c.post("/api/projects/import", content=wcu).json()["project"]
    new = c.post(f"/api/projects/{imported['id']}/open").json()["batch"]["id"]
    assert new != bid and opened["batch"]["id"] == bid
    regions = c.get(f"/api/batches/{new}/pages/1/regions").json()["regions"]
    assert [r["translation"] for r in regions] == ["PT[HELLO THERE!]", "PT[BAM]"]
    assert det.calls == calls


def test_merge_rescan_matches_by_overlap():
    img = balloon_page()
    old = regions_from_boxes([box(LETTERS, BUBBLE_TEXT, BALLOON)], img)
    old[0]["translation"] = "kept"
    manual = build_region(img, [(10, 10, 40, 40)], source="manual", kind="free")
    new = regions_from_boxes([box(LETTERS, BUBBLE_TEXT, BALLOON), box(SFX, FREE_TEXT)], img)
    merged = merge_rescan(old + [manual], new)
    assert len(merged) == 3 and merged[0]["id"] == manual["id"] or any(m["id"] == manual["id"] for m in merged)
    assert next(m for m in merged if m["id"] == old[0]["id"])["translation"] == "kept"


def test_report_flags_skip_and_delete_page(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    base = f"/api/batches/{bid}"
    c.post(base + "/pages/1/regions/translate", json={"engine": "online"})
    c.app.state.regions.reader.read = lambda image, bbox, source=None: ("", 0.0)       # page 2: OCR finds nothing
    c.post(base + "/pages/2/regions/ocr", json={})
    rep = c.get(base + "/regions/summary").json()
    assert rep["total"] == 2 and rep["pages"][0]["kinds"] == {"speech": 1, "free": 1}
    assert rep["pages"][0]["translated"] == 2 and rep["pages"][0]["flags"] == []
    assert "2 region(s) with no text read" in rep["pages"][1]["flags"] and rep["flagged"] == [2]
    assert c.post(base + "/pages/2/skip", json={"skipped": True}).json()["skipped"] is True
    assert c.get(base + "/regions/summary").json()["pages"][1]["skipped"] is True
    # permanent delete: files gone, page 2 becomes page 1 with its regions
    r1 = c.get(base + "/pages/2/regions").json()["regions"]
    assert c.delete(base + "/pages/1").status_code == 200
    batch = c.get(base).json()["batch"]
    assert batch["total"] == 1 and len(batch["outputs"]) == 1
    assert [r["id"] for r in c.get(base + "/pages/1/regions").json()["regions"]] == [r["id"] for r in r1]
    assert c.get(base + "/pages/1?original=true").status_code == 200
    assert c.get(base + "/pages/2").status_code == 404
    assert c.delete(base + "/pages/1").status_code == 400                   # last page stays


def _xlsx(rows):
    import io, zipfile
    cells = "".join("<row>" + "".join(f'<c r="{chr(65 + j)}{i + 1}" t="inlineStr"><is><t>{v}</t></is></c>' for j, v in enumerate(r)) + "</row>"
                    for i, r in enumerate(rows))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   f"<sheetData>{cells}</sheetData></worksheet>")
    return buf.getvalue()


def test_project_glossary_wins_over_global_and_xlsx_import(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    base = f"/api/batches/{bid}"
    c.put("/api/translate/glossary", json={"entries": [{"source": "there", "target": "la"}, {"source": "BAM", "target": "BUM"}]})
    r = c.post(base + "/glossary/import?merge=true&filename=g.xlsx",
               content=_xlsx([["Termo", "Tradução", "Obs"], ["there", "ali", "projeto"]])).json()
    assert r["added"] == 1 and r["entries"] == [{"source": "there", "target": "ali", "note": "projeto"}]
    assert c.get(base + "/glossary").json()["entries"][0]["target"] == "ali"
    out = c.post(base + "/pages/1/regions/translate", json={"engine": "online"}).json()["regions"]
    assert [x["translation"] for x in out] == ["PT[HELLO ALI!]", "PT[BUM]"]      # project term + global term
    # global glossary untouched; csv with ; (Excel pt-BR) + dedupe on merge
    assert c.get("/api/translate/glossary").json()["entries"][0]["target"] == "la"
    r = c.post(base + "/glossary/import?filename=g.csv", content="there;outro\nHunter;Caçador".encode()).json()
    assert (r["added"], r["skipped"]) == (1, 1)
    assert "Hunter" in c.get(base + "/glossary/export?format=csv").text
    # report tells whether a page has processed results (shown before deleting)
    assert c.get(base + "/regions/summary").json()["pages"][0]["has_result"] is True


def test_empty_ocr_is_not_repeated_and_page_leaves_queue(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    base = f"/api/batches/{bid}"
    calls = []
    c.app.state.regions.reader.read = lambda image, bbox, source=None: (calls.append(bbox) or ("", 0.0))
    c.post(base + "/pages/1/regions/ocr", json={})
    first = len(calls)
    assert first == 2
    c.post(base + "/pages/1/regions/translate", json={"engine": "online"})      # translate runs OCR again internally
    assert len(calls) == first                                                  # ...but not on regions already read
    p = c.get(base + "/regions/summary").json()["pages"][0]
    assert (p["to_read"], p["read"], p["translated"]) == (0, 0, 0)             # nothing left to do on this page
    c.post(base + "/pages/1/regions/ocr", json={"force": True})
    assert len(calls) == first + 2                                              # explicit re-read still works


def test_nested_unread_duplicates_are_dropped():
    from toonix.core.scanner import drop_nested_unread
    big = {"id": "a", "text_box": [100, 100, 300, 250], "text": "WHY", "ocr_confidence": 0.9, "translate": "translated", "clean": "pending", "source": "auto"}
    dup = {"id": "b", "text_box": [105, 110, 290, 150], "text": "", "ocr_confidence": None, "translate": "none", "clean": "pending", "source": "auto"}
    manual = {**dup, "id": "c", "source": "manual"}
    read = {**dup, "id": "d", "ocr_confidence": 0.0}
    other = {**dup, "id": "e", "text_box": [400, 400, 500, 450]}
    assert [r["id"] for r in drop_nested_unread([big, dup, manual, read, other])] == ["a", "c", "e"]   # same balloon -> copy
    # real page 55: two extra regions for the same balloon, already read and translated
    def reg(i, box, tb, text, tr="translated", kind="speech"):
        return {"id": i, "kind": kind, "source": "auto", "box": box, "text_box": tb, "text": text, "ocr_confidence": 0.9, "translate": tr}
    page = [reg("r8484b", [86, 3939, 392, 4191], [129, 3991, 352, 4134], "...ZHAO SIYU, I WILL NOT DODGE"),
            reg("r6c673", [87, 4080, 393, 4191], [135, 4080, 347, 4134], "YOUR SWORD, NO MATTER WHAT."),
            reg("r363c7", [88, 3939, 392, 4039], [143, 3998, 341, 4040], "...ZHAO SIYU, TWULWOT ROROF"),
            reg("r72d9d", [595, 667, 849, 1023], [648, 801, 825, 948], "WHY WOULD I BE AFRAID"),
            reg("r4527d", [597, 668, 849, 849], [646, 808, 829, 850], "WHY Y WOULD"),
            reg("rb02d0", [150, 7277, 458, 7350], [161, 7288, 447, 7339], "MANHWAFREAK.COM", kind="free"),
            reg("r1cac4", [436, 7285, 829, 7532], [484, 7388, 784, 7533], "HAS ALL BEEN FOR YOU")]
    assert [r["id"] for r in drop_nested_unread(page)] == ["r8484b", "r72d9d", "rb02d0", "r1cac4"]
    edited = [page[0], {**page[1], "translate": "edited"}]
    assert len(drop_nested_unread(edited)) == 2                                  # your edits are kept


def test_offline_engine_falls_back_to_online_for_non_english(setup, monkeypatch):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    c.app.state.regions.reader.read = lambda image, bbox, source=None: ("你好世界", 0.9)
    tr = c.app.state.regions.translator_ref()
    from toonix.core.translator import NotEnglishError
    monkeypatch.setattr(tr, "_translate_local", lambda *a, **k: (_ for _ in ()).throw(NotEnglishError("not English")))
    # a real translation (an answer still in Chinese is no longer accepted as one)
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: ("Olá mundo", "zh-CN"))
    r = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "argos"})
    assert r.status_code == 200, r.text
    regs = r.json()["regions"]
    assert all(x["translate"] == "translated" and x["translation"] == "Olá mundo" for x in regs)
    assert r.json().get("fallback") == "argos"


def test_source_language_picks_the_ocr_and_rereads_only_when_it_changes(setup):
    from toonix.core.ocr import reader_for
    assert [reader_for(x) for x in ("auto", "en", "es", None)] == ["standard"] * 4
    assert reader_for("ko") == "ocr-korean" and {reader_for(x) for x in ("ja", "zh-CN", "zh-TW")} == {"ocr-cjk"}
    c, _, _ = setup
    sources = []
    c.app.state.regions.reader.read = lambda image, bbox, source=None: (sources.append(source) or (f"T-{source}", 0.9))
    bid, _ = run_batch(c, True)
    base = f"/api/batches/{bid}/pages/1/regions"
    n = len(c.get(base).json()["regions"])
    c.post(base + "/translate", json={"engine": "online", "source": "auto", "target": "pt-BR"})
    assert sources == ["auto"] * n
    c.post(base + "/translate", json={"engine": "online", "source": "en", "target": "pt-BR"})     # same reader: no re-read
    assert len(sources) == n
    first = c.get(base).json()["regions"][0]["id"]
    c.patch(f"{base}/{first}", json={"text": "typed by hand"})
    regs = c.post(base + "/translate", json={"engine": "online", "source": "ko", "target": "pt-BR"}).json()["regions"]
    assert sources[n:] == ["ko"] * (n - 1)                       # Korean: read again with its OCR, except the typed one
    assert {r["id"]: r["text"] for r in regs}[first] == "typed by hand"
    assert {r["ocr_engine"] for r in regs if r["id"] != first} == {"ocr-korean"}
    c.post(base + "/ocr", json={"source": "ko"})
    assert len(sources) == 2 * n - 1                             # already read in Korean: nothing new


def test_asian_ocr_model_missing_is_reported_with_its_size(setup):
    from toonix.core.ocr import TextReader
    c, _, _ = setup
    c.app.state.regions.reader.read = TextReader.read.__get__(c.app.state.regions.reader)   # the real reader
    bid, _ = run_batch(c, True)
    r = c.post(f"/api/batches/{bid}/pages/1/regions/ocr", json={"source": "ja"})
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "model_not_installed" and err["details"]["model"]["id"] == "ocr-cjk"
    assert err["details"]["model"]["kind"] == "ocr" and err["details"]["model"]["download_bytes"] == 76629984
    engines = c.get("/api/translate/engines").json()
    assert {m["id"] for m in engines["ocr_models"]} == {"ocr-korean", "ocr-cjk"}
    assert not any(e.get("model", {}).get("engine") == "ocr" for e in engines["engines"])   # not a translation engine


def test_advanced_ocr_first_use_does_not_deadlock(tmp_path, monkeypatch):
    """Regression: _get_advanced() held the reader lock and _get() took it again (plain Lock -> hang)."""
    import sys
    import threading
    import types
    from toonix.core.ocr import TextReader

    class FakeRapid:
        def __init__(self, params=None):
            self.params = params

    fake = types.ModuleType("rapidocr")
    fake.RapidOCR = FakeRapid
    typings = types.ModuleType("rapidocr.utils.typings")
    typings.LangRec = types.SimpleNamespace(KOREAN="korean", CH="ch")
    typings.ModelType = types.SimpleNamespace(MOBILE="mobile", MEDIUM="medium")
    typings.OCRVersion = types.SimpleNamespace(PPOCRV5="v5", PPOCRV6="v6")
    for name, mod in {"rapidocr": fake, "rapidocr.utils": types.ModuleType("rapidocr.utils"),
                      "rapidocr.utils.typings": typings}.items():
        monkeypatch.setitem(sys.modules, name, mod)
    store = types.SimpleNamespace(installed=lambda model_id: True, folder=lambda model_id: tmp_path)
    reader = TextReader(store)                       # standard engine NOT loaded yet
    out = {}
    worker = threading.Thread(target=lambda: out.setdefault("engine", reader._get_advanced("ocr-cjk")), daemon=True)
    worker.start()
    worker.join(5)
    assert not worker.is_alive(), "advanced OCR deadlocked on first use"
    assert isinstance(out["engine"], FakeRapid) and reader._engine is not None


def _r(rid, box, **extra):
    return {"id": rid, "source": "auto", "kind": "speech", "detected_kind": "speech", "box": list(box),
            "text_box": list(box), "text": "", "translation": "", **extra}


def test_merge_rescan_low_iou_but_centre_inside_matches():
    old = [_r("o", (100, 100, 200, 140), text="HI", translation="OI")]
    merged = merge_rescan(old, [_r("n", (170, 100, 330, 140))])     # IoU 0.14, old centre (150) inside? no: use text_box
    assert [r["id"] for r in merged] == ["o"] or any(r.get("rescan_orphan") for r in merged)
    old = [_r("o", (100, 100, 200, 140), text="HI", translation="OI")]
    merged = merge_rescan(old, [_r("n", (140, 90, 400, 150))])      # IoU 0.23, centre 150 inside new box
    assert len(merged) == 1 and merged[0]["id"] == "o" and merged[0]["translation"] == "OI"
    assert not merged[0].get("stale")


def test_merge_rescan_translated_without_pair_is_kept_stale():
    old = [_r("o", (100, 100, 200, 140), text="HI", translation="OI")]
    merged = merge_rescan(old, [_r("n", (500, 500, 600, 540))])
    stale = [r for r in merged if r["id"] == "o"]
    assert stale and stale[0]["rescan_orphan"] and not stale[0].get("stale") and stale[0]["box"] == [100, 100, 200, 140] and len(merged) == 2


def test_merge_rescan_empty_without_pair_disappears():
    merged = merge_rescan([_r("o", (100, 100, 200, 140))], [_r("n", (500, 500, 600, 540))])
    assert [r["id"] for r in merged] == ["n"]


class BlackDetector:
    """Every pure-black blob is one free text box."""
    name = "black"

    def detect(self, image):
        count, _, stats, _ = cv2.connectedComponentsWithStats((image.max(axis=2) < 10).astype(np.uint8))
        return [box((x, y, x + w, y + h), FREE_TEXT) for x, y, w, h, _ in stats[1:count]]


def test_seam_region_owner_ocr_translate_delete_and_pieces(tmp_path, monkeypatch):
    p1 = np.full((600, 400, 3), 200, np.uint8); p1[570:600, 50:150] = 0
    p2 = np.full((600, 400, 3), 200, np.uint8); p2[0:20, 50:150] = 0
    client = TestClient(base_url="http://127.0.0.1", app=create_app(Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs"),
                                   CleaningPipeline(BlackDetector(), None, OpenCVInpainter())))
    seen, sent = [], []
    client.app.state.regions.reader.read = lambda image, bbox, source=None: (seen.append((image.shape[0], tuple(bbox))) or "SEAM", 0.9)
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: (sent.append(text) or f"PT[{text}]", "en"))
    with client:
        files = [("files", (f"{i}.png", encode_png(p), "image/png")) for i, p in ((1, p1), (2, p2))]
        bid = client.post("/api/batches", files=files).json()["batch"]["id"]
        for _ in range(300):
            if client.get(f"/api/batches/{bid}").json()["batch"]["status"] == "done":
                break
            time.sleep(0.05)
        r1 = client.get(f"/api/batches/{bid}/pages/1/regions").json()["regions"]
        r2 = client.get(f"/api/batches/{bid}/pages/2/regions").json()["regions"]
        assert len(r1) == 1 and r1[0]["text_box"][3] == 620 and "part_of" not in r1[0]       # whole owner, past the edge
        assert r2[0]["part_of"] == r1[0]["id"] and r2[0]["owner_page"] == 1 and r2[0]["text_box"][3] == 20
        client.post(f"/api/batches/{bid}/pages/1/regions/ocr", json={})
        assert seen == [(50, (50, 0, 150, 50))]                                              # strip = 30 rows + 20 rows
        client.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "online"})
        client.post(f"/api/batches/{bid}/pages/2/regions/translate", json={"engine": "online"})
        assert [s.upper() for s in sent] == ["SEAM"]                                                              # the piece never reaches the provider
        assert client.get(f"/api/batches/{bid}/regions/summary").json()["pages"][1]["regions"] == 0
        client.delete(f"/api/batches/{bid}/pages/1/regions/{r1[0]['id']}")
        assert client.get(f"/api/batches/{bid}/pages/2/regions").json()["regions"] == []


def test_old_scan_without_part_of_loads_unchanged():
    from toonix.core.scanner import migrate_region
    region = {"id": "r1", "box": [0, 0, 5, 5], "translation": "x"}
    before = dict(region)
    migrate_region(region)
    assert region == before


def test_second_region_of_the_same_balloon_gives_its_lines_to_the_kept_one():
    """Spiky balloon with two text blocks reported as two balloons: the duplicate is dropped but its line is
    kept (joined, cleaned and read with the owner) instead of being cleaned and never read."""
    from toonix.core.scanner import drop_nested_unread
    owner = {"id": "a", "kind": "speech", "source": "auto", "box": [17, 57, 684, 662], "text_box": [120, 396, 584, 565],
             "text_boxes": [[120, 396, 584, 565]], "text": "NAME", "ocr_confidence": 0.98, "translate": "translated",
             "clean": "cleaned"}
    dup = {"id": "b", "kind": "speech", "source": "auto", "box": [30, 60, 634, 325], "text_box": [95, 177, 565, 270],
           "text_boxes": [[95, 177, 565, 270]], "translate": "none", "clean": "cleaned"}
    [kept] = drop_nested_unread([owner, dup])
    assert kept["id"] == "a" and kept["text_boxes"] == [[120, 396, 584, 565], [95, 177, 565, 270]]
    assert kept["text_box"] == [95, 177, 584, 565] and kept["stale"] is True and kept["clean"] == "cleaned"
    again = drop_nested_unread([dict(kept), dict(dup)])                  # already joined: nothing added twice
    assert again[0]["text_boxes"] == kept["text_boxes"]
