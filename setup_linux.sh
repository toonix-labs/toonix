#!/usr/bin/env sh
# Toonix one-time setup for Linux/macOS (safe to run again).
set -eu
cd "$(dirname "$0")"

PY=""
for candidate in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && \
     "$candidate" -c 'import sys; raise SystemExit(not ((3,10) <= sys.version_info[:2] <= (3,14)))' 2>/dev/null; then
    PY="$candidate"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.10 - 3.14 is required. Install it (e.g. 'sudo apt install python3 python3-venv') and run again."
  exit 1
fi
if ! "$PY" -c 'import ensurepip' 2>/dev/null; then
  echo "$PY cannot create virtual environments. Run: sudo apt install python3-venv"
  exit 1
fi
if ! "$PY" -c 'import gi; gi.require_version("WebKit2", "4.1")' 2>/dev/null; then
  echo "Note: no GTK/WebKit for the desktop window; Toonix will open in the browser."
  echo "      For its own window run: sudo apt install python3-gi gir1.2-webkit2-4.1"
fi

echo "[1/3] Creating .venv with $PY"
# --system-site-packages: the desktop window (pywebview) uses the system GTK/WebKit bindings (python3-gi)
[ -x .venv/bin/python ] || "$PY" -m venv --system-site-packages .venv
echo "[2/3] Installing Python packages"
.venv/bin/python -m pip install --disable-pip-version-check --upgrade pip
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
if [ "${TOONIX_DEVICE:-auto}" != "cpu" ] && command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
  echo "NVIDIA GPU detected: installing onnxruntime-gpu"
  .venv/bin/python -m pip uninstall -y onnxruntime >/dev/null 2>&1 || true
  if .venv/bin/python -m pip install "onnxruntime-gpu[cuda,cudnn]" && .venv/bin/python -m toonix.gpu_check; then
    :
  else
    echo "GPU acceleration not usable; using CPU"
    .venv/bin/python -m pip uninstall -y onnxruntime-gpu >/dev/null 2>&1 || true
    .venv/bin/python -m pip install onnxruntime
  fi
elif ! .venv/bin/python -c "import onnxruntime" 2>/dev/null; then
  .venv/bin/python -m pip install onnxruntime
fi
echo "[3/3] Downloading AI models"
.venv/bin/python -m toonix.setup_models
echo "Setup complete. Run: sh start_linux.sh"
