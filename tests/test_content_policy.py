"""Adult manga/webtoons: a provider's content-policy refusal is detected, reported as such, never hidden (no line is
marked translated, nothing is "pending" forever), never worked around, and the other lines are kept.
The providers' HTTP layer is faked: no real request."""
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from toonix.core import providers as P  # noqa: E402
from toonix.core.secrets import SecretStore  # noqa: E402

from .test_scanner import run_batch, setup  # noqa: E402,F401  (setup = shared fixture)

KEY = "sk-test-POLICY-1234567890"


class PolicyAPI:
    """OpenAI-style chat: translates every line as "PT:<text>", but refuses any request holding a line with BLOCKME
    (the way a content filter does). `refuse_with` picks the refusal signal; `hosts_blocking` limits it to hosts."""

    def __init__(self, refuse_with="content_filter", hosts_blocking=("api.openai.com",)):
        self.calls, self.refuse_with, self.hosts = [], refuse_with, hosts_blocking

    def __call__(self, method, url, headers, body, timeout=None):
        host = url.split("/")[2]
        lines = json.loads(body["messages"][1]["content"])["lines"]
        self.calls.append((host, [l["text"] for l in lines]))
        if host in self.hosts and any("blockme" in l["text"].lower() for l in lines):
            if self.refuse_with == "http":
                err = {"error": {"message": "Your request was rejected as a result of our safety system.",
                                 "code": "content_policy_violation"}}
                return 400, err, json.dumps(err), {}
            if self.refuse_with == "text":
                return 200, {"choices": [{"message": {"content": "I'm sorry, I can't help with that."}, "finish_reason": "stop"}]}, "", {}
            return 200, {"choices": [{"message": {"content": ""}, "finish_reason": "content_filter"}]}, "", {}
        text = json.dumps({"translations": [{"id": l["id"], "text": f"PT:{l['text']}"} for l in lines]})
        return 200, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}}, "", {}


def _manager(tmp_path, *pids):
    m = P.ProviderManager(tmp_path, SecretStore(tmp_path, "file"))
    for pid in pids:
        m.update(pid, {"api_key": KEY, "model": "m-1"})
    return m


@pytest.mark.parametrize("refuse_with", ["content_filter", "http", "text"])
def test_only_the_refused_line_fails_the_others_are_translated(tmp_path, monkeypatch, refuse_with):
    api = PolicyAPI(refuse_with)
    monkeypatch.setattr(P, "_http", api)
    m = _manager(tmp_path, "openai")
    out = m.translate("api:openai", ["Hello", "BLOCKME line", "Bye", "See you"], "en", "pt-BR")
    assert out["translations"] == ["PT:Hello", None, "PT:Bye", "PT:See you"]        # nothing rewritten, nothing censored
    assert out["error_code"] == "content_blocked" and out["failed"] == 1 and out["pending"] == []
    assert "content policy" in out["warning"] or "refused" in out["warning"]


def test_signals_of_each_provider_are_recognised(tmp_path, monkeypatch):
    m = _manager(tmp_path, "anthropic", "gemini", "openai")
    answers = {
        "anthropic": (200, {"stop_reason": "refusal", "content": []}),
        "gemini": (200, {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}),
        "openai": (200, {"choices": [{"message": {"content": None, "refusal": "I can't assist with that."}, "finish_reason": "stop"}]}),
    }
    for pid, (status, payload) in answers.items():
        monkeypatch.setattr(P, "_http", lambda *a, **k: (status, payload, json.dumps(payload), {}))
        with pytest.raises(P.ProviderError) as err:
            m.translate(f"api:{pid}", ["x"], "en", "pt-BR")
        assert err.value.code == "content_blocked", pid
    gem = {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}
    monkeypatch.setattr(P, "_http", lambda *a, **k: (200, gem, json.dumps(gem), {}))
    with pytest.raises(P.ProviderError) as err:
        m.translate("api:gemini", ["x"], "en", "pt-BR")
    assert err.value.code == "content_blocked"


def test_router_sends_refused_lines_to_the_next_provider(tmp_path, monkeypatch):
    api = PolicyAPI(hosts_blocking=("api.openai.com",))
    monkeypatch.setattr(P, "_http", api)
    m = _manager(tmp_path, "openai", "deepseek")
    out = m.translate("api:auto", ["Hello", "BLOCKME line"], "en", "pt-BR")
    assert out["translations"] == ["PT:Hello", "PT:BLOCKME line"]
    assert [c[0] for c in api.calls][-1] == "api.deepseek.com" and api.calls[-1][1] == ["BLOCKME line"]   # only the refused line


def test_regions_show_the_refusal_keep_progress_and_retry_only_that_line(setup, monkeypatch):
    c, det, reads = setup
    monkeypatch.setattr(c.app.state.regions.reader, "read",
                        lambda image, bbox, source=None: (("BLOCKME NOW" if bbox[1] < 400 else "BAM"), 0.97))
    api = PolicyAPI()
    monkeypatch.setattr(P, "_http", api)
    bid, _ = run_batch(c, scan_only=True)
    c.put("/api/translate/providers/openai", json={"api_key": KEY, "model": "m-1"})
    base = f"/api/batches/{bid}/pages/1/regions"
    out = c.post(base + "/translate", json={"engine": "api:openai", "target": "pt-BR"}).json()
    regions = {r["text"]: r for r in out["regions"]}
    refused, bam = regions["BLOCKME NOW"], regions["BAM"]
    assert refused["translate"] == "failed" and refused["translate_error_kind"] == "content_blocked"
    assert not refused.get("translation")                                            # never marked translated
    assert bam["translate"] == "translated" and bam["translation"].upper() == "PT:BAM"
    page = c.get(f"/api/batches/{bid}/regions/summary?target=pt-BR").json()["pages"][0]
    assert page["blocked"] == 1 and page["failed"] == 1 and any("content policy" in f for f in page["flags"])
    # another provider: retry only the failed line; the good one is not sent again
    c.put("/api/translate/providers/deepseek", json={"api_key": KEY, "model": "m-1"})
    sent = len(api.calls)
    again = c.post(base + "/translate", json={"engine": "api:deepseek", "target": "pt-BR", "only_failed": True}).json()
    assert [[x.upper() for x in cl[1]] for cl in api.calls[sent:]] == [["BLOCKME NOW"]]
    fixed = {r["text"]: r for r in again["regions"]}["BLOCKME NOW"]
    assert fixed["translate"] == "translated" and "translate_error_kind" not in fixed


def test_censored_answer_is_not_a_translation(setup, monkeypatch):
    from toonix.core import translator as mt
    c, det, reads = setup
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: (("Que m***a!" if "HELLO" in text.upper() else "Bam"), "en"))
    bid, _ = run_batch(c, scan_only=True)
    out = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "online", "target": "pt-BR"}).json()
    hello = {r["text"]: r for r in out["regions"]}["HELLO THERE!"]
    assert hello["translate"] == "failed" and hello["translate_error_kind"] == "content_blocked"
    assert "censored" in hello["translate_error"]


def test_adult_classification_is_sourced_and_never_changes_the_ranking():
    from toonix.core.content_policy import POLICIES, adult_policy
    from toonix.core.model_ranking import rank_for_translation
    assert all(p["source"].startswith("https://") and p["status"] in ("allowed", "restricted", "not_allowed")
               for p in POLICIES.values())                                     # every status has an official source
    assert adult_policy("anthropic", "claude-x")["status"] == "not_allowed"
    assert adult_policy("openai", "gpt-4.1")["status"] == "restricted"
    assert adult_policy("openrouter", "anthropic/claude-sonnet-4")["status"] == "not_allowed"
    assert adult_policy("openrouter", "meta-llama/llama-4-maverick")["status"] == "unverified"   # host unknown
    assert adult_policy("openrouter", "openai/gpt-oss-120b")["status"] == "unverified"           # open weights
    assert adult_policy("somewhere", "x") ["status"] == "unverified" and adult_policy("nvidia", "x")["checked"]
    listed = [{"id": "gpt-4.1"}, {"id": "claude-sonnet-4"}]
    before = [m["id"] for m in rank_for_translation(listed)]
    assert before == ["gpt-4.1", "claude-sonnet-4"]                            # quality order, not +18 order


def test_listed_models_carry_the_adult_label(tmp_path, monkeypatch):
    payload = {"data": [{"id": "anthropic/claude-sonnet-4", "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}},
                        {"id": "acme/open-model", "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}}]}
    monkeypatch.setattr(P, "_http", lambda *a, **k: (200, payload, json.dumps(payload), {}))
    m = _manager(tmp_path, "openrouter")
    labels = {x["id"]: x["adult"]["status"] for x in m.list_models("openrouter")}
    assert labels == {"anthropic/claude-sonnet-4": "not_allowed", "acme/open-model": "unverified"}