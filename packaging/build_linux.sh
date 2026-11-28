#!/usr/bin/env sh
# Folder build of Toonix for Linux (dist/Toonix/Toonix), no package. Needs setup_linux.sh once.
# Details: docs/BUILD_LINUX.md
set -eu
cd "$(dirname "$0")/.."
.venv/bin/python -m pip install --disable-pip-version-check -q -r packaging/requirements-build.txt
.venv/bin/python -m PyInstaller packaging/toonix.spec --noconfirm --distpath dist --workpath build
echo "Built: dist/Toonix/Toonix"
