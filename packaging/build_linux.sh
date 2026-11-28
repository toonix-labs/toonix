#!/usr/bin/env sh
# Folder build of Toonix for Linux (dist/Toonix/Toonix), no package. Needs setup_linux.sh once.
# Details: docs/BUILD_LINUX.md
set -eu
cd "$(dirname "$0")/.."
.venv/bin/python -m pip install --disable-pip-version-check -q -r packaging/requirements-build.txt
# Reproducible build (same code, same files): keep these two values the same in every release.
export PYTHONHASHSEED=0 SOURCE_DATE_EPOCH=1764288000
.venv/bin/python -m PyInstaller packaging/toonix.spec --noconfirm --clean --distpath dist --workpath build
echo "Built: dist/Toonix/Toonix"
