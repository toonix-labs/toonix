#!/usr/bin/env sh
# Development mode: runs Toonix from the source code, no build.
#   - saving a .py file in toonix/ restarts only the server; a change in client/ needs only F5
#   - logs: this terminal (DEBUG) and ~/.local/share/toonix/logs/toonix.log; uses your REAL data in
#     ~/.local/share/toonix/data (set TOONIX_DATA_DIR/TOONIX_LOG_DIR to test with a temporary folder)
# Run setup_linux.sh once first. Details: docs/DEVELOPMENT.md
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo ".venv not found. Run ./setup_linux.sh first."
  exit 1
fi
TOONIX_LOG_LEVEL=DEBUG TOONIX_OPEN_BROWSER=1 exec .venv/bin/python -m toonix --dev
