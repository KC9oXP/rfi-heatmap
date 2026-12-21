#!/usr/bin/env bash
# One-time: USB GPS puck -> gpsd -> rfi-heatmap.   bash ~/rfi-heatmap/tools/gps-setup.sh
set -e
sudo apt-get install -y gpsd gpsd-clients
DEV=$(ls /dev/serial/by-id/* 2>/dev/null | grep -iE 'u-?blox|gps|gnss' | head -1 || true)
[[ -z "$DEV" ]] && DEV=$(ls /dev/ttyACM* 2>/dev/null | head -1 || true)
if [[ -n "$DEV" ]]; then
  sudo sed -i "s#^DEVICES=.*#DEVICES=\"$DEV\"#; s#^GPSD_OPTIONS=.*#GPSD_OPTIONS=\"-n\"#; s#^USBAUTO=.*#USBAUTO=\"true\"#" /etc/default/gpsd
  echo "GPS device: $DEV"
else
  echo "No GPS device found yet - plug it in and run this again."
fi
sudo systemctl enable --now gpsd.socket gpsd.service || true
sudo systemctl restart gpsd || true
cd "$(dirname "$0")/.."
python3 - <<'PY'
import yaml
c = yaml.safe_load(open("config.yaml")) or {}
c.setdefault("gps", {})["gpsd"] = {"enabled": True, "host": "127.0.0.1", "port": 2947}
yaml.safe_dump(c, open("config.yaml", "w"), sort_keys=False)
print("gpsd enabled in config.yaml")
PY
sudo -n systemctl restart rfi-heatmap 2>/dev/null || true
echo "Waiting up to 60 s for a fix (put the puck near a window)..."
timeout 60 gpspipe -w | grep -m1 '"mode":[23]' && echo "GPS FIX OK" || echo "No fix yet - give it a few minutes with sky view."
