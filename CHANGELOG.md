# Changelog

## v0.1.6 — 2026-12-29
- New packages: Windows installer (.exe) and portable (.zip), Linux .deb, and AppImage for x86_64
  and 64-bit ARM. The Windows packages and AppImage include the RTL-SDR, Airspy, Airspy HF+ and HackRF
  drivers. SDRplay is not included (its licence doesn't allow it).
- `--desktop` creates a config on first use and opens the survey page; `--port` picks the web port.
- `--list` also shows which SDR drivers are available.
- Every push is built and tested; a release is published only if every package passes.
- The Raspberry Pi install and update commands are unchanged.

## v0.1.5 — 2026-12-21
- Geiger-counter clicks on the survey screen (🔊 next to ⌖): click rate follows the live arc score
  of the receiver picked in the "colour" box. Keeps running with the screen off and across the
  page reloads (kiosk browser allowed to play audio without a tap).

## v0.1.4 — 2026-12-21
- Auto gain also turns the screen off (when "Screen off while measuring" is on), so the gain is
  set without the display's own noise. Shows the chosen gain when the screen comes back.

## v0.1.3 — 2026-12-21
- Screen-off while measuring is back on `wlr-randr` (output off), which is what actually removes
  the panel's 60 Hz noise. `wlopm` is not used: the official DSI panel ignores it and it left the
  desktop believing the screen was off, freezing the kiosk page.
- The survey page reloads itself as soon as the screen comes back, so it can't stay frozen.
  AUTO on/off and its distance counter survive the reload.
- Screen is forced on at app start. Optional `screen: {method: backlight | none}` in config.
- Version number shown in the status line and under MORE (was missing).

## v0.1.2 — 2026-12-21
- Fix: map stopped following GPS / AUTO stopped after the first measurement. The screen is now
  powered down with `wlopm` (panel off, window kept) instead of removing the display output,
  which left the kiosk browser frozen. Falls back to wlr-randr if wlopm is missing.
- Page forces a redraw when the screen wakes; follow-me no longer depends on animations;
  live link auto-reconnects if it goes quiet

## v0.1.1 — 2026-12-21
- ✕ EXIT button on the main survey screen (top right); exit now closes the kiosk browser
  reliably whichever browser (Chromium or Firefox) the desktop icon opened

## v0.1.0 — 2026-12-20
First release.

- Arc detector: broadband median envelope (ignores stations in the passband), impulsiveness,
  60/120 Hz mains lock, harmonic richness → 0–100 arc score; overload detection
- Receivers via SoapySDR (RTL-SDR incl. v4, HackRF, Airspy, SDRplay) and `hackrf_sweep`
- Touchscreen spot survey: tap the map or use GPS; AUTO measure every N feet; follow-me;
  screen switched off while measuring (Pi display radiates 60 Hz-locked noise)
- Live tuning (band presets, MHz entry, ±steps) and gain (slider, stages, Auto) from the page
- Surveys resume after restart; reopen any past survey; CSV / GeoJSON / KML export
- Drive map with heat grid and survey spots coloured by score, level or 120 Hz lock
- GPS: USB (gpsd), NMEA TCP/UDP, Bluetooth SPP, phone browser
- Desktop icons (kiosk launcher), installer, update script, `--sim` fake drive, recording analyzer
