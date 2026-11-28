"""Toonix Translation Memory: learns from human edits / accepted proposals, reuses whole lines per project."""
from toonix.core import translator as mt
from toonix.core.translation_memory import TranslationMemory

from .test_scanner import run_batch, setup  # noqa: F401  (setup = shared fixture)


def test_memory_core(tmp_path):
    tm = TranslationMemory(tmp_path / "tm.json")
    assert tm.record("p1", "pt-BR", "HELLO  there!", "") is None              # empty translation: nothing learned
    e = tm.record("p1", "pt-BR", "HELLO  there!", "Olá, você!")
    assert tm.lookup("p1", "pt-BR", ["hello there!", "Bye", "Hello there!"]) == ["Olá, você!", None, "Olá, você!"]
    assert tm.lookup("p2", "pt-BR", ["hello there!"]) == [None]                # other project: separate memory
    assert tm.lookup("p1", "es", ["hello there!"]) == [None]                   # other language
    tm.record("p1", "pt-BR", "Hello there!", "Oi, você!")
    tm.record("p1", "pt-BR", "Hello there!", "Oi, você aí!", merge=True)       # same edit, next keystroke
    again = TranslationMemory(tmp_path / "tm.json")                            # persisted
    [entry] = again.list("p1")
    assert entry["translation"] == "Oi, você aí!" and [h["translation"] for h in entry["history"]] == ["Olá, você!"]
    again.update(e["id"], approved=False)
    assert again.lookup("p1", "pt-BR", ["Hello there!"]) == [None]             # not approved: not reused
    again.update(e["id"], translation="Olá!", approved=True)
    assert again.lookup("p1", "pt-BR", ["Hello there!"]) == ["Olá!"] and again.list(query="olá")
    again.delete(e["id"])
    assert again.list() == []


def test_human_edit_is_learned_and_reused_without_calling_the_translator(setup, monkeypatch):
    c, det, reads = setup
    calls = []

    def provider(text, s, t):
        calls.append(text)
        return f"PT[{text}]", "en"
    monkeypatch.setitem(mt.PROVIDERS, "google", provider)
    bid, _ = run_batch(c, scan_only=True)
    out = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "online"}).json()
    assert out["from_memory"] == 0 and calls
    assert c.get("/api/translation-memory").json()["entries"] == []            # plain AI output is not learned
    hello = next(r for r in out["regions"] if r.get("text") == "HELLO THERE!")
    c.patch(f"/api/batches/{bid}/pages/1/regions/{hello['id']}", json={"translation": "OLÁ, PESSOAL!"})
    [entry] = c.get("/api/translation-memory").json()["entries"]
    assert entry["source"] == "HELLO THERE!" and entry["translation"] == "OLÁ, PESSOAL!" and entry["project"] is None
    calls.clear()
    c.app.state.translator._cache.clear()
    page2 = c.post(f"/api/batches/{bid}/pages/2/regions/translate", json={"engine": "online"}).json()
    reused = next(r for r in page2["regions"] if r.get("text") == "HELLO THERE!")
    assert page2["from_memory"] == 1 and reused["translation"] == "OLÁ, PESSOAL!" and reused["engine"] == "memory"
    assert "HELLO THERE!" not in " ".join(calls)                               # only the other line went out
    proposal = c.post(f"/api/batches/{bid}/pages/2/regions/translate",
                      json={"engine": "online", "ids": [reused["id"]], "as_proposal": True}).json()
    assert proposal["from_memory"] == 0                                        # asking for a new suggestion skips memory
    c.post(f"/api/batches/{bid}/pages/2/regions/{reused['id']}/proposal/accept")
    [entry] = c.get("/api/translation-memory").json()["entries"]
    assert entry["origin"] == "accepted" and entry["history"][0]["translation"] == "OLÁ, PESSOAL!"
    assert c.patch(f"/api/translation-memory/{entry['id']}", json={"approved": "yes"}).status_code == 422
    assert c.patch(f"/api/translation-memory/{entry['id']}", json={"translation": " "}).status_code == 422
    assert c.delete(f"/api/translation-memory/{entry['id']}").json()["deleted"] is True
    assert c.delete(f"/api/translation-memory/{entry['id']}").status_code == 404


def test_unreadable_memory_file_is_never_overwritten(tmp_path, monkeypatch):
    from toonix.core import translation_memory as tmod
    path = tmp_path / "tm.json"
    TranslationMemory(path).record(None, "pt-BR", "Hello", "Olá")
    before = path.read_bytes()

    def locked(p, attempts=40):
        raise PermissionError(13, "Acesso negado")
    monkeypatch.setattr(tmod, "read_text_retry", locked)
    tm = TranslationMemory(path)
    for call in (lambda: tm.record(None, "pt-BR", "Bye", "Tchau"), lambda: tm.lookup(None, "pt-BR", ["Hello"])):
        try:
            call()
            raise AssertionError("must raise")
        except PermissionError:
            pass
    assert path.read_bytes() == before                                       # nothing learned was lost
    monkeypatch.undo()
    assert tm.lookup(None, "pt-BR", ["Hello"]) == ["Olá"]                    # readable again: works, nothing cached
    assert tm.record(None, "pt-BR", "Long", "x" * 2001) is None             # never stored cut off


def test_memory_shared_within_a_series(tmp_path):
    tm = TranslationMemory(tmp_path / "tm.json")
    tm.record("ch1", "pt-BR", "Hunter!", "Caçador!")
    tm.record("ch2", "pt-BR", "Hunter!", "Caçadora!")
    tm.record("ch2", "pt-BR", "Gate", "Portal")
    assert tm.lookup("ch3", "pt-BR", ["Hunter!", "Gate"]) == [None, None]                       # no series: separate
    assert tm.lookup("ch3", "pt-BR", ["Hunter!", "Gate"], related=["ch2", "ch1"]) == ["Caçadora!", "Portal"]
    assert tm.lookup("ch3", "pt-BR", ["Hunter!"], related=["ch1", "ch2"]) == ["Caçador!"]       # order = preference
    tm.record("ch3", "pt-BR", "Hunter!", "Caçador")
    assert tm.lookup("ch3", "pt-BR", ["Hunter!"], related=["ch1", "ch2"]) == ["Caçador"]        # own line wins


def test_series_links_projects_and_their_memory(setup, monkeypatch):
    c, det, reads = setup
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: (f"PT[{text}]", "en"))
    ids = [c.post("/api/projects", json={"name": f"ch{i}"}).json()["project"]["id"] for i in (1, 2, 3)]
    one = c.post(f"/api/projects/{ids[0]}/series", json={"series": " Solo  Hunter\n"}).json()["project"]
    assert one["series"] == "Solo  Hunter"
    c.post(f"/api/projects/{ids[1]}/series", json={"series": "solo  hunter"})               # case ignored
    c.post(f"/api/projects/{ids[2]}/series", json={"series": "Other"})
    assert {p["id"]: p.get("series") for p in c.get("/api/projects").json()["projects"]}[ids[1]] == "solo  hunter"

    batches = c.app.state.regions.batches
    first, _ = run_batch(c, scan_only=True)
    batches.get(first).project_id = ids[0]
    out = c.post(f"/api/batches/{first}/pages/1/regions/translate", json={"engine": "online"}).json()
    hello = next(r for r in out["regions"] if r.get("text") == "HELLO THERE!")
    c.patch(f"/api/batches/{first}/pages/1/regions/{hello['id']}", json={"translation": "OLÁ, CAÇADOR!"})

    def reuse(project):
        bid, _ = run_batch(c, scan_only=True)
        batches.get(bid).project_id = project
        c.app.state.translator._cache.clear()
        regions = c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "online"}).json()["regions"]
        return next(r for r in regions if r.get("text") == "HELLO THERE!")["translation"]
    assert reuse(ids[1]) == "OLÁ, CAÇADOR!"                     # next chapter of the series
    assert reuse(ids[2]) != "OLÁ, CAÇADOR!"                     # another series never gets it

    copy = c.post(f"/api/projects/{ids[0]}/duplicate", json={}).json()["project"]
    assert copy["series"] == "Solo  Hunter"
    assert "series" not in c.post(f"/api/projects/{ids[1]}/series", json={"series": "  "}).json()["project"]
    assert reuse(ids[1]) != "OLÁ, CAÇADOR!"                     # left the series: memory separate again
    assert c.post("/api/projects/nope/series", json={"series": "x"}).status_code == 404


def test_examples_pick_approved_lines_that_share_words(tmp_path):
    tm = TranslationMemory(tmp_path / "tm.json")
    tm.record("ch1", "pt-BR", "The Shadow Monarch rises", "O Monarca das Sombras se ergue")
    tm.record("ch1", "pt-BR", "Shadow soldiers, attack!", "Soldados das sombras, ataquem!")
    tm.record("ch1", "pt-BR", "I am hungry", "Estou com fome")                       # no shared word
    tm.record("ch1", "es", "Shadow Monarch", "Monarca de las Sombras")               # other language
    off = tm.record("ch1", "pt-BR", "Monarch of shadows", "Monarca das sombras")
    tm.update(off["id"], approved=False)                                             # not approved
    tm.record("other", "pt-BR", "Shadow Monarch!", "Rei Sombrio!")                   # not in the series
    texts = ["Is that the SHADOW MONARCH?", "Shadow soldiers, attack!"]
    got = tm.examples("ch2", "pt-BR", texts, related=["ch1"])
    assert got == [{"original": "The Shadow Monarch rises", "translation": "O Monarca das Sombras se ergue"}]
    assert tm.examples("ch2", "pt-BR", texts) == []                                 # no series: nothing
    assert tm.examples("ch2", "pt-BR", ["?!"], related=["ch1"]) == []               # no words: nothing
    for i in range(12):
        tm.record("ch1", "pt-BR", f"Shadow line number{chr(97 + i)}", f"Linha {i}")
    assert len(tm.examples("ch2", "pt-BR", ["shadow"], related=["ch1"])) == 8       # capped
    assert sum(len(e["original"]) + len(e["translation"])
               for e in tm.examples("ch2", "pt-BR", ["shadow"], related=["ch1"], max_chars=60)) <= 60


def test_series_shares_the_glossary_saved_in_other_chapters(setup, monkeypatch):
    c, det, reads = setup
    sent = []
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda text, s, t: (sent.append(text) or f"PT[{text}]", "en"))
    ids = [c.post("/api/projects", json={"name": n}).json()["project"]["id"] for n in ("ch1", "ch2", "solo")]
    for pid in ids[:2]:
        c.post(f"/api/projects/{pid}/series", json={"series": "Hunters"})
    batches = c.app.state.regions.batches
    first, _ = run_batch(c, scan_only=True)
    batches.get(first).project_id = ids[0]
    c.put(f"/api/batches/{first}/glossary", json={"entries": [{"source": "HELLO", "target": "SALVE"},
                                                            {"source": "BAM", "target": "POW"}]})
    r = c.post(f"/api/projects/{ids[0]}/save", json={"batch_id": first, "client": {}, "reason": "test"})
    assert r.status_code == 200, r.text

    def translated(project, own=None):
        bid, _ = run_batch(c, scan_only=True)
        batches.get(bid).project_id = project
        if own:
            c.put(f"/api/batches/{bid}/glossary", json={"entries": own})
        c.app.state.translator._cache.clear()
        sent.clear()
        c.post(f"/api/batches/{bid}/pages/1/regions/translate", json={"engine": "online"})
        return " ".join(sent)
    assert "SALVE" in translated(ids[1]) and "POW" in translated(ids[1])          # next chapter of the series
    mine = translated(ids[1], own=[{"source": "HELLO", "target": "OI"}])
    assert "OI" in mine and "SALVE" not in mine and "POW" in mine                  # the chapter's own term wins
    other = translated(ids[2])
    assert "SALVE" not in other and "POW" not in other                             # other series: nothing
