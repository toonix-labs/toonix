"""Differential updates (toonix/patcher.py) on real program folders in temporary directories.

Each test builds an "installed" old version and a new version, makes the patch zip, applies it and compares the
whole folder with the expected version file by file (or with the untouched old version when it must fail).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from toonix import patcher


def _tree(root: Path, files: dict) -> Path:
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
    return root


def _release(version: str, **changes) -> dict:
    """A small program folder like the PyInstaller one: exe, bundled runtime, Toonix's own .py files, the UI."""
    files = {
        "Toonix.exe": b"MZ" + os.urandom(0) + b"bootloader" * 3000,
        "_internal/python313.dll": b"python-runtime" * 20000,
        "_internal/base_library.zip": b"stdlib" * 5000,
        "_internal/numpy/core.pyd": b"numpy" * 40000,
        "_internal/toonix/__init__.py": f'__version__ = "{version}"\n',
        "_internal/client/index.html": "<html>ui</html>",
    }
    for i in range(20):
        files[f"_internal/toonix/mod{i:02d}.py"] = f"# module {i}\nVALUE = {i}\n"
    files.update(changes)
    return {k: v for k, v in files.items() if v is not None}


def _install(tmp_path: Path, name: str, files: dict) -> Path:
    root = _tree(tmp_path / name, files)
    (root / "unins000.exe").write_bytes(b"inno uninstaller")         # never part of the index
    return root


def _patch(tmp_path, old: dict, new: dict, from_v="0.1.2", to_v="0.1.3"):
    old_dir, new_dir = _tree(tmp_path / f"build-{from_v}", old), _tree(tmp_path / f"build-{to_v}", new)
    out = tmp_path / f"patch-{from_v}-{to_v}.zip"
    info = patcher.make_patch(old_dir, new_dir, out, from_v, to_v, "windows-x64")
    return out, info, new_dir


def _same(root: Path, expected: Path) -> None:
    assert patcher.build_index(root) == patcher.build_index(expected)


def test_patch_turns_0_1_2_into_0_1_3_and_is_much_smaller_than_the_full_folder(tmp_path):
    old = _release("0.1.2")
    new = _release("0.1.3", **{"_internal/toonix/mod03.py": "# fixed\nVALUE = 33\n"})
    install = _install(tmp_path, "install", old)
    patch, info, new_dir = _patch(tmp_path, old, new)
    assert info["files"] == 2 and info["removed"] == 0
    assert info["size"] * 50 < info["full_tree"]            # a code fix downloads a tiny fraction of the program
    result = patcher.apply(install, patch)
    assert result == {"from": "0.1.2", "to": "0.1.3", "files": 2, "removed": 0}
    _same(install, new_dir)
    assert (install / "unins000.exe").is_file()              # the uninstaller is left alone
    assert patcher.recover(install) == "pending"             # first start of 0.1.3
    assert patcher.confirm(install)
    assert not (install / patcher.WORK / "backup").exists()
    assert patcher.last_result(install)["state"] == "applied"
    assert patcher.recover(install) is None


def test_one_changed_file(tmp_path):
    old = _release("0.1.3")
    new = _release("0.1.3", **{"_internal/client/index.html": "<html>ui 2</html>"})
    install = _install(tmp_path, "install", old)
    patch, info, new_dir = _patch(tmp_path, old, new)
    assert info["files"] == 1
    with zipfile.ZipFile(patch) as z:
        assert sorted(z.namelist()) == ["files/_internal/client/index.html", patcher.INDEX]
    patcher.apply(install, patch)
    _same(install, new_dir)


def test_eleven_changed_files(tmp_path):
    old = _release("0.1.2")
    changes = {f"_internal/toonix/mod{i:02d}.py": f"# v2\nVALUE = {i * 10}\n" for i in range(10)}
    new = _release("0.1.3", **changes)                       # 10 modules + __init__.py (version) = 11
    install = _install(tmp_path, "install", old)
    patch, info, new_dir = _patch(tmp_path, old, new)
    assert info["files"] == 11
    patcher.apply(install, patch)
    _same(install, new_dir)


def test_added_and_removed_files(tmp_path):
    old = _release("0.1.2", **{"_internal/toonix/old_feature.py": "x = 1\n", "_internal/legacy/data.bin": b"\0" * 999})
    new = _release("0.1.3", **{"_internal/toonix/new_feature.py": "y = 2\n", "_internal/fonts/new.ttf": b"font" * 99})
    install = _install(tmp_path, "install", old)
    patch, info, new_dir = _patch(tmp_path, old, new)
    assert info["added"] == 2 and info["removed"] == 2
    patcher.apply(install, patch)
    _same(install, new_dir)
    assert not (install / "_internal/toonix/old_feature.py").exists()


def test_tampered_file_inside_the_patch_is_refused_before_anything_changes(tmp_path):
    old, new = _release("0.1.2"), _release("0.1.3")
    install = _install(tmp_path, "install", old)
    patch, _, _ = _patch(tmp_path, old, new)
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(patch) as src, zipfile.ZipFile(bad, "w") as dst:
        for item in src.infolist():
            data = src.read(item)
            if item.filename == "files/_internal/toonix/__init__.py":
                data = data.replace(b"0.1.3", b"6.6.6")       # same size, different bytes
            dst.writestr(item, data)
    with pytest.raises(patcher.PatchError, match="não confere"):
        patcher.apply(install, bad)
    _same(install, tmp_path / "build-0.1.2")
    assert not (install / patcher.WORK).exists()


def test_patch_for_another_version_or_a_damaged_install_is_refused(tmp_path):
    old, new = _release("0.1.2"), _release("0.1.3")
    patch, _, _ = _patch(tmp_path, old, new)
    other = _install(tmp_path, "other", _release("0.1.1"))
    with pytest.raises(patcher.PatchError, match="não confere com a versão 0.1.2"):
        patcher.apply(other, patch)
    damaged = _install(tmp_path, "damaged", old)
    (damaged / "_internal/numpy/core.pyd").write_bytes(b"corrupted")
    with pytest.raises(patcher.PatchError, match="core.pyd"):
        patcher.apply(damaged, patch)
    assert (damaged / "_internal/numpy/core.pyd").read_bytes() == b"corrupted"   # untouched: full package repairs it


@pytest.mark.parametrize("bad", ["../evil.py", "/abs.py", "C:/x.py", "a\\b.py", "dir/../x", ".toonix-update/x",
                                 "unins000.exe"])
def test_paths_outside_the_folder_are_refused(tmp_path, bad):
    meta = {"format": 1, "from": "a", "to": "b", "platform": "windows-x64", "source": {}, "removed": [],
            "target": {bad: [1, "0" * 64]}, "carry": [bad]}
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as out:
        out.writestr(patcher.INDEX, json.dumps(meta))
        out.writestr("files/" + bad, b"x")
    with pytest.raises(patcher.PatchError):
        patcher.read_patch(z)


def test_not_enough_disk_space_changes_nothing(tmp_path):
    old, new = _release("0.1.2"), _release("0.1.3")
    install = _install(tmp_path, "install", old)
    patch, _, _ = _patch(tmp_path, old, new)

    class Full:
        free = 10 << 20
    with pytest.raises(patcher.PatchError, match="Espaço insuficiente"):
        patcher.apply(install, patch, disk_usage=lambda p: Full)
    _same(install, tmp_path / "build-0.1.2")
    assert not (install / patcher.WORK / patcher.JOURNAL).exists()


def test_failure_in_the_middle_of_the_swap_rolls_back(tmp_path):
    old = _release("0.1.2")
    new = _release("0.1.3", **{f"_internal/toonix/mod{i:02d}.py": f"v2 {i}" for i in range(8)},
                   **{"_internal/added.txt": "new"}, **{"_internal/client/index.html": None})
    install = _install(tmp_path, "install", old)
    patch, _, _ = _patch(tmp_path, old, new)
    calls = []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) == 9:
            raise PermissionError(13, "Access is denied")
        os.replace(src, dst)
    with pytest.raises(patcher.PatchApplyError, match="0.1.2 foi restaurada"):
        patcher.apply(install, patch, replace=flaky)
    _same(install, tmp_path / "build-0.1.2")
    assert patcher.last_result(install)["state"] == "rolled_back"
    assert patcher.recover(install) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file locks")
def test_file_locked_by_another_program_rolls_back(tmp_path):
    import ctypes
    from ctypes import wintypes
    old = _release("0.1.2")
    new = _release("0.1.3", **{"_internal/numpy/core.pyd": b"numpy2" * 40000})
    install = _install(tmp_path, "install", old)
    patch, _, _ = _patch(tmp_path, old, new)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    # open the way an antivirus or editor might: read access, no FILE_SHARE_DELETE -> cannot be renamed
    handle = k32.CreateFileW(str(install / "_internal/numpy/core.pyd"), 0x80000000, 0x1, None, 3, 0x80, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    try:
        with pytest.raises(patcher.PatchApplyError):
            patcher.apply(install, patch)
    finally:
        k32.CloseHandle(handle)
    _same(install, tmp_path / "build-0.1.2")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows: replacing a running program")
def test_running_program_and_loaded_files_are_replaced(tmp_path):
    cmd = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"
    old = _release("0.1.2", **{"Toonix.exe": cmd.read_bytes()})
    new = _release("0.1.3", **{"Toonix.exe": cmd.read_bytes() + b"\0" * 16})   # a different exe
    install = _install(tmp_path, "install", old)
    patch, _, new_dir = _patch(tmp_path, old, new)
    running = subprocess.Popen([str(install / "Toonix.exe"), "/c", "ping", "-n", "30", "127.0.0.1"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with pytest.raises(PermissionError):
            (install / "Toonix.exe").write_bytes(b"overwrite")   # what a naive updater would do
        patcher.apply(install, patch)                            # renaming the running exe works
        _same(install, new_dir)
        assert running.poll() is None                            # the old process keeps running from the backup
    finally:
        running.kill()
        running.wait()
    assert patcher.recover(install) == "pending" and patcher.confirm(install)


CRASH = """
import os, sys
sys.path.insert(0, sys.argv[3])
from toonix import patcher
patcher.apply(sys.argv[1], sys.argv[2], step=lambda i: i == 6 and os._exit(9))
"""


def test_crash_during_the_swap_is_rolled_back_at_the_next_start(tmp_path):
    old = _release("0.1.2")
    new = _release("0.1.3", **{f"_internal/toonix/mod{i:02d}.py": f"v2 {i}" for i in range(12)})
    install = _install(tmp_path, "install", old)
    patch, _, _ = _patch(tmp_path, old, new)
    root = Path(patcher.__file__).resolve().parents[1]
    code = subprocess.run([sys.executable, "-c", CRASH, str(install), str(patch), str(root)]).returncode
    assert code == 9                                         # the process really died half way
    assert json.loads((install / patcher.WORK / patcher.JOURNAL).read_text())["state"] == "swapping"
    assert patcher.build_index(install) != patcher.build_index(tmp_path / "build-0.1.2")   # half updated
    assert patcher.recover(install) == "rolled_back"
    _same(install, tmp_path / "build-0.1.2")
    assert patcher.last_result(install)["state"] == "rolled_back"


def test_crash_while_staging_leaves_the_install_untouched(tmp_path):
    old, new = _release("0.1.2"), _release("0.1.3")
    install = _install(tmp_path, "install", old)
    work = install / patcher.WORK
    (work / "staged/_internal").mkdir(parents=True)
    (work / "staged/_internal/half.py").write_text("partial")
    (work / patcher.JOURNAL).write_text(json.dumps({"state": "staging", "carry": [], "removed": [], "added": []}))
    assert patcher.recover(install) == "discarded"
    assert not (work / "staged").exists() and not (work / patcher.JOURNAL).exists()
    patch, _, new_dir = _patch(tmp_path, old, new)
    patcher.apply(install, patch)                            # and the next attempt works
    _same(install, new_dir)


def test_new_version_that_never_confirms_is_rolled_back(tmp_path):
    old = _release("0.1.2")
    new = _release("0.1.3", **{"_internal/toonix/__main__.py": "raise SystemExit('broken release')"})
    install = _install(tmp_path, "install", old)
    patch, _, new_dir = _patch(tmp_path, old, new)
    patcher.apply(install, patch)
    _same(install, new_dir)
    assert [patcher.recover(install) for _ in range(patcher.MAX_STARTS)] == ["pending"] * patcher.MAX_STARTS
    assert patcher.recover(install) == "rolled_back"
    _same(install, tmp_path / "build-0.1.2")
    assert "3 tentativas" in patcher.last_result(install)["error"]


def test_second_patch_waits_for_the_first_to_be_confirmed(tmp_path):
    v1, v2, v3 = _release("0.1.2"), _release("0.1.3"), _release("0.1.4")
    install = _install(tmp_path, "install", v1)
    p12, _, _ = _patch(tmp_path, v1, v2, "0.1.2", "0.1.3")
    p23, _, d3 = _patch(tmp_path, v2, v3, "0.1.3", "0.1.4")
    patcher.apply(install, p12)
    with pytest.raises(patcher.PatchError, match="anterior"):
        patcher.apply(install, p23)
    patcher.confirm(install)
    patcher.apply(install, p23)
    _same(install, d3)


def test_full_package_install_over_a_patched_folder(tmp_path):
    """Recovery path: the full package (installer) simply rewrites the program folder; a later patch still fits."""
    v1, v2, v3 = _release("0.1.2"), _release("0.1.3"), _release("0.1.4", **{"_internal/x.txt": "x"})
    install = _install(tmp_path, "install", v1)
    (install / "_internal/numpy/core.pyd").write_bytes(b"corrupted")
    p23, _, d3 = _patch(tmp_path, v2, v3, "0.1.3", "0.1.4")
    shutil.rmtree(install / "_internal")                     # the installer's [InstallDelete] {app}\_internal
    _tree(install, v2)                                       # ... and [Files]
    patcher.apply(install, p23)
    _same(install, d3)
