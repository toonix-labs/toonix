import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from tests.helpers import FakeDetector, make_page  # noqa: E402
from toonix.api.app import create_app  # noqa: E402
from toonix.config import Settings  # noqa: E402
from toonix.core.imageio import encode_png  # noqa: E402
from toonix.core.inpaint import OpenCVInpainter  # noqa: E402
from toonix.core.pipeline import CleaningPipeline  # noqa: E402


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", max_upload_mb=2)
    pipe = CleaningPipeline(FakeDetector(), None, OpenCVInpainter())
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipe)) as c:
        yield c


def _png():
    return encode_png(make_page())


def test_health_and_capabilities(client):
    assert client.get("/api/health").json()["status"] == "ok"
    caps = client.get("/api/capabilities").json()
    assert caps["ocr"]["available"] and caps["inpaint"]["lama_available"] is False


def test_job_lifecycle(client):
    r = client.post("/api/jobs", files={"image": ("p.png", _png(), "image/png")})
    assert r.status_code == 202
    jid = r.json()["job"]["id"]
    for _ in range(100):
        job = client.get(f"/api/jobs/{jid}").json()["job"]
        if job["status"] in {"done", "failed"}:
            break
        time.sleep(0.05)
    assert job["status"] == "done", job
    assert client.get(f"/api/jobs/{jid}/result").headers["content-type"] == "image/png"
    assert client.get(f"/api/jobs/{jid}/original").status_code == 200
    assert client.delete(f"/api/jobs/{jid}").status_code == 200
    assert client.get(f"/api/jobs/{jid}").status_code == 404


def test_sync_clean_returns_png_and_stats(client):
    r = client.post("/api/clean", files={"image": ("p.png", _png(), "image/png")})
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG" and "boxes" in r.headers["x-toonix-stats"]


def test_bad_image_returns_error_envelope(client):
    r = client.post("/api/jobs", files={"image": ("x.png", b"garbage", "image/png")})
    body = r.json()
    assert r.status_code == 400 and body["error"]["code"] == "invalid_image" and body["error"]["request_id"]


def test_bad_option_and_oversize(client):
    r = client.post("/api/jobs", files={"image": ("p.png", _png(), "image/png")}, data={"engine": "magic"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_options"
    r = client.post("/api/jobs", files={"image": ("p.png", b"0" * (3 * 1024 * 1024), "image/png")})
    assert r.status_code == 413


def test_unknown_job_and_kind(client):
    assert client.get("/api/jobs/nope").json()["error"]["code"] == "job_not_found"
    assert client.get("/api/jobs/nope/zzz").status_code == 404



def _chapter(client):
    r = client.post("/api/batches", files=[("files", ("ch/001.png", _png(), "image/png"))])
    bid = r.json()["batch"]["id"]
    for _ in range(200):
        batch = client.get(f"/api/batches/{bid}").json()["batch"]
        if batch["status"] in {"done", "failed"}:
            break
        time.sleep(0.05)
    assert batch["status"] == "done", batch
    return bid


def test_page_tools_restore_reconstruct_undo(client):
    import cv2
    import numpy as np
    bid = _chapter(client)
    page = f"/api/batches/{bid}/pages/1"
    get = lambda: cv2.imdecode(np.frombuffer(client.get(page).content, np.uint8), 1)  # noqa: E731
    original = cv2.imdecode(np.frombuffer(client.get(page + "?original=true").content, np.uint8), 1)
    cleaned = get()

    r = client.post(page + "/restore", json={"strokes": [{"size": 80, "points": [[200, 230]]}]})
    assert r.status_code == 200 and r.json()["history"] == 1
    restored = get()
    assert np.array_equal(restored[200:255, 170:230], original[200:255, 170:230])

    r = client.post(page + "/reconstruct", json={"strokes": [{"size": 80, "points": [[200, 230]]}]})
    assert r.status_code == 200 and r.json()["history"] == 2
    assert get()[205:255, 175:225].min() > 120          # painted lettering regenerated away

    assert client.post(page + "/undo").json()["history"] == 1
    assert np.array_equal(get(), restored)
    assert client.post(page + "/undo").json()["history"] == 0
    assert np.array_equal(get(), cleaned)
    assert client.post(page + "/undo").status_code == 409
    assert client.post(page + "/reconstruct", json={}).status_code == 400



def _done_batch(client, pages=1):
    files = [("files", (f"{i + 1:02d}.png", _png(), "image/png")) for i in range(pages)]
    bid = client.post("/api/batches", files=files).json()["batch"]["id"]
    for _ in range(200):
        batch = client.get(f"/api/batches/{bid}").json()["batch"]
        if batch["status"] in {"done", "failed"}:
            break
        time.sleep(0.05)
    assert batch["status"] == "done", batch
    return bid


def _page(client, bid, n=1, path=""):
    import cv2
    import numpy as np
    raw = client.get(f"/api/batches/{bid}/pages/{n}{path}").content
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def _layer(rect, color):
    import cv2
    import numpy as np
    layer = np.zeros((600, 400, 4), np.uint8)
    x0, y0, x1, y1 = rect
    layer[y0:y1, x0:x1] = (*color, 255)
    return cv2.imencode(".png", layer)[1].tobytes()


def test_typeset_replaces_text_instead_of_stacking(client):
    bid = _done_batch(client)
    areas = client.get(f"/api/batches/{bid}/pages/1/text-areas").json()["areas"]
    assert areas and {"x", "y", "w", "h", "kind"} <= set(areas[0])
    clean = _page(client, bid)
    red = lambda im: int(((im[:, :, 2] > 200) & (im[:, :, 1] < 50)).sum())     # noqa: E731
    blue = lambda im: int(((im[:, :, 0] > 200) & (im[:, :, 1] < 50)).sum())    # noqa: E731

    r = client.post(f"/api/batches/{bid}/pages/1/typeset", content=_layer((10, 10, 60, 60), (0, 0, 255)),
                    headers={"Content-Type": "image/png"})
    assert r.status_code == 200 and red(_page(client, bid)) == 2500
    # Re-applying a corrected translation replaces the first text (the server keeps a text-free base).
    client.post(f"/api/batches/{bid}/pages/1/typeset", content=_layer((100, 300, 150, 350), (255, 0, 0)),
                headers={"Content-Type": "image/png"})
    page = _page(client, bid)
    assert red(page) == 0 and blue(page) == 2500
    assert red(_page(client, bid, path="/text-base")) == 0 and blue(_page(client, bid, path="/text-base")) == 0
    # A repair made after typesetting is kept when the text is applied again.
    client.post(f"/api/batches/{bid}/pages/1/paint",
                json={"color": "#00ff00", "strokes": [{"size": 20, "points": [[300, 500], [350, 500]]}]})
    client.post(f"/api/batches/{bid}/pages/1/typeset", content=_layer((100, 300, 150, 350), (255, 0, 0)),
                headers={"Content-Type": "image/png"})
    assert int((_page(client, bid)[:, :, 1] > 200).sum()) > 500
    # Removing the text gives back the clean page (plus the repair).
    assert client.delete(f"/api/batches/{bid}/pages/1/typeset").status_code == 200
    page = _page(client, bid)
    assert blue(page) == 0 and red(page) == 0 and abs(int(page[5, 5].sum()) - int(clean[5, 5].sum())) < 3


def test_ocr_box_validates_and_reads_a_user_box(client):
    bid = _done_batch(client)
    url = f"/api/batches/{bid}/pages/1/ocr/box"
    for bad in ({"box": [1, 2, 3]}, {"box": [0, 0, 3, 3]}, {"box": "x"}, {}):
        assert client.post(url, json=bad).status_code == 422
    r = client.post(url, json={"box": [-50, 20, 380, 9999]})        # clamped to the page (400x600)
    assert r.status_code == 200, r.text
    assert r.json()["text_box"] == [0, 20, 380, 600] and isinstance(r.json()["text"], str)


def test_typeset_rejects_wrong_layer(client):
    bid = _done_batch(client)
    import cv2
    import numpy as np
    rgb = cv2.imencode(".png", np.zeros((600, 400, 3), np.uint8))[1].tobytes()
    assert client.post(f"/api/batches/{bid}/pages/1/typeset", content=rgb,
                       headers={"Content-Type": "image/png"}).status_code in (400, 422)
    small = cv2.imencode(".png", np.zeros((10, 10, 4), np.uint8))[1].tobytes()
    assert client.post(f"/api/batches/{bid}/pages/1/typeset", content=small,
                       headers={"Content-Type": "image/png"}).status_code in (400, 422)



def _plugin_zip(files: dict) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def plugin_client(tmp_path):
    from pathlib import Path
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", max_upload_mb=2,
                        plugins_dir=tmp_path / "plugins",
                        frontend_dir=Path(__file__).resolve().parents[1] / "client")
    pipe = CleaningPipeline(FakeDetector(), None, OpenCVInpainter())
    with TestClient(base_url="http://127.0.0.1", app=create_app(settings, pipe)) as c:
        yield c


def test_sideload_needs_developer_option(plugin_client):
    c = plugin_client
    data = _plugin_zip({"plugin.json": '{"id": "side", "name": "Side", "entry": "index.js"}', "index.js": ""})
    assert c.post("/api/plugins", content=data).status_code == 400             # off by default
    assert c.post("/api/settings", json={"allow_sideload": True}).status_code == 200
    assert c.post("/api/plugins", content=data).status_code == 200
    assert c.get("/user-plugins/side/index.js").status_code == 200
    c.post("/api/settings", json={"allow_sideload": False})
    plugin = next(p for p in c.get("/api/plugins").json()["plugins"] if p["id"] == "side")
    assert plugin["source"] == "sideload" and plugin["allowed"] is False
    assert c.get("/user-plugins/side/index.js").status_code == 404             # not served any more


def test_plugin_tools_are_validated_and_listed(plugin_client):
    """G4: a plugin declares its tools (tooltips, Dictionary); bad data never reaches the app."""
    from toonix.api.plugins import PluginError, validate_manifest
    base = {"id": "notes", "name": "Notes"}
    good = {"id": "next-note", "name": "Next note", "uses": [{"where": "translation", "category": "text", "key": "]", "text": "Go on"}]}
    assert validate_manifest({**base, "tools": [good]})["tools"] == [good]
    assert validate_manifest(base)["tools"] == []
    for bad in ([{**good, "id": "Bad id"}], [good, good], [{**good, "uses": []}],
                [{**good, "uses": [{"where": "moon", "category": "text"}]}],
                [{**good, "uses": [{"where": "page", "category": "secret"}]}],
                [{**good, "name": "x" * 81}], [{**good, "uses": [{"where": "page", "category": "page", "text": 5}]}],
                [good] * 81, "tools"):
        with pytest.raises(PluginError):
            validate_manifest({**base, "tools": bad})
    c = plugin_client
    assert c.post("/api/store/translation/install").status_code == 200
    tr = next(p for p in c.get("/api/plugins").json()["plugins"] if p["id"] == "translation")
    assert {"translate-page", "previous-region", "delete-box"} <= {t["id"] for t in tr["tools"]}


def test_plugin_scope_and_permissions(plugin_client):
    c = plugin_client
    c.post("/api/settings", json={"allow_sideload": True})
    manifest = ('{"id": "notes", "name": "Notes", "entry": "index.js", "scopes": ["app", "settings"],'
                ' "permissions": ["chapter:read", "cleaner:read", "storage"]}')
    assert c.post("/api/plugins", content=_plugin_zip({"plugin.json": manifest, "index.js": ""})).status_code == 200
    get = lambda pid: next(p for p in c.get("/api/plugins").json()["plugins"] if p["id"] == pid)
    notes = get("notes")
    assert notes["scope"] == "app" and notes["granted"] == []                 # sideloaded: nothing granted
    assert c.post("/api/store/translation/install").status_code == 200
    tr = get("translation")
    assert tr["source"] == "store"
    # official: aliases normalised (canvas:read -> chapter:read, limpador:access -> cleaner:read), all granted
    assert {"storage", "chapter:read", "cleaner:read"} <= set(tr["permissions"]) == set(tr["granted"])
    # storage cannot be taken away from an official plugin
    r = c.post("/api/plugins/translation/access", json={"scope": "app", "granted": ["ocr"]})
    assert sorted(r.json()["plugin"]["granted"]) == ["ocr", "storage"]
    r = c.post("/api/plugins/notes/access", json={"scope": "app", "granted": ["chapter:read", "cleaner:read"]})
    assert r.status_code == 200 and r.json()["plugin"]["granted"] == ["chapter:read", "cleaner:read"]
    # Settings-only scope: only storage survives, even if more is granted
    r = c.post("/api/plugins/notes/access", json={"scope": "settings", "granted": ["chapter:read", "storage"]})
    assert r.json()["plugin"]["scope"] == "settings" and r.json()["plugin"]["granted"] == ["storage"]
    assert c.post("/api/plugins/notes/access", json={"scope": "app", "granted": ["ocr"]}).status_code == 400   # not asked
    assert c.post("/api/plugins/notes/access", json={"scope": "moon", "granted": []}).status_code == 400
    assert c.post("/api/plugins/translation/access", json={"scope": "settings", "granted": []}).status_code == 400
    bad = '{"id": "bad", "name": "Bad", "entry": "index.js", "permissions": ["root"]}'
    assert c.post("/api/plugins", content=_plugin_zip({"plugin.json": bad, "index.js": ""})).status_code == 400


def test_settings_validation_and_request_log(plugin_client):
    c = plugin_client
    s = c.get("/api/settings").json()["settings"]
    assert s["request_log"] is False and s["allow_sideload"] is False
    assert c.post("/api/settings", json={"idle_unload_seconds": 7}).status_code == 422
    assert c.post("/api/settings", json={"request_log": "yes"}).status_code == 422
    assert c.post("/api/settings", json={"idle_unload_seconds": 0}).json()["settings"]["idle_unload_seconds"] == 0


def test_store_downloads_and_installs_translation(plugin_client):
    c = plugin_client
    store = c.get("/api/store").json()
    assert [p["id"] for p in store["plugins"]] == ["translation"]
    entry = store["plugins"][0]
    assert entry["publisher"]["id"] == "toonix-official" and entry["publisher"]["official"]
    assert entry["state"] == "available" and "sha256" not in entry          # not shipped inside the app
    assert all(p["id"] != "translation" for p in c.get("/api/plugins").json()["plugins"])
    assert c.post("/api/store/translation/install").json()["plugins"][0]["state"] == "installed"
    plugin = next(p for p in c.get("/api/plugins").json()["plugins"] if p["id"] == "translation")
    assert plugin["source"] == "store" and plugin["entry_url"] == "/user-plugins/translation/index.js"
    for f in ("index.js", "regions-panel.js", "typesetter.js", "font-library.js", "translation-pane.js"):
        assert c.get(f"/user-plugins/translation/{f}").status_code == 200        # served without sideloading
    assert "/modules/size-controls.js" in c.get("/user-plugins/translation/translation-pane.js").text
    assert c.post("/api/store/translation/uninstall").json()["plugins"][0]["state"] == "available"
    assert c.get("/user-plugins/translation/index.js").status_code == 404
    assert c.post("/api/store/not-official/install").status_code == 404
    # a sideloaded zip may not take the id of an official Store plugin
    c.post("/api/settings", json={"allow_sideload": True})
    fake = _plugin_zip({"plugin.json": '{"id": "translation", "name": "x", "entry": "index.js"}', "index.js": ""})
    assert c.post("/api/plugins", content=fake).status_code == 400


def test_older_store_plugin_is_updated_at_start(tmp_path):
    """An old copy installed from the Store (e.g. the dev app's plugins/ folder) follows the shipped version at start."""
    import json
    from pathlib import Path
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", plugins_dir=tmp_path / "plugins",
                        frontend_dir=Path(__file__).resolve().parents[1] / "client")
    start = lambda: TestClient(base_url="http://127.0.0.1", app=create_app(settings, CleaningPipeline(FakeDetector(), None, OpenCVInpainter())))
    with start() as c:
        shipped = next(p for p in c.get("/api/store").json()["plugins"] if p["id"] == "translation")["version"]
        assert c.post("/api/store/translation/install").status_code == 200
    manifest = tmp_path / "plugins" / "translation" / "plugin.json"
    doc = json.loads(manifest.read_text(encoding="utf-8")); doc["version"] = "1.0.0"
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    with start() as c:
        entry = next(p for p in c.get("/api/store").json()["plugins"] if p["id"] == "translation")
        assert entry["installed_version"] == shipped and entry["state"] == "installed"
        c.post("/api/store/translation/uninstall")


def test_store_packages_match_their_sources():
    from toonix.store.build import build
    assert build(check=True) == []        # run `python -m toonix.store.build` after editing store/plugins/


def test_store_policy_hides_unofficial_and_checks_packages(tmp_path):
    import hashlib
    import json
    from toonix.store.catalog import StoreCatalog
    data = _plugin_zip({"plugin.json": '{"id": "extra", "name": "Extra", "entry": "index.js"}', "index.js": ""})
    (tmp_path / "packages").mkdir()
    (tmp_path / "packages" / "extra.zip").write_bytes(data)
    catalog = {
        "publishers": {"toonix-official": {"name": "Toonix", "official": True, "plugins": ["extra"]},
                       "someone": {"name": "Someone", "official": False, "plugins": ["evil"]}},
        "plugins": [
            {"id": "extra", "publisher": "toonix-official", "source": "package", "package": "packages/extra.zip",
             "sha256": hashlib.sha256(data).hexdigest()},
            {"id": "evil", "publisher": "someone", "source": "package"},                 # unofficial publisher
            {"id": "stolen", "publisher": "toonix-official", "source": "package"},       # id not owned
        ],
    }
    (tmp_path / "catalog.json").write_text(json.dumps(catalog))
    store = StoreCatalog(tmp_path / "catalog.json")
    assert [e["id"] for e in store.entries] == ["extra"]
    entry = store.get("extra")
    assert store.policy.verify_package(entry, store.package_bytes(entry)).allowed
    assert not store.policy.verify_package(entry, data + b"tampered").allowed


def test_plugin_install_enable_uninstall(plugin_client):
    c = plugin_client
    c.post("/api/settings", json={"allow_sideload": True})
    manifest = '{"id": "page-notes", "name": "Page notes", "version": "1.0.0", "entry": "index.js"}'
    data = _plugin_zip({"page-notes/plugin.json": manifest, "page-notes/index.js": "export function activate(){}"})
    r = c.post("/api/plugins", content=data, headers={"Content-Type": "application/zip"})
    assert r.status_code == 200, r.text
    assert r.json()["plugin"]["entry_url"] == "/user-plugins/page-notes/index.js"
    js = c.get("/user-plugins/page-notes/index.js")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert c.post("/api/plugins/page-notes/enabled", json={"enabled": False}).json()["plugin"]["enabled"] is False
    assert c.delete("/api/plugins/page-notes").status_code == 200
    assert c.get("/user-plugins/page-notes/index.js").status_code == 404


def test_plugin_install_rejects_unsafe_archives(plugin_client):
    c = plugin_client
    c.post("/api/settings", json={"allow_sideload": True})
    ok_manifest = '{"id": "evil", "name": "Evil", "entry": "index.js"}'
    bad = [
        _plugin_zip({"plugin.json": ok_manifest, "index.js": "", "../escape.js": "x"}),
        _plugin_zip({"plugin.json": '{"id": "Bad Id!", "name": "x"}', "index.js": ""}),
        _plugin_zip({"plugin.json": ok_manifest}),                                    # entry missing
        _plugin_zip({"plugin.json": '{"id": "translation", "name": "x", "entry": "index.js"}', "index.js": ""}),
        b"not a zip",
    ]
    for data in bad:
        assert c.post("/api/plugins", content=data).status_code == 400
    assert c.get("/user-plugins/evil/../../../pyproject.toml").status_code == 404


def test_other_websites_cannot_change_anything(tmp_path):
    """A page on another site can POST simple requests to 127.0.0.1 (no CORS preflight): refused by Origin."""
    from fastapi.testclient import TestClient
    from toonix.api.app import create_app
    from toonix.config import Settings
    c = TestClient(base_url="http://127.0.0.1", app=create_app(Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")))
    evil = c.post("/api/projects", content='{"name": "x"}', headers={"Origin": "https://evil.example", "Content-Type": "text/plain"})
    assert evil.status_code == 403 and evil.json()["error"]["code"] == "forbidden_origin"
    assert c.post("/api/projects", json={"name": "x"}, headers={"Origin": "null"}).status_code == 403
    assert c.post("/api/projects", json={"name": "ok"}, headers={"Origin": "http://127.0.0.1"}).status_code == 200   # our own page
    assert c.post("/api/projects", json={"name": "cli"}).status_code == 200                                          # curl, scripts
    assert c.get("/api/health", headers={"Origin": "https://evil.example"}).status_code == 200                       # reads untouched


def test_dns_rebinding_is_refused(tmp_path):
    """evil.example re-pointed to 127.0.0.1: Origin and Host match, so only the Host name gives it away."""
    from fastapi.testclient import TestClient
    from toonix.api.app import create_app
    from toonix.config import Settings
    c = TestClient(base_url="http://127.0.0.1", app=create_app(Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")))
    evil = {"Host": "evil.example:5000", "Origin": "http://evil.example:5000"}
    for r in (c.get("/api/health", headers=evil), c.post("/api/projects", json={"name": "x"}, headers=evil)):
        assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden_host"
    assert c.get("/", headers={"Host": "evil.example"}).status_code == 403                    # pages too
    assert c.get("/api/health", headers={"Host": "testserver"}).status_code == 403
    for host in ("127.0.0.1:5000", "localhost:5000", "LOCALHOST", "[::1]:5000", "192.168.0.10:5000"):   # IPs: LAN
        assert c.get("/api/health", headers={"Host": host}).status_code == 200, host
    named = TestClient(base_url="http://mypc.lan", app=create_app(Settings(host="mypc.lan", data_dir=tmp_path / "d2", log_dir=tmp_path / "l2")))
    assert named.get("/api/health").status_code == 200                                         # TOONIX_HOST name


def test_editor_wiring_keeps_the_chapter_getter():
    """2026-11-12: a cleanup deleted every `getBatchId: () => state.batchId,` line in index.html; projects then
    opened without leaving the Projects screen, no screen switch worked and chapters were saved with 0 pages."""
    import re
    from pathlib import Path
    html = (Path(__file__).resolve().parents[1] / "client" / "index.html").read_text(encoding="utf-8")
    for factory in ("createProjectSession", "createCleanerBridge"):
        block = html[html.index(f"{factory}({{"):][:1500]
        assert re.search(r"getBatchId:\s*\(\)\s*=>\s*state\.batchId", block), factory


def test_store_package_is_the_same_with_crlf_or_lf_sources(tmp_path):
    """A Windows checkout (git autocrlf) and a Linux one must give the same package and SHA-256."""
    from toonix.store.build import package_bytes
    for name, eol in (("win", b"\r\n"), ("linux", b"\n")):
        src = tmp_path / name / "demo"
        src.mkdir(parents=True)
        (src / "index.js").write_bytes(b"export function activate() {" + eol + b"  return {};" + eol + b"}" + eol)
        (src / "font.ttf").write_bytes(b"\x00\r\n\x01")                 # binary files are packed as they are
    assert package_bytes(tmp_path / "win" / "demo") == package_bytes(tmp_path / "linux" / "demo")
