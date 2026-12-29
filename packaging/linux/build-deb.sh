#!/usr/bin/env bash
# Build releases/rfi-heatmap_VERSION_all.deb  (any Linux with dpkg-deb; pure Python, so one
# package covers x64 PCs and the Raspberry Pi).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
VER="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' rfi_heatmap/__init__.py)"
PKG="$ROOT/build/deb"
OUT="$ROOT/releases/rfi-heatmap_${VER}_all.deb"
rm -rf "$PKG"
APP="$PKG/usr/share/rfi-heatmap"
DOC="$PKG/usr/share/doc/rfi-heatmap"
install -d "$APP" "$DOC" "$PKG/DEBIAN" "$PKG/usr/bin" "$ROOT/releases"

cp -r rfi_heatmap "$APP/"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +
install -m644 config.example.yaml "$APP/"
# run by path, not "-m", so an ~/rfi-heatmap checkout in the current folder can't shadow it
install -m644 packaging/launcher.py "$APP/launcher.py"
install -m644 README.md CHANGELOG.md "$DOC/"
install -m644 LICENSE "$DOC/copyright"
install -Dm644 packaging/linux/rfi-heatmap.desktop "$PKG/usr/share/applications/rfi-heatmap.desktop"
install -Dm644 packaging/linux/rfi-heatmap.png "$PKG/usr/share/icons/hicolor/256x256/apps/rfi-heatmap.png"
cat > "$PKG/usr/bin/rfi-heatmap" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/share/rfi-heatmap/launcher.py "$@"
EOF
chmod -R u=rwX,go=rX "$PKG"
chmod 755 "$PKG/usr/bin/rfi-heatmap"

cat > "$PKG/DEBIAN/control" <<EOF
Package: rfi-heatmap
Version: $VER
Architecture: all
Maintainer: KC9OXP <kc9oxp@users.noreply.github.com>
Section: hamradio
Priority: optional
Installed-Size: $(du -sk "$PKG/usr" | cut -f1)
Depends: python3 (>= 3.10), python3-numpy, python3-yaml, python3-aiohttp
Recommends: python3-soapysdr, soapysdr-module-rtlsdr, soapysdr-module-airspy, soapysdr-module-hackrf, hackrf
Suggests: gpsd, wlr-randr
Homepage: https://github.com/KC9oXP/rfi-heatmap
Description: Find power-line arcing with SDR receivers
 Measures broadband noise on several SDR receivers at once, scores how much it
 looks like 60/120 Hz power-line arcing, and maps it live in a web browser.
 Includes a simulator that needs no hardware.
EOF
dpkg-deb --root-owner-group --build "$PKG" "$OUT"
