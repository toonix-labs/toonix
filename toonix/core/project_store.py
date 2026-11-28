"""Toonix projects on disk, with crash-safe saving and version history.

Layout of one project (``<data>/projects/<id>/``)::

    project.json          meta: id, name, created/updated, current version, page count
    versions/000012.json  one manifest per save (chapter metadata + file -> blob hash + UI state)
    blobs/<sha256>        page images, stored once by content (unchanged pages are never rewritten)
    thumb.jpg             gallery thumbnail

Why it cannot corrupt a project:
  * every file is written to a temporary name, flushed to disk (fsync) and then renamed over the
    target (``os.replace`` is atomic on Windows and Linux);
  * blobs are immutable and written before the manifest that references them; the manifest is
    written before ``project.json`` points at it. A crash at any moment leaves the previous
    version complete and valid;
  * loading verifies every blob of a version and falls back to the previous valid version;
  * a per-project lock refuses a second save while one is running.

The portable ``.wcu`` file is a ZIP of ``project.wcu.json`` (meta + the manifest) and ``blobs/``.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath

import cv2
import numpy as np

log = logging.getLogger("toonix.projects")

WCU_FORMAT = "toonix-wcu"
WCU_VERSION = 1
KEEP_VERSIONS = 20
ID_RE = re.compile(r"^[a-f0-9]{16}$")
SHA_RE = re.compile(r"^[a-f0-9]{64}$")
FILE_RE = re.compile(r"^(inputs|output|textbase|scan)/(?!\.)[^/\\\x00-\x1f:*?\"<>|]{1,200}$")
MAX_NAME = 80
MAX_WCU_BYTES = 2 * 1024 * 1024 * 1024


class ProjectError(Exception):
    """Invalid request or damaged project (message is shown to the user)."""


class ProjectBusyError(ProjectError):
    """Another save of the same project is running."""


class ProjectNotFound(ProjectError):
    pass


# ---- atomic file helpers ------------------------------------------------------------------------
_PATH_LOCKS: dict[str, threading.Lock] = {}
_PATH_LOCKS_GUARD = threading.Lock()


def _path_lock(path: Path) -> threading.Lock:
    """Windows refuses to replace a file another thread has open. Inside Toonix, reads and replaces of the
    same file take turns on this lock; the retries below are only for other programs (antivirus, indexer)."""
    key = os.path.normcase(os.path.abspath(path))
    with _PATH_LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(key, threading.Lock())


def replace_file(tmp: Path, path: Path, attempts: int = 40) -> None:
    """os.replace that survives Windows sharing errors: a reader (another thread, antivirus, indexer) that has
    `path` open makes the replace fail with "Access denied" for a moment."""
    for attempt in range(attempts):
        try:
            with _path_lock(path):
                os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.005 * (attempt + 1))


def read_text_retry(path: Path, attempts: int = 40) -> str:
    """read_text that waits out the same moment (the file being replaced). FileNotFoundError is not retried."""
    for attempt in range(attempts):
        try:
            with _path_lock(path):
                return Path(path).read_text(encoding="utf-8")
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.005 * (attempt + 1))


def atomic_write(path: Path, data: bytes) -> None:
    """Write `data` to `path` so that a crash leaves either the old file or the new one, complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        replace_file(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def atomic_write_json(path: Path, value) -> None:
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=1).encode("utf-8"))


def clean_name(name: object) -> str:
    text = re.sub(r"[\x00-\x1f]+", " ", str(name or "")).strip()
    if not text:
        raise ProjectError("Give the project a name.")
    return text[:MAX_NAME]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


class ProjectStore:
    def __init__(self, root: Path, keep_versions: int = KEEP_VERSIONS) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.keep_versions = keep_versions
        self._locks: dict[str, threading.Lock] = {}
        self._meta_lock = threading.Lock()
        self._hash_cache: dict[tuple[str, int, int], str] = {}   # (path, size, mtime_ns) -> sha
        self._clean_temp_files()

    # ---- paths / locks --------------------------------------------------------------------------
    def _dir(self, project_id: str) -> Path:
        if not ID_RE.match(str(project_id)):
            raise ProjectNotFound("Project not found.")
        path = self.root / project_id
        if not (path / "project.json").is_file():
            raise ProjectNotFound("Project not found (it may have been deleted).")
        return path

    def _lock(self, project_id: str) -> threading.Lock:
        with self._meta_lock:
            return self._locks.setdefault(project_id, threading.Lock())

    def _clean_temp_files(self) -> None:
        """Remove half-written temporary files left by a crash (they are never referenced)."""
        for tmp in self.root.glob("*/**/.*.tmp"):
            tmp.unlink(missing_ok=True)

    # ---- meta -----------------------------------------------------------------------------------
    def meta(self, project_id: str) -> dict:
        path = self._dir(project_id) / "project.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectError(f"project.json is damaged: {exc}") from exc

    def _public(self, meta: dict) -> dict:
        folder = self.root / meta["id"]
        thumb = folder / "thumb.jpg"
        return {**meta, "thumb": f"/api/projects/{meta['id']}/thumb?v={int(thumb.stat().st_mtime)}" if thumb.is_file() else None,
                "versions": len(self._version_numbers(meta["id"]))}

    def list(self) -> list[dict]:
        projects = []
        for folder in self.root.iterdir():
            if not folder.is_dir() or not ID_RE.match(folder.name):
                continue
            try:
                projects.append(self._public(json.loads((folder / "project.json").read_text(encoding="utf-8"))))
            except (OSError, ValueError, KeyError) as exc:
                log.warning("Skipping damaged project %s: %s", folder.name, exc)
        return sorted(projects, key=lambda p: p.get("updated_at", 0), reverse=True)

    def get(self, project_id: str) -> dict:
        return self._public(self.meta(project_id))

    def create(self, name: object) -> dict:
        project_id = uuid.uuid4().hex[:16]
        now = time.time()
        meta = {"id": project_id, "name": clean_name(name), "created_at": now, "updated_at": now,
                "current_version": 0, "pages": 0, "format": WCU_FORMAT, "format_version": WCU_VERSION}
        folder = self.root / project_id
        (folder / "versions").mkdir(parents=True)
        (folder / "blobs").mkdir()
        atomic_write_json(folder / "project.json", meta)
        log.info("Project %s created: %s", project_id, meta["name"])
        return self._public(meta)

    def rename(self, project_id: str, name: object) -> dict:
        with self._lock(project_id):
            meta = self.meta(project_id)
            meta["name"] = clean_name(name)
            meta["updated_at"] = time.time()
            atomic_write_json(self._dir(project_id) / "project.json", meta)
        return self._public(meta)

    def set_series(self, project_id: str, series: object) -> dict:
        """Series name ("" removes it). Projects with the same series share the Translation Memory."""
        text = re.sub(r"[\x00-\x1f]+", " ", str(series or "")).strip()[:MAX_NAME]
        with self._lock(project_id):
            meta = self.meta(project_id)
            if text:
                meta["series"] = text
            else:
                meta.pop("series", None)
            meta["updated_at"] = time.time()
            atomic_write_json(self._dir(project_id) / "project.json", meta)
        return self._public(meta)

    def series_siblings(self, project_id: str | None) -> list[str]:
        """Other projects of the same series (case ignored), newest first; [] without a series."""
        if not project_id:
            return []
        try:
            series = str(self.meta(project_id).get("series") or "").casefold()
        except (ProjectError, ProjectNotFound):
            return []
        return [p["id"] for p in self.list()
                if series and p["id"] != project_id and str(p.get("series") or "").casefold() == series]

    def saved_file(self, project_id: str, name: str) -> bytes | None:
        """A chapter file (e.g. "scan/glossary.json") from the newest complete saved version, or None."""
        try:
            _, manifest = self.load_version(project_id)
            sha = ((manifest.get("chapter") or {}).get("files") or {}).get(name)
            return (self._dir(project_id) / "blobs" / sha).read_bytes() if sha and SHA_RE.match(str(sha)) else None
        except (OSError, ProjectError, ProjectNotFound):
            return None

    def delete(self, project_id: str) -> None:
        folder = self._dir(project_id)
        with self._lock(project_id):
            # Rename first (atomic), then remove: a crash mid-delete never leaves a half project listed.
            trash = self.root / f".deleted-{project_id}-{uuid.uuid4().hex[:6]}"
            os.replace(folder, trash)
            shutil.rmtree(trash, ignore_errors=True)
        log.info("Project %s deleted", project_id)

    def duplicate(self, project_id: str, name: object | None = None) -> dict:
        source = self.meta(project_id)
        copy = self.create(name or f"{source['name']} (copy)")
        if source.get("series"):
            copy = self.set_series(copy["id"], source["series"])
        number, manifest = self.load_version(project_id)
        if number:
            src_blobs = self._dir(project_id) / "blobs"
            dst = self._dir(copy["id"])
            for sha in self._manifest_blobs(manifest):
                target = dst / "blobs" / sha
                if not target.exists():
                    try:
                        os.link(src_blobs / sha, target)          # same disk: no extra space
                    except OSError:
                        shutil.copyfile(src_blobs / sha, target)
            self._commit(copy["id"], manifest, reason="duplicate")
            thumb = self._dir(project_id) / "thumb.jpg"
            if thumb.is_file():
                atomic_write(dst / "thumb.jpg", thumb.read_bytes())
        return self.get(copy["id"])

    # ---- versions -------------------------------------------------------------------------------
    def _version_numbers(self, project_id: str) -> list[int]:
        folder = self.root / project_id / "versions"
        if not folder.is_dir():
            return []
        return sorted(int(p.stem) for p in folder.glob("*.json") if p.stem.isdigit())

    def versions(self, project_id: str) -> list[dict]:
        folder = self._dir(project_id) / "versions"
        out = []
        for number in reversed(self._version_numbers(project_id)):
            try:
                manifest = json.loads((folder / f"{number:06d}.json").read_text(encoding="utf-8"))
                out.append({"version": number, "saved_at": manifest.get("saved_at"), "reason": manifest.get("reason"),
                            "pages": len((manifest.get("chapter") or {}).get("outputs", []))})
            except (OSError, ValueError):
                out.append({"version": number, "damaged": True})
        return out

    @staticmethod
    def _manifest_blobs(manifest: dict) -> set[str]:
        return set(((manifest.get("chapter") or {}).get("files") or {}).values())

    def _valid(self, project_id: str, manifest: dict) -> bool:
        blobs = self.root / project_id / "blobs"
        return all(SHA_RE.match(sha) and (blobs / sha).is_file() for sha in self._manifest_blobs(manifest))

    def load_version(self, project_id: str, number: int | None = None) -> tuple[int, dict]:
        """Return (version, manifest). Without `number`: the newest COMPLETE version (a damaged one is
        skipped, so a crash during the last save opens the save before it). (0, {}) = empty project."""
        folder = self._dir(project_id) / "versions"
        candidates = [number] if number is not None else list(reversed(self._version_numbers(project_id)))
        for candidate in candidates:
            try:
                manifest = json.loads((folder / f"{int(candidate):06d}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                log.warning("Project %s: version %s unreadable, trying an older one", project_id, candidate)
                continue
            if self._valid(project_id, manifest):
                return int(candidate), manifest
            log.warning("Project %s: version %s has missing images, trying an older one", project_id, candidate)
        if number is not None:
            raise ProjectError(f"Version {number} cannot be restored (damaged or deleted).")
        return 0, {}

    def _commit(self, project_id: str, manifest: dict, reason: str) -> dict:
        """Write a new version manifest and point project.json at it (caller holds the lock or owns
        a brand new project)."""
        folder = self._dir(project_id)
        numbers = self._version_numbers(project_id)
        number = (numbers[-1] if numbers else 0) + 1
        manifest = {**manifest, "version": number, "saved_at": time.time(), "reason": reason}
        atomic_write_json(folder / "versions" / f"{number:06d}.json", manifest)
        meta = self.meta(project_id)
        meta.update(current_version=number, updated_at=manifest["saved_at"],
                    pages=len((manifest.get("chapter") or {}).get("outputs", [])))
        atomic_write_json(folder / "project.json", meta)
        self._prune(project_id)
        return meta

    def _prune(self, project_id: str) -> None:
        """Keep the newest versions; delete blobs no kept version references."""
        folder = self.root / project_id
        numbers = self._version_numbers(project_id)
        for old in numbers[:-self.keep_versions]:
            (folder / "versions" / f"{old:06d}.json").unlink(missing_ok=True)
        keep: set[str] = set()
        for number in self._version_numbers(project_id):
            try:
                keep |= self._manifest_blobs(json.loads((folder / "versions" / f"{number:06d}.json").read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        for blob in (folder / "blobs").iterdir():
            if SHA_RE.match(blob.name) and blob.name not in keep:
                blob.unlink(missing_ok=True)

    # ---- save -----------------------------------------------------------------------------------
    def _hash(self, path: Path) -> str:
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        sha = self._hash_cache.get(key)
        if sha is None:
            sha = sha256_file(path)
            if len(self._hash_cache) > 5000:
                self._hash_cache.clear()
            self._hash_cache[key] = sha
        return sha

    def save(self, project_id: str, *, chapter_dir: Path | None, chapter: dict | None, client: dict | None,
             reason: str = "manual", blocking: bool = False) -> dict:
        """Snapshot a chapter folder + UI state as a new version. Unchanged content = no new version.
        Returns {"saved": bool, "version": n, "project": meta}."""
        lock = self._lock(project_id)
        if not lock.acquire(blocking=blocking):
            raise ProjectBusyError("A save of this project is already running.")
        try:
            folder = self._dir(project_id)
            files: dict[str, str] = {}
            if chapter_dir is not None and chapter is not None:
                for sub in ("inputs", "output", "textbase", "scan"):
                    for path in sorted((chapter_dir / sub).glob("*")) if (chapter_dir / sub).is_dir() else []:
                        if not path.is_file() or path.name.startswith("."):
                            continue
                        sha = self._hash(path)
                        blob = folder / "blobs" / sha
                        if not blob.is_file():
                            atomic_write(blob, path.read_bytes())
                        files[f"{sub}/{path.name}"] = sha
            manifest = {
                "format": WCU_FORMAT, "format_version": WCU_VERSION,
                "chapter": {**chapter, "files": files} if chapter is not None else None,
                "client": client if isinstance(client, dict) else {},
            }
            current_number, current = self.load_version(project_id)
            same = current_number and {k: current.get(k) for k in ("chapter", "client")} == \
                {k: manifest.get(k) for k in ("chapter", "client")}
            if same:
                return {"saved": False, "version": current_number, "project": self.get(project_id)}
            self._commit(project_id, manifest, reason)
            if files:
                self._write_thumb(project_id, manifest)
            meta = self.get(project_id)
            log.info("Project %s saved (version %s, %s)", project_id, meta["current_version"], reason)
            return {"saved": True, "version": meta["current_version"], "project": meta}
        finally:
            lock.release()

    def restore_version(self, project_id: str, number: int) -> dict:
        """Make an old version current again (as a NEW version: nothing is lost)."""
        with self._lock(project_id):
            _, manifest = self.load_version(project_id, number)
            meta = self._commit(project_id, {k: manifest.get(k) for k in ("format", "format_version", "chapter", "client")},
                                f"restored from version {number}")
            self._write_thumb(project_id, manifest)
        return self._public(meta)

    def _write_thumb(self, project_id: str, manifest: dict) -> None:
        files = (manifest.get("chapter") or {}).get("files") or {}
        first = sorted(k for k in files if k.startswith("output/")) or sorted(k for k in files if k.startswith("inputs/"))
        if not first:
            return
        try:
            data = (self.root / project_id / "blobs" / files[first[0]]).read_bytes()
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                return
            h, w = image.shape[:2]
            width = 360
            height = min(int(h * width / w), 480)        # tall webtoon pages: keep the top
            scaled = cv2.resize(image, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)[:height]
            ok, jpg = cv2.imencode(".jpg", scaled, [cv2.IMWRITE_JPEG_QUALITY, 82])
            if ok:
                atomic_write(self.root / project_id / "thumb.jpg", jpg.tobytes())
        except Exception as exc:              # a thumbnail must never break a save
            log.warning("Project %s: thumbnail failed: %s", project_id, exc)

    def thumb(self, project_id: str) -> Path:
        path = self._dir(project_id) / "thumb.jpg"
        if not path.is_file():
            raise ProjectNotFound("No thumbnail yet.")
        return path

    # ---- open -----------------------------------------------------------------------------------
    def materialize(self, project_id: str, target: Path, number: int | None = None) -> tuple[int, dict]:
        """Copy the files of a version into `target` (a new chapter folder). Returns (version, manifest)."""
        version, manifest = self.load_version(project_id, number)
        files = (manifest.get("chapter") or {}).get("files") or {}
        blobs = self._dir(project_id) / "blobs"
        for relative, sha in files.items():
            if not FILE_RE.match(relative):
                raise ProjectError(f"Unexpected file in the project: {relative}")
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(blobs / sha, destination)     # a copy: editing never touches the saved blob
        return version, manifest

    # ---- .wcu export / import -------------------------------------------------------------------
    def export_wcu(self, project_id: str, out: Path) -> Path:
        meta = self.meta(project_id)
        version, manifest = self.load_version(project_id)
        tmp = out.with_name(f".{out.name}.{uuid.uuid4().hex[:6]}.tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as archive:   # PNGs are already compressed
            archive.writestr("project.wcu.json", json.dumps({
                "format": WCU_FORMAT, "format_version": WCU_VERSION, "name": meta["name"],
                **({"series": meta["series"]} if meta.get("series") else {}), "created_at": meta["created_at"], "updated_at": meta["updated_at"], "version": version,
                "manifest": manifest,
            }, ensure_ascii=False, indent=1))
            for sha in sorted(self._manifest_blobs(manifest)):
                archive.write(self._dir(project_id) / "blobs" / sha, f"blobs/{sha}")
        os.replace(tmp, out)
        return out

    def import_wcu(self, data: bytes, name: object | None = None) -> dict:
        if len(data) > MAX_WCU_BYTES:
            raise ProjectError("The .wcu file is too large.")
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
            head = json.loads(archive.read("project.wcu.json").decode("utf-8"))
        except (zipfile.BadZipFile, KeyError, ValueError) as exc:
            raise ProjectError("This is not a Toonix project (.wcu) file.") from exc
        if head.get("format") != WCU_FORMAT or int(head.get("format_version", 0)) > WCU_VERSION:
            raise ProjectError("This .wcu file was made by a newer Toonix version.")
        manifest = head.get("manifest") or {}
        files = (manifest.get("chapter") or {}).get("files") or {}
        if not isinstance(files, dict) or not all(FILE_RE.match(k) and SHA_RE.match(str(v)) for k, v in files.items()):
            raise ProjectError("The .wcu file lists invalid page files.")
        names = {PurePosixPath(n) for n in archive.namelist()}
        project = self.create(name or head.get("name") or "Imported project")
        if head.get("series"):
            project = self.set_series(project["id"], head["series"])
        try:
            folder = self._dir(project["id"])
            for sha in set(files.values()):
                if PurePosixPath(f"blobs/{sha}") not in names:
                    raise ProjectError("The .wcu file is incomplete (a page is missing).")
                blob = archive.read(f"blobs/{sha}")
                if hashlib.sha256(blob).hexdigest() != sha:
                    raise ProjectError("The .wcu file is damaged (a page does not match its checksum).")
                atomic_write(folder / "blobs" / sha, blob)
            self._commit(project["id"], {k: manifest.get(k) for k in ("format", "format_version", "chapter", "client")}, "imported")
            self._write_thumb(project["id"], manifest)
        except Exception:
            shutil.rmtree(self.root / project["id"], ignore_errors=True)
            raise
        return self.get(project["id"])
