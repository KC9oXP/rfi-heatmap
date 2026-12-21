#!/usr/bin/env bash
# Stop the receiver app (frees the SDRs for SDRangel etc.)
sudo -n systemctl stop rfi-heatmap.service 2>/dev/null
pkill -f "python3 -m rfi_heatmap" 2>/dev/null
pkill -f "rfi-survey-browser" 2>/dev/null
exit 0
