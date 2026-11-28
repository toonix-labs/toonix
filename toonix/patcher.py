"""Differential updates: replace only the files that changed in an installed Toonix folder.

A patch is a zip made by `make_patch` from two built program folders (old and new version):

    toonix-patch.json   format, from/to versions, platform, the full index of the NEW folder (path -> [size,
                        sha256]), "source" (old size/sha256 of every file the patch changes or removes), "carry"
                        (changed + added files, stored under files/<path>) and "removed"
    files/<path>        the new bytes of every carried file

The zip itself is trusted only through the signed update manifest (its size and SHA-256 are in it, see
toonix/update.py); every file is then checked again against the index before and after it is put in place.

Applying (`apply`) never deletes the working version before the new one is verified:
  1. precheck   every file of the install that the patch relies on must match the index (else: full package)
  2. staging    new files are extracted into <install>/.toonix-update/staged (same disk) and hashed
  3. swapping   per file: old file renamed into .toonix-update/backup, staged file renamed into place. Renaming
                works on Windows even for the running Toonix.exe and loaded DLLs (overwriting them does not)
  4. verify     every carried file hashed again in place, removed files gone, every other file present
  Any error in 3-4: rolled back from the backup. A crash in 3-4 leaves the journal in "swapping": the next start
  (`recover`, called by toonix/__main__.py while holding the instance lock) rolls back. After a successful apply
  the journal says "applied": each start counts one, the app calls `confirm` once the new version stayed up, and
  after MAX_STARTS unconfirmed starts the old files are put back.

Standard library only: it runs at start-up before anything else of Toonix is imported.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
import zipfile
from pathlib import Path

FORMAT = 1
WORK = ".toonix-update"
INDEX = "toonix-patch.json"
JOURNAL = "journal.json"
RESULT = "result.json"
MAX_STARTS = 3                   # unconfirmed starts of a new version before the old files are put back
SPACE_MARGIN = 64 << 20          # free space kept on top of the staged files
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# Swapped last, so that a crash during the swap leaves the start-up code (which runs `recover`) intact.
BOOTSTRAP = ("toonix/patcher.py", "toonix/instance.py", "toonix/logging_setup.py", "toonix/paths.py",
             "toonix/config.py", "toonix/errors.py", "toonix/__main__.py", "toonix/__init__.py", "Toonix.exe", "Toonix")


class PatchError(Exception):
    """The patch cannot be used here; the install was not changed (use the full package)."""


class PatchApplyError(PatchError):
    """Applying failed and the install was rolled back to the version it had."""


def ignored(rel: str) -> bool:
    """Files that are not part of a program folder's content (uninstaller, update work, bytecode caches)."""
    parts = rel.split("/")
    return parts[0] == WORK or "__pycache__" in parts or (len(parts) == 1 and parts[0].lower().startswith("unins"))


def check_path(rel) -> str:
    if not isinstance(rel, str) or not rel or len(rel) > 400 or "\\" in rel or ":" in rel or rel.startswith("/"):
        raise PatchError(f"Caminho inválido no patch: {rel!r}")
    for part in rel.split("/"):
        if part in ("", ".", "..") or part != part.rstrip(". ") or any(ord(c) < 32 for c in part):
            raise PatchError(f"Caminho inválido no patch: {rel!r}")
    if ignored(rel):
        raise PatchError(f"Caminho reservado no patch: {rel!r}")
    return rel


def file_digest(path: Path) -> list:
    h, size = hashlib.sha256(), 0
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
            size += len(block)
    return [size, h.hexdigest()]


def build_index(root) -> dict:
    """path (posix, relative) -> [size, sha256] of every file of a program folder."""
    root = Path(root)
    index = {}
    for folder, dirs, files in os.walk(root):
        rel_dir = Path(folder).relative_to(root).as_posix()
        dirs[:] = sorted(d for d in dirs if not ignored(d if rel_dir == "." else f"{rel_dir}/{d}"))
        for name in sorted(files):
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            path = Path(folder) / name
            if ignored(rel):
                continue
            if path.is_symlink():
                raise PatchError(f"Link simbólico na pasta do programa: {rel}")
            index[check_path(rel)] = file_digest(path)
    return index


def make_patch(old_root, new_root, out, from_version: str, to_version: str, platform: str) -> dict:
    """Write the patch zip that turns the folder old_root into new_root. Returns its size, SHA-256 and counts."""
    old, new = build_index(old_root), build_index(new_root)
    carry = sorted(p for p, v in new.items() if old.get(p) != v)
    removed = sorted(set(old) - set(new))
    meta = {"format": FORMAT, "from": from_version, "to": to_version, "platform": platform, "target": new,
            "source": {p: old[p] for p in carry + removed if p in old}, "carry": carry, "removed": removed}
    out = Path(out)
    part = out.with_name(out.name + ".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(INDEX, json.dumps(meta, separators=(",", ":")))
        for p in carry:
            z.write(Path(new_root, *p.split("/")), "files/" + p)
    part.replace(out)
    size, sha = file_digest(out)
    return {"size": size, "sha256": sha, "files": len(carry), "added": sum(p not in old for p in carry),
            "removed": len(removed), "unpacked": sum(new[p][0] for p in carry),
            "full_tree": sum(v[0] for v in new.values())}


def _entry(value) -> list:
    if (not isinstance(value, list) or len(value) != 2 or not isinstance(value[0], int) or value[0] < 0
            or not isinstance(value[1], str) or not _SHA256.match(value[1])):
        raise PatchError("Índice do patch inválido.")
    return value


def read_patch(path) -> dict:
    """Open and validate a patch zip (structure only; its bytes were already verified by the signed manifest)."""
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo(INDEX)
            if info.file_size > 32 << 20:
                raise PatchError("Índice do patch grande demais.")
            meta = json.loads(z.read(INDEX).decode("utf-8"))
            names = {i.filename: i.file_size for i in z.infolist()}
    except PatchError:
        raise
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        raise PatchError(f"Arquivo de patch ilegível ({e}).") from None
    if not isinstance(meta, dict) or meta.get("format") != FORMAT:
        raise PatchError("Formato de patch desconhecido.")
    for key in ("from", "to", "platform"):
        if not isinstance(meta.get(key), str):
            raise PatchError("Patch sem versões ou plataforma.")
    target, source = meta.get("target"), meta.get("source")
    carry, removed = meta.get("carry"), meta.get("removed")
    if not (isinstance(target, dict) and isinstance(source, dict) and isinstance(carry, list)
            and isinstance(removed, list)):
        raise PatchError("Índice do patch inválido.")
    for p, v in target.items():
        check_path(p)
        _entry(v)
    for p, v in source.items():
        check_path(p)
        _entry(v)
    if len(set(carry)) != len(carry) or len(set(removed)) != len(removed):
        raise PatchError("Índice do patch inválido.")
    for p in carry:
        if p not in target or names.get("files/" + check_path(p)) != target[p][0]:
            raise PatchError(f"Arquivo ausente ou de tamanho errado no patch: {p}")
    for p in removed:
        if check_path(p) in target or p not in source:
            raise PatchError("Índice do patch inválido.")
    if not set(source) <= set(carry) | set(removed):
        raise PatchError("Índice do patch inválido.")
    return meta


def precheck(root, plan: dict) -> None:
    """The install must be exactly the patch's source version where it matters. Raises PatchError otherwise."""
    root = Path(root)
    carry = set(plan["carry"])
    for p, want in plan["target"].items():
        if p in carry:
            continue
        path = root / p
        if not path.is_file() or file_digest(path) != want:
            raise PatchError(f"A instalação não confere com a versão {plan['from']} ({p}).")
    for p, want in plan["source"].items():
        path = root / p
        if p in carry and not path.is_file():
            raise PatchError(f"A instalação não confere com a versão {plan['from']} ({p} ausente).")
        if path.is_file() and file_digest(path) != want:
            raise PatchError(f"A instalação não confere com a versão {plan['from']} ({p}).")


def _write_json(path: Path, value) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"state": "unreadable"}


def _order(paths) -> list:
    return sorted(paths, key=lambda p: (BOOTSTRAP.index(p) if p in BOOTSTRAP else -1, p))


def _discard(path: Path, trash: Path) -> None:
    """Remove a file; one in use (Windows) is renamed into the trash instead and deleted at a later cleanup."""
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        trash.mkdir(parents=True, exist_ok=True)
        os.replace(path, trash / uuid.uuid4().hex)


def _rollback(root: Path, journal: dict) -> list:
    """Put back every backed-up file and take away every added one. Returns the paths that could not be restored."""
    work = root / WORK
    backup, trash = work / "backup", work / "trash"
    failed = []
    for p in reversed(_order(journal["carry"] + journal["removed"])):
        target, saved = root / p, backup / p
        try:
            if saved.is_file():
                if target.exists():
                    _discard(target, trash)
                os.replace(saved, target)
            elif p in journal["added"] and target.exists():
                _discard(target, trash)
        except OSError:
            failed.append(p)
    return failed


def _finish(root: Path, result: dict) -> None:
    work = root / WORK
    for name in ("backup", "staged", "trash"):
        shutil.rmtree(work / name, ignore_errors=True)
    (work / JOURNAL).unlink(missing_ok=True)
    _write_json(work / RESULT, {**result, "at": time.time()})


def apply(root, patch, *, step=None, replace=os.replace, disk_usage=shutil.disk_usage) -> dict:
    """Apply a verified patch zip to the program folder `root`. PatchError: nothing changed; PatchApplyError: the
    install was rolled back. `step(i)` is called before each file swap (tests: crash or fail at a given point)."""
    root = Path(root).resolve()
    work = root / WORK
    state = _read_json(work / JOURNAL)
    if state is not None:
        raise PatchError("Uma atualização anterior ainda não foi concluída; reinicie o Toonix.")
    plan = read_patch(patch)
    precheck(root, plan)
    carry, removed = plan["carry"], plan["removed"]
    need = sum(plan["target"][p][0] for p in carry) + SPACE_MARGIN
    try:
        free = disk_usage(root).free
        if free < need:
            raise PatchError(f"Espaço insuficiente no disco ({free >> 20} MB livres, {need >> 20} MB necessários).")
        for name in ("backup", "staged", "trash"):
            shutil.rmtree(work / name, ignore_errors=True)
        (work / "staged").mkdir(parents=True)
        journal = {"format": FORMAT, "from": plan["from"], "to": plan["to"], "state": "staging", "carry": carry,
                   "removed": removed, "added": [p for p in carry if p not in plan["source"]],
                   "target": {p: plan["target"][p] for p in carry}, "starts": 0}
        _write_json(work / JOURNAL, journal)
    except PatchError:
        raise
    except OSError as e:
        raise PatchError(f"Sem permissão para gravar na pasta do programa ({e}).") from None
    staged = work / "staged"
    try:
        with zipfile.ZipFile(patch) as z:
            for p in carry:
                dest = staged / p
                dest.parent.mkdir(parents=True, exist_ok=True)
                size, want = plan["target"][p]
                h, total = hashlib.sha256(), 0
                with z.open("files/" + p) as src, open(dest, "wb") as out:
                    for block in iter(lambda: src.read(1 << 20), b""):
                        total += len(block)
                        if total > size:
                            break
                        h.update(block)
                        out.write(block)
                    out.flush()
                    os.fsync(out.fileno())
                if total != size or h.hexdigest() != want:
                    raise PatchError(f"Arquivo do patch não confere: {p}")
    except BaseException as e:
        shutil.rmtree(work, ignore_errors=True)
        if isinstance(e, PatchError):
            raise
        if isinstance(e, (OSError, zipfile.BadZipFile)):
            raise PatchError(f"Não foi possível preparar os arquivos novos ({e}).") from None
        raise
    journal["state"] = "swapping"
    _write_json(work / JOURNAL, journal)
    backup = work / "backup"
    try:
        for i, p in enumerate(_order(carry + removed)):
            if step:
                step(i)
            target = root / p
            if target.exists():
                (backup / p).parent.mkdir(parents=True, exist_ok=True)
                replace(target, backup / p)
            if p in plan["target"]:
                target.parent.mkdir(parents=True, exist_ok=True)
                replace(staged / p, target)
        verify(root, plan)
    except Exception as e:
        failed = _rollback(root, journal)
        if failed:                                      # keep the journal: the next start tries again
            raise PatchApplyError(f"A atualização falhou ({e}) e {len(failed)} arquivo(s) não voltaram; "
                                  "reinicie o Toonix para concluir a restauração.") from e
        _finish(root, {"state": "rolled_back", "from": plan["from"], "to": plan["to"], "error": str(e)})
        raise PatchApplyError(f"A atualização falhou e a versão {plan['from']} foi restaurada ({e}).") from e
    journal["state"] = "applied"
    _write_json(work / JOURNAL, journal)
    shutil.rmtree(staged, ignore_errors=True)
    return {"from": plan["from"], "to": plan["to"], "files": len(carry), "removed": len(removed)}


def verify(root, plan: dict) -> None:
    """After the swap: carried files hashed in place, removed files gone, every other file of the index present."""
    root = Path(root)
    carry = set(plan["carry"])
    for p, (size, sha) in plan["target"].items():
        path = root / p
        if not path.is_file() or path.stat().st_size != size:
            raise PatchError(f"Arquivo ausente ou incompleto depois da troca: {p}")
        if p in carry and file_digest(path)[1] != sha:
            raise PatchError(f"Arquivo diferente do esperado depois da troca: {p}")
    for p in plan["removed"]:
        if (root / p).exists():
            raise PatchError(f"Arquivo que devia sair continua: {p}")


def recover(root, max_starts: int = MAX_STARTS) -> str | None:
    """Called at every start (holding the instance lock). Returns what it did: None (nothing pending),
    "discarded" (crash while staging), "rolled_back" (crash while swapping, or too many unconfirmed starts),
    "pending" (a new version is waiting for its confirmation) or "failed" (files could not be restored)."""
    root = Path(root)
    work = root / WORK
    journal = _read_json(work / JOURNAL)
    if journal is None:
        shutil.rmtree(work / "trash", ignore_errors=True)
        return None
    state = journal.get("state")
    if state in ("staging", "unreadable") or not isinstance(journal.get("carry"), list):
        for name in ("staged", "trash"):
            shutil.rmtree(work / name, ignore_errors=True)
        if state == "unreadable" and (work / "backup").exists():
            return "failed"                             # never guess: backups stay for a manual or full repair
        (work / JOURNAL).unlink(missing_ok=True)
        return "discarded"
    if state == "applied":
        journal["starts"] = int(journal.get("starts", 0)) + 1
        if journal["starts"] <= max_starts:
            _write_json(work / JOURNAL, journal)
            return "pending"
        reason = f"a versão {journal.get('to')} não confirmou a abertura em {max_starts} tentativas"
    else:
        reason = "o Toonix foi fechado no meio da troca de arquivos"
    failed = _rollback(root, journal)
    if failed:
        return "failed"
    _finish(root, {"state": "rolled_back", "from": journal.get("from"), "to": journal.get("to"), "error": reason})
    return "rolled_back"


def confirm(root) -> bool:
    """The new version started and stayed up: drop the backup. True if there was a pending update."""
    work = Path(root) / WORK
    journal = _read_json(work / JOURNAL)
    if not journal or journal.get("state") != "applied":
        return False
    _finish(Path(root), {"state": "applied", "from": journal.get("from"), "to": journal.get("to")})
    return True


def last_result(root) -> dict | None:
    """What the last patch ended as (applied / rolled_back), once; the file is removed after reading."""
    path = Path(root) / WORK / RESULT
    result = _read_json(path)
    path.unlink(missing_ok=True)
    return result if isinstance(result, dict) else None
