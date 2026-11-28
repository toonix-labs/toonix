#!/usr/bin/env sh
# Start Toonix on Linux/macOS. The first run installs everything automatically.
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c "import fastapi, uvicorn, cv2, onnxruntime, rapidocr, ctranslate2, sentencepiece" 2>/dev/null; then
  sh ./setup_linux.sh
fi
.venv/bin/python -m toonix.setup_models
# own window (GTK/WebKit or Qt); falls back to the browser when neither is installed
exec .venv/bin/python -m toonix --window
