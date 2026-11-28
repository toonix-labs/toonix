#!/usr/bin/env sh
# Toonix .deb (dist/toonix_<version>_amd64.deb) for Debian, Ubuntu, Kali and derivatives. Fase M11c.
# Installs to /opt/toonix with a `toonix` command and a menu entry. User data (~/.local/share/toonix) is never
# touched by install, upgrade or removal. Build on an OLD base (Ubuntu 22.04). Details: docs/BUILD_LINUX.md
set -eu
cd "$(dirname "$0")/.."
VERSION=$(.venv/bin/python -c "import toonix; print(toonix.__version__)")
ROOT=build/deb/toonix_${VERSION}_amd64
[ -d dist/Toonix ] || { echo "dist/Toonix missing: run packaging/build_linux.sh first"; exit 1; }
rm -rf "$ROOT"
mkdir -p "$ROOT/DEBIAN" "$ROOT/opt" "$ROOT/usr/bin" "$ROOT/usr/share/applications" \
         "$ROOT/usr/share/icons/hicolor/256x256/apps"
cp -a dist/Toonix "$ROOT/opt/toonix"
ln -s /opt/toonix/Toonix "$ROOT/usr/bin/toonix"
cp packaging/toonix.desktop "$ROOT/usr/share/applications/toonix.desktop"
cp client/icon.png "$ROOT/usr/share/icons/hicolor/256x256/apps/toonix.png"
SIZE=$(du -sk "$ROOT" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<CTRL
Package: toonix
Version: $VERSION
Architecture: amd64
Maintainer: Toonix
Installed-Size: $SIZE
Depends: libc6 (>= 2.35), libgtk-3-0 | libgtk-3-0t64, gir1.2-gtk-3.0
Recommends: libwebkit2gtk-4.1-0, gir1.2-webkit2-4.1
Section: graphics
Priority: optional
Description: Webtoon and manga cleaning, translation and lettering
 Toonix cleans speech balloons with AI, translates and letters webtoons and manga.
 Without WebKitGTK (Recommends) it opens in the web browser instead of its own window.
CTRL
dpkg-deb --root-owner-group --build "$ROOT" "dist/toonix_${VERSION}_amd64.deb"
echo "Built: dist/toonix_${VERSION}_amd64.deb"
