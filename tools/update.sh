#!/usr/bin/env bash
# Update rfi-heatmap on the Pi and restart it.
#   git checkout (normal):  bash ~/rfi-heatmap/tools/update.sh
#   offline: copy rfi-heatmap.zip to ~ first, same command
# Your config.yaml, certificate and survey data are never touched.
APP="$HOME/rfi-heatmap"
pkill -f '[r]fi-survey-browser'; pkill -f '[r]fi-kiosk'
sudo -n systemctl stop rfi-heatmap 2>/dev/null
pkill -f 'python3 -m [r]fi_heatmap'
if [[ -d "$APP/.git" ]]; then
  git -C "$APP" pull --ff-only && echo UPDATED-FROM-GITHUB || { echo "git pull failed"; }
elif [[ -f "$HOME/rfi-heatmap.zip" ]]; then
  (cd "$HOME" && unzip -o rfi-heatmap.zip >/dev/null) && echo UNZIPPED
else
  echo "nothing to update from (no git checkout, no ~/rfi-heatmap.zip)"
fi
chmod +x "$APP"/tools/*.sh 2>/dev/null
command -v wlr-randr >/dev/null || sudo -n apt-get install -y wlr-randr >/dev/null 2>&1 || true
bash "$APP/tools/install-desktop.sh"
sudo -n systemctl start rfi-heatmap && echo INSTALLED-OK
