"""Fase M4: user data in a per-user folder; the old data/ is copied once, verified, never deleted or overwritten."""
import json
import os

from toonix import paths
from toonix.config import Settings


def _old(tmp_path):
    old = tmp_path / "app" / "data"
    (old / "projects" / "p1").mkdir(parents=True)
    (old / "projects" / "p1" / "project.json").write_text('{"name": "Cap 1"}', encoding="utf-8")
    (old / "app-settings.json").write_text('{"allow_sideload": false}', encoding="utf-8")
    (old / "blob.bin").write_bytes(os.urandom(300_000))
    return old


def _files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_copies_once_verified_and_keeps_the_old_folder(tmp_path):
    old, new = _old(tmp_path), tmp_path / "user" / "data"
    before = _files(old)
    assert paths.migrate_legacy(old, new) == new
    assert _files(old) == before                                          # old folder untouched
    copied = {k: v for k, v in _files(new).items() if k != paths.MARKER}
    assert copied == before
    marker = json.loads((new / paths.MARKER).read_text(encoding="utf-8"))
    assert marker["copied"] == 3 and marker["kept_existing"] == 0
    (old / "late.txt").write_text("x", encoding="utf-8")                  # second run: marker present, no new copy
    assert paths.migrate_legacy(old, new) == new and not (new / "late.txt").exists()


def test_never_overwrites_a_file_already_in_the_new_folder(tmp_path):
    old, new = _old(tmp_path), tmp_path / "user" / "data"
    new.mkdir(parents=True)
    (new / "app-settings.json").write_text('{"allow_sideload": true}', encoding="utf-8")
    assert paths.migrate_legacy(old, new) == new
    assert (new / "app-settings.json").read_text(encoding="utf-8") == '{"allow_sideload": true}'
    assert json.loads((new / paths.MARKER).read_text(encoding="utf-8"))["kept_existing"] == 1


def test_bad_copy_keeps_using_the_old_folder(tmp_path, monkeypatch):
    old, new = _old(tmp_path), tmp_path / "user" / "data"
    real = paths.shutil.copy2

    def corrupt(src, dst):
        real(src, dst)
        if str(src).endswith("blob.bin"):
            with open(dst, "r+b") as handle:
                handle.write(b"\0\0\0\0")

    monkeypatch.setattr(paths.shutil, "copy2", corrupt)
    assert paths.migrate_legacy(old, new) == old                          # verification failed: old folder in use
    assert not (new / paths.MARKER).exists() and not (new / "blob.bin").exists()
    assert (old / "blob.bin").exists()


def test_settings_use_the_user_folder_and_env_still_wins(tmp_path, monkeypatch):
    app = tmp_path / "app"
    _old(tmp_path)
    monkeypatch.setattr(paths, "app_root", lambda: app)
    monkeypatch.setattr(paths, "user_data_root", lambda: tmp_path / "user")
    monkeypatch.delenv("TOONIX_DATA_DIR")
    monkeypatch.delenv("TOONIX_LOG_DIR")
    s = Settings.from_env()
    assert s.data_dir == tmp_path / "user" / "data" and s.log_dir == tmp_path / "user" / "logs"
    assert (s.data_dir / "projects" / "p1" / "project.json").is_file()
    assert s.lama_model == app / "models" / "lama_fp32.onnx" and s.plugins_dir == app / "plugins"
    monkeypatch.setenv("TOONIX_DATA_DIR", str(tmp_path / "custom"))
    assert Settings.from_env().data_dir == tmp_path / "custom"


def test_user_data_root_per_platform(monkeypatch, tmp_path):
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert paths.user_data_root() == tmp_path / "Local" / "Toonix"
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    assert paths.user_data_root() == tmp_path / "share" / "toonix"


def test_packaged_build_keeps_models_and_plugins_in_the_user_folder(tmp_path, monkeypatch):
    """Program Files is read-only: a packaged Toonix downloads models and installs plugins per user."""
    monkeypatch.setattr(paths, "app_root", lambda: tmp_path / "Program Files" / "Toonix")
    monkeypatch.setattr(paths, "user_data_root", lambda: tmp_path / "user")
    assert paths.models_root() == tmp_path / "Program Files" / "Toonix" / "models"     # source checkout: as before
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    assert paths.models_root() == tmp_path / "user" / "models"
    assert paths.plugins_root() == tmp_path / "user" / "plugins"
    for var in ("TOONIX_LAMA_MODEL", "TOONIX_BUBBLE_MODEL", "TOONIX_PLUGINS_DIR"):
        monkeypatch.delenv(var, raising=False)
    s = Settings.from_env()
    assert s.lama_model == tmp_path / "user" / "models" / "lama_fp32.onnx" and s.plugins_dir == tmp_path / "user" / "plugins"
