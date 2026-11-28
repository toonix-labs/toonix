#!/usr/bin/env sh
# Toonix AppImage (dist/Toonix-<version>-x86_64.AppImage). Fase M11c. Details: docs/BUILD_LINUX.md
# Build it on an OLD base (Ubuntu 22.04, glibc 2.35) so it runs on newer distros too. Needs dist/Toonix
# (packaging/build_linux.sh). GTK/WebKit come from the user's system (not bundled; see packaging/toonix.spec).
set -eu
cd "$(dirname "$0")/.."
VERSION=$(.venv/bin/python -c "import toonix; print(toonix.__version__)")
APPDIR=build/Toonix.AppDir
TOOL=build/appimagetool-x86_64.AppImage
TOOL_URL=https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-x86_64.AppImage
[ -d dist/Toonix ] || { echo "dist/Toonix missing: run packaging/build_linux.sh first"; exit 1; }
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -a dist/Toonix "$APPDIR/usr/lib/toonix"
cp packaging/toonix.desktop "$APPDIR/toonix.desktop"
cp packaging/toonix.desktop "$APPDIR/usr/share/applications/toonix.desktop"
cp client/icon.png "$APPDIR/toonix.png"
cp client/icon.png "$APPDIR/usr/share/icons/hicolor/256x256/apps/toonix.png"
cat > "$APPDIR/AppRun" <<'RUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/toonix/Toonix" "$@"
RUN
chmod +x "$APPDIR/AppRun"
if [ ! -x "$TOOL" ]; then
  wget -q -O "$TOOL" "$TOOL_URL"
  chmod +x "$TOOL"
fi
echo "appimagetool sha256: $(sha256sum "$TOOL" | cut -d' ' -f1)"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" --no-appstream "$APPDIR" "dist/Toonix-$VERSION-x86_64.AppImage"
echo "Built: dist/Toonix-$VERSION-x86_64.AppImage"
