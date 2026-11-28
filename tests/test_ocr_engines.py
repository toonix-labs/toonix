"""Two OCR engines (Settings -> OCR): RapidOCR (default, PaddleOCR models) and EasyOCR (optional install).
EasyOCR is faked here (no PyTorch, no download): what is tested is the integration, not its quality."""
import sys
import types

import numpy as np
import pytest

pytest.importorskip("fastapi")

from toonix.core import ocr as ocr_mod  # noqa: E402
from toonix.core.scanner import text_boxes_for_cleaning  # noqa: E402

from .test_scanner import run_batch, setup  # noqa: E402,F401  (setup = shared fixture)


class FakeEasyReader:
    made = []

    def __init__(self, langs, gpu=True, verbose=True, **kw):
        assert gpu is False                                   # never needs a GPU
        FakeEasyReader.made.append(list(langs))

    def readtext(self, crop, detail=1, paragraph=False):
        h, w = crop.shape[:2]
        return [([[2, 2], [w - 3, 2], [w - 3, h // 2], [2, h // 2]], "SECOND LINE", 0.8),   # out of order on purpose
                ([[2, h // 2 + 1], [w - 3, h // 2 + 1], [w - 3, h - 3], [2, h - 3]], "FIRST", 0.6)][::-1]


@pytest.fixture
def fake_easyocr(monkeypatch):
    FakeEasyReader.made = []
    import importlib.machinery
    module = types.ModuleType("easyocr")
    module.__spec__ = importlib.machinery.ModuleSpec("easyocr", None)
    module.Reader = FakeEasyReader
    monkeypatch.setitem(sys.modules, "easyocr", module)


def test_easyocr_reads_in_order_with_page_boxes_and_one_language_set_in_ram(fake_easyocr):
    reader = ocr_mod.TextReader()
    reader.set_engine("easyocr")
    image = np.full((300, 400, 3), 255, np.uint8)
    text, conf = reader.read(image, (100, 50, 300, 150), "auto")
    assert text == "SECOND LINE FIRST" and abs(conf - 0.7) < 1e-6           # rows top to bottom
    boxes = reader.last_boxes()
    assert boxes and all(94 <= b[0] and b[2] <= 306 and 44 <= b[1] and b[3] <= 156 for b in boxes)   # page coords
    assert reader.last_boxes() is None                                      # consumed
    reader.read(image, (100, 50, 300, 150), "ko")
    assert FakeEasyReader.made == [["en"], ["ko", "en"]] and reader.reader_id("ko") == "easyocr:ko"
    reader.set_engine("rapidocr")
    assert not reader.loaded and reader.reader_id("ko") == "ocr-korean"     # switching frees the other engine


def test_missing_easyocr_is_a_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "easyocr", None)                       # import fails
    reader = ocr_mod.TextReader()
    reader.set_engine("easyocr")
    with pytest.raises(Exception) as err:
        reader.read(np.full((100, 100, 3), 255, np.uint8), (10, 10, 90, 90), "auto")
    assert "EasyOCR is not installed" in str(err.value)
    with pytest.raises(ValueError):
        reader.set_engine("paddle")


def test_engine_setting_switches_the_reader_and_rereads_regions(setup, fake_easyocr):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    reader = c.app.state.regions.reader
    assert c.get("/api/settings").json()["settings"]["ocr_engine"] == "rapidocr"           # default unchanged
    c.app.state.regions.ocr(bid, 1)
    n = len(reads)
    c.app.state.regions.ocr(bid, 1)
    assert len(reads) == n                                                 # same engine: cached, not read again
    assert c.post("/api/settings", json={"ocr_engine": "easyocr"}).json()["settings"]["ocr_engine"] == "easyocr"
    assert reader.engine == "easyocr"
    c.app.state.regions.ocr(bid, 1)
    assert len(reads) > n                                                  # another engine: read again
    regions = c.get(f"/api/batches/{bid}/pages/1/regions").json()["regions"]
    assert {r["ocr_engine"] for r in regions if not r.get("part_of")} == {"easyocr:auto"}
    assert c.post("/api/settings", json={"ocr_engine": "tesseract"}).status_code == 422
    listed = c.get("/api/ocr/engines").json()
    assert [e["id"] for e in listed["engines"]] == ["rapidocr", "easyocr"] and listed["selected"] == "easyocr"


def test_ocr_line_boxes_join_the_cleaning_mask():
    region = {"kind": "speech", "text_box": [10, 10, 50, 30], "confidence": 0.9,
              "ocr_boxes": [[8, 12, 60, 28]]}                          # a letter the detector box only grazed
    boxes = text_boxes_for_cleaning([region])
    assert len(boxes) == 2 and boxes[1].bbox == (8, 12, 60, 28)
    assert len(text_boxes_for_cleaning([{**region, "ocr_boxes": None}])) == 1   # older projects: same as before


def test_easyocr_install_uses_cpu_torch_on_linux():
    from toonix.api.ocr_engines import TORCH_CPU_INDEX, install_commands
    linux, windows = install_commands("linux"), install_commands("win32")
    assert TORCH_CPU_INDEX in linux[0] and linux[-1][-1] == "easyocr"
    assert len(windows) == 1 and windows[0][-1] == "easyocr"                     # PyPI torch is CPU-only on Windows


def test_packaged_app_refuses_easyocr_install_without_running_pip(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from tests.helpers import FakeDetector
    from toonix import paths
    from toonix.api.app import create_app
    from toonix.config import Settings
    from toonix.core.inpaint import OpenCVInpainter
    from toonix.core.ocr import TextReader
    from toonix.core.pipeline import CleaningPipeline
    monkeypatch.setattr(TextReader, "easyocr_available", staticmethod(lambda: False))
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    started = []
    monkeypatch.setattr("toonix.api.ocr_engines.EasyOcrInstaller.start", lambda self: started.append(1))
    app = create_app(Settings(data_dir=tmp_path / "d", log_dir=tmp_path / "l"),
                     CleaningPipeline(FakeDetector(), None, OpenCVInpainter()))
    with TestClient(base_url="http://127.0.0.1", app=app) as client:
        r = client.post("/api/ocr/engines/easyocr/install")
    assert r.status_code == 409 and "cannot be installed" in r.json()["error"]["message"] and not started
