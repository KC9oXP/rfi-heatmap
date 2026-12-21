#!/usr/bin/env python3
"""Run the arc detector over a recording, so we can tune it on real noise.

  python3 tools/analyze_iq.py near_pole_140M.sdriq            # SDRangel recording
  python3 tools/analyze_iq.py capture.cu8 --rate 2.048e6      # rtl_sdr raw output
  python3 tools/analyze_iq.py capture.cs16 --rate 2e6
  python3 tools/analyze_iq.py capture.cf32 --rate 2.5e6 --plot out.png

Formats: .sdriq (SDRangel, header read automatically), .cu8 (rtl_sdr),
.cs8 (hackrf_transfer), .cs16, .cf32 / .raw (complex float32).
"""
import argparse
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rfi_heatmap.dsp import ArcAnalyzer  # noqa: E402


def read_sdriq(path):
    with open(path, "rb") as fh:
        hdr = fh.read(32)
    rate, cf, ts, ssize = struct.unpack("<IQQI", hdr[:24])
    dt = np.int16 if ssize == 16 else np.int32
    scale = 32768.0 if ssize == 16 else 8388608.0
    raw = np.memmap(path, dtype=dt, mode="r", offset=32)
    return rate, cf, raw, scale


def blocks(path, rate_arg):
    ext = Path(path).suffix.lower()
    cf = None
    if ext == ".sdriq":
        rate, cf, raw, scale = read_sdriq(path)
        conv = lambda a: (a[0::2].astype(np.float32) + 1j * a[1::2].astype(np.float32)) / scale
    else:
        if not rate_arg:
            sys.exit("--rate is required for raw files")
        rate = rate_arg
        if ext == ".cu8":
            raw = np.memmap(path, dtype=np.uint8, mode="r")
            conv = lambda a: ((a[0::2].astype(np.float32) - 127.5) + 1j * (a[1::2].astype(np.float32) - 127.5)) / 128
        elif ext == ".cs8":
            raw = np.memmap(path, dtype=np.int8, mode="r")
            conv = lambda a: (a[0::2].astype(np.float32) + 1j * a[1::2].astype(np.float32)) / 128
        elif ext == ".cs16":
            raw = np.memmap(path, dtype=np.int16, mode="r")
            conv = lambda a: (a[0::2].astype(np.float32) + 1j * a[1::2].astype(np.float32)) / 32768
        else:
            raw = np.memmap(path, dtype=np.float32, mode="r")
            conv = lambda a: a[0::2] + 1j * a[1::2]
    step = 2 * 262144
    def gen():
        for i in range(0, raw.size - 1, step):
            yield conv(np.asarray(raw[i:i + step])).astype(np.complex64)
    return float(rate), cf, gen()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--rate", type=float)
    ap.add_argument("--plot", help="save envelope + envelope-spectrum PNG (needs matplotlib)")
    a = ap.parse_args()
    rate, cf, gen = blocks(a.file, a.rate)
    print(f"{a.file}: {rate/1e6:.3f} MS/s" + (f", centre {cf/1e6:.4f} MHz" if cf else ""))
    an = ArcAnalyzer(rate)
    rows = []
    t = 0.0
    print(f"{'t':>6} {'level':>7} {'floor':>7} {'imp':>5} {'rate':>6} {'sync':>5} {'Hz':>4} {'rich':>6} {'score':>5} {'ovl':>7}")
    for blk in gen:
        for r in an.push(blk):
            t += r.t_span
            d = r.as_dict()
            rows.append(d)
            print(f"{t:6.1f} {d['level']:7.1f} {d['floor']:7.1f} {d['imp']:5.1f} {d['rate']:6.0f} "
                  f"{d['sync']:5.1f} {d['sync_hz']:4d} {d['rich']:6.1f} {d['score']:5.0f} {d['ovl']:7.5f}")
    if rows:
        sc = np.array([r["score"] for r in rows[4:]] or [0])
        print(f"\nscore median {np.median(sc):.0f}, max {sc.max():.0f};  "
              f"sync median {np.median([r['sync'] for r in rows[4:]] or [0]):.1f} dB")
    if a.plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        env = 10 * np.log10(an.ring[-an.ring_fill:])
        tt = np.arange(env.size) / an.frame_rate * 1000
        x = env - env.mean()
        P = 10 * np.log10(np.abs(np.fft.rfft(x * np.hanning(x.size), an.sync_nfft)) ** 2 + 1e-20)
        f = np.fft.rfftfreq(an.sync_nfft, 1 / an.frame_rate)
        fig, ax = plt.subplots(2, 1, figsize=(11, 7))
        n = int(0.05 * an.frame_rate)
        ax[0].plot(tt[:n], env[:n], lw=0.7)
        for k in range(7):
            ax[0].axvline(k * 8.333, color="r", alpha=0.25)
        ax[0].set_xlabel("ms (red lines 8.33 ms apart = 120 Hz)"); ax[0].set_ylabel("broadband envelope dB")
        m = f < 1000
        ax[1].plot(f[m], P[m], lw=0.7)
        for h in range(1, 9):
            ax[1].axvline(120 * h, color="r", alpha=0.25)
        ax[1].set_xlabel("Hz"); ax[1].set_ylabel("envelope spectrum dB")
        fig.tight_layout(); fig.savefig(a.plot, dpi=110)
        print("saved", a.plot)


if __name__ == "__main__":
    main()
