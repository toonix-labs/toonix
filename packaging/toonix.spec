# PyInstaller spec: a folder build (dist/Toonix/Toonix.exe), no installer. Fase M10a2.
#   .venv313\Scripts\python.exe -m PyInstaller packaging\toonix.spec --noconfirm
# The AI models are NOT inside: they go to the user folder (toonix/paths.py models_root) via
# `Toonix.exe --setup-models` (the installer runs it) or on first use.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "client"), "client"),
         (str(ROOT / "store" / "catalog.json"), "store"),
         (str(ROOT / "store" / "packages"), "store/packages")]
binaries, hiddenimports = [], ["toonix.api.app", "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
                               "uvicorn.protocols.websockets.auto", "uvicorn.lifespan.on"]
for package in ("rapidocr", "onnxruntime", "ctranslate2", "sentencepiece", "webview"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("toonix")

hiddenimports += ["toonix.patcher"]
# Toonix's own code as plain .py files in _internal/toonix (not inside Toonix.exe): a differential update
# (toonix/patcher.py) then replaces only the changed modules instead of the whole 28 MB executable.
a = Analysis([str(ROOT / "packaging" / "launcher.py")], pathex=[str(ROOT)], binaries=binaries, datas=datas,
             hiddenimports=hiddenimports, excludes=["tkinter", "pytest", "easyocr", "torch"], noarchive=False,
             module_collection_mode={"toonix": "py"})
if sys.platform.startswith("linux"):
    # Linux: use the distribution's GTK/WebKit stack, never a copy (a bundled GTK next to the system WebKitGTK breaks
    # on other distros). Without WebKitGTK installed the app opens in the browser (toonix/desktop.py).
    import re
    # libgirepository-1.0 stays bundled: the bundled PyGObject needs it and new distros (Ubuntu 26.04) only ship 2.0
    SYSTEM_GUI = re.compile(r"^lib(gtk|gdk|gdk_pixbuf|glib|gobject|gio|gmodule|pango|cairo|harfbuzz|atk|"
                            r"atspi|epoxy|fontconfig|freetype|X|xcb|xkb|wayland|EGL|GL|gbm|drm|dbus|webkit|javascript"
                            r"|soup|secret|mount|blkid|selinux|pcre|pcre2|uuid"   # + GLib's own deps
                            r"|stdc\+\+|gcc_s)[-_.0-9a-zA-Z]*\.so")   # system C++ runtime: never older than WebKit needs
    # only libraries taken from the build system (/usr/lib, /lib); wheels' own copies (e.g. opencv's libdrm) stay
    a.binaries = [b for b in a.binaries
                  if not (SYSTEM_GUI.match(Path(b[0]).name) and str(b[1]).startswith(("/usr/lib", "/lib")))]
    a.datas = [d for d in a.datas if not d[0].startswith("gi_typelibs")]

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Toonix", icon=str(ROOT / "client" / "icon.ico"),
          console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="Toonix", upx=False)
