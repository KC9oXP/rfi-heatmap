#!/usr/bin/env bash
# Install a new rfi-heatmap.zip that was copied to ~ . Run:  bash ~/rfi-heatmap/tools/update.sh
cd "$HOME" || exit 1
[[ -f rfi-heatmap.zip ]] || { echo "no ~/rfi-heatmap.zip"; exit 1; }
pkill -f '[r]fi-survey-browser'; pkill -f '[r]fi-kiosk'
sudo -n systemctl stop rfi-heatmap 2>/dev/null
pkill -f 'python3 -m [r]fi_heatmap'
unzip -o rfi-heatmap.zip >/dev/null && echo UNZIPPED || exit 1
bash rfi-heatmap/tools/install-desktop.sh
sudo -n systemctl start rfi-heatmap && echo INSTALLED-OK
