#!/usr/bin/env bash
# One-line install of the latest release:
#   curl -fsSL https://raw.githubusercontent.com/KC9oXP/rfi-heatmap/main/tools/install-latest.sh | bash
set -e
cd "$HOME"
if [[ -d rfi-heatmap/.git ]]; then
  echo "git checkout found - updating instead"; exec bash rfi-heatmap/tools/update.sh
fi
curl -fsSL -o rfi-heatmap.zip https://github.com/KC9oXP/rfi-heatmap/releases/latest/download/rfi-heatmap.zip
unzip -o -q rfi-heatmap.zip
cd rfi-heatmap && bash install.sh
