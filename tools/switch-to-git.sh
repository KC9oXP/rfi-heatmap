#!/usr/bin/env bash
# One-time: turn an unzipped ~/rfi-heatmap into a git checkout of GitHub, keeping config/certs/data.
set -e
cd "$HOME/rfi-heatmap"
[[ -d .git ]] && { echo "already a git checkout"; exit 0; }
git init -q -b main
git remote add origin https://github.com/KC9oXP/rfi-heatmap
git fetch -q --depth 20 origin main
git reset -q --hard origin/main          # replaces program files; config.yaml, *.pem stay (gitignored)
git branch -q -u origin/main
echo "Now tracking GitHub: $(git log --oneline -1)"
