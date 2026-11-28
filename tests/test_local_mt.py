"""Offline translation: model store (download/verify/extract), glossary, sentence handling, API.
The real models are not needed: downloads use file:// URLs and the engine is faked."""
import hashlib
import io
import json
import threading
import zipfile

import pytest

from toonix.core import local_mt
from toonix.core.local_mt import Glossary, LocalTranslator, ModelFile, ModelSpec, ModelStore, needs_context, split_sentences


def _spec_for(path, archive=False, sha=None, model_id="argos-en-pb"):
    data = path.read_bytes()
    return ModelSpec(id=model_id, engine="argos" if archive else "opus", label="Test", description="", source="en", target="pt-BR",
                     files=(ModelFile(path.name, path.as_uri(), len(data), sha or hashlib.sha256(data).hexdigest()),),
                     license="test", homepage="", archive=archive, disk_mb=1, context=not archive)


def _argos_zip(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("translate-en_pb-1_9/model/model.bin", b"bin")
        zf.writestr("translate-en_pb-1_9/model/config.json", "{}")
        zf.writestr("translate-en_pb-1_9/sentencepiece.model", b"spm")
        zf.writestr("translate-en_pb-1_9/metadata.json", "{}")
        zf.writestr("translate-en_pb-1_9/stanza/en/tokenize/ewt.pt", b"x" * 1000)     # not needed: skipped
        zf.writestr("translate-en_pb-1_9/../evil.txt", b"x")                          # path traversal: skipped
    path = tmp_path / "translate-en_pb-1_9.argosmodel"
    path.write_bytes(buf.getvalue())
    return path


def _wait(store, model_id):
    for _ in range(200):
        st = store.status(model_id)
        if st["installed"] or (st["download"] and st["download"]["state"] == "error"):
            return st
        threading.Event().wait(0.02)   # not time.sleep: a test may patch local_mt.time.sleep, the same function
    raise AssertionError("download did not finish")


def test_install_argos_package_without_stanza(tmp_path, monkeypatch):
    spec = _spec_for(_argos_zip(tmp_path), archive=True)
    monkeypatch.setitem(local_mt.MODELS, spec.id, spec)
    store = ModelStore(tmp_path / "models")
    assert store.status(spec.id)["installed"] is False
    store.install(spec.id)
    st = _wait(store, spec.id)
    assert st["installed"], st
    folder = store.folder(spec.id)
    assert (folder / "model" / "model.bin").read_bytes() == b"bin"
    assert (folder / "sentencepiece.model").exists()
    assert not (folder / "stanza").exists() and not (tmp_path / "models" / "evil.txt").exists()
    assert not list((tmp_path / "models").glob(".tmp-*"))
    store.remove(spec.id)
    assert not folder.exists()


def test_checksum_mismatch_installs_nothing(tmp_path, monkeypatch):
    path = tmp_path / "model.bin"
    path.write_bytes(b"tampered")
    spec = _spec_for(path, sha="0" * 64)
    monkeypatch.setitem(local_mt.MODELS, spec.id, spec)
    store = ModelStore(tmp_path / "models")
    store.install(spec.id)
    st = _wait(store, spec.id)
    assert st["installed"] is False and "checksum" in st["download"]["error"]
    assert not store.folder(spec.id).exists() and not list((tmp_path / "models").glob(".tmp-*"))


def test_transient_network_error_is_retried(tmp_path, monkeypatch):
    path = tmp_path / "model.bin"
    path.write_bytes(b"model-bytes")
    spec = _spec_for(path)
    monkeypatch.setitem(local_mt.MODELS, spec.id, spec)
    monkeypatch.setattr(local_mt.time, "sleep", lambda s: None)
    real, calls = local_mt.urllib.request.urlopen, []

    def flaky(request, timeout=None):          # the CDN host fails to resolve once, then works
        calls.append(1)
        if len(calls) == 1:
            raise local_mt.urllib.error.URLError("getaddrinfo failed")
        return real(request, timeout=timeout)
    monkeypatch.setattr(local_mt.urllib.request, "urlopen", flaky)
    store = ModelStore(tmp_path / "models")
    store.install(spec.id)
    st = _wait(store, spec.id)
    assert st["installed"] and len(calls) == 2 and st["download"]["done"] == len(b"model-bytes")


def test_sentence_split_and_context_gate():
    assert split_sentences("Hurry up! We're running out of time!") == ["Hurry up!", "We're running out of time!"]
    assert split_sentences("You brat... How dare you!") == ["You brat...", "How dare you!"]
    assert split_sentences("Wait... what?") == ["Wait... what?"]                 # no capital after: one sentence
    assert needs_context("It's broken.") and needs_context("She is badly hurt.")
    assert not needs_context("Level up!") and not needs_context("The dungeon gate has opened.")


def test_glossary_case_insensitive_longest_first(tmp_path):
    g = Glossary(tmp_path / "g.json")
    g.replace_all([{"source": "Demon", "target": "Demônio"}, {"source": "Heavenly Demon", "target": "Demônio Celestial"},
                   {"source": "", "target": "x"}, {"source": "demon", "target": "dup"}])
    assert [e["source"] for e in g.entries] == ["Demon", "Heavenly Demon"]
    text, inserted = g.apply("The power of the heavenly demon and a demon.")
    assert text == "The power of the Demônio Celestial and a Demônio."
    assert Glossary(tmp_path / "g.json").entries == g.entries                     # persisted
    masked, tokens = g.apply("A heavenly demon.", placeholders=True)
    assert masked == "A TX0Q." and tokens == {"TX0Q": "Demônio Celestial"}


class FakeEngine:
    """Upper-cases nothing, prefixes PT: and tags context calls, like a model would translate."""
    def __init__(self, spec):
        self.spec = spec
        self.calls = []

    def translate(self, sentences):
        self.calls.append(list(sentences))
        return [f"PT:{s}" for s in sentences]

    def translate_after(self, prev_src, prev_tr, sentence):
        return f"CTX:{sentence}"


def _local(tmp_path, monkeypatch, context=True):
    spec = ModelSpec(id="m", engine="opus", label="m", description="", source="en", target="pt-BR", files=(), license="",
                     homepage="", context=context)
    monkeypatch.setitem(local_mt.MODELS, "m", spec)
    lt = LocalTranslator(ModelStore(tmp_path / "models"), Glossary(tmp_path / "g.json"))
    fake = FakeEngine(spec)
    monkeypatch.setattr(lt, "engine", lambda model_id: fake)
    return lt, fake


def test_local_translate_caps_sentences_context_and_non_english(tmp_path, monkeypatch):
    lt, fake = _local(tmp_path, monkeypatch)
    out, failures = lt.translate(["WHERE IS MY SWORD? IT'S BROKEN.", "", "안녕하세요", "Level up!"], "m", context=True)
    # caps -> sentence case for the model, result upper-cased; one batch for every sentence
    assert fake.calls[0] == ["Where is my sword?", "It's broken.", "Level up!"]
    assert out[0] == "PT:WHERE IS MY SWORD? CTX:IT'S BROKEN."           # "It's" points back: context used
    assert out[1] == "" and out[2] is None and failures == 1
    assert out[3] == "PT:Level up!"                                        # no back-reference: plain


def test_context_disabled_for_engine_without_it(tmp_path, monkeypatch):
    lt, _ = _local(tmp_path, monkeypatch, context=False)
    out, _ = lt.translate(["Where is my sword?", "It's broken."], "m", context=True)
    assert out == ["PT:Where is my sword?", "PT:It's broken."]


def test_api_engines_install_flow_and_errors(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from tests.helpers import FakeDetector
    from toonix.api.app import create_app
    from toonix.config import Settings
    from toonix.core.inpaint import OpenCVInpainter
    from toonix.core.pipeline import CleaningPipeline
    monkeypatch.setenv("TOONIX_TRANSLATE_MODELS_DIR", str(tmp_path / "mt"))
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(FakeDetector(), None, OpenCVInpainter()))) as c:
        engines = c.get("/api/translate/engines").json()
        ids = [e["id"] for e in engines["engines"]]
        assert ids == ["online", "argos", "opus-light", "opus-big"]
        argos = engines["engines"][1]
        assert argos["model"]["download_bytes"] == 66179201 and argos["model"]["installed"] is False
        r = c.post("/api/translate", json={"texts": ["Hello"], "engine": "argos"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "model_not_installed"
        assert r.json()["error"]["details"]["model"]["id"] == "argos-en-pb"           # the client shows the size from here
        # Offline models only do English -> pt-BR: another source/target goes to the online engine
        # (labelled `fallback`) instead of failing and leaving the old translation in place.
        from toonix.core.translator import Translator
        seen = []

        def fake_online(self, texts, source, target, glossary=None):
            seen.append((source, target))
            return {"translations": [f"[{target}] {t}" for t in texts], "detected": "en", "detected_name": "English",
                    "target": target, "provider": "fake", "failed": 0, "engine": "online"}
        monkeypatch.setattr(Translator, "_translate_online", fake_online)
        r = c.post("/api/translate", json={"texts": ["Hello"], "engine": "argos", "source": "ko"})
        assert r.status_code == 200 and r.json()["fallback"] == "argos"
        r = c.post("/api/translate", json={"texts": ["Hello"], "engine": "argos", "target": "es"})
        assert r.status_code == 200 and r.json()["translations"] == ["[es] Hello"] and r.json()["fallback"] == "argos"
        assert seen == [("ko", "pt-BR"), ("auto", "es")]
        assert c.post("/api/translate", json={"texts": ["Hello"], "engine": "nope"}).status_code == 422
        assert c.post("/api/translate/models/nope/install").status_code == 404
        saved = c.put("/api/translate/glossary", json={"entries": [{"source": "Murim", "target": "Murim"}]}).json()
        assert saved["entries"] == [{"source": "Murim", "target": "Murim", "note": ""}]
        assert c.get("/api/translate/glossary").json()["entries"] == saved["entries"]
        assert json.loads((tmp_path / "data" / "translate-glossary.json").read_text(encoding="utf-8")) == saved["entries"]
        # note field is kept round-trip
        n = c.put("/api/translate/glossary", json={"entries": [{"source": "Dungeon", "target": "Masmorra", "note": "RPG"}]}).json()
        assert n["entries"][0]["note"] == "RPG"
        # import (merge + dedupe) from CSV, then export
        csv = b"source,target,note\nHunter,Ca\xc3\xa7ador,job\nDungeon,Outro"
        r = c.post("/api/translate/glossary/import?merge=true&filename=g.csv", content=csv).json()
        assert r["added"] == 1 and r["skipped"] == 1                         # Dungeon already present -> skipped
        assert {e["source"] for e in r["entries"]} == {"Dungeon", "Hunter"}
        assert next(e for e in r["entries"] if e["source"] == "Hunter")["target"] == "Caçador"
        # TXT with "=" and JSON object
        assert c.post("/api/translate/glossary/import?merge=false&filename=g.txt",
                      content="Shadow Monarch = Monarca das Sombras".encode()).json()["entries"] == [{"source": "Shadow Monarch", "target": "Monarca das Sombras", "note": ""}]
        assert c.post("/api/translate/glossary/import?merge=false&filename=g.json", content=b'{"Hunter":"Cacador"}').json()["added"] == 1
        assert c.post("/api/translate/glossary/import?filename=bad.json", content=b"not json").status_code == 422
        export = c.get("/api/translate/glossary/export?format=csv")
        assert export.status_code == 200 and "Hunter" in export.text and "source,target,note" in export.text


def test_links_keep_case_and_are_not_glossary_targets(tmp_path, monkeypatch):
    lt, fake = _local(tmp_path, monkeypatch)
    lt.glossary.replace_all([{"source": "ArcaneScans", "target": "ArcaneScans"}])
    out, _ = lt.translate(["JOIN ARCANESCANS ON DISCORD https://dsc.gg/arcanescans"], "m")
    assert fake.calls[-1] == ["Join ArcaneScans on discord https://dsc.gg/arcanescans"]
    assert out[0] == "PT:JOIN ARCANESCANS ON DISCORD https://dsc.gg/arcanescans"


def test_english_balloons_in_a_korean_chapter_use_offline_and_online_failure_is_explained(tmp_path, monkeypatch):
    """Regression: a Korean/Japanese/Chinese source with an English balloon used the ONLINE engine for it; when the
    online call failed, the line came back as 'not English for an offline engine?' with no real reason."""
    from toonix.core.translator import Translator, TranslationError
    t = Translator(local=None, glossary=None, external=None)
    calls = {"local": [], "online": []}

    class FakeLocal:
        def translate(self, texts, model_id, *, context=True, glossary=None):
            calls["local"].append((list(texts), model_id))
            return [f"PT[{x}]" for x in texts], 0

    t.local = FakeLocal()
    monkeypatch.setattr(local_mt, "ENGINE_MODELS", {"argos": "argos-en-pb"})

    def online(texts, source, target, glossary=None):
        calls["online"].append((list(texts), source))
        raise TranslationError("Google: connection reset")
    monkeypatch.setattr(t, "_translate_online", online)

    out = t.translate(["ARE OKAY? YOU", "같이 가자", "Where is my sword?"], source="ko", target="pt-BR", engine="argos")
    assert calls["local"] == [(["ARE OKAY? YOU", "Where is my sword?"], "argos-en-pb")]     # English: offline
    assert calls["online"] == [(["같이 가자"], "ko")]                                         # Korean: online
    assert out["translations"][0] == "PT[ARE OKAY? YOU]" and out["translations"][2] == "PT[Where is my sword?]"
    assert out["translations"][1] is None and out["failed"] == 1
    assert "connection reset" in out["warning"]                                              # the real reason
    assert out["engine"] == "argos"
