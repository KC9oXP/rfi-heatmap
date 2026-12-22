#!/usr/bin/env bash
# Diagnostics for rfi-heatmap.  Run on the Pi:  bash ~/rfi-heatmap/tools/diag.sh
APP="$HOME/rfi-heatmap"
echo "=== VERSION"; grep -o '"[0-9.]*"' "$APP/rfi_heatmap/__init__.py"; git -C "$APP" log --oneline -1 2>/dev/null
echo "=== APP RUNNING"; systemctl is-active rfi-heatmap; pgrep -af 'python3 -m [r]fi_heatmap' | cut -c1-90
echo "=== PAGE THE PI SERVES"; curl -s localhost:8080/spot | grep -c 'id="verLine"' | sed 's/^/has version line: /'
echo "=== DISPLAY CONTROL"
RT="/run/user/$(id -u)"; WL=$(ls "$RT" 2>/dev/null | grep -E '^wayland-[0-9]+$' | head -1)
echo "wayland socket: ${WL:-none}  compositor: $(pgrep -l -x labwc || pgrep -l -x wayfire || echo '?')"
for t in wlopm wlr-randr; do printf '%s: ' $t; command -v $t || echo "NOT INSTALLED"; done
XDG_RUNTIME_DIR=$RT WAYLAND_DISPLAY=$WL wlopm 2>&1 | head -3
XDG_RUNTIME_DIR=$RT WAYLAND_DISPLAY=$WL wlr-randr 2>&1 | head -2
echo "=== APP LOG (screen/gps)"; journalctl -u rfi-heatmap -n 400 --no-pager 2>/dev/null | grep -iE "wlopm|wlr|screen|gps|gpsd|error|Traceback" | tail -12
echo "=== GPSD (8 s)"; systemctl is-active gpsd
timeout 8 gpspipe -w 2>/dev/null | grep -m4 TPV | grep -oE '"mode":[0-9]|"lat":[0-9.-]+|"lon":[0-9.-]+' | paste -sd' ' - || echo "no TPV"
echo "=== WHAT THE APP SEES"
python3 - <<'PY'
import asyncio, json
try:
    import aiohttp
except ImportError:
    print("aiohttp missing"); raise SystemExit
async def m():
    async with aiohttp.ClientSession() as s:
        async with s.ws_connect("http://localhost:8080/ws") as ws:
            seen = []
            for _ in range(40):
                msg = json.loads((await asyncio.wait_for(ws.receive(), 5)).data)
                if msg.get("type") == "hello": print("app version:", msg.get("version"))
                if msg.get("type") == "status":
                    g = msg["gps"]; seen.append((g.get("lat"), g.get("lon"), g.get("age"), g.get("src")))
                    if len(seen) >= 4: break
            for x in seen: print("gps:", x)
            print("position changing:", len({(a, b) for a, b, _, _ in seen}) > 1)
try: asyncio.run(m())
except Exception as e: print("could not reach app:", e)
PY
