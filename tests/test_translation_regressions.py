"""Etapa A (Fase 2): reproduce translation-error bugs. These tests FAIL until the bugs are fixed."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from toonix.core import local_mt, translator as mt  # noqa: E402

from .test_scanner import run_batch, setup  # noqa: E402,F401  (setup = shared fixture)
from .test_stability import _providers, _translate  # noqa: E402


def _failed_bam(c, monkeypatch, **body):
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    _translate(c, bid)
    _providers(monkeypatch, fail_on=("bam", "Bam"))
    again = _translate(c, bid, **body)
    return {r["text"]: r for r in again["regions"]}["BAM"]


# Fase 2.3: "Nunca apagar uma tradução aprovada por falha de outro provedor" / "Preservar traduções já concluídas"
# (toonix/api/scanner.py:401-403 blanks `translation` on failure)
def test_failed_retry_keeps_the_approved_translation(setup, monkeypatch):
    c, _, _ = setup
    bam = _failed_bam(c, monkeypatch, target="en")
    assert bam["translation"].lower() == "pt-br[bam]"


# Fase 2.3: "guardar o erro em um campo próprio de diagnóstico"
# (nothing stores the failure reason; prev_translation is reused as a dumping place)
def test_failure_reason_is_stored_in_its_own_field(setup, monkeypatch):
    c, _, _ = setup
    bam = _failed_bam(c, monkeypatch, target="en")
    assert any("error" in k and "boom" in str(v) for k, v in bam.items())


# Fase 2.3: "Registrar corretamente o motor utilizado" (failed region keeps engine None: scanner.py:403-405 never sets it)
def test_failed_region_records_the_engine_that_was_tried(setup, monkeypatch):
    c, _, _ = setup
    _providers(monkeypatch, fail_on=("bam", "Bam"))
    bid, _ = run_batch(c, scan_only=True)
    out = _translate(c, bid)
    bam = {r["text"]: r for r in out["regions"]}["BAM"]
    assert bam["translate"] == "failed" and bam["engine"] is not None


# Fase 2.2 / 2.5: engine "argos", source "auto" (or "en") with Korean mixed in: translator.py:194-203 only falls back
# online when ALL lines fail offline; partial failures stay None and nothing is sent online.
def test_mixed_chapter_offline_failures_go_online_not_lost(monkeypatch):
    class FakeLocal:
        def translate(self, texts, model_id, *, context=True, glossary=None):
            out = [None if "가" in t else f"PT[{t}]" for t in texts]
            return out, sum(v is None for v in out)

    t = mt.Translator(local=FakeLocal(), glossary=None, external=None)
    monkeypatch.setattr(local_mt, "ENGINE_MODELS", {"argos": "argos-en-pb"})
    online = []
    monkeypatch.setattr(t, "_translate_online", lambda texts, s, tg, g=None: online.append(list(texts)) or
                        {"translations": [f"ON[{x}]" for x in texts], "failed": 0, "engine": "online", "provider": "g"})
    out = t.translate(["Where is my sword?", "같이 가자"], source="auto", target="pt-BR", engine="argos")
    assert out["translations"] == ["PT[Where is my sword?]", "ON[같이 가자]"]


# Fase 2.5: "mensagens que indiquem a causa real": failed>0 must always come with a reason (UI falls back to the
# misleading 'not English for an offline engine?' at store/plugins/translation/regions-panel.js:475 when warning is empty)
def test_partial_offline_failure_has_a_real_reason(monkeypatch):
    class FakeLocal:
        def translate(self, texts, model_id, *, context=True, glossary=None):
            return [f"PT[{texts[0]}]", None], 1

    t = mt.Translator(local=FakeLocal(), glossary=None, external=None)
    monkeypatch.setattr(local_mt, "ENGINE_MODELS", {"argos": "argos-en-pb"})
    out = t.translate(["Hello", "Hmm"], source="en", target="pt-BR", engine="argos")
    assert out["failed"] == 1 and out.get("warning")


def test_lines_from_caseless_languages_start_with_a_capital(monkeypatch):
    """Chinese/Japanese/Korean have no case; engines often answer "oh?" / "certo!" in lower case."""
    from toonix.core import translator as mt
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: ({"哦？": "oh?", "對！": "…certo!", "Hi": "olá"}[text], s))
    out = mt.Translator(providers=("google",)).translate(["哦？", "對！", "Hi"], "auto", "pt-BR", "online")
    assert out["translations"] == ["Oh?", "…Certo!", "olá"]          # a source with case keeps the engine's choice
