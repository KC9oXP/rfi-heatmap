#!/usr/bin/env bash
# Build releases/rfi-heatmap-VERSION-ARCH.AppImage for the machine this runs on (x86_64 or aarch64).
# Needs desktop-file-utils (apt) and the environment in packaging/environment.yml:
#   micromamba create -f packaging/environment.yml
#   micromamba run -n rfi-heatmap-build bash packaging/linux/build-appimage.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
VER="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' rfi_heatmap/__init__.py)"
ARCH="$(uname -m)"
DIR="$ROOT/build/AppDir"
OUT="$ROOT/releases/rfi-heatmap-${VER}-${ARCH}.AppImage"
TOOL="$ROOT/build/appimagetool-$ARCH.AppImage"
mkdir -p build releases

python -m PyInstaller --noconfirm --distpath dist --workpath build/pyinstaller packaging/rfi-heatmap.spec

rm -rf "$DIR"
mkdir -p "$DIR/usr/lib"
cp -r dist/rfi-heatmap "$DIR/usr/lib/rfi-heatmap"
cp packaging/linux/rfi-heatmap.desktop packaging/linux/rfi-heatmap.png "$DIR/"
cat > "$DIR/AppRun" <<'EOF'
#!/bin/sh
exec "$(dirname "$(readlink -f "$0")")/usr/lib/rfi-heatmap/rfi-heatmap" "$@"
EOF
chmod +x "$DIR/AppRun"

if [[ ! -x "$TOOL" ]]; then
  curl -fsSL --retry 3 -o "$TOOL.part" \
    "https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-$ARCH.AppImage"
  chmod +x "$TOOL.part"
  mv "$TOOL.part" "$TOOL"
fi
ARCH="$ARCH" "$TOOL" --appimage-extract-and-run --no-appstream "$DIR" "$OUT"
chmod +x "$OUT"
echo "Built $OUT"
