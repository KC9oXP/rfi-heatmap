# Changelog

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
