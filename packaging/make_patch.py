"""Make a differential update (toonix/patcher.py) between two built program folders.

    python packaging/make_patch.py OLD_DIR NEW_DIR --from 0.1.3 --to 0.1.4 --out dist/patches \\
        --url-base https://github.com/toonix-labs/toonix-releases/releases/download/v0.1.4/

OLD_DIR must be exactly the published build of the old version (keep each release's dist\\Toonix folder, or extract
it from its installer). Prints the entry to add to the platform's "patches" list in latest-<channel>.json; the
manifest is then signed as usual (docs/UPDATES.md). Only windows-x64 takes patches.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from toonix import patcher  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old_dir", type=Path)
    ap.add_argument("new_dir", type=Path)
    ap.add_argument("--from", dest="from_version", required=True)
    ap.add_argument("--to", dest="to_version", required=True)
    ap.add_argument("--platform", default="windows-x64", choices=["windows-x64"])
    ap.add_argument("--out", type=Path, required=True, help="folder for the patch zip")
    ap.add_argument("--url-base", required=True, help="https folder (release) the zip will be uploaded to")
    a = ap.parse_args(argv)
    if not a.url_base.startswith("https://"):
        raise SystemExit("--url-base precisa ser https://")
    for folder in (a.old_dir, a.new_dir):
        if not (folder / "Toonix.exe").is_file():
            raise SystemExit(f"{folder} não é uma pasta do programa (sem Toonix.exe).")
    a.out.mkdir(parents=True, exist_ok=True)
    name = f"Toonix-patch-{a.from_version}-to-{a.to_version}-{a.platform}.zip"
    info = patcher.make_patch(a.old_dir, a.new_dir, a.out / name, a.from_version, a.to_version, a.platform)
    entry = {"from": a.from_version, "url": a.url_base.rstrip("/") + "/" + name, "size": info["size"],
             "sha256": info["sha256"]}
    print(f"{name}: {info['files']} arquivo(s) ({info['added']} novos), {info['removed']} removido(s); "
          f"download {info['size'] / 1048576:.2f} MB, arquivos novos {info['unpacked'] / 1048576:.2f} MB, "
          f"programa inteiro {info['full_tree'] / 1048576:.1f} MB", file=sys.stderr)
    print(json.dumps(entry, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
