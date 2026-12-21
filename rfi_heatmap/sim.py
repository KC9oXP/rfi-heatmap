"""Synthetic signals and a fake drive, for bench-testing without hardware.

SignalGen makes IQ with receiver noise, a few carriers, and optionally:
  - power-line arcing: bursts of sharp impulses locked to the 120 Hz half-cycles
  - ignition-like random impulses (NOT mains-locked)
  - a 120 Hz-modulated smooth buzz (like a poorly filtered supply)
"""
from __future__ import annotations

import math
import time

import numpy as np

EARTH_R = 6371000.0


class SignalGen:
    def __init__(self, fs=2.048e6, noise=0.01, seed=None, mains_hz=60.0):
        self.fs = fs
        self.noise = noise
        self.rng = np.random.default_rng(seed)
        self.n0 = 0
        self.mains = mains_hz
        self.carriers = [(0.23, 0.05), (-0.31, 0.02), (0.07, 0.008)]  # (freq/fs, amp)
        self.arc_amp = 0.0       # impulse amplitude (linear, same units as noise)
        self.ign_amp = 0.0
        self.ign_rate = 90.0     # pulses/s
        self.buzz_amp = 0.0
        self.arc_phase = 0.31    # where in the half-cycle bursts happen (0..1)
        self.arc_miss = 0.15     # fraction of half-cycles with no burst

    def block(self, n):
        rng = self.rng
        t0 = self.n0
        x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * (self.noise / math.sqrt(2))
        k = np.arange(t0, t0 + n)
        for fr, a in self.carriers:
            x += a * np.exp(2j * np.pi * fr * k)
        if self.buzz_amp > 0:
            env = np.abs(np.sin(2 * np.pi * self.mains * k / self.fs)) ** 4
            x += self.buzz_amp * env * (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / math.sqrt(2)
        if self.arc_amp > 0:
            half = self.fs / (2 * self.mains)
            first = math.ceil((t0 - half) / half)
            last = int((t0 + n) / half) + 1
            for h in range(first, last + 1):
                if rng.random() < self.arc_miss:
                    continue
                centre = h * half + self.arc_phase * half + rng.normal(0, 0.0003 * self.fs)
                for _ in range(rng.poisson(4) + 1):
                    pos = int(centre + rng.normal(0, 0.0002 * self.fs))
                    self._impulse(x, pos - t0, self.arc_amp * rng.uniform(0.4, 1.0))
        if self.ign_amp > 0:
            cnt = rng.poisson(self.ign_rate * n / self.fs)
            for pos in rng.integers(0, n, cnt):
                self._impulse(x, int(pos), self.ign_amp * rng.uniform(0.6, 1.0))
        self.n0 += n
        return x.astype(np.complex64)

    def _impulse(self, x, pos, amp):
        # damped broadband ring, ~4 samples
        ph = self.rng.uniform(0, 2 * np.pi)
        shape = np.array([1.0, -0.6, 0.35, -0.15])
        for i, s in enumerate(shape):
            j = pos + i
            if 0 <= j < x.size:
                x[j] += amp * s * np.exp(1j * (ph + i * 2.1))


# ----------------------------------------------------------------------
def offset_ll(lat, lon, dn, de):
    dlat = dn / EARTH_R
    dlon = de / (EARTH_R * math.cos(math.radians(lat)))
    return lat + math.degrees(dlat), lon + math.degrees(dlon)


def dist_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


class SimWorld:
    """A fake drive: a rectangular route of roads around a 'bad pole'."""

    def __init__(self, lat=41.6820, lon=-85.9767, speed_mps=11.0):
        self.home = (lat, lon)
        # bad pole 30 m off the road, 300 m north of start
        self.pole = offset_ll(lat, lon, 300, 30)
        # second, weaker source (think car wash) on the west road
        self.pole2 = offset_ll(lat, lon, -350, -830)
        corners = [(0, 0), (900, 0), (900, 900), (-700, 900), (-700, -800),
                   (300, -800), (300, 0), (0, 0)]
        self.path = [offset_ll(lat, lon, n, e) for n, e in corners]
        seglen = [dist_m(*self.path[i], *self.path[i + 1]) for i in range(len(self.path) - 1)]
        self.seglen = seglen
        self.total = sum(seglen)
        self.speed = speed_mps
        self.t0 = time.time()

    def position(self, t=None):
        t = time.time() if t is None else t
        d = ((t - self.t0) * self.speed) % self.total
        for i, L in enumerate(self.seglen):
            if d <= L:
                f = d / L if L else 0
                a, b = self.path[i], self.path[i + 1]
                lat = a[0] + (b[0] - a[0]) * f
                lon = a[1] + (b[1] - a[1]) * f
                hdg = math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(lat)), b[0] - a[0])) % 360
                return lat, lon, self.speed, hdg
            d -= L
        return self.path[0][0], self.path[0][1], self.speed, 0.0

    def arc_amp_at(self, freq_hz, lat, lon):
        """Arc impulse amplitude seen at this spot: higher freq falls off faster."""
        out = 0.0
        for (plat, plon), strength in ((self.pole, 1.0), (self.pole2, 0.35)):
            d = max(15.0, dist_m(lat, lon, plat, plon))
            mhz = freq_hz / 1e6
            # HF travels along the line: slow decay. UHF: fast decay.
            scale = 2500.0 / (1 + mhz / 8.0)      # metres
            out += strength * 0.6 * math.exp(-d / scale) * (60.0 / d) ** (0.3 if mhz < 30 else 1.0)
        return out
