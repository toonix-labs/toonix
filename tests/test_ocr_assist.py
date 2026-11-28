"""AI OCR assist: a vision model re-reads ONLY the regions the local OCR got wrong, from image crops, as proposals.
No real request: the providers' HTTP layer is faked."""
import base64
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from toonix.core import providers as P  # noqa: E402
from toonix.core.model_ranking import history_by_model  # noqa: E402
from toonix.core.secrets import SecretStore  # noqa: E402

from .test_scanner import run_batch, setup  # noqa: E402,F401  (setup = shared fixture)

KEY = "sk-test-VISION-1234567890"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


class FakeVision:
    """Answers "AI READ n" for image n of each request; records the requests."""

    def __init__(self, skip=()):
        self.calls, self.skip = [], set(skip)

    def __call__(self, method, url, headers, body, timeout=None):
        self.calls.append({"url": url, "headers": dict(headers), "body": body})
        host = url.split("/")[2]
        if "anthropic" in host:
            n = sum(p["type"] == "image" for p in body["messages"][0]["content"])
        elif "generativelanguage" in host:
            n = sum("inline_data" in p for p in body["contents"][0]["parts"])
        else:
            n = sum(p["type"] == "image_url" for p in body["messages"][1]["content"])
        items = [{"id": str(i), "text": f"AI READ {i}"} for i in range(1, n + 1) if i not in self.skip]
        text = json.dumps({"items": items})
        if "anthropic" in host:
            return 200, {"content": [{"type": "text", "text": text}], "usage": {"input_tokens": 300, "output_tokens": 20}}, "", {}
        if "generativelanguage" in host:
            return 200, {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
                         "usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 20}}, "", {}
        return 200, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 300, "completion_tokens": 20}}, "", {}


@pytest.fixture
def vision(monkeypatch):
    api = FakeVision()
    monkeypatch.setattr(P, "_http", api)
    return api


@pytest.mark.parametrize("pid", ["openai", "anthropic", "gemini", "openrouter", "nvidia"])
def test_images_go_in_each_providers_format(tmp_path, vision, pid):
    manager = P.ProviderManager(tmp_path, SecretStore(tmp_path, "file"))
    manager.update(pid, {"api_key": KEY, "model": "vision-1"})
    out = manager.read_images(pid, "vision-1", [PNG, PNG], "ko")
    assert out["texts"] == ["AI READ 1", "AI READ 2"]
    body = vision.calls[-1]["body"]
    b64 = base64.b64encode(PNG).decode()
    if pid == "anthropic":
        parts = body["messages"][0]["content"]
        assert parts[0]["source"] == {"type": "base64", "media_type": "image/png", "data": b64} and parts[-1]["type"] == "text"
    elif pid == "gemini":
        parts = body["contents"][0]["parts"]
        assert parts[0]["inline_data"] == {"mime_type": "image/png", "data": b64} and "text" in parts[-1]
    else:
        parts = body["messages"][1]["content"]
        assert parts[1]["image_url"]["url"] == f"data:image/png;base64,{b64}"
    assert "probably in this language: ko" in json.dumps(body)                   # language hint, never a translation
    log = manager.usage.entries()
    assert log[-1]["kind"] == "ocr" and history_by_model(log, pid) == {}           # not mixed with translation results


def test_batches_unanswered_crops_and_translation_service_refused(tmp_path, monkeypatch):
    api = FakeVision(skip={2})
    monkeypatch.setattr(P, "_http", api)
    manager = P.ProviderManager(tmp_path, SecretStore(tmp_path, "file"))
    manager.update("openai", {"api_key": KEY, "model": "v"})
    out = manager.read_images("openai", "v", [PNG] * 10)
    # 8 + 2 per request; the model skipped image 2 of each request: those stay None (not answered), never invented
    assert len(api.calls) == 2 and out["texts"][1] is None and out["texts"][9] is None and out["texts"][8] == "AI READ 1"
    est = manager.ocr_estimate("openai", "v", [(300, 200)] * 10)
    assert est["requests"] == 2 and est["crops"] == 10 and est["input_tokens"] > 10 * 80
    manager.update("gcloud", {"api_key": KEY})
    with pytest.raises(P.ProviderError):
        manager.read_images("gcloud", "", [PNG])


def _low_confidence_hello(c, monkeypatch):
    def read(image, bbox, source=None):
        return ("HELL0 THRE", 0.41) if bbox[1] < 400 else ("BAM", 0.97)        # HELLO read badly, BAM fine
    monkeypatch.setattr(c.app.state.regions.reader, "read", read)


def test_off_by_default_nothing_is_sent(setup, vision, monkeypatch):
    c, det, reads = setup
    _low_confidence_hello(c, monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    r = c.post(f"/api/batches/{bid}/pages/1/regions/ocr-assist", json={})
    assert r.status_code == 409 and "Settings" in r.json()["error"]["message"]
    assert vision.calls == []
    assert c.get("/api/settings").json()["settings"]["ocr_assist_provider"] == ""


def test_only_problem_regions_become_proposals_and_accept_reject(setup, vision, monkeypatch):
    c, det, reads = setup
    _low_confidence_hello(c, monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    c.put("/api/translate/providers/openai", json={"api_key": KEY, "model": "gpt-vision"})
    assert c.post("/api/settings", json={"ocr_assist_provider": "openai", "ocr_assist_model": "gpt-vision"}).status_code == 200
    base = f"/api/batches/{bid}/pages/1/regions"
    est = c.post(base + "/ocr-assist", json={"estimate_only": True}).json()
    assert est["crops"] == 1 and len(est["regions"]) == 1 and vision.calls == []      # estimate sends nothing
    out = c.post(base + "/ocr-assist", json={}).json()
    assert out["proposed"] == 1 and len(vision.calls) == 1
    sent = vision.calls[0]["body"]["messages"][1]["content"]
    assert sum(p["type"] == "image_url" for p in sent) == 1                          # ONE crop, the bad region only
    png = base64.b64decode(sent[1]["image_url"]["url"].split(",", 1)[1])
    assert png.startswith(b"\x89PNG")
    regions = {r["text"]: r for r in out["regions"]}
    hello = regions["HELL0 THRE"]
    assert hello["ocr_proposal"]["text"] == "AI READ 1" and "ocr_proposal" not in regions["BAM"]
    # summary tells the chapter view how many regions still need the AI / a decision
    page = c.get(f"/api/batches/{bid}/regions/summary?target=pt-BR").json()["pages"][0]
    assert page["ocr_help"] == 1 and page["ocr_proposals"] == 1
    # reject keeps the text; accept replaces it and the local OCR never overwrites it again
    c.post(f"{base}/{hello['id']}/ocr-proposal/reject")
    assert c.get(base).json()["regions"][0]["text"] == "HELL0 THRE"
    c.post(base + "/ocr-assist", json={"ids": [hello["id"]]})
    accepted = c.post(f"{base}/{hello['id']}/ocr-proposal/accept").json()["region"]
    assert accepted["text"] == "AI READ 1" and accepted["ocr_engine"] == "ai-assist" and "ocr_proposal" not in accepted
    c.post(base + "/ocr", json={})
    assert {r["id"]: r for r in c.get(base).json()["regions"]}[hello["id"]]["text"] == "AI READ 1"
    page = c.get(f"/api/batches/{bid}/regions/summary?target=pt-BR").json()["pages"][0]
    assert page["ocr_help"] == 0                                                     # nothing left to ask the AI
    assert c.post("/api/settings", json={"ocr_assist_provider": "gcloud"}).status_code == 422


def test_accepting_after_translation_marks_it_stale(setup, vision, monkeypatch):
    from toonix.core import translator as mt
    c, det, reads = setup
    _low_confidence_hello(c, monkeypatch)
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: (f"PT[{text}]", "en"))
    bid, _ = run_batch(c, scan_only=True)
    base = f"/api/batches/{bid}/pages/1/regions"
    c.post(base + "/translate", json={"engine": "online", "target": "pt-BR"})
    c.put("/api/translate/providers/openai", json={"api_key": KEY, "model": "gpt-vision"})
    c.post("/api/settings", json={"ocr_assist_provider": "openai", "ocr_assist_model": "gpt-vision"})
    hello = c.post(base + "/ocr-assist", json={}).json()["regions"][0]
    region = c.post(f"{base}/{hello['id']}/ocr-proposal/accept").json()["region"]
    assert region["translation_stale"] is True and region["translation"].startswith("PT[")   # kept, flagged to redo
