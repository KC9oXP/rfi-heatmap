# rfi-heatmap

Find the pole. A Raspberry Pi 5 + SDR tool for hunting **power-line arcing** and other
broadband RFI: tap-to-measure spot surveys or GPS auto-measure while you drive, an
arc detector that looks for 120 Hz-locked impulses (not just "loud"), and a live map
on the Pi's touchscreen.

- Works with RTL-SDR (incl. v4), HackRF, Airspy, SDRplay via SoapySDR, plus `hackrf_sweep`
- Tune any receiver and set gain (incl. Auto) live from the touchscreen
- Spots coloured by arc score, level or 120 Hz lock; worst spot flagged; CSV / KML export
- USB GPS (gpsd), NMEA over Wi-Fi/Bluetooth, or just tap the map
- Turns the Pi's own screen off while measuring (the display radiates 60 Hz-locked noise)
- `--sim` mode: a fake drive past a fake bad pole, no hardware needed

Install the latest release on a Pi 5 (Raspberry Pi OS 64-bit):

```bash
curl -fsSL https://raw.githubusercontent.com/KC9oXP/rfi-heatmap/main/tools/install-latest.sh | bash
python3 -m rfi_heatmap --sim      # try it, then open http://<pi>:8080/spot
```

### Windows and desktop Linux

Download from [Releases](https://github.com/KC9oXP/rfi-heatmap/releases/latest):

- **Windows 10/11:** `…-setup.exe` (no admin rights needed), or unzip `…-portable.zip` and run `rfi-heatmap.exe`
- **Debian / Ubuntu:** `sudo apt install ./rfi-heatmap_*_all.deb`
- **Other Linux:** `chmod +x rfi-heatmap-*.AppImage`, then run it from a terminal

It opens the survey page in your browser; close the program's window to stop it. Try
`rfi-heatmap --desktop --sim` first, which needs no receiver. The config is `rfi-heatmap/config.yaml` in your home
folder (created on first use) and survey data is in `rfi-data`. Run `rfi-heatmap --list` to see your receivers.

- The Windows packages and AppImage include drivers for RTL-SDR, Airspy, Airspy HF+ and HackRF, but not SDRplay.
- RTL-SDR dongles on Windows need the WinUSB driver, installed once with [Zadig](https://zadig.akeo.ie).
- Screen-off while measuring, kiosk mode and start at boot are only on the Raspberry Pi install.

To build the packages yourself, see [docs/BUILDING.md](docs/BUILDING.md).

Or track development with git: `git clone https://github.com/KC9oXP/rfi-heatmap ~/rfi-heatmap && bash ~/rfi-heatmap/install.sh`.
Releases and changes: see [Releases](https://github.com/KC9oXP/rfi-heatmap/releases) and `CHANGELOG.md`.

73 de KC9OXP

---

Several SDRs listen at the same time on different bands. For every half-second slice the app
measures **how loud** the broadband noise is and **whether it looks like power-line arcing**. Each
measurement is tagged with your phone's GPS. The Pi serves a live map to the phone's browser.
HF tells you you're on the right circuit; VHF narrows it to a few poles; UHF lights up at the pole.

## What the "arc score" means

For each receiver the detector builds a *broadband envelope*: the **median** power across the
passband, about 8,000 times a second. A station only lifts a few FFT bins, so the median ignores it;
an arc impulse lifts every bin at once. From that envelope it computes:

| Number | Meaning | Plain noise | Arcing |
|---|---|---|---|
| `imp` | spikiness: 99.5th percentile vs median, dB | ~1–2 | 8–15+ |
| `sync` | strength of **120 Hz** (or 60 Hz) comb in the envelope, dB over background — i.e. locked to the AC line | ~2–5 | 12–25+ |
| `rich` | harmonics 2–4 vs fundamental. Short arc bursts give a flat comb; a smooth supply buzz doesn't | — | −1 to −6 |
| `score` | 0–100 combining the three | 0–5 | 60–100 |

Bench results on synthetic signals (`python3 -m tests.test_dsp`):

```
noise only                        score   0
strong arcing                     score  97
weak arcing (at the noise floor)  score  34   <- caught by the 120 Hz lock alone
ignition-like random pulses       score   2   <- your truck: not mains-locked
120 Hz smooth buzz (supply)       score  30
big carriers in passband          score   0
```

Ignition noise follows engine RPM, not the 60 Hz grid, so it scores low. One caveat: a gas engine
idling at *exactly* the RPM that puts sparks at 120/s could fool it. Your baseline (below) shows that.

## Hardware

- Raspberry Pi 5 (4 or 8 GB) with the **official 27 W (5 V 5 A) supply**, or a good 12 V→5 V 5 A
  converter in the truck. Without 5 A the Pi limits USB current and dongles drop out.
- **Powered USB 3 hub** for the SDRs. Put the HackRF on its own Pi USB port if it misbehaves.
- SDRs (default plan): **SDRplay** → HF, **Airspy** → 140 MHz, **RTL-SDR v4** → 432 MHz,
  **HackRF** → wide sweep 30 MHz–3 GHz. A second RTL on ~915 MHz is in the config, disabled.
- Antennas: dual-band 2 m/70 cm mag-mount (VHF/UHF, use a diplexer or a second mag-mount),
  a short HF whip on a mag-mount, and an 800–900 MHz whip if you enable that channel.
- **Keep the Pi and hub inside the cab and the antennas on the roof.** The Pi 5, hubs and 12 V
  converters make their own noise. Clip-on ferrites on the USB/power leads help.

## Install

1. Flash **Raspberry Pi OS (64-bit)**, enable SSH, boot, `sudo apt update && sudo apt full-upgrade`.
2. Clone this repo to the Pi as `~/rfi-heatmap` (`git clone https://github.com/KC9oXP/rfi-heatmap ~/rfi-heatmap`), then:
   ```bash
   cd ~/rfi-heatmap && bash install.sh
   ```
   That installs SoapySDR, the **RTL-SDR Blog driver** (the stock one doesn't handle the v4
   properly), Airspy and HackRF tools, a systemd service and a self-signed HTTPS cert.
3. **SDRplay**: their licence means you download the API yourself: sdrplay.com/api → *Linux ARM64*,
   run the `.run` installer, then run `bash install.sh` again to build the Soapy module.
4. Reboot, plug in the SDRs, then:
   ```bash
   python3 -m rfi_heatmap --list
   ```
   Copy the `device:` strings into `config.yaml`. If you have two RTLs, use `driver=rtlsdr,serial=…`.
   Change an RTL's serial with `rtl_eeprom -s 00000002` if both are the same.

### Try it without hardware first

```bash
cd ~/rfi-heatmap && python3 -m rfi_heatmap --sim
```

Open `http://<pi>:8080/`. A fake truck drives a loop past a fake bad pole and a weaker second
source. Pick HF, VHF and UHF in the top-left list to watch the hot area shrink. Then
☰ → *Show top hotspots*.

## Phone ↔ Pi

**Network:** the Pi joins the phone's hotspot. Do this once (it reconnects automatically after that):
```bash
sudo nmcli dev wifi connect "YourHotspotName" password "hotspotpassword"
```
The phone keeps cellular data for the map tiles. Find the Pi's address in the phone's hotspot
"connected devices" list, or try `http://<pi-hostname>.local:8080/`. Bookmark it.

**GPS — pick one:**

1. **Easiest: phone browser.** Open **`https://<pi-ip>:8443/`**, accept the self-signed certificate
   warning (Advanced → Proceed), then ☰ → *Use this phone's GPS*. Browsers only hand out GPS on
   https pages. Alternative: in Chrome open `chrome://flags`, enable *Insecure origins treated as
   secure*, add `http://<pi-ip>:8080`, relaunch, and use plain http. **The page has to stay open
   on screen** (tick *Keep screen on*).
2. **gpsdRelay** (free, F-Droid). Create a **UDP** server sending to the Pi's IP, port **10110**.
   Or create a **TCP** server on the phone and set `gps.nmea_tcp.port` in `config.yaml` to its port.
   The Pi finds the phone automatically (it's the hotspot gateway). This keeps working if you
   switch away from the browser, as long as the app is allowed to keep running.
3. **Bluetooth** (no hotspot or browser needed for GPS). On the phone, install an app that serves
   NMEA over Bluetooth (SPP); "Share GPS" has a Bluetooth mode. Make the phone discoverable,
   then pair from the Pi:
   ```bash
   bluetoothctl
     power on
     agent on
     default-agent
     scan on            # wait for the phone to appear, note its MAC
     pair  AA:BB:CC:DD:EE:FF
     trust AA:BB:CC:DD:EE:FF
     quit
   ```
   In `config.yaml` set `gps.bluetooth: {enabled: true, mac: "AA:BB:CC:DD:EE:FF", channel: auto}`.
   Start the app's Bluetooth sharing, then start rfi-heatmap. The bottom line should show
   `GPS OK · bluetooth`.
4. Later, a USB GPS puck: set `gps.gpsd.enabled: true` (and install gpsd).

The bottom line of the map shows `GPS OK · <source> · age`.

## Updating

```bash
bash ~/rfi-heatmap/tools/update.sh     # git pull + restart; keeps config, gains, data
```

## Running

```bash
sudo systemctl start rfi-heatmap        # or it starts at boot
journalctl -u rfi-heatmap -f            # logs
```

## Spot survey (touchscreen, no GPS needed)

Double-tap **RFI Survey** on the Pi desktop. It starts the receiver app if needed and opens the
survey page full-window.

1. Tap **RADIO**: pick a band preset or type MHz (retunes live, remembered), then **Auto** gain (no OVERLOAD).
2. At a quiet spot, measure once, then press **BASELINE**.
3. Walk or drive to a spot, **tap the map where you are**. It measures for the selected time
   (3/5/10/20 s), saves a numbered spot, then waits. Turn off "measure on tap" if you'd rather
   place the pin first and press **MEASURE**.
4. Spots are coloured by the receiver picked in the "colour" box (UHF is the best pinpointer).
   The worst spot is marked **WORST**. Tap a spot for every receiver's numbers, and tag it
   Pole / Transformer / Car wash.
5. **MORE → Spots CSV / KML** to export. **RFI Stop** on the desktop frees the SDRs for SDRangel.

The map needs internet for its background (the Pi on the phone hotspot is fine). Without it you
still get a grey canvas you can tap on: relative positions and the ranking still work.

### With a USB GPS
`tools/gps-setup.sh` once (installs gpsd, turns it on in config.yaml). Then on the survey page:
- **MEASURE HERE (GPS)** measures at your live position (the position from the middle of the
  measurement, since you keep moving). Tapping the map still measures at the tapped spot, once.
- **⌖** (bottom-left of the map) keeps the map centred on you; dragging the map turns it off.
- **AUTO** + **every ___ ft** measures by itself each time you've covered that distance
  (presets 50 ft to 1 mile, or custom). With screen-off measuring, the screen is dark most of the
  time in AUTO; tap AUTO again to stop. Drive slowly: at 30 mph a 5 s measurement covers 220 ft.

## Field procedure (drive mode)

1. **Set gains** with the **GAIN** button. Each receiver has a slider, −/+ (3 dB) and **Auto**.
   Auto starts at max gain and steps down until there's no clipping, then backs off 3 dB more.
   Settings are saved (`~/rfi-data/gains.json`) and override `config.yaml`.
   Set the gains once before you drive. "Level vs baseline" is corrected for gain, so changing it
   mid-drive is OK, but the arc score is most consistent if you don't.
2. **Baseline.** Park somewhere quiet, away from lines if you can, with the **engine running**,
   for 15 seconds. Press ☰ → *Set baseline*. Levels then read in dB above that spot, and the
   "Level vs baseline" colouring works. Rev the engine and watch the scores. They should stay
   low. If one band climbs with RPM, that's the truck: re-route that antenna's coax or add ferrite.
3. **Drive slowly** (15–25 mph) up and down the roads along the line. Slower means more samples
   per pole. A 25 m grid works well for VHF, 10 m for UHF.
4. **Read the layers in order:** HF (should be hot everywhere along the circuit) → VHF 140 →
   UHF 432 → HackRF 470–1000. The hot spot should get smaller each step. Turn on 🔊: it clicks
   like a Geiger counter on the selected layer's arc score, so you can keep your eyes on the road.
5. Where UHF peaks, press **MARK** and note the pole number. Switch to Satellite to see the poles.
6. On foot: a handheld 70 cm Yagi on the RTL or Airspy (SDRangel AM, wide filter), or an
   ultrasonic dish, gets you to the exact hardware.
7. Export: ☰ → **KML (arc score)** for Google Earth, with measurements, hotspots and marks.
   That and the CSV are what you hand to the utility.

## Tuning on real noise (please do this once)

Park near the repaired pole. In SDRangel, record about 30 s of IQ on each band (≥1 MS/s, **no
decimation**, gain set so nothing clips), then run:
```bash
python3 tools/analyze_iq.py near_pole_140M.sdriq --plot near_pole_140M.png
```
It prints the detector numbers every half-second. The plot shows the envelope with 8.33 ms
markers and the envelope spectrum with 120 Hz harmonic lines. If real arcing scores lower than
expected, adjust the `arc:` thresholds in `config.yaml` (or send me the output).

## Files

```
rfi_heatmap/dsp.py        arc detector (envelope, impulse, 120 Hz sync, richness, score)
rfi_heatmap/channels.py   SoapySDR channels, hackrf_sweep channel, simulator channel
rfi_heatmap/gps.py        phone browser / NMEA TCP / NMEA UDP / gpsd / sim position sources
rfi_heatmap/store.py      SQLite log (~/rfi-data/rfi.db), CSV/GeoJSON/KML export, hotspots
rfi_heatmap/main.py       web server + WebSocket
rfi_heatmap/static/       phone map UI (Leaflet bundled for offline use)
tools/analyze_iq.py       run the detector on recordings
tests/test_dsp.py         synthetic-signal tests
packaging/                Windows, .deb and AppImage builds
```

## Troubleshooting

- **Tile says ERR**: the dongle isn't found or dropped off USB. The channel retries automatically.
  Check `--list`, the hub's power and `dmesg`.
- **`drops` in the logs**: USB or CPU is falling behind. Lower that channel's `rate` or move it to another port.
- **RTL v4 shows nothing on HF**: that channel only needs VHF/UHF here; HF is the SDRplay's job.
- **HackRF sweep layers flat**: raise `lna_gain`. Only turn on `amp: true` away from strong transmitters.
- **Map blank but tiles show**: no GPS yet. Check the bottom line.
