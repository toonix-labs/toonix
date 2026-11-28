"""Differential updates through the update API: signed manifest with "patches", choice patch/full, download,
apply to a real program folder in a temporary directory, fallback to the full package, compatibility with the
updater of 0.1.2, restart after the update and the result shown at the next start."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from toonix import __version__, patcher, update  # noqa: E402
from toonix.update import UpdateError  # noqa: E402

from tests.test_patcher import _install, _release, _tree  # noqa: E402
from tests.test_update_service import Launcher, client_for, keys, server, sign_manifest, wait_done  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[1]
NEW = "9.9.9"
FULL = b"full-installer" * 300_000                       # 4.2 MB stand-in for Toonix-Setup.exe


def _publish(server, tmp_path, priv, patch: Path | None, *, platform="windows-x64", patch_from=__version__,
             patch_sha=None, tamper=None):
    server.files["/files/Toonix-Setup.exe"] = FULL
    entry = {"url": f"{server.url}/files/Toonix-Setup.exe", "size": len(FULL),
             "sha256": hashlib.sha256(FULL).hexdigest()}
    if patch is not None:
        data = patch.read_bytes()
        server.files["/files/patch.zip"] = data
        entry["patches"] = [{"from": "0.0.1", "url": f"{server.url}/files/old.zip", "size": 1, "sha256": "0" * 64},
                            {"from": patch_from, "url": f"{server.url}/files/patch.zip", "size": len(data),
                             "sha256": patch_sha or hashlib.sha256(data).hexdigest()}]
    manifest = {"channel": "stable", "version": NEW, "notes": "n", "platforms": {platform: entry}}
    path = tmp_path / "latest-stable.json"
    path.write_text(json.dumps(manifest))
    sig = sign_manifest.sign(path, priv)
    body = path.read_bytes()
    if tamper:
        body = tamper(body)
    server.files["/latest-stable.json"] = body
    server.files["/latest-stable.json.sig"] = sig.read_bytes()
    return manifest


def _setup(tmp_path, changes=None):
    old = _release(__version__)
    new = _release(NEW, **(changes or {"_internal/toonix/mod04.py": "fixed = True\n"}))
    install = _install(tmp_path, "Programs/Toonix", old)
    old_dir, new_dir = _tree(tmp_path / "b-old", old), _tree(tmp_path / "b-new", new)
    patch = tmp_path / "patch.zip"
    patcher.make_patch(old_dir, new_dir, patch, __version__, NEW, "windows-x64")
    return install, patch, old_dir, new_dir


class Relaunch:
    def __init__(self):
        self.calls = []

    def __call__(self, exe):
        self.calls.append(Path(exe))


def _client(tmp_path, server, pub, install, **kw):
    kw.setdefault("relaunch", Relaunch())
    kw.setdefault("launcher", Launcher())
    quits = []
    c = client_for(tmp_path, server, pub, install_root=install, quit_app=lambda: quits.append(1), **kw)
    c.quits = quits
    return c


def test_patch_is_chosen_downloaded_applied_and_toonix_restarts(tmp_path, server, keys):
    pub, priv = keys
    install, patch, _, new_dir = _setup(tmp_path)
    _publish(server, tmp_path, priv, patch)
    relaunch = Relaunch()
    c = _client(tmp_path, server, pub, install, relaunch=relaunch)
    s = c.post("/api/update/check").json()
    assert s["kind"] == "patch" and s["download_size"] == patch.stat().st_size and s["total"] == s["download_size"]
    assert s["offer"]["size"] == len(FULL)
    c.post("/api/update/download")
    assert wait_done(c)["state"] == "ready"
    assert "/files/Toonix-Setup.exe" not in server.paths            # the full package was never fetched
    downloaded = patch.stat().st_size
    assert downloaded * 10 < len(FULL)
    s = c.post("/api/update/install", json={"version": NEW, "confirm": True}).json()
    assert s["state"] == "installing" and s["kind"] == "patch"
    assert patcher.build_index(install) == patcher.build_index(new_dir)
    assert relaunch.calls == [install / "Toonix.exe"]
    time.sleep(0.1)
    assert c.quits == [1] and c.service.launcher.calls == []          # no installer ran
    marker = json.loads((tmp_path / "data/updates/installed.json").read_text())
    assert marker["to"] == NEW


def test_next_start_reports_the_patch_and_confirms_it(tmp_path, server, keys, monkeypatch):
    pub, priv = keys
    install, patch, _, new_dir = _setup(tmp_path)
    patcher.apply(install, patch)
    assert patcher.recover(install) == "pending"
    from toonix.api import updates
    monkeypatch.setattr(updates.UpdateService, "confirm_seconds", 0.05)
    c = _client(tmp_path, server, pub, install)
    assert "Atualizado para 9.9.9" in c.get("/api/update").json()["notice"]
    time.sleep(0.4)
    assert not (install / patcher.WORK / "backup").exists()
    assert patcher.build_index(install) == patcher.build_index(new_dir)


def test_rolled_back_patch_is_reported_at_the_next_start(tmp_path, server, keys):
    pub, priv = keys
    install, patch, old_dir, _ = _setup(tmp_path)
    patcher.apply(install, patch)
    for _ in range(patcher.MAX_STARTS):
        patcher.recover(install)
    assert patcher.recover(install) == "rolled_back"
    c = _client(tmp_path, server, pub, install)
    s = c.get("/api/update").json()
    assert s["state"] == "failed" and "foi desfeita" in s["error"]
    assert patcher.build_index(install) == patcher.build_index(old_dir)


def test_damaged_install_falls_back_to_the_full_package(tmp_path, server, keys):
    pub, priv = keys
    install, patch, _, _ = _setup(tmp_path)
    (install / "_internal/python313.dll").write_bytes(b"damaged")
    _publish(server, tmp_path, priv, patch)
    launcher = Launcher()
    c = _client(tmp_path, server, pub, install, launcher=launcher)
    c.post("/api/update/check")
    c.post("/api/update/download")
    wait_done(c)
    r = c.post("/api/update/install", json={"version": NEW, "confirm": True})
    assert r.status_code == 503 and "completa" in r.json()["error"]["message"]
    s = c.get("/api/update").json()
    assert s["kind"] == "full" and s["state"] == "idle" and s["download_size"] == len(FULL)
    assert (install / "_internal/python313.dll").read_bytes() == b"damaged"     # untouched
    c.post("/api/update/download")
    assert wait_done(c)["state"] == "ready"
    c.post("/api/update/install", json={"version": NEW, "confirm": True})
    assert launcher.calls and launcher.calls[0][0].read_bytes() == FULL        # the full installer runs


def test_failed_apply_rolls_back_and_offers_the_full_package(tmp_path, server, keys, monkeypatch):
    pub, priv = keys
    install, patch, old_dir, _ = _setup(tmp_path, {f"_internal/toonix/mod{i:02d}.py": "v2" for i in range(11)})
    _publish(server, tmp_path, priv, patch)
    c = _client(tmp_path, server, pub, install)
    c.post("/api/update/check")
    c.post("/api/update/download")
    wait_done(c)
    real = patcher.apply
    calls = []

    def failing(src, dst):
        calls.append(1)
        if len(calls) == 5:
            raise PermissionError(5, "Access is denied")
        import os
        os.replace(src, dst)
    monkeypatch.setattr(patcher, "apply", lambda root, path: real(root, path, replace=failing))
    r = c.post("/api/update/install", json={"version": NEW, "confirm": True})
    assert r.status_code == 503 and "restaurada" in r.json()["error"]["message"]
    assert patcher.build_index(install) == patcher.build_index(old_dir)
    assert c.get("/api/update").json()["kind"] == "full" and c.service.relaunch.calls == [] and c.quits == []


def test_tampered_patch_download_is_blocked(tmp_path, server, keys):
    pub, priv = keys
    install, patch, old_dir, _ = _setup(tmp_path)
    _publish(server, tmp_path, priv, patch, patch_sha="ab" * 32)
    c = _client(tmp_path, server, pub, install)
    assert c.post("/api/update/check").json()["kind"] == "patch"
    c.post("/api/update/download")
    s = wait_done(c)
    assert s["state"] == "failed" and "SHA-256" in s["error"]
    assert patcher.build_index(install) == patcher.build_index(old_dir)


def test_manifest_with_patches_changed_after_signing_is_blocked(tmp_path, server, keys):
    pub, priv = keys
    install, patch, _, _ = _setup(tmp_path)
    _publish(server, tmp_path, priv, patch, tamper=lambda b: b.replace(b"/files/patch.zip", b"/files/evil.zip"))
    c = _client(tmp_path, server, pub, install)
    r = c.post("/api/update/check")
    assert r.status_code == 422 and "Assinatura" in r.json()["error"]["message"]


def test_interrupted_patch_download_resumes(tmp_path, server, keys):
    pub, priv = keys
    install, patch, _, new_dir = _setup(tmp_path, {"_internal/numpy/core.pyd": b"numpy-v2" * 40000})
    _publish(server, tmp_path, priv, patch)
    c = _client(tmp_path, server, pub, install)
    c.post("/api/update/check")
    server.cut_after = 1000
    c.post("/api/update/download")
    s = wait_done(c)
    assert s["state"] == "failed" and "incompleto" in s["error"]
    c.post("/api/update/download")
    assert wait_done(c)["state"] == "ready"
    assert server.ranges[-1] == "bytes=1000-"
    c.post("/api/update/install", json={"version": NEW, "confirm": True})
    assert patcher.build_index(install) == patcher.build_index(new_dir)


@pytest.mark.parametrize("case", ["no_patch_for_this_version", "too_big", "read_only", "linux"])
def test_full_package_when_a_patch_does_not_apply(tmp_path, server, keys, monkeypatch, case):
    pub, priv = keys
    install, patch, _, _ = _setup(tmp_path)
    if case == "no_patch_for_this_version":
        _publish(server, tmp_path, priv, patch, patch_from="0.0.9")
    elif case == "too_big":
        monkeypatch.setattr(sys.modules[__name__], "FULL", b"x" * int(patch.stat().st_size * 1.2))
        _publish(server, tmp_path, priv, patch)
    elif case == "read_only":
        monkeypatch.setattr(update, "can_write", lambda folder: False)
        _publish(server, tmp_path, priv, patch)
    else:
        _publish(server, tmp_path, priv, None, platform="linux-x64-appimage")
    if case == "linux":
        s = _client_linux(tmp_path, server, pub, install).post("/api/update/check").json()
    else:
        s = _client(tmp_path, server, pub, install).post("/api/update/check").json()
    assert s["kind"] == "full" and s["download_size"] == s["offer"]["size"]


def _client_linux(tmp_path, server, pub, install):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from toonix.api.app_settings import RuntimeSettings
    from toonix.api.updates import register_updates
    from toonix.config import Settings
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", update_url=server.url)
    app = FastAPI()
    register_updates(app, settings, RuntimeSettings(settings), public_key=pub, platform="linux-x64-appimage",
                     install_root=install, quit_app=lambda: None)
    return TestClient(base_url="http://127.0.0.1", app=app)


def test_patches_are_only_accepted_where_they_can_be_applied(tmp_path, keys):
    pub, priv = keys
    bad = {"channel": "stable", "version": NEW, "platforms": {"linux-x64-appimage": {
        "url": "https://x/a", "size": 1, "sha256": "0" * 64,
        "patches": [{"from": "0.1.2", "url": "https://x/p", "size": 1, "sha256": "0" * 64}]}}}
    with pytest.raises(UpdateError, match="patches"):
        update._validate(bad)
    worse = {"channel": "stable", "version": NEW, "platforms": {"windows-x64": {
        "url": "https://x/a", "size": 1, "sha256": "0" * 64,
        "patches": [{"from": "0.1.2", "url": "http://x/p", "size": 1, "sha256": "0" * 64}]}}}
    with pytest.raises(UpdateError, match="Patch inválido"):
        update._validate(worse)


def test_updater_of_0_1_2_still_reads_the_new_manifest_and_gets_the_full_package(tmp_path, keys):
    """Installs of 0.1.2 have no patch engine: the new field must not break them, they install the full package."""
    pub, priv = keys
    old_src = subprocess.run(["git", "show", "f0f4e28:toonix/update.py"], cwd=ROOT, capture_output=True,
                             check=False).stdout
    if not old_src:
        pytest.skip("git history of 0.1.2 not available")
    path = tmp_path / "update_0_1_2.py"
    path.write_bytes(old_src)
    spec = importlib.util.spec_from_file_location("update_0_1_2", path)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    manifest = {"channel": "stable", "version": "0.1.3", "notes": "n", "platforms": {"windows-x64": {
        "url": "https://x/Toonix-Setup-0.1.3.exe", "size": 9, "sha256": "1" * 64,
        "patches": [{"from": "0.1.2", "url": "https://x/patch.zip", "size": 3, "sha256": "2" * 64}]}}}
    mpath = tmp_path / "latest-stable.json"
    mpath.write_text(json.dumps(manifest))
    sig = sign_manifest.sign(mpath, priv).read_bytes()
    verified = old.verify_manifest(mpath.read_bytes(), sig.strip(), pub)
    offer = old.pick_update(verified, "stable", "windows-x64", "0.1.2")
    assert offer["url"].endswith("Toonix-Setup-0.1.3.exe") and offer["size"] == 9
    new_offer = update.pick_update(update.verify_manifest(mpath.read_bytes(), sig.strip(), pub), "stable",
                                   "windows-x64", "0.1.2")
    assert new_offer["patch"]["url"].endswith("patch.zip")


WAITER = """
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("launcher", sys.argv[1])
launcher = importlib.util.module_from_spec(spec); spec.loader.exec_module(launcher)
argv = ["Toonix.exe", "--wait-pid", sys.argv[2], "--window"]
start = time.monotonic(); launcher.wait_pid(argv)
print(round(time.monotonic() - start, 1), argv)
"""


def test_restart_waits_for_the_old_process_to_end():
    import threading
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
    # reap it as soon as it ends: on Linux an unreaped child stays a zombie and still answers kill(pid, 0)
    threading.Thread(target=sleeper.wait, daemon=True).start()
    out = subprocess.run([sys.executable, "-c", WAITER, str(ROOT / "packaging/launcher.py"), str(sleeper.pid)],
                         capture_output=True, text=True, timeout=60).stdout.split(" ", 1)
    sleeper.wait()
    assert float(out[0]) >= 1.0 and out[1].strip() == "['Toonix.exe', '--window']"
