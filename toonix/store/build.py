"""Build the official Store packages.

    python -m toonix.store.build            # rebuild every package + update store/catalog.json
    python -m toonix.store.build --check    # exit 1 if a package is missing or out of date (CI/tests)

Sources live in store/plugins/<id>/ (each with plugin.json). The zip is deterministic (sorted
files, fixed timestamps), so the same source always gives the same SHA-256 that the catalog pins
and the PublishPolicy verifies on install.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

STORE = Path(__file__).resolve().parents[2] / "store"
FIXED_TIME = (2020, 1, 1, 0, 0, 0)
SKIP = {"__pycache__", ".DS_Store", "Thumbs.db"}
# Text files are packed with LF line ends: a Windows checkout (git core.autocrlf) gives CRLF, Linux gives LF,
# and the package (and the SHA-256 the catalog pins) must be the same on both.
TEXT = {".js", ".mjs", ".json", ".css", ".html", ".md", ".txt", ".svg"}


def package_bytes(source: Path) -> bytes:
    buffer = io.BytesIO()
    plugin_id = source.name
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(p for p in source.rglob("*") if p.is_file() and not (set(p.parts) & SKIP)):
            info = zipfile.ZipInfo(f"{plugin_id}/{path.relative_to(source).as_posix()}", FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            data = path.read_bytes()
            archive.writestr(info, data.replace(b"\r\n", b"\n") if path.suffix.lower() in TEXT else data)
    return buffer.getvalue()


def _contents(data: bytes | None) -> list | None:
    """What a package holds, independent of the zlib build that compressed it (Windows and Linux differ)."""
    if data is None:
        return None
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return [(i.filename, i.date_time, i.external_attr, archive.read(i)) for i in archive.infolist()]


def build(store: Path = STORE, check: bool = False) -> list[str]:
    catalog_path = store / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    problems: list[str] = []
    for entry in catalog.get("plugins", []):
        source = store / "plugins" / entry["id"]
        if entry.get("source") != "package" or not source.is_dir():
            continue
        manifest = json.loads((source / "plugin.json").read_text(encoding="utf-8"))
        data = package_bytes(source)
        digest = hashlib.sha256(data).hexdigest()
        relative = f"packages/{entry['id']}-{manifest['version']}.zip"
        target = store / relative
        current = target.read_bytes() if target.is_file() else None
        if current is not None and _contents(current) == _contents(data):
            data, digest = current, hashlib.sha256(current).hexdigest()   # same package: keep the published bytes
        up_to_date = current == data and entry.get("sha256") == digest and entry.get("package") == relative \
            and entry.get("version") == manifest["version"]
        if up_to_date:
            continue
        if check:
            problems.append(f"{entry['id']}: package out of date (run python -m toonix.store.build)")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        for old in target.parent.glob(f"{entry['id']}-*.zip"):
            if old != target:
                old.unlink()
        target.write_bytes(data)
        entry.update({"package": relative, "sha256": digest, "version": manifest["version"]})
        problems.append(f"{entry['id']}: built {relative} ({len(data) // 1024} KB, sha256 {digest[:12]}…)")
    if not check:
        catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    messages = build(check=args.check)
    for message in messages:
        print(message)
    if not messages:
        print("All store packages are up to date.")
    return 1 if args.check and messages else 0


if __name__ == "__main__":
    sys.exit(main())
