"""Arc / power-line-noise detector.

Works on complex IQ blocks from any SDR.

Idea
----
1. Chop IQ into short FFT frames (default 256 points -> ~125 us per frame at 2 MS/s).
2. For each frame take the MEDIAN power across the passband bins. A carrier only
   raises a few bins, so it barely moves the median. A broadband impulse (an arc)
   raises every bin at once, so the median jumps. This gives a "broadband
   envelope" sampled at fs/nfft (~8 kHz) that ignores stations in the passband.
3. From that envelope, every `emit_interval` seconds, compute:
     level_db    mean broadband power (uncalibrated dBFS-ish)
     floor_db    20th percentile (quiet floor between pulses)
     impulse_db  99.5th percentile / median  -> how spiky (Gaussian noise ~1 dB)
     pulse_rate  pulses per second crossing median + 6 dB
     sync_db     strength of 120 Hz (or 60 Hz) harmonics in the envelope
                 spectrum over a longer window -> locked to the AC mains
     score       0..100 combining sync and impulsiveness
     overload    ADC clipping fraction
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class ArcParams:
    nfft: int = 256
    emit_interval: float = 0.5      # seconds between results
    sync_window: float = 2.0        # seconds of envelope used for 60/120 Hz test
    pulse_thresh_db: float = 6.0    # pulse = frame above median + this
    imp_lo: float = 3.0             # impulse_db mapped 0..1 between lo and hi
    imp_hi: float = 15.0
    sync_lo: float = 5.0            # sync_db mapped 0..1 between lo and hi
    sync_hi: float = 16.0
    harm_tol_hz: float = 0.4        # mains drifts << 0.1 Hz, allow for window res
    rich_lo: float = -18.0          # harmonic richness (dB) mapped 0..1
    rich_hi: float = -7.0
    clip_level: float = 0.98        # |I| or |Q| above this (normalised) = clipping


@dataclass
class ArcResult:
    level_db: float
    floor_db: float
    impulse_db: float
    pulse_rate: float
    sync_db: float
    sync_hz: int
    score: float
    overload: float
    t_span: float = 0.0
    extra: dict = field(default_factory=dict)

    def as_dict(self):
        d = {
            "level": round(self.level_db, 2),
            "floor": round(self.floor_db, 2),
            "imp": round(self.impulse_db, 2),
            "rate": round(self.pulse_rate, 1),
            "sync": round(self.sync_db, 2),
            "sync_hz": self.sync_hz,
            "score": round(self.score, 1),
            "ovl": round(self.overload, 5),
        }
        d.update(self.extra)
        return d


def _clip01(x):
    return float(min(1.0, max(0.0, x)))


class ArcAnalyzer:
    def __init__(self, fs: float, params: ArcParams | None = None):
        self.p = params or ArcParams()
        self.fs = float(fs)
        n = self.p.nfft
        self.frame_rate = self.fs / n
        self.win = np.hanning(n).astype(np.float32)
        # bins to use: skip DC (+/-1%) and outer 10% each side (filter roll-off)
        idx = np.fft.fftshift(np.arange(n))
        keep = np.ones(n, bool)
        edge = int(n * 0.10)
        keep[:edge] = False
        keep[n - edge:] = False
        c = n // 2
        dc = max(2, int(n * 0.01))
        keep[c - dc:c + dc + 1] = False
        self.bins = idx[keep]            # indices in unshifted FFT order
        self._k = len(self.bins) // 2
        self._leftover = np.zeros(0, np.complex64)
        self.ring_len = int(round(self.p.sync_window * self.frame_rate))
        self.ring = np.zeros(self.ring_len, np.float64)
        self.ring_fill = 0
        self.emit_frames = max(8, int(round(self.p.emit_interval * self.frame_rate)))
        self._since_emit = 0
        self._clip_count = 0
        self._sample_count = 0
        self._last_rich = -40.0
        # FFT size for envelope spectrum (zero padded for fine bins)
        self.sync_nfft = 1 << int(math.ceil(math.log2(self.ring_len * 4)))

    # ------------------------------------------------------------------
    def push(self, iq: np.ndarray) -> list[ArcResult]:
        """Feed complex64 samples (normalised to +/-1). Returns 0+ results."""
        if iq.size == 0:
            return []
        iq = np.asarray(iq, np.complex64)
        mx = np.maximum(np.abs(iq.real), np.abs(iq.imag))
        self._clip_count += int(np.count_nonzero(mx >= self.p.clip_level))
        self._sample_count += iq.size

        if self._leftover.size:
            iq = np.concatenate([self._leftover, iq])
        n = self.p.nfft
        nfr = iq.size // n
        self._leftover = iq[nfr * n:].copy()
        if nfr == 0:
            return []
        frames = iq[: nfr * n].reshape(nfr, n) * self.win
        spec = np.fft.fft(frames, axis=1)
        p = (spec.real ** 2 + spec.imag ** 2)[:, self.bins]
        env = np.partition(p, self._k, axis=1)[:, self._k].astype(np.float64)
        env = np.maximum(env, 1e-20)
        return self._add_env(env)

    def _add_env(self, env: np.ndarray) -> list[ArcResult]:
        out = []
        pos = 0
        while pos < env.size:
            need = self.emit_frames - self._since_emit
            chunk = env[pos:pos + need]
            self._ring_push(chunk)
            self._since_emit += chunk.size
            pos += chunk.size
            if self._since_emit >= self.emit_frames:
                self._since_emit = 0
                out.append(self._compute())
        return out

    def _ring_push(self, x: np.ndarray):
        m = x.size
        if m >= self.ring_len:
            self.ring[:] = x[-self.ring_len:]
        else:
            self.ring = np.roll(self.ring, -m)
            self.ring[-m:] = x
        self.ring_fill = min(self.ring_len, self.ring_fill + m)

    # ------------------------------------------------------------------
    def _compute(self) -> ArcResult:
        p = self.p
        recent = self.ring[-self.emit_frames:]
        med = float(np.median(recent))
        level_db = 10 * math.log10(float(np.mean(recent)))
        floor_db = 10 * math.log10(float(np.percentile(recent, 20)))
        impulse_db = 10 * math.log10(float(np.percentile(recent, 99.5)) / med)

        thr = med * 10 ** (p.pulse_thresh_db / 10)
        above = recent > thr
        edges = int(np.count_nonzero(above[1:] & ~above[:-1]))
        pulse_rate = edges / (recent.size / self.frame_rate)

        sync_db, sync_hz = self._sync()

        ovl = self._clip_count / max(1, self._sample_count)
        self._clip_count = 0
        self._sample_count = 0

        imp_n = _clip01((impulse_db - p.imp_lo) / (p.imp_hi - p.imp_lo))
        sync_n = _clip01((sync_db - p.sync_lo) / (p.sync_hi - p.sync_lo))
        rich = self._last_rich
        rich_n = _clip01((rich - p.rich_lo) / (p.rich_hi - p.rich_lo))
        score = 100.0 * sync_n * (0.4 + 0.6 * imp_n) * (0.25 + 0.75 * rich_n)
        return ArcResult(level_db, floor_db, impulse_db, pulse_rate,
                         sync_db, sync_hz, score, ovl,
                         t_span=recent.size / self.frame_rate,
                         extra={"rich": round(rich, 1)})

    def _sync(self) -> tuple[float, int]:
        """Strength of mains-locked periodicity in the envelope (dB over background)."""
        if self.ring_fill < self.ring_len * 0.5:
            return 0.0, 0
        x = 10 * np.log10(self.ring[-self.ring_fill:])
        # tame isolated giant pulses so one spike doesn't dominate
        hi = np.percentile(x, 99.9)
        x = np.minimum(x, hi)
        x = x - x.mean()
        x = x * np.hanning(x.size)
        P = np.abs(np.fft.rfft(x, self.sync_nfft)) ** 2
        f = np.fft.rfftfreq(self.sync_nfft, 1.0 / self.frame_rate)
        df = f[1]
        fmax = min(1000.0, self.frame_rate / 2 * 0.9)
        band = (f >= 20) & (f <= fmax)
        # background: exclude everything near multiples of 60 Hz
        near60 = np.abs(((f + 30) % 60) - 30) < 3
        bg_mask = band & ~near60
        bg = float(np.median(P[bg_mask])) if np.any(bg_mask) else 1e-20
        bg = max(bg, 1e-20)
        tol = max(self.p.harm_tol_hz, 1.5 * df)

        def harm_vals(base, n):
            vals = []
            for h in range(1, n + 1):
                fc = base * h
                if fc > fmax:
                    break
                m = (f >= fc - tol) & (f <= fc + tol)
                if np.any(m):
                    vals.append(float(P[m].max()))
            return vals

        best = (0.0, 0, -40.0)
        for base, n in ((120.0, 4), (60.0, 5)):
            v = harm_vals(base, n)
            if not v:
                continue
            s = 10 * math.log10(max(np.mean(v), 1e-20) / bg)
            # richness: harmonics 2..4 relative to the fundamental.
            # Short arc bursts -> flat comb (~ -3 dB). Smooth supply buzz -> -20 dB.
            rich = -40.0
            if len(v) >= 3:
                rich = 10 * math.log10(max(np.mean(v[1:4]), 1e-20) / max(v[0], 1e-20))
            if s > best[0]:
                best = (s, int(base), rich)
        self._last_rich = best[2]
        return best[0], best[1]
