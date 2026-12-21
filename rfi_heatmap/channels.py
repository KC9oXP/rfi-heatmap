"""Receiver channels. Each runs in its own thread and calls `emit(ch_id, dict)`.

Kinds
-----
SoapyChannel   any SoapySDR device (RTL-SDR, Airspy, SDRplay, HackRF in IQ mode)
               -> full arc detector (level, impulse, 120 Hz sync, score)
SweepChannel   `hackrf_sweep` wide sweeps -> broadband level per segment
               (one map layer per segment; no time-domain arc test)
SimChannel     synthetic IQ driven by the fake drive, for bench tests
"""
from __future__ import annotations

import collections
import logging
import shutil
import subprocess
import threading
import time

import numpy as np

from .dsp import ArcAnalyzer, ArcParams

log = logging.getLogger("channels")


def arc_params(cfg: dict) -> ArcParams:
    p = ArcParams()
    for k, v in (cfg or {}).items():
        if hasattr(p, k):
            setattr(p, k, type(getattr(p, k))(v))
    return p


class Channel:
    kind = "iq"

    def __init__(self, cfg: dict, emit, arc_cfg: dict | None = None):
        self.cfg = cfg
        self.id = cfg["id"]
        self._cfg_name = cfg.get("name", self.id)
        dev = str(cfg.get("device", ""))
        drv = dev.split("driver=")[1].split(",")[0] if "driver=" in dev else ""
        self.label = cfg.get("label") or {"rtlsdr": "RTL", "hackrf": "HackRF", "airspy": "Airspy",
                                          "airspyhf": "Airspy HF", "sdrplay": "SDRplay"}.get(drv, "")
        self.freq = float(cfg.get("freq", 0))
        self.emit = emit
        self.arc_cfg = arc_cfg or {}
        self.state = "starting"
        self.error = ""
        self.last_ok = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run_forever, name=self.id, daemon=True)
        self.cmds = collections.deque()     # gain commands from the web UI
        self.ginfo = {}                     # gain ranges/values for the web UI
        self.on_gain = None                 # callback(ch_id, cfg_update) to persist

    def command(self, cmd: dict):
        self.cmds.append(cmd)

    @property
    def name(self):
        if self.kind == "sweep" or not self.freq:
            return self._cfg_name
        f = self.freq / 1e6
        ftxt = f"{f:.3f}".rstrip("0").rstrip(".") if f < 100 else f"{f:.2f}".rstrip("0").rstrip(".")
        return f"{ftxt} MHz" + (f" ({self.label})" if self.label else f" ({self._cfg_name})")

    def layers(self):
        """Map layers this channel produces: list of (layer_id, label, freq_hz)."""
        return [(self.id, self.name, self.freq)]

    def info(self):
        return {"id": self.id, "name": self.name, "freq": self.freq, "kind": self.kind,
                "layers": [{"id": i, "name": n, "freq": f} for i, n, f in self.layers()]}

    def status(self):
        return {"state": self.state, "err": self.error, "gain": self.ginfo, "freq": self.freq,
                "tunable": self.kind != "sweep",
                "age": round(time.time() - self.last_ok, 1) if self.last_ok else None}

    def _persist(self, upd):
        if self.on_gain:
            try:
                self.on_gain(self.id, upd)
            except Exception as e:
                log.warning("saving gain for %s: %s", self.id, e)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run_forever(self):
        backoff = 2.0
        while not self._stop.is_set():
            try:
                self.state = "starting"
                self.run()
                backoff = 2.0
            except Exception as e:  # keep driving even if a dongle drops off USB
                self.state = "error"
                self.error = str(e)[:200]
                log.warning("%s: %s (retry in %.0fs)", self.id, e, backoff)
                self._stop.wait(backoff)
                backoff = min(backoff * 1.5, 15.0)

    def run(self):
        raise NotImplementedError

    # --- live gain (shared) -------------------------------------------------
    def _hw_set(self, element, v):
        raise NotImplementedError

    def _hw_tune(self, f):
        raise NotImplementedError

    def _refresh_ginfo(self):
        pass

    def _set_overall(self, v):
        o = self.ginfo["overall"]
        v = float(min(o["max"], max(o["min"], v)))
        self._hw_set(None, v)
        self._skip = 1
        self._refresh_ginfo()

    def _apply(self, cmd):
        op = cmd.get("op")
        try:
            if op == "set":
                if cmd.get("element"):
                    self._hw_set(str(cmd["element"]), float(cmd["value"]))
                    self._skip = 1
                    self._refresh_ginfo()
                    gains = {k: e["val"] for k, e in self.ginfo["elements"].items()}
                    self.cfg["gains"] = gains
                    self.cfg.pop("gain", None)
                    self._persist({"gains": gains})
                else:
                    self._set_overall(float(cmd["value"]))
                    g = self.ginfo["overall"]["val"]
                    self.cfg["gain"] = g
                    self.cfg.pop("gains", None)
                    self._persist({"gain": g})
                self._auto = None
                log.info("%s: gain -> %s", self.id, self.ginfo["overall"]["val"])
            elif op == "freq":
                f = float(cmd["value"])
                if not (1e5 <= f <= 6e9):
                    raise ValueError("frequency out of range")
                self._hw_tune(f)
                self.freq = f
                self.cfg["freq"] = f
                self._an = None           # fresh analysis after retune
                self._skip = 1
                self._persist({"freq": f})
                log.info("%s: tuned to %.4f MHz", self.id, f / 1e6)
            elif op == "auto":
                # start at max, step down until no clipping, then 3 dB more for margin
                self._auto = {"ok": 0}
                self._set_overall(self.ginfo["overall"]["max"])
                self.ginfo["auto"] = True
                log.info("%s: auto gain started", self.id)
        except Exception as e:
            log.warning("%s: gain command %s failed: %s", self.id, cmd, e)

    def _auto_step(self, ovl):
        o = self.ginfo["overall"]
        step = max(3.0, o["step"])
        if ovl > 2e-5:
            self._auto["ok"] = 0
            if o["val"] <= o["min"]:
                return self._auto_done()
            self._set_overall(o["val"] - step)
            self.ginfo["auto"] = True
        else:
            self._auto["ok"] += 1
            if self._auto["ok"] >= 3:
                self._set_overall(o["val"] - 3.0)
                self._auto_done()

    def _auto_done(self):
        self._auto = None
        self._refresh_ginfo()
        g = self.ginfo["overall"]["val"]
        self.cfg["gain"] = g
        self.cfg.pop("gains", None)
        self._persist({"gain": g})
        log.info("%s: auto gain settled at %s", self.id, g)


# ----------------------------------------------------------------------
class SoapyChannel(Channel):
    def run(self):
        import SoapySDR
        from SoapySDR import SOAPY_SDR_RX, SOAPY_SDR_CF32

        c = self.cfg
        dev = SoapySDR.Device(c.get("device", ""))
        try:
            ch = int(c.get("channel", 0))
            want = float(c.get("rate", 2.048e6))
            rates = list(dev.listSampleRates(SOAPY_SDR_RX, ch))
            rate = min(rates, key=lambda r: abs(r - want)) if rates else want
            dev.setSampleRate(SOAPY_SDR_RX, ch, rate)
            rate = dev.getSampleRate(SOAPY_SDR_RX, ch)
            if c.get("antenna"):
                dev.setAntenna(SOAPY_SDR_RX, ch, c["antenna"])
            if c.get("bandwidth"):
                dev.setBandwidth(SOAPY_SDR_RX, ch, float(c["bandwidth"]))
            for k, v in (c.get("settings") or {}).items():
                dev.writeSetting(str(k), str(v))
            if c.get("ppm"):
                try:
                    dev.setFrequencyCorrection(SOAPY_SDR_RX, ch, float(c["ppm"]))
                except Exception:
                    pass
            # fixed gain: AGC would ruin level comparisons between places
            try:
                dev.setGainMode(SOAPY_SDR_RX, ch, False)
            except Exception:
                pass
            if c.get("gains"):
                for name, g in c["gains"].items():
                    dev.setGain(SOAPY_SDR_RX, ch, str(name), float(g))
            elif c.get("gain") is not None:
                dev.setGain(SOAPY_SDR_RX, ch, float(c["gain"]))
            dev.setFrequency(SOAPY_SDR_RX, ch, self.freq)

            self._an = ArcAnalyzer(rate, arc_params(self.arc_cfg))
            self._rate = rate
            self._dev, self._ch = dev, ch
            self._auto = None
            self._skip = 0
            self._refresh_ginfo()
            st = dev.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CF32, [ch])
            dev.activateStream(st)
            buf = np.empty(65536, np.complex64)
            log.info("%s: %s @ %.3f MHz, %.3f MS/s, gain %s", self.id, c.get("device"), self.freq / 1e6,
                     rate / 1e6, self.ginfo.get("overall", {}).get("val"))
            self.state = "running"
            self.error = ""
            try:
                overflows = 0
                while not self._stop.is_set():
                    while self.cmds:
                        self._apply(self.cmds.popleft())
                    sr = dev.readStream(st, [buf], buf.size, timeoutUs=1_000_000)
                    if sr.ret > 0:
                        if self._an is None:
                            self._an = ArcAnalyzer(self._rate, arc_params(self.arc_cfg))
                        for r in self._an.push(buf[:sr.ret].copy()):
                            self.last_ok = time.time()
                            d = r.as_dict()
                            d["gain"] = self.ginfo.get("overall", {}).get("val")
                            d["freq"] = self.freq
                            if overflows:
                                d["drops"] = overflows
                                overflows = 0
                            if self._skip:
                                self._skip -= 1      # window straddles a gain change
                            elif self._auto:
                                self._auto_step(d["ovl"])
                            self.emit(self.id, d)
                    elif sr.ret == -4:          # SOAPY_SDR_OVERFLOW: CPU/USB fell behind
                        overflows += 1
                    elif sr.ret == -1:          # timeout
                        if time.time() - (self.last_ok or time.time()) > 5:
                            raise RuntimeError("no samples for 5 s")
                    else:
                        raise RuntimeError(f"readStream error {sr.ret}")
            finally:
                dev.deactivateStream(st)
                dev.closeStream(st)
        finally:
            self._dev = None
            del dev

    # --- live gain / tuning ---------------------------------------------------
    def _hw_tune(self, f):
        from SoapySDR import SOAPY_SDR_RX
        self._dev.setFrequency(SOAPY_SDR_RX, self._ch, f)

    def _hw_set(self, element, v):
        from SoapySDR import SOAPY_SDR_RX
        if element:
            self._dev.setGain(SOAPY_SDR_RX, self._ch, element, v)
        else:
            self._dev.setGain(SOAPY_SDR_RX, self._ch, v)

    def _refresh_ginfo(self):
        from SoapySDR import SOAPY_SDR_RX
        dev, ch = self._dev, self._ch

        def rng(r, v):
            step = r.step() if r.step() > 0 else 1.0
            return {"min": r.minimum(), "max": r.maximum(), "step": step, "val": round(v, 2)}
        info = {"overall": rng(dev.getGainRange(SOAPY_SDR_RX, ch), dev.getGain(SOAPY_SDR_RX, ch)),
                "elements": {}, "auto": bool(getattr(self, "_auto", None))}
        for name in dev.listGains(SOAPY_SDR_RX, ch):
            try:
                info["elements"][name] = rng(dev.getGainRange(SOAPY_SDR_RX, ch, name),
                                             dev.getGain(SOAPY_SDR_RX, ch, name))
            except Exception:
                pass
        self.ginfo = info

# ----------------------------------------------------------------------
class SweepChannel(Channel):
    """Runs `hackrf_sweep` and reports broadband level per frequency segment.

    For each segment and each emit interval:
      level = strongest per-sweep MEDIAN bin power in the segment (dB).
    The median ignores individual stations; a broadband rise lifts it.
    """
    kind = "sweep"

    def __init__(self, cfg, emit, arc_cfg=None):
        super().__init__(cfg, emit, arc_cfg)
        self.segments = [tuple(map(float, s)) for s in cfg.get("segments", [[30, 88], [108, 174], [174, 470], [470, 1000], [1000, 2000]])]
        self.emit_interval = float(cfg.get("emit_interval", 0.5))
        self._restart = False
        self._refresh_ginfo()

    def _refresh_ginfo(self):
        c = self.cfg
        self.ginfo = {"overall": None, "auto": False, "elements": {
            "LNA": {"min": 0, "max": 40, "step": 8, "val": int(c.get("lna_gain", 32))},
            "VGA": {"min": 0, "max": 62, "step": 2, "val": int(c.get("vga_gain", 20))},
            "AMP": {"min": 0, "max": 14, "step": 14, "val": 14 if c.get("amp") else 0}}}

    def _apply(self, cmd):
        if cmd.get("op") != "set" or not cmd.get("element"):
            log.info("%s: only LNA/VGA/AMP can be set on the sweep", self.id)
            return
        el, v = cmd["element"], float(cmd["value"])
        if el == "LNA":
            self.cfg["lna_gain"] = int(min(40, max(0, round(v / 8) * 8)))
        elif el == "VGA":
            self.cfg["vga_gain"] = int(min(62, max(0, round(v / 2) * 2)))
        elif el == "AMP":
            self.cfg["amp"] = v >= 7
        self._refresh_ginfo()
        self._persist({"lna_gain": self.cfg.get("lna_gain", 32), "vga_gain": self.cfg.get("vga_gain", 20),
                       "amp": bool(self.cfg.get("amp"))})
        self._restart = True

    def seg_id(self, lo, hi):
        return f"{self.id}:{int(lo)}-{int(hi)}"

    def layers(self):
        return [(self.seg_id(lo, hi), f"{self.name} {int(lo)}-{int(hi)} MHz", (lo + hi) / 2 * 1e6)
                for lo, hi in self.segments]

    def run(self):
        exe = shutil.which("hackrf_sweep")
        if not exe:
            raise RuntimeError("hackrf_sweep not installed")
        c = self.cfg
        lo = int(min(s[0] for s in self.segments))
        hi = int(max(s[1] for s in self.segments))
        cmd = [exe, "-f", f"{lo}:{hi}", "-w", str(int(c.get("bin_width", 500000))),
               "-l", str(int(c.get("lna_gain", 32))), "-g", str(int(c.get("vga_gain", 20)))]
        if c.get("amp"):
            cmd += ["-a", "1"]
        if c.get("serial"):
            cmd += ["-d", str(c["serial"])]
        log.info("%s: %s", self.id, " ".join(cmd))
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.state = "running"
        self.error = ""
        try:
            freqs: list[float] = []
            pows: list[float] = []
            first_lo = None
            per_seg: dict[str, list[float]] = {}
            t_emit = time.time() + self.emit_interval
            for line in proc.stdout:
                if self._stop.is_set():
                    break
                while self.cmds:
                    self._apply(self.cmds.popleft())
                if self._restart:
                    break
                parts = line.split(",")
                if len(parts) < 7:
                    continue
                try:
                    f_lo = float(parts[2]); bw = float(parts[4])
                    vals = [float(v) for v in parts[6:]]
                except ValueError:
                    continue
                if first_lo is None:
                    first_lo = f_lo
                if f_lo == first_lo and freqs:
                    # one sweep finished
                    self._sweep_done(np.array(freqs), np.array(pows), per_seg)
                    freqs, pows = [], []
                for i, v in enumerate(vals):
                    freqs.append(f_lo + (i + 0.5) * bw)
                    pows.append(v)
                if time.time() >= t_emit and per_seg:
                    t_emit = time.time() + self.emit_interval
                    self.last_ok = time.time()
                    for sid, levels in per_seg.items():
                        self.emit(sid, {"level": round(max(levels), 2),
                                        "mean": round(float(np.mean(levels)), 2),
                                        "sweeps": len(levels)})
                    per_seg = {}
            if self._restart:
                self._restart = False
                log.info("%s: restarting sweep with new gain", self.id)
            elif proc.poll() is not None and not self._stop.is_set():
                raise RuntimeError(f"hackrf_sweep exited ({proc.returncode})")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def _sweep_done(self, f, p, per_seg):
        f = f / 1e6
        for lo, hi in self.segments:
            m = (f >= lo) & (f < hi)
            if np.count_nonzero(m) >= 3:
                per_seg.setdefault(self.seg_id(lo, hi), []).append(float(np.median(p[m])))


# ----------------------------------------------------------------------
class SimChannel(Channel):
    """Fake receiver: synthetic IQ whose arcing strength follows the fake drive."""

    def __init__(self, cfg, emit, arc_cfg=None, world=None):
        super().__init__(cfg, emit, arc_cfg)
        self.world = world
        self.sim_gain = float(cfg.get("gain", 30.0))
        self._auto = None
        self._skip = 0
        self._refresh_ginfo()

    def _hw_set(self, element, v):
        self.sim_gain = round(v, 1)

    def _hw_tune(self, f):
        pass

    def _refresh_ginfo(self):
        self.ginfo = {"overall": {"min": 0.0, "max": 49.6, "step": 0.1, "val": self.sim_gain},
                      "elements": {}, "auto": bool(self._auto)}

    def run(self):
        from .sim import SignalGen
        fs = float(self.cfg.get("rate", 1.024e6))
        g = SignalGen(fs=fs)
        g.ign_amp = 0.15          # the truck's own ignition noise
        g.carriers = g.carriers + [(0.41, 0.2)]   # a strong broadcaster: clips at high gain
        self._an = ArcAnalyzer(fs, arc_params(self.arc_cfg))
        blk = 32768
        self.state = "running"
        t_next = time.time()
        while not self._stop.is_set():
            lat, lon, _, _ = self.world.position()
            g.arc_amp = self.world.arc_amp_at(self.freq, lat, lon)
            while self.cmds:
                self._apply(self.cmds.popleft())
            x = g.block(blk) * np.float32(10 ** ((self.sim_gain - 30.0) / 20))
            x = (np.clip(x.real, -1, 1) + 1j * np.clip(x.imag, -1, 1)).astype(np.complex64)
            if self._an is None:
                self._an = ArcAnalyzer(fs, arc_params(self.arc_cfg))
            for r in self._an.push(x):
                self.last_ok = time.time()
                d = r.as_dict()
                d["gain"] = self.sim_gain
                d["freq"] = self.freq
                if self._skip:
                    self._skip -= 1
                elif self._auto:
                    self._auto_step(d["ovl"])
                self.emit(self.id, d)
            t_next += blk / fs
            dt = t_next - time.time()
            if dt > 0:
                time.sleep(dt)
            elif dt < -2:
                t_next = time.time()


def build_channels(cfg: dict, emit, world=None) -> list[Channel]:
    arc_cfg = cfg.get("arc", {})
    out = []
    for c in cfg.get("channels", []):
        if not c.get("enabled", True):
            continue
        t = c.get("type", "soapy")
        if world is not None:
            if t == "sweep":
                continue
            out.append(SimChannel(c, emit, arc_cfg, world))
        elif t == "soapy":
            out.append(SoapyChannel(c, emit, arc_cfg))
        elif t == "sweep":
            out.append(SweepChannel(c, emit, arc_cfg))
        else:
            raise ValueError(f"unknown channel type {t}")
    return out
