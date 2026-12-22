#!/usr/bin/env bash
# RFI heat map installer for Raspberry Pi 5 (Raspberry Pi OS 64-bit, Bookworm or newer).
# Run from the unpacked folder:   cd ~/rfi-heatmap && bash install.sh
# Safe to re-run (e.g. after installing the SDRplay API).
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
USER_NAME="${SUDO_USER:-$USER}"
BUILD=/tmp/rfi-build
mkdir -p "$BUILD"
say() { printf '\n\033[1;33m== %s\033[0m\n' "$*"; }

if [[ $EUID -eq 0 && -z "${SUDO_USER:-}" ]]; then
  echo "Run as your normal user (the script uses sudo where needed)."; exit 1
fi

say "System packages"
sudo apt-get update
sudo apt-get install -y git cmake build-essential pkg-config libusb-1.0-0-dev openssl curl \
  python3-numpy python3-yaml python3-aiohttp \
  python3-soapysdr soapysdr-tools libsoapysdr-dev \
  soapysdr-module-airspy soapysdr-module-hackrf hackrf airspy
sudo apt-get install -y wlopm wlr-randr 2>/dev/null || true

# --------------------------------------------------------------------------
say "RTL-SDR Blog driver (needed for the RTL-SDR v4 / R828D)"
if ! ldconfig -p | grep -q "/usr/local/lib/librtlsdr.so"; then
  # the distro librtlsdr can't drive a v4 properly; replace it
  sudo apt-get purge -y '^librtlsdr' rtl-sdr soapysdr-module-rtlsdr soapysdr0.8-module-rtlsdr 2>/dev/null || true
  rm -rf "$BUILD/rtl-sdr-blog"
  git clone --depth 1 https://github.com/rtlsdrblog/rtl-sdr-blog "$BUILD/rtl-sdr-blog"
  cmake -S "$BUILD/rtl-sdr-blog" -B "$BUILD/rtl-sdr-blog/build" -DINSTALL_UDEV_RULES=ON -DDETACH_KERNEL_DRIVER=ON
  make -C "$BUILD/rtl-sdr-blog/build" -j4
  sudo make -C "$BUILD/rtl-sdr-blog/build" install
  sudo ldconfig
  echo 'blacklist dvb_usb_rtl28xxu' | sudo tee /etc/modprobe.d/blacklist-rtl.conf >/dev/null
else
  echo "already installed"
fi

if ! SoapySDRUtil --info 2>/dev/null | grep -q rtlsdr; then
  say "SoapyRTLSDR (built against the RTL-SDR Blog driver)"
  rm -rf "$BUILD/SoapyRTLSDR"
  git clone --depth 1 https://github.com/pothosware/SoapyRTLSDR "$BUILD/SoapyRTLSDR"
  cmake -S "$BUILD/SoapyRTLSDR" -B "$BUILD/SoapyRTLSDR/build"
  make -C "$BUILD/SoapyRTLSDR/build" -j4
  sudo make -C "$BUILD/SoapyRTLSDR/build" install
  sudo ldconfig
fi

# --------------------------------------------------------------------------
say "SDRplay"
if ls /usr/local/lib/libsdrplay_api.so* >/dev/null 2>&1; then
  if ! SoapySDRUtil --info 2>/dev/null | grep -q sdrplay; then
    rm -rf "$BUILD/SoapySDRPlay3"
    git clone --depth 1 https://github.com/pothosware/SoapySDRPlay3 "$BUILD/SoapySDRPlay3"
    cmake -S "$BUILD/SoapySDRPlay3" -B "$BUILD/SoapySDRPlay3/build"
    make -C "$BUILD/SoapySDRPlay3/build" -j4
    sudo make -C "$BUILD/SoapySDRPlay3/build" install
    sudo ldconfig
  fi
  sudo systemctl enable --now sdrplay.service 2>/dev/null || sudo systemctl enable --now sdrplay_apiService.service 2>/dev/null || true
  echo "SDRplay support OK"
else
  cat <<'EOF'
  SDRplay API not found. SDRplay's licence means it has to be downloaded by you:
    1. On the Pi, go to https://www.sdrplay.com/api/  -> "API 3.x for Linux ARM64" (Raspberry Pi 64-bit)
    2. chmod +x SDRplay_RSP_API-Linux-*.run && sudo ./SDRplay_RSP_API-Linux-*.run
    3. Re-run:  bash install.sh
  The app runs fine without it; the HF channel just shows an error until then.
EOF
fi

# --------------------------------------------------------------------------
say "USB permissions"
sudo usermod -aG plugdev "$USER_NAME" || true

say "Map library (Leaflet) for offline use"
mkdir -p "$APP_DIR/rfi_heatmap/static/vendor"
for f in leaflet.js leaflet.css; do
  curl -fsSL "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/$f" -o "$APP_DIR/rfi_heatmap/static/vendor/$f" || \
    echo "  (couldn't download $f - the page will load it from the internet instead)"
done
mkdir -p "$APP_DIR/rfi_heatmap/static/vendor/images"
for f in marker-icon.png marker-shadow.png layers.png; do
  curl -fsSL "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/images/$f" -o "$APP_DIR/rfi_heatmap/static/vendor/images/$f" || true
done

say "Config"
if [[ ! -f "$APP_DIR/config.yaml" ]]; then
  sed "s#~/rfi-heatmap/#$APP_DIR/#g" "$APP_DIR/config.example.yaml" > "$APP_DIR/config.yaml"
  echo "created $APP_DIR/config.yaml - edit the device strings (see: python3 -m rfi_heatmap --list)"
else
  echo "keeping existing config.yaml"
fi

say "HTTPS certificate (lets the phone browser share its GPS)"
if [[ ! -f "$APP_DIR/cert.pem" ]]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$(hostname)" \
    -keyout "$APP_DIR/key.pem" -out "$APP_DIR/cert.pem" 2>/dev/null
fi

say "Service"
sudo tee /etc/systemd/system/rfi-heatmap.service >/dev/null <<EOF
[Unit]
Description=RFI heat map (SDR power-line noise logger)
After=network-online.target sdrplay.service
Wants=network-online.target

[Service]
User=$USER_NAME
WorkingDirectory=$APP_DIR
ExecStart=/usr/bin/python3 -m rfi_heatmap -c $APP_DIR/config.yaml
Restart=always
RestartSec=3
Nice=-5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable rfi-heatmap.service

say "Desktop icons"
bash "$APP_DIR/tools/install-desktop.sh" || true

say "Attached SDRs"
cd "$APP_DIR" && python3 -m rfi_heatmap --list || true

cat <<EOF

Done.
  Bench test (no hardware):  cd $APP_DIR && python3 -m rfi_heatmap --sim
  Start for real:            sudo systemctl start rfi-heatmap     (logs: journalctl -u rfi-heatmap -f)
  Map on the phone:          http://$(hostname).local:8080/   or  https://<pi-ip>:8443/
Reboot once so the RTL driver blacklist and USB group take effect.
EOF
