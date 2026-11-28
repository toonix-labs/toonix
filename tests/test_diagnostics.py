import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from tests.helpers import FakeDetector  # noqa: E402
from toonix import __version__  # noqa: E402
from toonix.api.app import create_app  # noqa: E402
from toonix.api.diagnostics import redact  # noqa: E402
from toonix.config import Settings  # noqa: E402
from toonix.core.inpaint import OpenCVInpainter  # noqa: E402
from toonix.core.pipeline import CleaningPipeline  # noqa: E402

FAKE_KEYS = ["sk-proj-abcdEFGH12345678xyz", "nvapi-QwErTy1234567890abcd", "AIzaSyA1234567890abcdefghijklmnop",
             "sk-ant-api03-zzzzzzzzzzzz"]


def test_diagnostics_report_has_facts_and_no_keys(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    settings.log_dir.mkdir(parents=True)
    (settings.log_dir / "toonix.log").write_text(
        "INFO toonix: started\n"
        f"WARNING toonix.providers: request failed api_key={FAKE_KEYS[0]}\n"
        f"ERROR x: Authorization: Bearer {FAKE_KEYS[1]}\n"
        f'DEBUG y: {{"x-goog-api-key": "{FAKE_KEYS[2]}"}} and {FAKE_KEYS[3]}\n', encoding="utf-8")
    pipe = CleaningPipeline(FakeDetector(), None, OpenCVInpainter())
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipe)) as client:
        response = client.get("/api/diagnostics")
    assert response.status_code == 200
    report = response.json()
    assert report["toonix"] == __version__
    assert report["system"]["python"] and "fastapi" in report["packages"]
    assert isinstance(report["chapters"], dict) and report["models"]
    assert any("started" in line for line in report["log_tail"])
    text = response.text
    for key in FAKE_KEYS:
        assert key not in text
    assert text.count("[redacted]") >= 4


def test_redact_keeps_normal_lines():
    line = "INFO toonix.batches: Chapter abc123 interrupted (3/10 pages done)"
    assert redact(line) == line
