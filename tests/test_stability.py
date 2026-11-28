"""Stability: translate again with another language, repeated AI cleaning, undo/redo, no stale results."""
import threading
import time

import cv2
import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from toonix.core import translator as mt  # noqa: E402

from .test_scanner import LETTERS, run_batch, setup  # noqa: E402,F401  (setup = shared fixture)

decode = lambda b: cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)  # noqa: E731


def _providers(monkeypatch, fail_on=()):
    def fake(text, source, target):
        if any(bad in text for bad in fail_on):
            raise mt.TranslationError("boom")
        return f"{target}[{text}]", "en"
    monkeypatch.setitem(mt.PROVIDERS, "google", fake)
    monkeypatch.setitem(mt.PROVIDERS, "mymemory", fake)


def _translate(c, bid, page=1, **body):
    body.setdefault("engine", "online")
    body.setdefault("target", "pt-BR")
    out = c.post(f"/api/batches/{bid}/pages/{page}/regions/translate", json=body).json()
    # ALL-CAPS lettering is translated in normal case and put back in caps: compare ignoring case
    for r in out.get("regions", []):
        r["translation"] = r["translation"].lower() if r.get("translation") else r.get("translation")
    return out


# ---- translation -------------------------------------------------------------------------------
def test_new_target_language_is_used_at_once_and_original_is_kept(setup, monkeypatch):
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    first = _translate(c, bid)
    assert [r["translation"] for r in first["regions"]] == ["pt-br[hello there!]", "pt-br[bam]"]
    assert {r["translation_target"] for r in first["regions"]} == {"pt-BR"}
    # the chapter report knows these translations are old for English
    pages = c.get(f"/api/batches/{bid}/regions/summary?target=en").json()["pages"]
    assert pages[0]["outdated"] == 2
    assert c.get(f"/api/batches/{bid}/regions/summary?target=pt-BR").json()["pages"][0]["outdated"] == 0
    # change the language (offline engine selected: it cannot do English, so it must fall back, not fail)
    second = _translate(c, bid, engine="argos", target="en")
    assert [r["translation"] for r in second["regions"]] == ["en[hello there!]", "en[bam]"]
    assert second["fallback"] == "argos"
    assert [r["text"] for r in second["regions"]] == ["HELLO THERE!", "BAM"]        # originals untouched
    assert len(reads) == 2                                                            # no OCR again
    assert c.get(f"/api/batches/{bid}/regions/summary?target=en").json()["pages"][0]["outdated"] == 0
    assert c.get(f"/api/batches/{bid}/regions/summary?target=pt-BR").json()["pages"][0]["outdated"] == 2
    # and back: the same project translates again, nothing to recreate
    third = _translate(c, bid)
    assert [r["translation"] for r in third["regions"]] == ["pt-br[hello there!]", "pt-br[bam]"]


def test_failed_retranslation_keeps_old_translation_but_never_as_current_language(setup, monkeypatch):
    # Rule 2.3: a failure never erases/moves a valid translation; it only records the reason. The old line stays
    # labelled with ITS target (pt-BR), so it is never shown as the current (en) one: the chapter report counts it outdated.
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    _translate(c, bid)
    _providers(monkeypatch, fail_on=("bam", "Bam"))
    again = _translate(c, bid, target="en")
    by_text = {r["text"]: r for r in again["regions"]}
    assert by_text["HELLO THERE!"]["translation"] == "en[hello there!]"
    bam = by_text["BAM"]
    assert bam["translation"].lower() == "pt-br[bam]" and bam["translation_target"] == "pt-BR"
    assert bam["translate"] == "translated" and "boom" in bam["translate_error"] and "prev_translation" not in bam
    assert c.get(f"/api/batches/{bid}/regions/summary?target=en").json()["pages"][0]["outdated"] == 1
    _providers(monkeypatch)
    ok = _translate(c, bid, target="en")          # a later success clears the error
    assert "translate_error" not in {r["text"]: r for r in ok["regions"]}["BAM"]


def test_all_online_failing_marks_regions_failed_without_error_status(setup, monkeypatch):
    c, det, reads = setup
    _providers(monkeypatch, fail_on=("",))
    bid, _ = run_batch(c, scan_only=True)
    out = _translate(c, bid)
    assert out["failed"] == 2 and out["warning"] and {r["translate"] for r in out["regions"]} == {"failed"}
    assert all(r["translation"] == "" and r["translate_error"] for r in out["regions"])


def test_error_looking_answer_is_not_saved_as_translation(setup, monkeypatch):
    c, det, reads = setup
    monkeypatch.setitem(mt.PROVIDERS, "google", lambda t, s, g: ("nvidia: 401 invalid key", "en"))
    bid, _ = run_batch(c, scan_only=True)
    out = _translate(c, bid)
    assert out["translated"] == 0 and {r["translate"] for r in out["regions"]} == {"failed"}
    assert all(r["translation"] == "" for r in out["regions"])


def test_retranslate_can_keep_hand_edited_lines(setup, monkeypatch):
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    first = _translate(c, bid)
    rid = first["regions"][0]["id"]
    c.patch(f"/api/batches/{bid}/pages/1/regions/{rid}", json={"translation": "my own line"})
    assert c.get(f"/api/batches/{bid}/regions/summary").json()["pages"][0]["edited"] == 1
    again = _translate(c, bid, target="en", keep_edited=True)
    by_id = {r["id"]: r for r in again["regions"]}
    assert by_id[rid]["translation"] == "my own line"
    assert [r["translation"] for r in again["regions"] if r["id"] != rid] == ["en[bam]"]
    forced = _translate(c, bid, target="en")                       # without keep_edited it is replaced
    assert {r["id"]: r for r in forced["regions"]}[rid]["translation"] == "en[hello there!]"


# ---- AI cleaning: repeat, undo, redo, other pages ---------------------------------------------------
def _reconstruct(c, bid, page, x, y, size=24):
    r = c.post(f"/api/batches/{bid}/pages/{page}/reconstruct", json={"strokes": [{"size": size, "points": [[x, y], [x + 40, y]]}]})
    assert r.status_code == 200, r.text
    return r.json()


def _page(c, bid, n):
    return c.get(f"/api/batches/{bid}/pages/{n}").content


def test_ai_cleaner_can_run_many_times_undo_redo_and_other_pages(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=False)
    start = [_page(c, bid, 1), _page(c, bid, 2)]
    versions = [start[0]]
    spots = [(40, 40), (40, 400), (300, 520), (40, 40), (200, 560)]        # includes the same spot twice
    for x, y in spots:
        out = _reconstruct(c, bid, 1, x, y)
        versions.append(_page(c, bid, 1))
        assert out["history"] == len(versions) - 1
    assert len(set(versions)) >= 2
    # another page works at once, with its own history
    _reconstruct(c, bid, 2, 40, 40)
    assert _page(c, bid, 2) != start[1]
    assert c.get(f"/api/batches/{bid}/pages/1").content == versions[-1]
    # undo everything, one by one, each step returns EXACTLY the previous version
    for expected in reversed(versions[:-1]):
        assert c.post(f"/api/batches/{bid}/pages/1/undo").status_code == 200
        assert _page(c, bid, 1) == expected
    assert c.post(f"/api/batches/{bid}/pages/1/undo").status_code == 409
    # redo everything
    for expected in versions[1:]:
        assert c.post(f"/api/batches/{bid}/pages/1/redo").status_code == 200
        assert _page(c, bid, 1) == expected
    assert c.post(f"/api/batches/{bid}/pages/1/redo").status_code == 409
    # a new edit after an undo drops the redo chain
    c.post(f"/api/batches/{bid}/pages/1/undo")
    _reconstruct(c, bid, 1, 100, 100)
    assert c.post(f"/api/batches/{bid}/pages/1/redo").status_code == 409
    # after all that the tool still works (no state is stuck)
    _reconstruct(c, bid, 1, 120, 300)


def test_undo_also_restores_the_text_free_copy(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=False)
    layer = np.zeros((600, 400, 4), np.uint8)
    cv2.rectangle(layer, (20, 20), (120, 70), (0, 0, 255, 255), -1)
    ok, buf = cv2.imencode(".png", layer)
    assert c.post(f"/api/batches/{bid}/pages/1/typeset", content=buf.tobytes(), headers={"Content-Type": "image/png"}).status_code == 200
    base_with_text = c.get(f"/api/batches/{bid}/pages/1/text-base").content
    _reconstruct(c, bid, 1, 40, 400)                           # edits the page AND its text-free copy
    base_after = c.get(f"/api/batches/{bid}/pages/1/text-base").content
    assert base_after != base_with_text
    c.post(f"/api/batches/{bid}/pages/1/undo")
    assert c.get(f"/api/batches/{bid}/pages/1/text-base").content == base_with_text    # not left edited
    c.post(f"/api/batches/{bid}/pages/1/redo")
    assert c.get(f"/api/batches/{bid}/pages/1/text-base").content == base_after


def test_slow_ai_edit_does_not_freeze_the_rest_of_the_api(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=False)
    pipeline = c.app.state.pipeline
    real_run = pipeline.run

    def slow_run(*a, **k):
        time.sleep(1.5)
        return real_run(*a, **k)
    pipeline.run = slow_run
    worker = threading.Thread(target=lambda: _reconstruct(c, bid, 1, 40, 40))
    worker.start()
    time.sleep(0.3)
    t0 = time.perf_counter()
    assert c.get(f"/api/batches/{bid}").status_code == 200
    assert c.get(f"/api/batches/{bid}/pages/2").status_code == 200
    assert time.perf_counter() - t0 < 0.8            # used to wait for the whole reconstruction
    worker.join()
    pipeline.run = real_run


def test_clean_a_page_again_as_many_times_as_wanted(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)                       # nothing cleaned yet
    original = c.get(f"/api/batches/{bid}/pages/1?original=true").content
    assert _page(c, bid, 1) == original
    r = c.post(f"/api/batches/{bid}/pages/1/reclean", json={})
    assert r.status_code == 200, r.text
    once = _page(c, bid, 1)
    x0, y0, x1, y1 = LETTERS
    before, after = decode(original), decode(once)
    assert (after[y0:y1, x0:x1] < 60).sum() < (before[y0:y1, x0:x1] < 60).sum() * 0.1       # lettering gone
    assert [x["clean"] for x in r.json()["regions"]] == ["cleaned", "cleaned"]
    # again, with other settings: it starts from the ORIGINAL, so the result does not degrade or accumulate
    r2 = c.post(f"/api/batches/{bid}/pages/1/reclean", json={"dilate_px": 10})
    assert r2.status_code == 200 and r2.json()["history"] == 2
    # a manual AI brush edit in between, then another automatic pass, then undo everything
    _reconstruct(c, bid, 1, 40, 40)
    c.post(f"/api/batches/{bid}/pages/1/reclean", json={})
    for _ in range(4):
        assert c.post(f"/api/batches/{bid}/pages/1/undo").status_code == 200
    assert _page(c, bid, 1) == original
    # bad option values are a clean 4xx, not a stuck state
    assert c.post(f"/api/batches/{bid}/pages/1/reclean", json={"dilate_px": 999}).status_code in (400, 422)
    assert c.post(f"/api/batches/{bid}/pages/2/reclean", json={}).status_code == 200


def test_a_page_that_failed_to_clean_can_be_cleaned_again(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=False)
    batch = c.app.state.batches.get(bid)
    batch.outputs[0]["cleaned"] = False                          # what a failed page looks like
    assert c.post(f"/api/batches/{bid}/pages/1/reconstruct", json={"strokes": [{"size": 10, "points": [[5, 5]]}]}).status_code == 400
    assert c.post(f"/api/batches/{bid}/pages/1/reclean", json={}).status_code == 200
    assert batch.outputs[0]["cleaned"] is True
    _reconstruct(c, bid, 1, 40, 40)                              # and the AI brush works on it again


def test_history_endpoint_matches_undo_and_redo(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=False)
    assert c.get(f"/api/batches/{bid}/pages/1/history").json() == {"undo": 0, "redo": 0}
    _reconstruct(c, bid, 1, 40, 40)
    _reconstruct(c, bid, 1, 40, 400)
    c.post(f"/api/batches/{bid}/pages/1/undo")
    assert c.get(f"/api/batches/{bid}/pages/1/history").json() == {"undo": 1, "redo": 1}
    assert c.get(f"/api/batches/{bid}/pages/9/history").status_code == 404



def test_balloon_that_starts_like_a_provider_name_is_still_a_translation():
    from toonix.api.scanner import valid_translation
    assert not valid_translation("NVIDIA: model not available for this key")
    assert valid_translation("Google: procure no Google", original="Google: search it on Google")
    assert not valid_translation("   ") and not valid_translation(None)


# ---- history, proposals, restore, states, chapter state (Phase 2.3 / 6 / 9) ------------------------------
def _base(bid, page=1):
    return f"/api/batches/{bid}/pages/{page}"


def _regs(c, bid, page=1):
    return {r["text"]: r for r in c.get(_base(bid, page) + "/regions").json()["regions"]}


def test_history_on_translate_patch_and_limit(setup, monkeypatch):
    monkeypatch.setattr("toonix.api.scanner.MANUAL_MERGE_SECONDS", 0)      # every PATCH is its own version here
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    _translate(c, bid)
    hello = _regs(c, bid)["HELLO THERE!"]
    assert "history" not in hello and hello["translation_origin"] == "auto"
    rid = hello["id"]
    _translate(c, bid, target="en")                                     # retranslate: old one -> history
    hello = _regs(c, bid)["HELLO THERE!"]
    assert [h["origin"] for h in hello["history"]] == ["auto"] and hello["history"][0]["target"] == "pt-BR"
    assert hello["translation_origin"] == "retranslate"
    bam = _regs(c, bid)["BAM"]
    assert len(bam["history"]) == 1 and bam["history"][0]["translation"].lower() == "pt-br[bam]"   # region B has its own
    c.patch(_base(bid) + f"/regions/{rid}", json={"translation": "Oi 1"})
    r = _regs(c, bid)["HELLO THERE!"]
    assert r["history"][-1]["origin"] == "retranslate" and r["translate"] == "edited" and r["translation_origin"] == "manual"
    for i in range(2, 30):
        c.patch(_base(bid) + f"/regions/{rid}", json={"translation": f"Oi {i}"})
    r = _regs(c, bid)["HELLO THERE!"]
    assert len(r["history"]) == 20 and r["history"][-1]["translation"] == "Oi 28" and r["history"][0]["translation"] == "Oi 9"
    c.patch(_base(bid) + f"/regions/{rid}", json={"translation": "Oi 29"})        # same value: no new item
    assert len(_regs(c, bid)["HELLO THERE!"]["history"]) == 20


def test_prev_translation_is_migrated_and_version_1_file_loads(setup):
    import json
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    c.get(_base(bid) + "/regions")
    path = c.app.state.batches.scan_path(c.app.state.batches.get(bid), 1)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["version"] = 1
    for region in doc["regions"]:
        for key in ("history", "proposal", "translate_error"):
            region.pop(key, None)
    doc["regions"][0]["prev_translation"] = "antiga"
    path.write_text(json.dumps(doc), encoding="utf-8")
    first = c.get(_base(bid) + "/regions").json()["regions"][0]
    assert "prev_translation" not in first
    assert [(h["translation"], h["origin"]) for h in first["history"]] == [("antiga", "auto")]
    assert c.patch(_base(bid) + f"/regions/{first['id']}", json={"translation": "nova"}).status_code == 200
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["version"] == 2 and "prev_translation" not in saved["regions"][0]


def test_proposal_accept_reject_and_restore(setup, monkeypatch):
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    _translate(c, bid)
    hello = _regs(c, bid)["HELLO THERE!"]
    rid, old = hello["id"], hello["translation"]
    _translate(c, bid, ids=[rid], target="en", as_proposal=True, instruction="shorter")
    r = _regs(c, bid)["HELLO THERE!"]
    assert r["translation"] == old and r["translate"] == "review" and "history" not in r
    assert r["proposal"]["origin"] == "ai_suggestion" and r["proposal"]["instruction"] == "shorter"
    assert r["proposal"]["translation"].lower() == "en[hello there!]"
    other = _regs(c, bid)["BAM"]
    assert "proposal" not in other and other["translate"] == "translated"
    rej = c.post(_base(bid) + f"/regions/{rid}/proposal/reject").json()["region"]
    assert "proposal" not in rej and rej["translation"] == old and rej["translate"] == "translated"
    assert c.post(_base(bid) + f"/regions/{rid}/proposal/accept").status_code == 422     # nothing pending
    _translate(c, bid, ids=[rid], target="en", as_proposal=True)
    acc = c.post(_base(bid) + f"/regions/{rid}/proposal/accept").json()["region"]
    assert acc["translation"].lower() == "en[hello there!]" and acc["translate"] == "translated" and "proposal" not in acc
    assert acc["translation_target"] == "en" and [h["translation"] for h in acc["history"]] == [old]
    back = c.post(_base(bid) + f"/regions/{rid}/history/restore", json={"index": 0}).json()["region"]
    assert back["translation"] == old and back["translation_origin"] == "restore"
    assert back["history"][-1]["translation"].lower() == "en[hello there!]"           # redo = restore it again
    assert c.post(_base(bid) + f"/regions/{rid}/history/restore", json={"index": 9}).status_code == 422
    assert c.post(_base(bid) + f"/regions/{rid}/history/restore", json={}).status_code == 422


def test_ignored_is_skipped_and_only_failed_retries_only_failures(setup, monkeypatch):
    c, det, reads = setup
    _providers(monkeypatch, fail_on=("bam", "Bam"))
    bid, _ = run_batch(c, scan_only=True)
    c.post(_base(bid) + "/regions/ocr", json={})
    regs = _regs(c, bid)
    hid = regs["HELLO THERE!"]["id"]
    assert c.patch(_base(bid) + f"/regions/{hid}", json={"ignored": True}).json()["region"]["translate"] == "ignored"
    out = _translate(c, bid)
    by = {r["text"]: r for r in out["regions"]}
    assert by["HELLO THERE!"]["translate"] == "ignored" and by["HELLO THERE!"]["translation"] == ""
    assert by["BAM"]["translate"] == "failed"
    page = c.get(f"/api/batches/{bid}/regions/summary").json()["pages"][0]
    assert page["ignored"] == 1 and page["review"] == 0      # client counts ignored as done, so the page can close
    c.patch(_base(bid) + f"/regions/{hid}", json={"ignored": False})
    assert _regs(c, bid)["HELLO THERE!"]["translate"] == "read"
    _providers(monkeypatch)
    _translate(c, bid, ids=[hid])
    _providers(monkeypatch, fail_on=("bam", "Bam"))
    _translate(c, bid, ids=[hid], target="en")      # HELLO now has history
    before = _regs(c, bid)["HELLO THERE!"]
    _providers(monkeypatch)
    retry = _translate(c, bid, only_failed=True)
    assert retry["translated"] == 1
    after = {r["text"]: r for r in retry["regions"]}
    assert after["BAM"]["translate"] == "translated" and "translate_error" not in after["BAM"]
    assert after["HELLO THERE!"]["translation_at"] == before["translation_at"] and after["HELLO THERE!"]["history"] == before["history"]
    assert _translate(c, bid, only_failed=True)["translated"] == 0           # nothing failed left


def test_chapter_state_default_put_get_and_persist_in_wcu(setup, monkeypatch):
    import io
    import json
    import zipfile
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    url = f"/api/batches/{bid}/chapter-state"
    assert c.get(url).json()["work_mode"] is None and c.get(url).json()["initial_translation_done"] is False
    assert c.put(url, json={"work_mode": "turbo"}).status_code == 422
    assert c.put(url, json={"initial_translation_done": "yes"}).status_code == 422
    put = c.put(url, json={"work_mode": "interactive", "initial_translation_done": True}).json()
    assert put["work_mode"] == "interactive" and c.get(url).json()["initial_translation_done"] is True
    assert c.put(url, json={"work_mode": None}).json()["initial_translation_done"] is True      # partial update
    c.put(url, json={"work_mode": "auto"})
    _translate(c, bid)
    rid = _regs(c, bid)["BAM"]["id"]
    _translate(c, bid, target="en")
    _translate(c, bid, ids=[rid], target="fr", as_proposal=True)
    expected = _regs(c, bid)["BAM"]
    assert expected["history"] and expected["proposal"]
    pid = c.post("/api/projects", json={"name": "hist"}).json()["project"]["id"]
    assert c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": {}}).json()["saved"]
    wcu = c.get(f"/api/projects/{pid}/export").content
    manifest = zipfile.ZipFile(io.BytesIO(wcu)).read("project.wcu.json").decode()
    assert "scan/chapter.json" in manifest and json.loads(manifest)["format_version"] == 1
    imported = c.post("/api/projects/import", content=wcu).json()["project"]
    new = c.post(f"/api/projects/{imported['id']}/open").json()["batch"]["id"]
    assert new != bid
    got = _regs(c, new)["BAM"]
    for key in ("translation", "history", "proposal", "translate", "translation_origin"):
        assert got[key] == expected[key], key
    state = c.get(f"/api/batches/{new}/chapter-state").json()
    assert state["work_mode"] == "auto" and state["initial_translation_done"] is True


def test_concurrent_edits_on_one_page_lose_nothing(setup, monkeypatch):
    monkeypatch.setattr("toonix.api.scanner.MANUAL_MERGE_SECONDS", 0)      # every PATCH is its own version here
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    _translate(c, bid)
    regs = _regs(c, bid)
    errors = []

    def hammer(rid, tag):
        for i in range(8):
            if c.patch(_base(bid) + f"/regions/{rid}", json={"translation": f"{tag}{i}"}).status_code != 200:
                errors.append(tag)

    threads = [threading.Thread(target=hammer, args=(regs[t]["id"], tag)) for t, tag in (("HELLO THERE!", "a"), ("BAM", "b"))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    after = _regs(c, bid)
    assert not errors and after["HELLO THERE!"]["translation"] == "a7" and after["BAM"]["translation"] == "b7"
    assert len(after["HELLO THERE!"]["history"]) == 8 and len(after["BAM"]["history"]) == 8


def test_merge_rescan_keeps_history_proposal_and_error():
    from toonix.core.scanner import merge_rescan
    box = [0, 0, 100, 100]
    old = [{"id": "rold", "box": box, "text_box": box, "source": "auto", "kind": "speech", "detected_kind": "speech",
            "history": [{"translation": "x"}], "proposal": {"translation": "y"}, "translate_error": "boom", "translate": "failed"}]
    new = [{"id": "rnew", "box": box, "text_box": box, "source": "auto", "kind": "speech", "detected_kind": "speech"}]
    merged = merge_rescan(old, new)[0]
    assert merged["id"] == "rold" and merged["history"] and merged["proposal"] and merged["translate_error"] == "boom"


def test_manual_edits_within_two_minutes_are_one_history_version(setup, monkeypatch):
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    _translate(c, bid)
    rid = _regs(c, bid)["HELLO THERE!"]["id"]
    for text in ("O", "Oi", "Oi!"):                       # client debounce: typing saves several times
        c.patch(_base(bid) + f"/regions/{rid}", json={"translation": text})
    r = _regs(c, bid)["HELLO THERE!"]
    assert r["translation"] == "Oi!" and [h["origin"] for h in r["history"]] == ["auto"]      # only the AI version stacked
    r["translation_at"] = 0
    path = c.app.state.batches.scan_path(c.app.state.batches.get(bid), 1)
    import json
    doc = json.loads(path.read_text(encoding="utf-8"))
    for reg in doc["regions"]:
        if reg["id"] == rid:
            reg["translation_at"] = time.time() - 500
    path.write_text(json.dumps(doc), encoding="utf-8")
    c.patch(_base(bid) + f"/regions/{rid}", json={"translation": "Novo"})
    assert [h["origin"] for h in _regs(c, bid)["HELLO THERE!"]["history"]] == ["auto", "manual"]


def test_translate_result_never_overwrites_an_edit_made_during_the_call(setup, monkeypatch):
    c, det, reads = setup
    _providers(monkeypatch)
    bid, _ = run_batch(c, scan_only=True)
    _translate(c, bid)
    regs = _regs(c, bid)
    hid, bid_ = regs["HELLO THERE!"]["id"], regs["BAM"]["id"]
    real = mt.PROVIDERS["google"]

    def slow(text, source, target):
        c.patch(_base(bid) + f"/regions/{hid}", json={"translation": "minha edicao"})
        c.patch(_base(bid) + f"/regions/{bid_}", json={"text": "NOVO"})
        return real(text, source, target)

    monkeypatch.setitem(mt.PROVIDERS, "google", slow)
    monkeypatch.setitem(mt.PROVIDERS, "mymemory", slow)
    c.post(_base(bid) + "/regions/translate", json={"engine": "online", "target": "en", "ids": [hid, bid_]})
    after = {r["id"]: r for r in c.get(_base(bid) + "/regions").json()["regions"]}
    assert after[hid]["translation"] == "minha edicao" and after[hid]["translate"] == "review"
    assert after[hid]["proposal"]["translation"].lower() == "en[hello there!]"
    assert after[bid_]["text"] == "NOVO" and "proposal" not in after[bid_] and after[bid_]["translation_target"] == "pt-BR"


def test_failure_keeps_ignored_and_review_and_summary_ignores_empty_review(setup, monkeypatch):
    c, det, reads = setup
    _providers(monkeypatch, fail_on=("HELLO", "BAM", "Hello", "Bam"))
    bid, _ = run_batch(c, scan_only=True)
    c.post(_base(bid) + "/regions/ocr", json={})
    regs = _regs(c, bid)
    hid, bam = regs["HELLO THERE!"]["id"], regs["BAM"]["id"]
    c.patch(_base(bid) + f"/regions/{hid}", json={"ignored": True})
    c.patch(_base(bid) + f"/regions/{bam}", json={"review": True})
    _translate(c, bid, ids=[hid, bam])
    after = _regs(c, bid)
    assert after["HELLO THERE!"]["translate"] == "ignored" and after["BAM"]["translate"] == "review"
    assert after["HELLO THERE!"]["translate_error"] and after["BAM"]["translate_error"]
    page = c.get(f"/api/batches/{bid}/regions/summary").json()["pages"][0]
    assert page["review"] == 1 and page["translated"] == 0


def test_invalid_history_items_are_dropped_on_load():
    from toonix.core.scanner import migrate_region
    region = {"history": [{"translation": "ok"}, "lixo", {"translation": 5}, None, {"x": 1}]}
    migrate_region(region)
    assert region["history"] == [{"translation": "ok"}]


def test_typeset_doc_lives_on_the_server_and_travels_in_wcu(setup):
    c, det, reads = setup
    bid, _ = run_batch(c, scan_only=True)
    url = f"/api/batches/{bid}/typeset"
    assert c.get(url).json() == {"doc": None}                                   # nothing saved yet
    assert c.put(url, json={"style": {}}).status_code == 422                     # no "pages"
    assert c.put(url, json=[1, 2]).status_code == 422
    doc = {"pages": {"1": {"boxes": [{"id": "b1", "text": "Olá!", "x": 10, "y": 20}], "applied": True}},
           "style": {"font": "Anime Ace"}, "savedAt": 1731400000000}
    assert c.put(url, json=doc).json()["saved"] is True
    assert c.get(url).json()["doc"] == doc
    pid = c.post("/api/projects", json={"name": "typeset"}).json()["project"]["id"]
    assert c.post(f"/api/projects/{pid}/save", json={"batch_id": bid, "client": {}}).json()["saved"]
    imported = c.post("/api/projects/import", content=c.get(f"/api/projects/{pid}/export").content).json()["project"]
    new = c.post(f"/api/projects/{imported['id']}/open").json()["batch"]["id"]
    assert c.get(f"/api/batches/{new}/typeset").json()["doc"] == doc
