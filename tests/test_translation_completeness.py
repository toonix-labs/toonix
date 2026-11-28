"""Chapter translation leaves balloons in the original language (bug report 2026-11-13, chapter of ~193 pages).

Root causes reproduced here:
- an engine that answers with the original Korean/Japanese/Chinese text was saved as "translated", so the page
  counted as done and "Translate chapter" never came back to it;
- "Translate page/chapter" re-sent lines that were already translated (cost, and good lines could change);
- the chapter report counted those echoed lines as translated instead of failed.
"""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from toonix.core import translator as mt  # noqa: E402

from .test_scanner import run_batch, setup  # noqa: E402,F401  (setup = shared fixture)
from .test_stability import _translate  # noqa: E402


def _engine(monkeypatch, answer):
    calls = []

    def fake(text, source, target):
        calls.append(text)
        return answer(text, target), "ko"
    monkeypatch.setitem(mt.PROVIDERS, "google", fake)
    monkeypatch.setitem(mt.PROVIDERS, "mymemory", fake)
    return calls


def _by_text(out):
    return {r["text"]: r for r in out["regions"]}


def _store_old_bug(c, bid, region_id):
    """What the old code saved: the engine's Korean echo kept as a valid "translated" line."""
    def change(doc, original):
        for region in doc["regions"]:
            if region["id"] == region_id:
                region["translation"], region["translate"] = "안녕하세요", "translated"
    c.app.state.regions._with_doc(bid, 1, change)


def test_answer_still_in_korean_is_a_failure_not_a_translation(setup, monkeypatch):
    c, _, _ = setup
    # The engine "translates" BAM, but answers the other balloon with Korean (what it was given, in a real chapter).
    _engine(monkeypatch, lambda text, target: "안녕하세요" if text.upper().startswith("HELLO") else f"{target}[{text}]")
    bid, _ = run_batch(c, scan_only=True)
    out = _translate(c, bid)
    hello = _by_text(out)["HELLO THERE!"]
    assert hello["translate"] == "failed" and hello.get("translate_error")
    assert out["translated"] == 1 and out["failed"] == 1
    page = c.get(f"/api/batches/{bid}/regions/summary?target=pt-BR").json()["pages"][0]
    assert page["translated"] == 1 and page["failed"] == 1


def test_only_pending_never_resends_lines_already_translated(setup, monkeypatch):
    c, _, _ = setup
    _engine(monkeypatch, lambda text, target: "안녕하세요" if text.upper().startswith("HELLO") else f"{target}[{text}]")
    bid, _ = run_batch(c, scan_only=True)
    _translate(c, bid)
    calls = _engine(monkeypatch, lambda text, target: f"{target}[{text}]")       # the provider works again
    out = _translate(c, bid, only_pending=True)
    assert [x.upper() for x in calls] == ["HELLO THERE!"]                       # BAM was not sent again
    regions = _by_text(out)
    assert regions["HELLO THERE!"]["translate"] == "translated"
    assert regions["BAM"]["translation"] == "pt-br[bam]"                          # kept as it was
    assert out["translated"] == 1 and out["failed"] == 0


def test_retry_failed_also_retries_lines_saved_in_the_original_alphabet(setup, monkeypatch):
    """Projects translated before this fix hold Korean text marked "translated": Retry must pick them up."""
    c, _, _ = setup
    _engine(monkeypatch, lambda text, target: f"{target}[{text}]")
    bid, _ = run_batch(c, scan_only=True)
    first = _translate(c, bid)
    hello_id = _by_text(first)["HELLO THERE!"]["id"]
    # simulate the old bug: the stored translation is Korean
    _store_old_bug(c, bid, hello_id)
    page = c.get(f"/api/batches/{bid}/regions/summary?target=pt-BR").json()["pages"][0]
    assert page["failed"] == 1 and page["translated"] == 1
    calls = _engine(monkeypatch, lambda text, target: f"{target}[{text}]")
    out = _translate(c, bid, only_failed=True)          # the valid result may come from the engine's cache
    assert _by_text(out)["BAM"]["translation"] == "pt-br[bam]"
    assert _by_text(out)["HELLO THERE!"]["translation"] == "pt-br[hello there!]"


def test_failure_on_a_line_with_korean_marks_it_failed(setup, monkeypatch):
    c, _, _ = setup
    _engine(monkeypatch, lambda text, target: f"{target}[{text}]")
    bid, _ = run_batch(c, scan_only=True)
    first = _translate(c, bid)
    hello_id = _by_text(first)["HELLO THERE!"]["id"]
    _store_old_bug(c, bid, hello_id)

    def down(text, source, target):
        raise mt.TranslationError("network down")
    c.app.state.regions.translator_ref()._cache.clear()   # nothing valid cached: the engine must be asked
    monkeypatch.setitem(mt.PROVIDERS, "google", down)
    monkeypatch.setitem(mt.PROVIDERS, "mymemory", down)
    out = _translate(c, bid, only_failed=True)
    hello = _by_text(out)["HELLO THERE!"]
    assert hello["translate"] == "failed" and "network down" in hello["translate_error"]


def test_echo_goes_to_the_next_engine_and_is_never_cached(monkeypatch):
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: (text, "ko"))          # echoes the Korean back
    monkeypatch.setitem(mt.PROVIDERS, "mymemory", lambda text, s, t: ("Vamos juntos", "ko"))
    t = mt.Translator()
    assert t.translate(["같이 가자"], "auto", "pt-BR", "online")["translations"] == ["Vamos juntos"]
    monkeypatch.setitem(mt.PROVIDERS, "mymemory", lambda text, s, t: (text, "ko"))
    out = mt.Translator().translate(["같이 가자", "Hi"], "auto", "pt-BR", "online")
    assert out["translations"][0] is None and out["failed"] == 1 and "original alphabet" in out["warning"]
    assert not any("가" in str(v) for v in t._cache.values())