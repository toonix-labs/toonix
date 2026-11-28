"""M12b1: check + resumable download against a local HTTP server, through the API. Nothing is installed."""
import hashlib
import importlib.util
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from toonix import __version__, update  # noqa: E402
from toonix.api.app_settings import RuntimeSettings  # noqa: E402
from toonix.api.updates import register_updates  # noqa: E402
from toonix.config import Settings  # noqa: E402
from toonix.errors import ToonixError  # noqa: E402
from toonix.update import UpdateError, UpdateUnavailableError  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "sign_manifest", Path(__file__).resolve().parents[1] / "packaging" / "sign_manifest.py")
sign_manifest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sign_manifest)

PAYLOAD = bytes(range(256)) * 2000          # 512 000 bytes


class Server:
    """Serves self.files; honours Range unless ignore_range; cut_after closes the body early once."""

    def __init__(self):
        self.files, self.ranges, self.ignore_range, self.cut_after, self.paths = {}, [], False, None, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                outer.paths.append(self.path)
                body = outer.files.get(self.path)
                if body is None:
                    self.send_error(404)
                    return
                start = 0
                rng = self.headers.get("Range")
                outer.ranges.append(rng)
                if rng and not outer.ignore_range:
                    start = int(rng.split("=")[1].split("-")[0])
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
                else:
                    self.send_response(200)
                chunk = body[start:]
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                if outer.cut_after is not None:
                    chunk, outer.cut_after = chunk[:outer.cut_after], None
                self.wfile.write(chunk)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(update, "ALLOWED_SCHEMES", ("https", "http"))   # local test server only
    s = Server()
    yield s
    s.httpd.shutdown()


@pytest.fixture
def keys(tmp_path):
    pub = bytes.fromhex(sign_manifest.genkey(tmp_path / "keys"))
    return pub, (tmp_path / "keys" / "update-private.key").read_text()


def publish(server, tmp_path, priv, channel, version, payload=PAYLOAD, sha=None):
    name = f"Toonix-Setup-{version}.exe"
    server.files[f"/files/{name}"] = payload
    manifest = {"channel": channel, "version": version, "notes": f"notas {version}",
                "platforms": {"windows-x64": {"url": f"{server.url}/files/{name}", "size": len(PAYLOAD),
                                              "sha256": sha or hashlib.sha256(PAYLOAD).hexdigest()}}}
    path = tmp_path / f"latest-{channel}.json"
    path.write_text(json.dumps(manifest))
    sig = sign_manifest.sign(path, priv)
    server.files[f"/latest-{channel}.json"] = path.read_bytes()
    server.files[f"/latest-{channel}.json.sig"] = sig.read_bytes()


def offer_for(server, version="0.2.0"):
    name = f"Toonix-Setup-{version}.exe"
    return {"url": f"{server.url}/files/{name}", "size": len(PAYLOAD), "sha256": hashlib.sha256(PAYLOAD).hexdigest(),
            "version": version}


def client_for(tmp_path, server, pub, channel="stable", **kwargs):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", update_url=server.url)
    runtime = RuntimeSettings(settings)
    runtime.update({"update_channel": channel})
    kwargs.setdefault("quit_app", lambda: None)                 # never close the test process
    app = FastAPI()

    @app.exception_handler(ToonixError)
    async def _err(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)

    service = register_updates(app, settings, runtime, public_key=pub, platform="windows-x64", **kwargs)
    client = TestClient(base_url="http://127.0.0.1", app=app)
    client.runtime, client.service = runtime, service
    return client


def wait_done(client):
    for _ in range(200):
        state = client.get("/api/update").json()
        if state["state"] in {"ready", "failed"}:
            return state
        time.sleep(0.02)
    raise AssertionError("download did not finish")


def test_check_and_download_through_the_api(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    c = client_for(tmp_path, server, pub)
    assert c.post("/api/update/download").status_code == 409             # nothing verified yet
    view = c.post("/api/update/check").json()
    assert view["offer"]["version"] == "0.2.0" and view["channel"] == "stable"
    assert c.post("/api/update/download").status_code == 200
    state = wait_done(c)
    assert state["state"] == "ready" and state["file"] == "Toonix-Setup-0.2.0.exe"
    assert (tmp_path / "data" / "updates" / "Toonix-Setup-0.2.0.exe").read_bytes() == PAYLOAD


def test_channels_stable_never_sees_beta_and_missing_channel_is_skipped(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    publish(server, tmp_path, priv, "beta", "0.3.0-beta.1")
    assert update.check(server.url, "stable", "windows-x64", "0.1.0", pub)["version"] == "0.2.0"
    assert update.check(server.url, "beta", "windows-x64", "0.1.0", pub)["version"] == "0.3.0-beta.1"
    # no latest-development.json on the server: skipped, not an error
    assert update.check(server.url, "development", "windows-x64", "0.1.0", pub)["version"] == "0.3.0-beta.1"
    assert update.check(server.url, "stable", "windows-x64", "0.2.0", pub) is None   # up to date


def test_offer_from_a_channel_left_behind_is_not_downloaded(tmp_path, server, keys):
    """Checked on development, then back to stable: the beta offer must not be downloaded."""
    pub, priv = keys
    publish(server, tmp_path, priv, "beta", "0.3.0")
    c = client_for(tmp_path, server, pub, channel="development")
    assert c.post("/api/update/check").json()["offer"]["version"] == "0.3.0"
    c.runtime.update({"update_channel": "stable"})
    r = c.post("/api/update/download")
    assert r.status_code == 409 and "canal" in r.json()["error"]["message"]
    assert not any(p.startswith("/files/") for p in server.paths)   # nothing downloaded


def test_bad_signature_blocks_the_check_and_the_download(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    server.files["/latest-stable.json"] = server.files["/latest-stable.json"].replace(b"0.2.0", b"0.9.0")
    c = client_for(tmp_path, server, pub)
    r = c.post("/api/update/check")
    assert r.status_code == 422 and r.json()["error"]["code"] == "update_rejected"
    assert c.post("/api/update/download").status_code == 409
    del server.files["/latest-stable.json.sig"]
    with pytest.raises(UpdateError, match="sem assinatura"):
        update.check(server.url, "stable", "windows-x64", "0.1.0", pub)


def test_manifest_moved_to_another_channel_is_blocked(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "beta", "0.3.0-beta.1")
    for suffix in ("", ".sig"):                                          # beta manifest served as stable
        server.files[f"/latest-stable.json{suffix}"] = server.files[f"/latest-beta.json{suffix}"]
    with pytest.raises(UpdateError, match="canal errado"):
        update.check(server.url, "stable", "windows-x64", "0.1.0", pub)


def test_interrupted_download_resumes_with_range(tmp_path, server, keys):
    _, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    server.cut_after = 100_000
    with pytest.raises(UpdateUnavailableError):
        update.download(offer_for(server), tmp_path / "dl")
    part = tmp_path / "dl" / "Toonix-Setup-0.2.0.exe.part"
    assert part.stat().st_size == 100_000                                # kept for the next try
    path = update.download(offer_for(server), tmp_path / "dl")
    assert server.ranges[-1] == "bytes=100000-" and path.read_bytes() == PAYLOAD and not part.exists()


def test_server_ignoring_range_restarts_cleanly(tmp_path, server, keys):
    _, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    server.cut_after, server.ignore_range = 50_000, True
    with pytest.raises(UpdateUnavailableError):
        update.download(offer_for(server), tmp_path / "dl")
    assert update.download(offer_for(server), tmp_path / "dl").read_bytes() == PAYLOAD


def test_tampered_file_is_deleted_and_blocked(tmp_path, server, keys):
    _, priv = keys
    bad = bytearray(PAYLOAD)
    bad[1234] ^= 0xFF
    publish(server, tmp_path, priv, "stable", "0.2.0", payload=bytes(bad))
    with pytest.raises(UpdateError, match="SHA-256"):
        update.download(offer_for(server), tmp_path / "dl")
    assert list((tmp_path / "dl").iterdir()) == []


def test_oversized_body_is_blocked(tmp_path, server, keys):
    _, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0", payload=PAYLOAD + b"extra")
    with pytest.raises(UpdateError, match="mais bytes"):
        update.download(offer_for(server), tmp_path / "dl")
    assert list((tmp_path / "dl").iterdir()) == []


def test_http_is_refused_by_default(tmp_path):
    with pytest.raises(UpdateError, match="HTTPS"):
        update.check("http://127.0.0.1:1", "stable", "windows-x64", "0.1.0", b"\0" * 32)


def test_not_configured_and_channel_setting(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", update_url="")    # TOONIX_UPDATE_URL=""
    runtime = RuntimeSettings(settings)
    app = FastAPI()
    register_updates(app, settings, runtime, platform="windows-x64")
    c = TestClient(base_url="http://127.0.0.1", app=app)
    assert c.post("/api/update/check").json()["configured"] is False
    assert runtime.get("update_channel") == "stable"
    with pytest.raises(ToonixError):
        runtime.update({"update_channel": "experimental"})


def real_app(tmp_path, server, pub):
    """The full create_app (origin middleware + /api/tasks), with the test key and platform."""
    from tests.helpers import FakeDetector
    from toonix.api.app import create_app
    from toonix.core.inpaint import OpenCVInpainter
    from toonix.core.pipeline import CleaningPipeline
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", update_url=server.url)
    app = create_app(settings, CleaningPipeline(FakeDetector(), None, OpenCVInpainter()))
    app.state.updates.public_key, app.state.updates.platform = pub, "windows-x64"
    return TestClient(base_url="http://127.0.0.1", app=app)


ROUTES = ("/api/update/check", "/api/update/download", "/api/update/install")


def test_update_routes_follow_the_app_origin_policy(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    with real_app(tmp_path, server, pub) as c:
        for route in ROUTES:                                             # other websites: refused, nothing runs
            for origin in ("https://evil.example", "null", "http://127.0.0.1.evil.example"):
                r = c.post(route, headers={"Origin": origin})
                assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden_origin"
            simple = c.post(route, content="x", headers={"Origin": "https://evil.example", "Content-Type": "text/plain"})
            assert simple.status_code == 403                             # form-like request, no CORS preflight
        assert "/latest-stable.json" not in server.paths and c.get("/api/update").json()["offer"] is None
        assert c.post("/api/update/check", headers={"Origin": "http://127.0.0.1"}).json()["offer"]   # own page
        assert c.post("/api/update/download", headers={"Origin": "http://127.0.0.1"}).status_code == 200
        wait_done(c)
        c.post("/api/update/check")                                      # no Origin (curl/tools): allowed, as elsewhere
        assert c.get("/api/update").json()["offer"]["version"] == "0.2.0"


def test_download_is_listed_in_tasks(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    with real_app(tmp_path, server, pub) as c:
        c.post("/api/update/check")
        assert c.get("/api/tasks").json()["tasks"] == []                 # a check alone is not a task
        c.post("/api/update/download")
        wait_done(c)
        task, = c.get("/api/tasks").json()["tasks"]
        assert task["kind"] == "update_download" and task["state"] == "done" and task["progress"] == 1
        assert task["id"] == "update-0.2.0" and task["version"] == "0.2.0"


def test_failed_download_is_a_failed_task(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0", payload=b"x" * len(PAYLOAD))
    with real_app(tmp_path, server, pub) as c:
        c.post("/api/update/check")
        c.post("/api/update/download")
        assert wait_done(c)["state"] == "failed"
        task, = c.get("/api/tasks").json()["tasks"]
        assert task["state"] == "failed" and "SHA-256" in task["message"]


def test_simultaneous_download_requests_fetch_the_file_once(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    with real_app(tmp_path, server, pub) as c:
        c.post("/api/update/check")
        for _ in range(5):
            assert c.post("/api/update/download").status_code == 200
        assert wait_done(c)["state"] == "ready"
        time.sleep(0.2)
        assert c.get("/api/update").json()["state"] == "ready"
    assert server.paths.count("/files/Toonix-Setup-0.2.0.exe") == 1
    assert c.post("/api/update/check").status_code in (200, 409)        # never two downloads at once


def test_download_request_while_downloading_returns_instead_of_deadlocking(tmp_path):
    from toonix.api.updates import UpdateService
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs", update_url="https://x.invalid")
    service = UpdateService(settings, RuntimeSettings(settings), platform="windows-x64")
    service._state.update(state="downloading", offer={"version": "0.2.0", "size": 10, "channel": "stable"}, started=time.time())
    result = {}
    worker = threading.Thread(target=lambda: result.update(service.start_download()), daemon=True)
    worker.start()
    worker.join(2)
    assert not worker.is_alive() and result["state"] == "downloading"   # no second thread, no hang


# ---- M12b3a: install = every check again right before running, explicit confirmation, one at a time ----------

class Launcher:
    def __init__(self, error=None, gate=None):
        self.calls, self.error, self.gate = [], error, gate

    def __call__(self, path, offer, platform):
        self.calls.append((Path(path), platform, Path(path).read_bytes() == PAYLOAD))
        if self.gate:
            self.gate.wait(5)
        if self.error:
            raise self.error


def ready_client(tmp_path, server, keys, channel="stable", published=("stable", "0.2.0"), **kwargs):
    pub, priv = keys
    publish(server, tmp_path, priv, *published)
    c = client_for(tmp_path, server, pub, channel=channel, **kwargs)
    assert c.post("/api/update/check").json()["offer"]
    c.post("/api/update/download")
    assert wait_done(c)["state"] == "ready"
    return c


def test_install_needs_confirmation_of_the_ready_version(tmp_path, server, keys):
    launcher = Launcher()
    c = ready_client(tmp_path, server, keys, launcher=launcher)
    assert c.post("/api/update/install", json={"version": "0.2.0"}).status_code == 422            # no confirm
    assert c.post("/api/update/install", json={"version": "0.2.0", "confirm": "yes"}).status_code == 422
    assert c.post("/api/update/install", content="x").status_code == 422                          # not JSON
    assert c.post("/api/update/install", json={"version": "0.3.0", "confirm": True}).status_code == 409
    assert launcher.calls == []
    r = c.post("/api/update/install", json={"version": "0.2.0", "confirm": True})
    assert r.status_code == 200 and r.json()["state"] == "installing"
    path, platform, intact = launcher.calls[0]
    assert len(launcher.calls) == 1 and intact and platform == "windows-x64"
    assert path.name == "Toonix-Setup-0.2.0.exe" and path.parent == (tmp_path / "data" / "updates").resolve()


def test_install_without_a_finished_download_is_refused(tmp_path, server, keys):
    pub, priv = keys
    publish(server, tmp_path, priv, "stable", "0.2.0")
    launcher = Launcher()
    c = client_for(tmp_path, server, pub, launcher=launcher)
    assert c.post("/api/update/install", json={"version": "0.2.0", "confirm": True}).status_code == 409
    c.post("/api/update/check")
    assert c.post("/api/update/install", json={"version": "0.2.0", "confirm": True}).status_code == 409   # only checked
    assert launcher.calls == []


def test_beta_is_not_installed_after_going_back_to_stable(tmp_path, server, keys):
    launcher = Launcher()
    c = ready_client(tmp_path, server, keys, channel="development", published=("beta", "0.3.0"), launcher=launcher)
    c.runtime.update({"update_channel": "stable"})
    r = c.post("/api/update/install", json={"version": "0.3.0", "confirm": True})
    assert r.status_code == 422 and "canal" in r.json()["error"]["message"] and launcher.calls == []
    assert c.get("/api/update").json()["state"] == "failed"


def test_tampered_installer_is_deleted_and_never_run(tmp_path, server, keys):
    launcher = Launcher()
    c = ready_client(tmp_path, server, keys, launcher=launcher)
    path = tmp_path / "data" / "updates" / "Toonix-Setup-0.2.0.exe"
    path.write_bytes(b"X" + PAYLOAD[1:])                       # same size, other content
    r = c.post("/api/update/install", json={"version": "0.2.0", "confirm": True})
    assert r.status_code == 422 and "SHA-256" in r.json()["error"]["message"]
    assert launcher.calls == [] and not path.exists()


def test_only_one_install_and_nothing_else_meanwhile(tmp_path, server, keys):
    gate = threading.Event()
    launcher = Launcher(gate=gate)
    c = ready_client(tmp_path, server, keys, launcher=launcher)
    first = threading.Thread(target=lambda: c.post("/api/update/install", json={"version": "0.2.0", "confirm": True}))
    first.start()
    for _ in range(200):
        if launcher.calls:
            break
        time.sleep(0.01)
    try:
        assert c.post("/api/update/install", json={"version": "0.2.0", "confirm": True}).status_code == 409
        assert c.post("/api/update/check").status_code == 409
        assert c.post("/api/update/download").status_code == 409
    finally:
        gate.set()
        first.join(5)
    assert len(launcher.calls) == 1


def test_installer_that_fails_to_start_leaves_toonix_ready(tmp_path, server, keys):
    launcher = Launcher(error=UpdateUnavailableError("Instalador não abriu."))
    c = ready_client(tmp_path, server, keys, launcher=launcher)
    r = c.post("/api/update/install", json={"version": "0.2.0", "confirm": True})
    assert r.status_code == 503
    state = c.get("/api/update").json()
    assert state["state"] == "ready" and state["error"] == "Instalador não abriu." and state["file"]
    launcher.error = RuntimeError("boom")                       # unexpected crash: same, with a generic message
    assert c.post("/api/update/install", json={"version": "0.2.0", "confirm": True}).status_code == 503
    assert c.get("/api/update").json()["state"] == "ready"


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows CreateProcess")
def test_real_launch_of_a_non_executable_fails_and_toonix_stays_ready(tmp_path, server, keys):
    """Real launcher, real CreateProcess: the signed payload is not a program, so Windows refuses to start it."""
    quits = []
    c = ready_client(tmp_path, server, keys, quit_app=lambda: quits.append(1))
    r = c.post("/api/update/install", json={"version": "0.2.0", "confirm": True})
    assert r.status_code == 503 and "não pôde ser iniciado" in r.json()["error"]["message"]
    assert c.get("/api/update").json()["state"] == "ready" and quits == []
    assert not list((tmp_path / "data" / "updates").glob("install-*"))        # private copy removed


def test_linux_has_no_automatic_install_yet():
    with pytest.raises(UpdateUnavailableError):
        update.launch_installer(Path("x"), {}, "linux-x64-appimage")             # M12b3c


def test_installable_rejects_partial_foreign_and_old_files(tmp_path):
    dest = tmp_path / "updates"
    dest.mkdir()
    offer = {"version": "0.2.0", "channel": "stable", "size": len(PAYLOAD), "sha256": hashlib.sha256(PAYLOAD).hexdigest()}
    good = dest / "Toonix-Setup-0.2.0.exe"
    good.write_bytes(PAYLOAD)
    assert update.installable(offer, good, dest, "stable", "0.1.0") == good.resolve()
    part = dest / "Toonix-Setup-0.2.0.exe.part"
    part.write_bytes(PAYLOAD)
    outside = tmp_path / "elsewhere.exe"
    outside.write_bytes(PAYLOAD)
    for path, current, channel in ((part, "0.1.0", "stable"), (outside, "0.1.0", "stable"),
                                   (dest / "missing.exe", "0.1.0", "stable"), (good, "0.2.0", "stable"),
                                   (good, "0.3.0", "stable"), (good, "0.1.0", "nope")):
        with pytest.raises(UpdateError):
            update.installable(offer, path, dest, channel, current)
    assert good.exists() and part.exists() and outside.exists()           # only a tampered file is deleted


# ---- M12b3b: the Windows launcher runs only a private, locked, re-verified copy (unit tests: fake process) ------

class FakeProcess:
    def __init__(self, exit_code=None):
        self.exit_code = exit_code

    def wait(self, timeout):
        if self.exit_code is None:
            import subprocess
            raise subprocess.TimeoutExpired("setup", timeout)
        return self.exit_code


class FakePopen:
    def __init__(self, exit_code=None, error=None):
        self.calls, self.exit_code, self.error = [], exit_code, error

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs, Path(args[0]).read_bytes() == PAYLOAD))
        if self.error:
            raise self.error
        return FakeProcess(self.exit_code)


def installer_in(tmp_path, payload=PAYLOAD):
    dest = tmp_path / "updates"
    dest.mkdir(exist_ok=True)
    path = dest / "Toonix-Setup-0.2.0.exe"
    path.write_bytes(payload)
    offer = {"version": "0.2.0", "channel": "stable", "size": len(PAYLOAD), "sha256": hashlib.sha256(PAYLOAD).hexdigest()}
    return dest, path, offer


def plain_open(path):
    return open(path, "rb")


def test_launcher_runs_only_the_private_verified_copy(tmp_path):
    dest, path, offer = installer_in(tmp_path)
    popen = FakePopen()
    update.launch_windows(path, offer, popen=popen, open_locked=plain_open, settle=0.01)
    (args, kwargs, intact), = popen.calls
    copy = Path(args[0])
    assert intact and copy != path and copy.name == "Toonix-Setup.exe" and copy.parent.parent == dest
    assert copy.parent.name.startswith("install-") and kwargs["cwd"] == str(copy.parent)
    assert {"/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TOONIXRELAUNCH=1"} <= set(args)
    assert f"/TOONIXPID={os.getpid()}" in args and path.read_bytes() == PAYLOAD          # original untouched
    assert copy.exists()                                             # the running installer still reads it


@pytest.mark.parametrize("change", ["content", "size"])
def test_copy_changed_before_the_check_is_never_run(tmp_path, change):
    dest, path, offer = installer_in(tmp_path)
    popen = FakePopen()

    def swap_then_open(copy):                                       # another process rewrites the copy
        copy.write_bytes(b"X" + PAYLOAD[1:] if change == "content" else PAYLOAD + b"!")
        return open(copy, "rb")

    with pytest.raises(UpdateError):
        update.launch_windows(path, offer, popen=popen, open_locked=swap_then_open, settle=0.01)
    assert popen.calls == [] and not list(dest.glob("install-*"))


def test_wrong_sha_or_size_in_the_offer_runs_nothing(tmp_path):
    for bad in ({"sha256": "0" * 64}, {"size": len(PAYLOAD) - 1}):
        dest, path, offer = installer_in(tmp_path)
        popen = FakePopen()
        with pytest.raises(UpdateError):
            update.launch_windows(path, {**offer, **bad}, popen=popen, open_locked=plain_open, settle=0.01)
        assert popen.calls == [] and not list(dest.glob("install-*"))


def test_copy_or_start_failure_cleans_up_and_runs_nothing(tmp_path):
    dest, path, offer = installer_in(tmp_path)
    with pytest.raises(UpdateUnavailableError):                     # copy fails (source gone)
        update.launch_windows(dest / "missing.exe", offer, popen=FakePopen(), open_locked=plain_open, settle=0.01)
    with pytest.raises(UpdateUnavailableError):                     # lock fails
        update.launch_windows(path, offer, popen=FakePopen(), settle=0.01,
                              open_locked=lambda p: (_ for _ in ()).throw(OSError(32, "in use")))
    with pytest.raises(UpdateUnavailableError):                     # CreateProcess fails
        update.launch_windows(path, offer, popen=FakePopen(error=OSError(193, "bad exe")), open_locked=plain_open, settle=0.01)
    with pytest.raises(UpdateUnavailableError):                     # installer dies at once
        update.launch_windows(path, offer, popen=FakePopen(exit_code=1), open_locked=plain_open, settle=0.01)
    assert not list(dest.glob("install-*")) and path.read_bytes() == PAYLOAD


@pytest.mark.skipif(sys.platform != "win32", reason="Windows share modes")
def test_locked_copy_cannot_be_changed_renamed_or_deleted(tmp_path):
    """Real Windows lock: between the hash and the launch no process can touch the copy."""
    copy = tmp_path / "Toonix-Setup.exe"
    copy.write_bytes(PAYLOAD)
    locked = update._open_locked(copy)
    try:
        with pytest.raises(PermissionError):
            open(copy, "r+b")
        with pytest.raises(PermissionError):
            copy.rename(tmp_path / "moved.exe")
        with pytest.raises(PermissionError):
            copy.unlink()
        assert open(copy, "rb").read(4) == PAYLOAD[:4]               # reading (the installer) still works
    finally:
        locked.close()
    copy.unlink()                                                     # released afterwards


def test_started_installer_closes_toonix_and_copy_mismatch_blocks(tmp_path, server, keys):
    quits = []
    c = ready_client(tmp_path, server, keys, launcher=Launcher(), quit_app=lambda: quits.append(1))
    assert c.post("/api/update/install", json={"version": "0.2.0", "confirm": True}).status_code == 200
    for _ in range(100):
        if quits:
            break
        time.sleep(0.01)
    assert quits == [1]
    (tmp_path / "b").mkdir()
    c2 = ready_client(tmp_path / "b", server, keys, launcher=Launcher(error=UpdateError("SHA-256 da cópia não confere.")))
    assert c2.post("/api/update/install", json={"version": "0.2.0", "confirm": True}).status_code == 422
    assert c2.get("/api/update").json()["state"] == "failed"


def test_old_install_copies_are_removed_at_start(tmp_path):
    from toonix.api.updates import UpdateService
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    old = tmp_path / "data" / "updates" / "install-abc"
    old.mkdir(parents=True)
    (old / "Toonix-Setup.exe").write_bytes(b"x")
    keep = tmp_path / "data" / "updates" / "Toonix-Setup-0.2.0.exe"
    keep.write_bytes(b"y")
    UpdateService(settings, RuntimeSettings(settings), platform="windows-x64")
    assert not old.exists() and keep.exists()


# --- Linux (M12b3c) -----------------------------------------------------------------------------------------------
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux AppImage replace")


class ShPopen:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error


def appimage_in(tmp_path):
    dest, path, offer = installer_in(tmp_path)
    app = tmp_path / "apps" / "Toonix.AppImage"
    app.parent.mkdir()
    app.write_bytes(b"old version")
    app.chmod(0o755)
    return path, offer, app


@linux
def test_appimage_is_replaced_atomically_and_the_old_one_kept(tmp_path, monkeypatch):
    path, offer, app = appimage_in(tmp_path)
    monkeypatch.setenv("APPIMAGE", str(app))
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/local/lib")
    popen = ShPopen()
    update.launch_appimage(path, offer, popen=popen)
    assert app.read_bytes() == PAYLOAD and os.access(app, os.X_OK)
    assert (app.parent / "Toonix.AppImage.previous").read_bytes() == b"old version"
    assert sorted(p.name for p in app.parent.iterdir()) == ["Toonix.AppImage", "Toonix.AppImage.previous"]
    (args, kwargs), = popen.calls
    assert args[:2] == ["/bin/sh", "-c"] and args[-2:] == [str(os.getpid()), str(app)]
    assert kwargs["start_new_session"] and "APPIMAGE" not in kwargs["env"]
    assert kwargs["env"]["LD_LIBRARY_PATH"] == "/usr/local/lib"


@linux
def test_appimage_with_bad_hash_or_size_changes_nothing(tmp_path):
    for i, bad in enumerate(({"sha256": "0" * 64}, {"size": len(PAYLOAD) + 1})):
        (tmp_path / str(i)).mkdir()
        path, offer, app = appimage_in(tmp_path / str(i))
        popen = ShPopen()
        with pytest.raises(UpdateError):
            update.launch_appimage(path, {**offer, **bad}, target=app, popen=popen)
        assert app.read_bytes() == b"old version" and popen.calls == []
        assert [p.name for p in app.parent.iterdir()] == ["Toonix.AppImage"]


@linux
def test_appimage_refuses_links_and_missing_target(tmp_path):
    path, offer, app = appimage_in(tmp_path)
    link = path.with_name("link.AppImage")
    link.symlink_to(path)
    with pytest.raises(UpdateUnavailableError):                      # download replaced by a link
        update.launch_appimage(link, offer, target=app, popen=ShPopen())
    with pytest.raises(UpdateUnavailableError):                      # not started from an AppImage
        update.launch_appimage(path, offer, target=tmp_path / "none.AppImage", popen=ShPopen())
    app_link = app.with_name("link-to-app")
    app_link.symlink_to(app)
    with pytest.raises(UpdateUnavailableError):
        update.launch_appimage(path, offer, target=app_link, popen=ShPopen())
    assert app.read_bytes() == b"old version"


@linux
def test_appimage_in_a_read_only_folder_changes_nothing(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root ignores folder permissions")
    path, offer, app = appimage_in(tmp_path)
    app.parent.chmod(0o555)
    try:
        with pytest.raises(UpdateUnavailableError):
            update.launch_appimage(path, offer, target=app, popen=ShPopen())
        assert app.read_bytes() == b"old version"
    finally:
        app.parent.chmod(0o755)


@linux
def test_appimage_relaunch_failure_says_the_new_version_is_installed(tmp_path):
    path, offer, app = appimage_in(tmp_path)
    with pytest.raises(UpdateUnavailableError, match="já foi instalada"):
        update.launch_appimage(path, offer, target=app, popen=ShPopen(error=OSError(2, "no sh")))
    assert app.read_bytes() == PAYLOAD


@linux
def test_relaunch_script_waits_for_the_pid_then_starts_the_app(tmp_path):
    import subprocess
    marker = tmp_path / "started"
    app = tmp_path / "app.sh"
    app.write_text(f"#!/bin/sh\necho ok > '{marker}'\n")
    app.chmod(0o755)
    sleeper = subprocess.Popen(["sleep", "0.5"])
    helper = subprocess.Popen(["/bin/sh", "-c", update.RELAUNCH_SCRIPT, "t", str(sleeper.pid), str(app)])
    time.sleep(0.2)
    assert not marker.exists()                                       # the old Toonix is still running
    sleeper.wait()
    helper.wait(10)
    assert marker.read_text().strip() == "ok"


def test_deb_is_never_installed_by_toonix(tmp_path):
    dest, path, offer = installer_in(tmp_path)
    with pytest.raises(UpdateUnavailableError, match="sudo apt install"):
        update.launch_installer(path, offer, "linux-x64-deb")
    assert path.read_bytes() == PAYLOAD


# --- M13b: installers removed only after the new version started and stayed up -----------------------------------
def installed(tmp_path, server, keys):
    """Install 0.2.0 through the API (fake launcher), plus an older installer and an old partial file."""
    c = ready_client(tmp_path, server, keys, launcher=Launcher())
    updates = tmp_path / "data" / "updates"
    (updates / "Toonix-Setup-0.1.5.exe").write_bytes(b"old")
    (updates / "Toonix-Setup-0.1.9.exe.part").write_bytes(b"part")
    assert c.post("/api/update/install", json={"version": "0.2.0", "confirm": True}).status_code == 200
    marker = json.loads((updates / "installed.json").read_text(encoding="utf-8"))
    assert marker["to"] == "0.2.0" and marker["file"] == "Toonix-Setup-0.2.0.exe" \
        and marker["from"] == __version__                             # the running version, whatever it is
    rollback = tmp_path / "Toonix.AppImage.previous"                 # lives next to the AppImage, never in updates/
    rollback.write_bytes(b"previous")
    return updates, rollback


def restart_as(tmp_path, monkeypatch, version, confirm=0.0):
    from toonix.api import updates as updates_api
    monkeypatch.setattr(updates_api, "__version__", version)
    monkeypatch.setattr(updates_api.UpdateService, "confirm_seconds", confirm)
    settings = Settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    return updates_api.UpdateService(settings, RuntimeSettings(settings), platform="windows-x64")


def wait_gone(path):
    for _ in range(200):
        if not path.exists():
            return
        time.sleep(0.01)
    raise AssertionError(f"{path.name} still there")


def test_successful_update_removes_only_the_older_installers(tmp_path, server, keys, monkeypatch):
    updates, rollback = installed(tmp_path, server, keys)
    service = restart_as(tmp_path, monkeypatch, "0.2.0")
    wait_gone(updates / "installed.json")
    assert sorted(p.name for p in updates.iterdir()) == ["Toonix-Setup-0.2.0.exe"]   # repairs the running version
    assert rollback.read_bytes() == b"previous" and service.view()["state"] == "idle"


def test_nothing_is_removed_before_the_new_version_stayed_up(tmp_path, server, keys, monkeypatch):
    updates, _ = installed(tmp_path, server, keys)
    service = restart_as(tmp_path, monkeypatch, "0.2.0", confirm=30)
    service.confirm_timer.cancel()                                  # closed or crashed within the window
    assert len(list(updates.iterdir())) == 4                       # 2 installers + part + marker


def test_failed_or_rolled_back_update_keeps_every_installer(tmp_path, server, keys, monkeypatch):
    updates, rollback = installed(tmp_path, server, keys)
    before = sorted(p.name for p in updates.iterdir())
    service = restart_as(tmp_path, monkeypatch, "0.1.0")           # the old version came back
    assert service.view()["state"] == "failed" and "0.2.0" in service.view()["error"]
    time.sleep(0.1)
    assert sorted(p.name for p in updates.iterdir()) == before and rollback.exists()
    again = restart_as(tmp_path, monkeypatch, "0.1.0")             # reported once, files still kept
    assert again.view()["state"] == "idle" and sorted(p.name for p in updates.iterdir()) == before


def test_installer_that_did_not_start_leaves_no_marker(tmp_path, server, keys, monkeypatch):
    c = ready_client(tmp_path, server, keys, launcher=Launcher(error=UpdateUnavailableError("não iniciou")))
    assert c.post("/api/update/install", json={"version": "0.2.0", "confirm": True}).status_code != 200
    updates = tmp_path / "data" / "updates"
    assert not (updates / "installed.json").exists()
    restart_as(tmp_path, monkeypatch, "0.2.0")
    time.sleep(0.1)
    assert (updates / "Toonix-Setup-0.2.0.exe").exists()


def test_unreadable_marker_keeps_everything(tmp_path, monkeypatch):
    updates = tmp_path / "data" / "updates"
    updates.mkdir(parents=True)
    (updates / "installed.json").write_text("{broken", encoding="utf-8")
    (updates / "Toonix-Setup-0.1.0.exe").write_bytes(b"x")
    restart_as(tmp_path, monkeypatch, "0.2.0")
    time.sleep(0.1)
    assert len(list(updates.iterdir())) == 2
