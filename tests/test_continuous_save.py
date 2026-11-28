"""Etapa G: salvar/abrir projeto e exportar/importar .wcu preservam o trabalho da pagina continua."""
import json

import pytest

from toonix.core.project_store import WCU_VERSION, ProjectStore


def _region(i, **extra):
    return {"id": i, "box": [10, 20, 100, 80], "text": f"t{i}", "translation": f"x{i}", **extra}


def _scan_v2():
    return {
        0: {"version": 2, "regions": [
            _region(1, history=[{"translation": "a"}, {"translation": "b"}], proposal="p",
                    translation_origin="ai", translation_at=1.5, provider="nvidia"),
            _region(2, y=-30, h=400),                                       # dona: a regiao inteira, y fora da pagina
            _region(3, state="stale", stale=True)]},
        1: {"version": 2, "regions": [_region(2, part_of=2, owner_page=0)]},   # recorte na emenda
        2: {"version": 2, "regions": []},
    }


def _chapter(tmp, scans, outputs=True):
    d = tmp / "chapter"
    for sub in ("inputs", "output", "textbase", "scan"):
        (d / sub).mkdir(parents=True)
    for n, scan in scans.items():
        (d / "inputs" / f"{n:03d}.png").write_bytes(b"\x89PNG-in-%d" % n + bytes(range(256)))
        if outputs:
            (d / "output" / f"{n:03d}.png").write_bytes(b"\x89PNG-out-%d" % n)   # pagina 1 = editada
        (d / "scan" / f"{n:03d}.json").write_text(json.dumps(scan, ensure_ascii=False), encoding="utf-8")
    (d / "scan" / "chapter.json").write_text(
        json.dumps({"work_mode": "continuous", "initial_translation_done": True}), encoding="utf-8")
    return d


def _tree(d):
    return {p.relative_to(d).as_posix(): p.read_bytes()
            for sub in ("inputs", "output", "textbase", "scan") for p in (d / sub).glob("*")}


def _roundtrip(tmp_path, scans):
    store = ProjectStore(tmp_path / "projects")
    src = _chapter(tmp_path, scans)
    pid = store.create("cont")["id"]
    store.save(pid, chapter_dir=src, chapter={"name": "c"}, client={"zoom": 2}, blocking=True)
    # 1) abrir projeto salvo
    opened = tmp_path / "opened"
    store.materialize(pid, opened)
    # 2) exportar .wcu e importar em outro armazenamento
    wcu = store.export_wcu(pid, tmp_path / "p.wcu")
    other = ProjectStore(tmp_path / "other")
    pid2 = other.import_wcu(wcu.read_bytes())["id"]
    imported = tmp_path / "imported"
    _, manifest = other.materialize(pid2, imported)
    return src, opened, imported, manifest


def test_save_open_export_import_preserve_everything(tmp_path):
    src, opened, imported, manifest = _roundtrip(tmp_path, _scan_v2())
    original = _tree(src)
    assert "scan/chapter.json" in original and "scan/002.json" in original
    for copy in (opened, imported):
        assert _tree(copy) == original                      # bytes identicos (inputs, output, scan, chapter.json)
    scan1 = json.loads((imported / "scan" / "001.json").read_text(encoding="utf-8"))
    assert scan1["regions"][0]["part_of"] == 2 and scan1["regions"][0]["owner_page"] == 0
    scan0 = json.loads((imported / "scan" / "000.json").read_text(encoding="utf-8"))
    assert scan0 == _scan_v2()[0] and len(scan0["regions"][0]["history"]) == 2
    assert json.loads((imported / "scan" / "chapter.json").read_text())["work_mode"] == "continuous"
    assert manifest["client"] == {"zoom": 2} and manifest["format_version"] == WCU_VERSION == 1


def test_scan_v1_without_new_fields_still_opens(tmp_path):
    v1 = {0: {"version": 1, "regions": [{"id": 1, "box": [0, 0, 5, 5], "text": "a"}]}}
    _, _, imported, _ = _roundtrip(tmp_path, v1)
    from toonix.core.scanner import ScanStore
    path = imported / "scan" / "000.json"
    assert json.loads(path.read_text(encoding="utf-8")) == v1[0]       # bytes do arquivo intactos
    doc = ScanStore.load(path)                                          # leitor migra v1 sem erro
    assert doc and doc["regions"][0]["text"] == "a"


def test_wcu_from_newer_version_refused(tmp_path):
    import io
    import zipfile
    from toonix.core.project_store import ProjectError
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("project.wcu.json", json.dumps({"format": "toonix-wcu", "format_version": 2, "manifest": {}}))
    with pytest.raises(ProjectError):
        ProjectStore(tmp_path / "s").import_wcu(buf.getvalue())
