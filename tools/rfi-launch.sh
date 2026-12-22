#!/usr/bin/env bash
# Desktop launcher: make sure the receiver app is running, then open the
# touchscreen page FULL SCREEN (kiosk: no browser toolbars). Exit via MORE -> Exit.
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PAGE="${1:-spot}"; [[ "$PAGE" == map ]] && PAGE=""
URL="http://localhost:8080/$PAGE"
mkdir -p "$HOME/rfi-data"

up() { curl -s -o /dev/null --max-time 2 http://localhost:8080/; }

if ! up; then
  if systemctl cat rfi-heatmap.service >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    sudo -n systemctl start rfi-heatmap.service
  else
    (cd "$APP_DIR" && nohup python3 -m rfi_heatmap -c "$APP_DIR/config.yaml" > "$HOME/rfi-data/app.log" 2>&1 &)
  fi
  for i in $(seq 1 30); do up && break; sleep 1; done
fi

# close any previous survey window first
pkill -f rfi-survey-browser 2>/dev/null; pkill -f rfi-kiosk 2>/dev/null; sleep 0.5

B="$(command -v chromium-browser || command -v chromium || true)"
if [[ -n "$B" ]]; then
  exec "$B" --kiosk "$URL" --password-store=basic --noerrdialogs --disable-infobars \
       --disable-session-crashed-bubble --disable-features=Translate,TouchpadOverscrollHistoryNavigation \
       --overscroll-history-navigation=0 --disable-pinch --touch-events=enabled --autoplay-policy=no-user-gesture-required --check-for-update-interval=31536000 \
       --user-data-dir="$HOME/.config/rfi-survey-browser"
fi
F="$(command -v firefox || command -v firefox-esr || true)"
if [[ -n "$F" ]]; then
  # MOZ_USE_XINPUT2 = proper finger scrolling in Firefox
  PROF="$HOME/.config/rfi-kiosk-firefox"; mkdir -p "$PROF"
  # hand finger gestures to the page (map pinch-zoom), not to Firefox's own page zoom
  cat > "$PROF/user.js" <<'PREFS'
user_pref("dom.w3c_touch_events.enabled", 1);
user_pref("dom.w3c_pointer_events.enabled", true);
user_pref("apz.allow_zooming", false);
user_pref("browser.gesture.pinch.in", "");
user_pref("browser.gesture.pinch.out", "");
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.reportingpolicy.firstRun", false);
PREFS
  export MOZ_USE_XINPUT2=1
  [[ -n "$WAYLAND_DISPLAY" ]] && export MOZ_ENABLE_WAYLAND=1
  exec "$F" --kiosk --profile "$PROF" --no-remote "$URL"
fi
exec xdg-open "$URL"
