#!/usr/bin/env bash
# Puts "RFI Survey" and "RFI Stop" icons on the Pi desktop and in the app menu.
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
chmod +x "$APP_DIR/tools/"*.sh
mkdir -p "$HOME/Desktop" "$HOME/.local/share/applications"
mk() {  # name exec icon file
cat > "$4" <<EOT
[Desktop Entry]
Type=Application
Name=$1
Exec=$2
Icon=$3
Terminal=false
Categories=HamRadio;Utility;
EOT
chmod +x "$4"
}
for d in "$HOME/Desktop" "$HOME/.local/share/applications"; do
  mk "RFI Survey" "$APP_DIR/tools/rfi-launch.sh spot" "network-wireless" "$d/rfi-survey.desktop"
  mk "RFI Drive Map" "$APP_DIR/tools/rfi-launch.sh map" "applications-internet" "$d/rfi-drive-map.desktop"
  mk "RFI Stop" "$APP_DIR/tools/rfi-stop.sh" "process-stop" "$d/rfi-stop.desktop"
done
# let the Pi desktop run .desktop files without the "Execute?" prompt
CONF="$HOME/.config/libfm/libfm.conf"
mkdir -p "$(dirname "$CONF")"
if [[ -f "$CONF" ]] && grep -q '^quick_exec' "$CONF"; then
  sed -i 's/^quick_exec=.*/quick_exec=1/' "$CONF"
elif [[ -f "$CONF" ]] && grep -q '^\[config\]' "$CONF"; then
  sed -i '/^\[config\]/a quick_exec=1' "$CONF"
else
  printf '[config]\nquick_exec=1\n' >> "$CONF"
fi
echo "Desktop icons installed: RFI Survey, RFI Drive Map, RFI Stop"
