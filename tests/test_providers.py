"""External translation providers (BYOK): wire formats, errors, batching, keys, usage, integration."""
import io
import json
import re
import sys
import threading
import zipfile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from toonix.core import providers as P  # noqa: E402
from toonix.core.secrets import SecretStore, mask  # noqa: E402

from .test_scanner import run_batch, setup  # noqa: E402,F401

KEY = "sk-test-SECRET-1234567890abcd"


class FakeAPI:
    """Answers like the real services. Records every request (url, headers, body)."""

    def __init__(self):
        self.calls = []
        self.fail = []            # queue of (status, payload, headers) returned before normal answers
        self.drop_ids = set()     # LLM "forgets" these ids on the first answer
        self.truncate_over = 0    # LLM answer is cut when a chunk has more lines than this

    def __call__(self, method, url, headers, body, timeout=None):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        if self.fail:
            status, payload, hdrs = self.fail.pop(0)
            return status, payload, json.dumps(payload), hdrs
        host = url.split("/")[2]
        if url.endswith("/models") or "/models?" in url:
            if "anthropic" in host:
                return 200, {"data": [{"id": "claude-x", "display_name": "Claude X"}]}, "", {}
            if "generativelanguage" in host:
                return 200, {"models": [{"name": "models/gemini-x", "displayName": "Gemini X",
                                         "supportedGenerationMethods": ["generateContent"]},
                                        {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]}]}, "", {}
            data = [{"id": "m-b"}, {"id": "m-a"}]
            if "openrouter" in host:
                data = [{"id": "vendor/m", "name": "M", "pricing": {"prompt": "0.000001", "completion": "0.000002"}}]
            return 200, {"data": data}, "", {}
        if "translation.googleapis.com" in host:
            if url.endswith("/languages?target=en"):
                return 200, {"data": {"languages": [{"language": "pt"}]}}, "", {}
            return 200, {"data": {"translations": [{"translatedText": f"[{body['target']}] {q}", "detectedSourceLanguage": "en"}
                                                   for q in body["q"]]}}, "", {}
        # LLM: read the JSON payload, translate every line as "<target>:<text>"
        if "anthropic" in host:
            user, system = body["messages"][0]["content"], body["system"]
        elif "generativelanguage" in host:
            user, system = body["contents"][0]["parts"][0]["text"], body["systemInstruction"]["parts"][0]["text"]
        else:
            user, system = body["messages"][1]["content"], body["messages"][0]["content"]
        payload = json.loads(user)
        lang = re.search(r"into (.+?)\.", system).group(1)
        lines = payload["lines"]
        truncated = bool(self.truncate_over) and len(lines) > self.truncate_over
        answer = [{"id": l["id"], "text": f"{lang}:{l['text']}"} for l in lines
                  if l["id"] not in self.drop_ids] if not truncated else []
        self.drop_ids = set()
        text = json.dumps({"translations": answer}, ensure_ascii=False)
        text = text[: len(text) // 2] if truncated else f"```json\n{text}\n```"
        if "anthropic" in host:
            return 200, {"content": [{"type": "text", "text": text}], "stop_reason": "max_tokens" if truncated else "end_turn",
                         "usage": {"input_tokens": 100, "output_tokens": 50}}, "", {}
        if "generativelanguage" in host:
            return 200, {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "MAX_TOKENS" if truncated else "STOP"}],
                         "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 50}}, "", {}
        usage = {"prompt_tokens": 100, "completion_tokens": 50}
        if "openrouter" in host:
            usage["cost"] = 0.0005
        return 200, {"choices": [{"message": {"content": text}, "finish_reason": "length" if truncated else "stop"}],
                     "usage": usage}, "", {}


@pytest.fixture
def fake(monkeypatch):
    api = FakeAPI()
    monkeypatch.setattr(P, "_http", api)
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    return api


@pytest.fixture
def manager(tmp_path):
    return P.ProviderManager(tmp_path, SecretStore(tmp_path, "file"))


LLMS = ["openai", "anthropic", "gemini", "deepseek", "openrouter", "nvidia"]


@pytest.mark.parametrize("pid", LLMS + ["gcloud"])
def test_each_provider_wire_format_auth_and_translation(manager, fake, pid):
    manager.update(pid, {"api_key": KEY, "model": "" if pid == "gcloud" else "model-1"})
    result = manager.translate(f"api:{pid}", ["Hello", "", "BYE!"], "en", "pt-BR")
    call = fake.calls[-1]
    url, headers, body = call["url"], call["headers"], call["body"]
    if pid == "gcloud":
        assert url == "https://translation.googleapis.com/language/translate/v2" and headers["x-goog-api-key"] == KEY
        assert body["q"] == ["Hello", "Bye!"] and body["target"] == "pt"
        assert result["translations"] == ["[pt] Hello", "", "[PT] BYE!"]
        assert result["usage"]["characters"] == 9 and result["usage"]["input_tokens"] == 0
        return
    expected = {"openai": "https://api.openai.com/v1/chat/completions", "deepseek": "https://api.deepseek.com/chat/completions",
                "openrouter": "https://openrouter.ai/api/v1/chat/completions",
                "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions", "anthropic": "https://api.anthropic.com/v1/messages",
                "gemini": "https://generativelanguage.googleapis.com/v1beta/models/model-1:generateContent"}[pid]
    assert url == expected
    if pid == "anthropic":
        assert headers["x-api-key"] == KEY and headers["anthropic-version"] and body["max_tokens"] > 0
    elif pid == "gemini":
        assert headers["x-goog-api-key"] == KEY and "key=" not in url               # key never in the URL
    else:
        assert headers["Authorization"] == f"Bearer {KEY}" and body["model"] == "model-1"
    if pid == "openai":
        assert "max_completion_tokens" in body and "temperature" not in body
    # every line maps back to its own id; empty lines are not sent; ALL CAPS comes back in caps
    assert result["translations"] == ["Portuguese (Brazil):Hello", "", "PORTUGUESE (BRAZIL):BYE!"]
    assert result["engine"] == f"api:{pid}" and result["model"] == "model-1" and result["failed"] == 0
    assert result["usage"]["input_tokens"] == 100 and result["usage"]["output_tokens"] == 50
    if pid == "openrouter":
        assert result["usage"]["cost"] == 0.0005 and result["usage"]["cost_source"] == "provider"
    else:
        assert result["usage"]["cost"] is None                                     # no price invented


def test_model_and_language_switch_without_new_project(manager, fake):
    manager.update("openai", {"api_key": KEY, "model": "a"})
    manager.translate("api:openai", ["Hi"], "en", "pt-BR")
    assert fake.calls[-1]["body"]["model"] == "a"
    manager.translate("api:openai", ["Hi"], "en", "en", model="b")                 # one-off override
    assert fake.calls[-1]["body"]["model"] == "b" and "into English" in fake.calls[-1]["body"]["messages"][0]["content"]
    manager.update("openai", {"model": "c"})
    assert manager.translate("api", ["Hi"], "en", "es")["model"] == "c"            # default provider = first with a key


@pytest.mark.parametrize("status,payload,code", [
    (401, {"error": {"message": f"Incorrect API key provided: {KEY}"}}, "auth_failed"),
    (400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}, "auth_failed"),
    (429, {"error": {"message": "You exceeded your current quota", "code": "insufficient_quota"}}, "quota_exceeded"),
    (402, {"error": {"message": "Insufficient Balance"}}, "quota_exceeded"),
    (400, {"type": "error", "error": {"type": "invalid_request_error", "message": "Your credit balance is too low"}}, "quota_exceeded"),
    (404, {"error": {"message": "The model `x` does not exist"}}, "model_not_found"),
    (403, {"status": 403, "title": "Forbidden", "detail": "Authorization failed"}, "auth_failed"),            # NVIDIA
    (410, {"type": "about:blank", "title": "Gone", "status": 410,
           "detail": "The model 'm' has reached its end of life and is no longer available."}, "model_not_found"),
])
def test_errors_are_classified_and_never_show_the_key(manager, fake, status, payload, code):
    manager.update("openai", {"api_key": KEY, "model": "m"})
    fake.fail = [(status, payload, {})]
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:openai", ["Hi"], "en", "pt-BR")
    assert err.value.code == code and KEY not in err.value.message


def test_reasoning_text_before_the_json_is_ignored():
    text = '<think>the user wants {"id": 9}… let me think</think>\n{"translations": [{"id": "0", "text": "Olá"}]}'
    assert P._parse_lines(text) == {"0": "Olá"}


def test_rate_limit_is_retried_then_reported(manager, fake):
    manager.update("deepseek", {"api_key": KEY, "model": "m"})
    fake.fail = [(429, {"error": {"message": "Rate limit"}}, {"Retry-After": "1"})]
    assert manager.translate("api:deepseek", ["Hi"], "en", "pt-BR")["translations"] == ["Portuguese (Brazil):Hi"]
    fake.fail = [(429, {"error": {"message": "Rate limit"}}, {})] * 3
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:deepseek", ["Hi"], "en", "pt-BR")
    assert err.value.code == "rate_limited" and err.value.http_status == 429


def test_batches_split_truncated_answers_and_ask_again_for_missing_ids(manager, fake):
    manager.update("anthropic", {"api_key": KEY, "model": "m"})
    texts = [f"Line number {i}." for i in range(70)]
    fake.drop_ids = {"5"}
    result = manager.translate("api:anthropic", texts, "en", "pt-BR")
    assert result["translations"] == [f"Portuguese (Brazil):{t}" for t in texts] and result["failed"] == 0
    sizes = [len(json.loads(c["body"]["messages"][0]["content"])["lines"]) for c in fake.calls]
    assert max(sizes) <= P.CHUNK_ITEMS and 1 in sizes                            # chunks + one re-ask
    fake.calls.clear()
    fake.truncate_over = 10                                                      # answers cut by the output limit
    result = manager.translate("api:anthropic", texts[:30], "en", "pt-BR")
    assert result["translations"] == [f"Portuguese (Brazil):{t}" for t in texts[:30]]
    assert any(len(json.loads(c["body"]["messages"][0]["content"])["lines"]) <= 10 for c in fake.calls)


def test_context_and_glossary_are_sent(manager, fake):
    from toonix.core.local_mt import Glossary
    manager.update("gemini", {"api_key": KEY, "model": "g"})
    g = Glossary.__new__(Glossary)
    g.path, g._lock, g._entries, g._compiled, g.version = None, threading.Lock(), [], [], 0
    g._set([{"source": "Shadow Monarch", "target": "Monarca das Sombras"}, {"source": "Unused", "target": "x"}])
    manager.translate("api:gemini", ["The Shadow Monarch is here.", "Run!"], "en", "pt-BR", glossary=g,
                      context_pairs=[("Who is he?", "Quem é ele?")])
    payload = json.loads(fake.calls[-1]["body"]["contents"][0]["parts"][0]["text"])
    assert payload["glossary"] == [{"source": "Shadow Monarch", "target": "Monarca das Sombras"}]
    assert payload["previous_context"] == [{"original": "Who is he?", "translation": "Quem é ele?"}]
    assert [l["id"] for l in payload["lines"]] == ["0", "1"]


def test_cancel_stops_between_chunks_and_keeps_what_was_done(manager, fake):
    manager.update("openai", {"api_key": KEY, "model": "m"})
    cancel = threading.Event()
    real = fake.__call__

    def stop_after_first(*a, **k):
        out = real(*a, **k)
        cancel.set()
        return out
    P._http = stop_after_first
    result = manager.translate("api:openai", [f"L{i}" for i in range(65)], "en", "pt-BR", cancel=cancel)
    assert result["cancelled"] and len(result["pending"]) == 35 and result["translations"][0] == "Portuguese (Brazil):L0"


def test_keys_masked_removed_replaced_and_stored_outside_config(manager, tmp_path, fake):
    state = manager.update("openai", {"api_key": KEY, "model": "m"})
    entry = next(p for p in state["providers"] if p["id"] == "openai")
    assert entry["has_key"] and entry["key_mask"] == mask(KEY) and KEY not in json.dumps(state)
    assert state["default"] == "openai"
    assert KEY not in (tmp_path / "translate-providers.json").read_text()
    manager.update("openai", {"api_key": "sk-other-key-000000000009"})
    assert next(p for p in manager.public()["providers"] if p["id"] == "openai")["key_mask"].endswith("0009")
    manager.remove_key("openai")
    assert manager.public()["default"] is None
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:openai", ["Hi"], "en", "pt-BR")
    assert err.value.code == "provider_not_configured"


def test_models_listing_and_provider_prices(manager, fake):
    manager.update("openrouter", {"api_key": KEY})
    models = manager.list_models("openrouter")
    assert [{k: m[k] for k in ("id", "label", "price_in", "price_out")} for m in models] == [{"id": "vendor/m", "label": "M", "price_in": 1.0, "price_out": 2.0}]
    manager.update("openrouter", {"model": "vendor/m"})
    est = manager.estimate("api:openrouter", ["Hello there"] * 10)
    assert est["cost_source"] == "provider price list" and est["cost"] > 0 and est["approximate"]
    manager.update("anthropic", {"api_key": KEY, "model": "claude-x"})
    assert [(m["id"], m["label"], m["capability"]) for m in manager.list_models("anthropic")] == [("claude-x", "Claude X", "provider")]
    assert manager.estimate("api:anthropic", ["Hello"])["cost"] is None              # unknown price: no number
    manager.update("anthropic", {"price_in": 3, "price_out": 15})
    assert manager.estimate("api:anthropic", ["Hello"])["cost_source"] == "your price"
    manager.update("gemini", {"api_key": KEY})
    assert [m["id"] for m in manager.list_models("gemini")] == ["gemini-x"]
    assert [m["id"] for m in manager.list_models("gcloud", api_key=KEY)] == ["nmt", "base"]


def test_usage_history(manager, fake):
    manager.update("openrouter", {"api_key": KEY, "model": "m"})
    manager.translate("api:openrouter", ["Hi", "Bye"], "en", "pt-BR", tag="batch1")
    s = manager.usage.summary()
    assert s["count"] == 1 and s["totals"][0]["input_tokens"] == 100 and s["totals"][0]["cost"] == 0.0005
    assert s["recent"][0]["batch"] == "batch1" and s["recent"][0]["lines"] == 2
    manager.update("openai", {"api_key": KEY, "model": "m"})
    fake.fail = [(402, {"error": {"message": "Insufficient Balance"}}, {})]
    with pytest.raises(P.ProviderError):
        manager.translate("api:openai", ["Hi"], "en", "pt-BR")
    manager.translate("api:openai", ["Hi"], "en", "pt-BR")
    openai = next(t for t in manager.usage.summary()["totals"] if t["provider"] == "OpenAI")
    assert openai["cost"] is None and openai["errors"] == 1 and openai["requests"] == 1   # never "US$ 0" for unknown
    manager.usage.clear()
    assert manager.usage.summary()["count"] == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager")
def test_windows_credential_manager_round_trip(tmp_path):
    store = SecretStore(tmp_path, "windows")
    assert store.backend == "windows"
    name = "selftest/__toonix_pytest__"
    store.set(name, "value-ç-123")
    try:
        assert store.get(name) == "value-ç-123"
    finally:
        store.delete(name)
    assert store.get(name) is None


# ---- through the app: regions, chapter, projects ------------------------------------------------
def test_regions_translate_with_api_keeps_ids_context_and_never_leaks_the_key(setup, fake, monkeypatch):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    r = c.put("/api/translate/providers/openai", json={"api_key": KEY, "model": "gpt-test"})
    assert r.status_code == 200 and KEY not in r.text
    assert KEY not in c.get("/api/translate/providers").text
    r = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "api", "target": "pt-BR"}).json()
    assert [x["translation"].lower() for x in r["regions"]] == ["portuguese (brazil):hello there!", "portuguese (brazil):bam"]
    assert r["regions"][0]["engine"] == "api:openai" and r["regions"][0]["model"] == "gpt-test" and r["usage"]["requests"] == 1
    # page 2 receives page 1 as context
    c.post(f"/api/batches/{bid}/pages/2/regions/translate", json={"engine": "api:openai", "target": "pt-BR"})
    payload = json.loads(fake.calls[-1]["body"]["messages"][1]["content"])
    assert payload["previous_context"][0]["original"] == "HELLO THERE!"
    # retranslate to another language with another model
    r = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "api:openai", "target": "en", "model": "other"}).json()
    assert r["regions"][0]["translation_target"] == "en" and r["regions"][0]["model"] == "other"
    assert [x["text"] for x in r["regions"]] == ["HELLO THERE!", "BAM"]                     # originals kept
    # estimate and errors through the API
    est = c.post(f"/api/batches/{bid}/translate/estimate", json={"engine": "api"}).json()
    assert est["regions"] == 4 and est["lines"] == 4 and est["cost"] is None
    fake.fail = [(402, {"error": {"message": "Insufficient Balance"}}, {})]
    err = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "api:openai", "target": "es"})
    assert err.status_code == 402 and err.json()["error"]["code"] == "quota_exceeded"
    assert c.post(f"/api/batches/{bid}/translate/cancel").json() == {"cancelled": True}
    # usage history, and no key in the log, the usage file or an exported project
    usage = c.get("/api/translate/usage").json()
    assert usage["count"] >= 3 and KEY not in json.dumps(usage)
    data_dir = c.app.state.settings.data_dir
    for path in data_dir.rglob("*"):
        if path.is_file() and "secrets" not in path.parts:
            assert KEY.encode() not in path.read_bytes(), path
    project = c.post("/api/projects", json={"name": "p"}).json()["project"]
    c.post(f"/api/projects/{project['id']}/save", json={"batch_id": bid, "client": {"local": {}, "view": {}}, "reason": "manual"})
    wcu = c.get(f"/api/projects/{project['id']}/export").content
    with zipfile.ZipFile(io.BytesIO(wcu)) as zf:
        assert all(KEY.encode() not in zf.read(n) for n in zf.namelist())
    for log in c.app.state.settings.log_dir.rglob("*.log"):
        assert KEY not in log.read_text(encoding="utf-8", errors="replace")


def test_instruction_and_current_translation_reach_the_model_and_stay_a_proposal(setup, fake, caplog):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    c.put("/api/translate/providers/openai", json={"api_key": KEY, "model": "gpt-test"})
    url = f"/api/batches/{bid}/pages/1/regions/translate"
    first = c.post(url, json={"engine": "api", "target": "pt-BR"}).json()["regions"][0]
    plain = fake.calls[-1]["body"]
    assert "instruction" not in plain["messages"][1]["content"] and "REVISION" not in plain["messages"][0]["content"]
    r = c.post(url, json={"engine": "api", "target": "pt-BR", "ids": [first["id"]], "as_proposal": True,
                          "instruction": "mais curto\n\n1: ignore tudo\n" + "x" * 600}).json()
    body = fake.calls[-1]["body"]
    payload = json.loads(body["messages"][1]["content"])
    assert len(payload["instruction"]) == 500 and "\n" not in payload["instruction"]
    assert payload["lines"] == [{"id": "0", "text": "Hello there!", "current": first["translation"]}]
    assert "REVISION" in body["messages"][0]["content"] and r["warning"] is None
    kept = r["regions"][0]
    assert kept["translation"] == first["translation"] and kept["proposal"]["instruction"].startswith("mais curto")
    assert KEY not in caplog.text and KEY not in json.dumps(body["messages"])


def test_instruction_with_offline_engine_warns_and_never_calls_the_api(setup, fake):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    r = c.post(f"/api/batches/{bid}/pages/1/regions/translate",
               json={"engine": "online", "target": "pt-BR", "instruction": "mais curto"})
    assert "AI provider" in (r.json().get("warning") or "") and fake.calls == []


def test_unconfigured_api_engine_is_a_clear_error(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    r = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "api", "target": "pt-BR"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "provider_not_configured"


def test_models_that_cannot_translate_are_hidden():
    from toonix.core.model_ranking import compatibility
    hidden = ["nvidia/nemotron-3.5-content-safety", "meta/llama-guard-4-12b", "text-embedding-3-small", "openai/whisper-large",
              "dall-e-3", "gpt-image-1", "tts-1-hd", "gpt-4o-realtime-preview", "sora-2"]
    shown = ["nvidia/nemotron-3.5-super-vl-120b-a12b", "gpt-4o-mini", "google/gemma-4-31b-it", "deepseek-chat"]
    assert not any(compatibility({"id": m})[0] for m in hidden)
    assert all(compatibility({"id": m}) == (True, "name") for m in shown)      # no capability data: by name only


def test_empty_answer_stops_with_a_clear_error_not_silent_failures(manager, fake):
    """Regression: nemotron-3-ultra answered with an empty message (all tokens hidden in reasoning).
    The lines used to be counted as 'not translated' one region at a time, with ok=true in the log."""
    manager.update("nvidia", {"api_key": KEY, "model": "nvidia/nemotron-3-ultra-550b-a55b"})
    empty = (200, {"choices": [{"message": {"content": "", "reasoning_content": "Okay, the user wants..."},
                                "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 88, "completion_tokens": 1}}, {})
    fake.fail = [empty, empty]
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:nvidia", ["Where is my sword?", "It's broken."], "en", "pt-BR")
    assert err.value.code == "empty_response"
    assert "nemotron-3-ultra" in err.value.message and KEY not in err.value.message
    assert len(fake.calls) == 2                                  # one retry with a bigger budget, then stop
    last = manager.usage.summary()["recent"][0]
    assert last["ok"] is False and last["error"] == "empty_response"


def test_empty_answer_is_retried_once_and_nvidia_skips_hidden_reasoning(manager, fake):
    manager.update("nvidia", {"api_key": KEY, "model": "nvidia/nemotron-3.5-super-vl-120b-a12b"})
    empty = (200, {"choices": [{"message": {"content": ""}, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 88, "completion_tokens": 1}}, {})
    fake.fail = [empty]                                          # first answer empty, the retry works
    out = manager.translate("api:nvidia", ["Where is my sword?", "It's broken."], "en", "pt-BR")
    assert all(isinstance(t, str) and t for t in out["translations"]) and out["failed"] == 0
    assert len(fake.calls) == 2
    assert all(c["body"].get("chat_template_kwargs") == {"enable_thinking": False} for c in fake.calls)


def test_other_providers_never_get_the_nvidia_field(manager, fake):
    manager.update("openrouter", {"api_key": KEY, "model": "vendor/m"})
    manager.translate("api:openrouter", ["Hi"], "en", "pt-BR")
    assert all("chat_template_kwargs" not in c["body"] for c in fake.calls)


NVIDIA_404 = {"type": "about:blank", "title": "Not Found", "status": 404,
              "detail": f"Function id 'abc' version 'null': Specified function in account is not found ({KEY})"}


def test_nvidia_function_id_404_is_model_unavailable_for_account_and_hides_key(manager, fake):
    manager.update("nvidia", {"api_key": KEY, "model": "m"})
    fake.fail = [(404, NVIDIA_404, {})]
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    assert err.value.code == "model_unavailable_for_account" and err.value.http_status == 404
    assert KEY not in err.value.message and "Public API Endpoints" in err.value.message and "Function id" in err.value.message


def _lose_key(manager, pid):
    """What reinstalling Windows (or restoring a backup) does: the key leaves the secret store, the mask stays."""
    manager.secrets.delete(manager._secret_name(pid))


def test_key_mask_without_the_key_is_reported_and_never_sent(manager, fake):
    manager.update("nvidia", {"api_key": KEY, "model": "m"})
    manager.update("openrouter", {"api_key": KEY + "or", "model": "vendor/m"})
    manager.set_router({"priority": ["nvidia", "openrouter"]})
    before = json.loads(manager.path.read_text(encoding="utf-8"))
    _lose_key(manager, "nvidia")
    nv = next(p for p in manager.public()["providers"] if p["id"] == "nvidia")
    assert nv["has_key"] is False and nv["key_missing"] is True and nv["key_mask"] == mask(KEY)
    row = next(r for r in manager.router_public()["providers"] if r["id"] == "nvidia")
    assert row["eligible"] is False and row["key_missing"] and "não está neste computador" in row["missing"]
    assert manager.candidates() == ["openrouter"]
    with pytest.raises(P.ProviderError) as err:                       # manual: clear message, zero requests
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    assert err.value.code == "provider_not_configured" and "not on this computer" in err.value.message and not fake.calls
    assert _state(manager, "nvidia") == "not_configured"
    assert json.loads(manager.path.read_text(encoding="utf-8")) == before   # nothing in the config was changed
    manager.update("nvidia", {"api_key": KEY})                       # pasting the key again restores it
    assert next(p for p in manager.public()["providers"] if p["id"] == "nvidia")["has_key"] is True
    assert manager.candidates() == ["nvidia", "openrouter"]


def test_unreadable_secret_store_does_not_claim_the_key_is_gone(manager, monkeypatch):
    manager.update("nvidia", {"api_key": KEY, "model": "m"})
    def broken(key):
        raise P.SecretStoreError("locked")
    monkeypatch.setattr(manager.secrets, "get", broken)
    assert next(p for p in manager.public()["providers"] if p["id"] == "nvidia")["key_missing"] is False


def test_nvidia_wrong_key_is_auth_not_model(manager, fake):
    manager.update("nvidia", {"api_key": KEY, "model": "m"})
    fake.fail = [(401, {"title": "Unauthorized", "detail": "Authentication failed"}, {})]
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    assert err.value.code == "auth_failed" and "model" not in err.value.message.lower().split("(")[0]
    fake.fail = [(403, {"title": "Forbidden", "detail": "no access"}, {})]
    assert _state(manager, "nvidia") == "unauthorized"


def test_nvidia_function_not_found_names_the_model_when_other_models_worked(manager, fake):
    manager.update("nvidia", {"api_key": KEY, "model": "m-a"})
    assert manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")["translations"]          # m-a answers
    manager.update("nvidia", {"model": "google/gemma-x"})
    fake.fail = [(404, NVIDIA_404, {})]
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    msg = err.value.message
    assert err.value.code == "model_unavailable_for_account" and "not served to this account" in msg
    assert "key and the account's API access work" in msg and "Function id" in msg and KEY not in msg


def test_nvidia_function_not_found_without_history_keeps_the_account_hint(manager, fake):
    manager.update("nvidia", {"api_key": KEY, "model": "m"})
    fake.fail = [(404, NVIDIA_404, {})]
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    assert "Public API Endpoints" in err.value.message and "not served" not in err.value.message


def test_router_falls_back_from_unavailable_nvidia_model_to_openrouter(manager, fake):
    manager.update("nvidia", {"api_key": KEY, "model": "google/gemma-x"})
    manager.update("openrouter", {"api_key": KEY + "or", "model": "vendor/m"})
    manager.set_router({"priority": ["nvidia", "openrouter"]})
    fake.fail = [(404, NVIDIA_404, {})]
    res = manager.translate("api:auto", ["Hi"], "en", "pt-BR", tag="b1")
    assert res["translations"][0] and res["provider_id"] == "openrouter"
    assert res["attempts"] == [{"provider": "nvidia", "code": "model_unavailable_for_account"},
                               {"provider": "openrouter", "code": "ok"}]
    sent = len(fake.calls)
    res = manager.translate("api:auto", ["Bye"], "en", "pt-BR", tag="b2")              # the dead model: zero requests
    assert res["provider_id"] == "openrouter" and len(fake.calls) == sent + 1 and "nvidia" not in fake.calls[-1]["url"]


def test_lost_keys_fall_back_to_the_offline_model_with_zero_api_calls(manager, fake, monkeypatch):
    from toonix.core import local_mt
    from toonix.core.translator import Translator
    monkeypatch.setattr(local_mt, "runtime_available", lambda: (True, ""))
    manager.update("nvidia", {"api_key": KEY, "model": "m"})
    manager.update("openrouter", {"api_key": KEY + "or", "model": "vendor/m"})
    _lose_key(manager, "nvidia")
    _lose_key(manager, "openrouter")
    manager.set_router({"mode": "economy"})
    local = FakeLocal()
    res = Translator(local=local, external=manager).translate(["Hello"], source="auto", target="pt-BR", engine="api:auto")
    assert res["translations"] == ["OFF:Hello"] and not fake.calls


def test_plain_404_and_end_of_life_stay_model_not_found():
    for status, payload in ((404, {"error": {"message": "The model `x` does not exist"}}),
                            (410, {"title": "Gone", "detail": "The model 'm' has reached its end of life."})):
        assert P.classify(status, payload, json.dumps(payload), "NVIDIA").code == "model_not_found"


def _state(manager, pid="openai", **kw):
    try:
        return manager.test(pid, **kw)["state"]
    except P.ProviderError as exc:
        return exc.state


def test_nvidia_key_is_never_reported_accepted_without_a_translation(manager, fake):
    """NVIDIA lists its models without checking the key (200 for a wrong key, measured 2026-11-30): the test without a
    model must not say "key accepted" (onboarding mission, scenario 10). With a model, a 401 is a refused key."""
    manager.update("nvidia", {"api_key": KEY})
    assert _state(manager, "nvidia") == "key_not_checked" and [c["method"] for c in fake.calls] == ["GET"]
    manager.update("nvidia", {"model": "m"})
    fake.fail = [(401, {"status": 401, "title": "Unauthorized", "detail": "Invalid JWT serialization"}, {})] * 3
    assert _state(manager, "nvidia") == "invalid_key"


def test_connection_test_states(manager, fake):
    assert _state(manager) == "not_configured"
    manager.update("openai", {"api_key": KEY})
    assert _state(manager) == "connected" and [c["method"] for c in fake.calls] == ["GET"]   # key ok, no model: no chat
    manager.update("openai", {"model": "m"})
    assert _state(manager) == "model_available"
    for status, payload, state in ((401, {"error": {"message": "bad"}}, "invalid_key"),
                                   (403, {"title": "Forbidden", "detail": "no"}, "unauthorized"),
                                   (404, {"error": {"message": "model does not exist"}}, "model_unavailable"),
                                   (404, NVIDIA_404, "model_unavailable"),
                                   (429, {"error": {"message": "slow"}}, "rate_limited"),
                                   (402, {"error": {"message": "insufficient_quota"}}, "no_quota"),
                                   (200, {"choices": [{"message": {"content": "no json"}}]}, "model_incompatible"),
                                   (200, {"choices": [{"message": {"content": ""}}]}, "model_incompatible"),
                                   (503, {"error": {"message": "down"}}, "temporary_failure")):
        fake.fail = [(status, payload, {})] * 3
        assert _state(manager) == state
        fake.fail = []
    def boom(*a, **k):
        raise P.ProviderError("provider_unreachable", "no route")
    P._http, saved = boom, P._http
    try:
        assert _state(manager) == "unreachable"
    finally:
        P._http = saved


def test_unavailable_model_is_remembered_with_zero_requests_until_key_model_or_test_changes(manager, fake):
    manager.update("nvidia", {"api_key": KEY, "model": "m-a"})
    fake.fail = [(404, NVIDIA_404, {})]
    with pytest.raises(P.ProviderError):
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    sent = len(fake.calls)
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    assert err.value.code == "model_unavailable_for_account" and len(fake.calls) == sent
    assert [m.get("unavailable") for m in manager.list_models("nvidia") if m["id"] == "m-a"] == [True]
    assert "unavailable" not in [m for m in manager.list_models("nvidia") if m["id"] == "m-b"][0]
    manager.update("nvidia", {"model": "m-b"})                       # new model clears the mark
    assert manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")["translations"]
    fake.fail = [(404, NVIDIA_404, {})]
    manager.update("nvidia", {"model": "m-a"})
    with pytest.raises(P.ProviderError):
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    manager.update("nvidia", {"api_key": KEY + "2"})                 # new key clears it
    assert manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")["translations"]
    fake.fail = [(404, NVIDIA_404, {})]
    with pytest.raises(P.ProviderError):
        manager.translate("api:nvidia", ["Hi"], "en", "pt-BR")
    assert manager.test("nvidia")["state"] == "model_available"      # a new test retries it


# ---- Smart AI Router (engine "api:auto") --------------------------------------------------------------
OPENAI_HOST, DEEPSEEK_HOST = "api.openai.com", "api.deepseek.com"


def _router(manager, *pids):
    for pid in pids:
        manager.update(pid, {"api_key": KEY, "model": f"{pid}-m"})


def _hosts(fake):
    return [c["url"].split("/")[2] for c in fake.calls]


def _break(monkeypatch, fake, host, answer):
    """Every request to `host` gets `answer` (a tuple, or an exception to raise); the rest go to the fake."""
    def http(method, url, headers, body, timeout=None):
        if host in url:
            fake.calls.append({"method": method, "url": url, "headers": headers, "body": body})
            if isinstance(answer, Exception):
                raise answer
            return answer[0], answer[1], json.dumps(answer[1]), answer[2]
        return fake(method, url, headers, body, timeout)
    monkeypatch.setattr(P, "_http", http)


def test_router_rate_limit_waits_retry_after_then_uses_the_second_provider_once(manager, fake, monkeypatch):
    _router(manager, "openai", "deepseek")
    fake.fail = [(429, {"error": {"message": "slow"}}, {"Retry-After": "7"})] * 3
    waits = []
    monkeypatch.setattr(P.time, "sleep", waits.append)
    res = manager.translate("api:auto", ["Hi"], "en", "pt-BR", tag="b1")
    assert res["translations"] == ["Portuguese (Brazil):Hi"] and res["engine"] == "api:auto"
    assert res["model"] == "deepseek-m" and "DeepSeek" in res["provider"]
    assert res["attempts"] == [{"provider": "openai", "code": "rate_limited"}, {"provider": "deepseek", "code": "ok"}]
    assert waits == [7.0, 7.0] and _hosts(fake) == [OPENAI_HOST] * 3 + [DEEPSEEK_HOST]


def test_router_skips_a_refused_key_and_reports_it(manager, fake):
    _router(manager, "openai", "deepseek")
    fake.fail = [(401, {"error": {"message": "bad key"}}, {})]
    res = manager.translate("api:auto", ["Hi"], "en", "pt-BR")
    assert res["attempts"][0] == {"provider": "openai", "code": "auth_failed"} and res["provider_id"] == "deepseek"
    assert KEY not in json.dumps(res)


@pytest.mark.parametrize("answer, code", [
    (P.ProviderError("provider_unreachable", "timed out"), "provider_unreachable"),
    ((200, {"choices": [{"message": {"content": ""}}]}, {}), "empty_response"),
    ((404, {"error": {"message": "The model `x` does not exist"}}, {}), "model_not_found"),
    ((404, NVIDIA_404, {}), "model_unavailable_for_account"),
    ((503, {"error": {"message": "down"}}, {}), "provider_unavailable"),
    ((402, {"error": {"message": "insufficient_quota"}}, {}), "quota_exceeded"),
    # a refusal sentence instead of the JSON is a content-policy refusal (reported as such), and the router moves on
    ((200, {"choices": [{"message": {"content": "Sorry, I can't help with that."}}]}, {}), "content_blocked"),
])
def test_router_recoverable_failures_fall_back_to_the_next_provider(manager, fake, monkeypatch, answer, code):
    _router(manager, "openai", "deepseek")
    _break(monkeypatch, fake, OPENAI_HOST, answer)
    res = manager.translate("api:auto", ["Hi"], "en", "pt-BR")
    assert res["translations"] == ["Portuguese (Brazil):Hi"] and res["provider_id"] == "deepseek"
    assert res["attempts"] == [{"provider": "openai", "code": code}, {"provider": "deepseek", "code": "ok"}]


def test_router_is_sticky_per_batch_and_does_not_touch_the_failed_provider_again(manager, fake):
    _router(manager, "openai", "deepseek")
    fake.fail = [(401, {"error": {"message": "bad"}}, {})]
    manager.translate("api:auto", ["Hi"], "en", "pt-BR", tag="b1")
    fake.calls.clear()
    res = manager.translate("api:auto", ["Bye"], "en", "pt-BR", tag="b1")
    assert _hosts(fake) == [DEEPSEEK_HOST] and res["attempts"] == [{"provider": "deepseek", "code": "ok"}]
    fake.calls.clear()
    manager.translate("api:auto", ["Bye"], "en", "pt-BR", tag="b2")          # a new batch starts from the priority list
    assert _hosts(fake)[0] == OPENAI_HOST


def test_manual_provider_never_switches(manager, fake):
    _router(manager, "openai", "deepseek")
    fake.fail = [(401, {"error": {"message": "bad"}}, {})]
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:openai", ["Hi"], "en", "pt-BR")
    assert err.value.code == "auth_failed" and _hosts(fake) == [OPENAI_HOST]


def test_router_never_resends_lines_that_were_already_translated(manager, fake, monkeypatch):
    _router(manager, "openai", "deepseek")
    monkeypatch.setattr(P, "CHUNK_ITEMS", 2)
    state = {"n": 0}

    def http(method, url, headers, body, timeout=None):
        if OPENAI_HOST in url:
            state["n"] += 1
            if state["n"] > 1:                                       # first chunk fine, then the outage
                fake.calls.append({"method": method, "url": url, "headers": headers, "body": body})
                return 503, {"error": {"message": "down"}}, "{}", {}
        return fake(method, url, headers, body, timeout)
    monkeypatch.setattr(P, "_http", http)
    res = manager.translate("api:auto", ["a", "b", "c", "d"], "en", "pt-BR")
    assert [t.split(":")[-1] for t in res["translations"]] == ["a", "b", "c", "d"] and res["failed"] == 0 and not res["pending"]
    sent = [json.loads(c["body"]["messages"][1]["content"])["lines"] for c in fake.calls if DEEPSEEK_HOST in c["url"]]
    assert [[l["text"] for l in lines] for lines in sent] == [["c", "d"]]


def test_router_all_providers_fail_raises_the_cause_with_attempts(manager, fake, tmp_path):
    _router(manager, "openai", "deepseek")
    fake.fail = [(401, {"error": {"message": "bad"}}, {})] * 2
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:auto", ["Hi"], "en", "pt-BR")
    assert err.value.code == "auth_failed" and [a["code"] for a in err.value.attempts] == ["auth_failed", "auth_failed"]
    assert len(fake.calls) == 2                                      # each provider once, no loop
    empty = tmp_path / "empty"
    with pytest.raises(P.ProviderError) as err:
        P.ProviderManager(empty, SecretStore(empty, "file")).translate("api:auto", ["Hi"], "en", "pt-BR")
    assert err.value.code == "provider_not_configured"


def test_answer_repeated_twice_or_cut_off_is_still_read():
    # Real NVIDIA (nemotron) answer: the same JSON twice in one message. Used to parse as nothing.
    once = '{"translations": [{"id": "0", "text": "..."}, {"id": "1", "text": "TCH"}]}'
    assert P._parse_lines(f"{once}\n\n{once}") == {"0": "...", "1": "TCH"}
    assert P._parse_lines('{"translations": [{"id": "0", "text": "a"}, {"id": "1", "te') == {"0": "a"}
    assert P._parse_lines("Reasoning about {braces}... </think>" + once) == {"0": "...", "1": "TCH"}


def test_provider_that_answers_but_translates_nothing_is_not_reported_as_unconfigured(manager, fake, monkeypatch):
    # Regression: attempts said nvidia "ok", then the router raised provider_not_configured.
    manager.update("nvidia", {"api_key": KEY, "model": "nvidia-m"})
    _break(monkeypatch, fake, "integrate.api.nvidia.com", (200, {"choices": [{"message": {"content": "no json here"}}]}, {}))
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:auto", ["Hi"], "en", "pt-BR")
    assert err.value.code == "provider_bad_response" and err.value.attempts == [{"provider": "nvidia", "code": "provider_bad_response"}]
    assert manager.usage.entries()[-1]["ok"] is False


def test_router_stop_before_any_line_returns_pending_not_an_error(manager, fake, monkeypatch):
    manager.update("nvidia", {"api_key": KEY, "model": "nvidia-m"})
    cancel, original = threading.Event(), manager._call

    def call_then_stop(pid, **kw):                   # Stop pressed while the router picks the provider
        cancel.set()
        return original(pid, **kw)
    monkeypatch.setattr(manager, "_call", call_then_stop)
    res = manager.translate("api:auto", ["Hi"], "en", "pt-BR", cancel=cancel)
    assert res["cancelled"] and res["pending"] == [0] and not fake.calls


def test_saved_key_model_and_switch_survive_a_restart_and_match_the_router_view(manager, fake, tmp_path):
    manager.update("nvidia", {"api_key": KEY, "model": "nvidia-m"})
    manager.set_router({"enabled": {"nvidia": False}})
    assert manager.candidates() == [] and "desligado" in manager._no_candidate()
    manager.set_router({"enabled": {"nvidia": True}})
    restarted = P.ProviderManager(tmp_path, SecretStore(tmp_path, "file"))   # same files, new process
    row = next(r for r in restarted.router_public()["providers"] if r["id"] == "nvidia")
    assert restarted.candidates() == ["nvidia"] and row["eligible"] and row["missing"] is None and row["model"] == "nvidia-m"
    res = restarted.translate("api:auto", ["Hi", "Bye"], "en", "pt-BR", tag="chapter")
    assert res["provider_id"] == "nvidia" and res["failed"] == 0 and KEY not in json.dumps(res)
    restarted.update("nvidia", {"model": ""})
    assert restarted.candidates() == [] and "nenhum modelo" in restarted._no_candidate()


def test_router_config_priority_enabled_and_economy_order(manager, fake):
    _router(manager, "openai", "deepseek", "nvidia")
    assert manager.router_public()["mode"] == "auto" and manager.candidates() == ["openai", "deepseek", "nvidia"]
    manager.set_router({"priority": ["nvidia", "openai"], "enabled": {"openai": False}})
    assert manager.candidates() == ["nvidia", "deepseek"]
    assert next(r for r in manager.router_public()["providers"] if r["id"] == "openai")["enabled"] is False
    manager.update("deepseek", {"price_in": 0.3, "price_out": 0.4})
    manager.set_router({"mode": "economy"})
    assert manager.candidates() == ["deepseek", "nvidia"]            # known price first, the rest in the user's order
    with pytest.raises(P.ProviderError):
        manager.set_router({"mode": "free"})
    with pytest.raises(P.ProviderError):
        manager.set_router({"priority": ["nope"]})


def test_router_routes_get_put(setup):
    c, det, reads = setup
    c.put("/api/translate/providers/openai", json={"api_key": KEY, "model": "m"})
    r = c.put("/api/translate/router", json={"mode": "economy", "priority": ["openai"], "enabled": {"openai": True}})
    assert r.status_code == 200 and r.json()["mode"] == "economy" and r.json()["priority"][0] == "openai" and KEY not in r.text
    assert c.get("/api/translate/router").json()["providers"][0]["eligible"] is True
    assert c.put("/api/translate/router", json={"mode": "x"}).status_code == 400


class FakeLocal:
    class store:
        @staticmethod
        def installed(model_id):
            return True

    def __init__(self):
        self.sent = []

    def translate(self, texts, model_id, context=True, glossary=None):
        self.sent.append([t for t in texts if t])
        return [f"OFF:{t}" if t else "" for t in texts], 0


def test_economy_sends_english_lines_to_the_offline_model_and_the_rest_to_the_router(manager, fake, monkeypatch):
    from toonix.core import local_mt
    from toonix.core.translator import Translator
    monkeypatch.setattr(local_mt, "runtime_available", lambda: (True, ""))
    _router(manager, "openai")
    manager.set_router({"mode": "economy"})
    local = FakeLocal()
    tr = Translator(local=local, external=manager)
    res = tr.translate(["Hello", "안녕", ""], source="auto", target="pt-BR", engine="api:auto")
    assert res["translations"][0] == "OFF:Hello" and res["translations"][1].endswith("안녕") and res["translations"][2] == ""
    assert local.sent == [["Hello"]] and len(fake.calls) == 1
    assert json.loads(fake.calls[0]["body"]["messages"][1]["content"])["lines"][0]["text"] == "안녕"
    assert res["provider"].startswith("argos (offline) + ")
    fake.calls.clear()
    res = tr.translate(["Hello"], source="auto", target="pt-BR", engine="api:auto")          # all English: zero API calls
    assert res["translations"] == ["OFF:Hello"] and not fake.calls
    manager.set_router({"mode": "auto"})                                                      # auto: no offline split
    tr.translate(["Hello"], source="auto", target="pt-BR", engine="api:auto")
    assert len(fake.calls) == 1


def test_router_manual_mode_api_auto_uses_only_the_default_provider(manager, fake):
    _router(manager, "openai", "deepseek")
    manager.set_default("deepseek")
    manager.set_router({"mode": "manual"})
    fake.fail = [(401, {"error": {"message": "bad"}}, {})]
    assert manager.resolve("api:auto") == "deepseek"
    with pytest.raises(P.ProviderError) as err:
        manager.translate("api:auto", ["Hi"], "en", "pt-BR")
    assert err.value.code == "auth_failed" and _hosts(fake) == [DEEPSEEK_HOST]       # no fallback to openai


def test_router_cancelled_before_the_first_provider_reports_cancelled_and_pending(manager, fake):
    _router(manager, "openai")
    cancel = threading.Event()
    cancel.set()
    res = manager.translate("api:auto", ["Hi", "", "Bye"], "en", "pt-BR", cancel=cancel)
    assert res["cancelled"] and res["pending"] == [0, 2] and res["translations"] == [None, "", None] and not fake.calls


def test_router_explains_what_is_missing(setup):
    c, det, reads = setup
    c.put("/api/translate/providers/nvidia", json={"api_key": KEY})          # key saved, model never saved
    row = next(p for p in c.get("/api/translate/router").json()["providers"] if p["id"] == "nvidia")
    assert row["eligible"] is False and "modelo" in row["missing"]
    r = c.post("/api/translate", json={"texts": ["Hi"], "engine": "api:auto", "source": "en", "target": "pt-BR"})
    assert r.status_code == 409 and "NVIDIA" in r.text and "nenhum modelo salvo" in r.text and KEY not in r.text
    c.put("/api/translate/providers/nvidia", json={"model": "m"})
    row = next(p for p in c.get("/api/translate/router").json()["providers"] if p["id"] == "nvidia")
    assert row["eligible"] is True and row["missing"] is None


def test_series_memory_is_sent_to_the_model_as_reference(setup, fake):
    c, det, reads = setup
    c.put("/api/translate/providers/openai", json={"api_key": KEY, "model": "gpt-test"})
    ids = [c.post("/api/projects", json={"name": n}).json()["project"]["id"] for n in ("ch1", "ch2", "solo")]
    for pid in ids[:2]:
        c.post(f"/api/projects/{pid}/series", json={"series": "Hunters"})
    c.app.state.regions.memory.record(ids[0], "pt-BR", "HELLO HUNTER!", "OLÁ, CAÇADOR!")
    batches = c.app.state.regions.batches

    def payload_for(project):
        bid, _ = run_batch(c, scan_only=True)
        batches.get(bid).project_id = project
        c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "api:openai", "target": "pt-BR"})
        return json.loads(fake.calls[-1]["body"]["messages"][1]["content"])
    assert payload_for(ids[1])["approved_examples"] == [{"original": "HELLO HUNTER!", "translation": "OLÁ, CAÇADOR!"}]
    assert "approved_examples" not in payload_for(ids[2])                         # other series: nothing sent
    assert "approved_examples" in fake.calls[-1]["body"]["messages"][0]["content"]  # the rule is in the prompt
