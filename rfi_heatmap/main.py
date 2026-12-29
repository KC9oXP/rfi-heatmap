"""RFI heat map server.

    python3 -m rfi_heatmap -c config.yaml          # real SDRs
    python3 -m rfi_heatmap -c config.yaml --sim    # fake drive, no hardware
    python3 -m rfi_heatmap --list                  # show attached SDRs
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import logging
import os
import shutil
import ssl
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import yaml
from aiohttp import WSMsgType, web

from . import gps as gpsmod
from .channels import build_channels
from .store import Store
from . import __version__

log = logging.getLogger("rfi")
HERE = Path(__file__).parent
STATIC = HERE / "static"
FROZEN = getattr(sys, "frozen", False)      # running from the Windows package or the AppImage
if FROZEN:
    # use the SDR drivers and HackRF tools shipped inside the package
    os.environ["SOAPY_SDR_PLUGIN_PATH"] = os.path.join(sys._MEIPASS, "soapy-modules")
    os.environ["PATH"] = sys._MEIPASS + os.pathsep + os.environ.get("PATH", "")


class App:
    def __init__(self, cfg: dict, sim: bool):
        self.cfg = cfg
        self.sim = sim
        data_dir = Path(os.path.expanduser(cfg.get("data_dir", "~/rfi-data")))
        data_dir.mkdir(parents=True, exist_ok=True)
        self.store = Store(str(data_dir / ("rfi-sim.db" if sim else "rfi.db")))
        if sim or cfg.get("new_survey_on_start", False):
            self.store.new_session(("SIM " if sim else "") + time.strftime("Survey %Y-%m-%d %H:%M"))
        else:
            self.store.resume_latest()
        self.baselines = self.store.baselines()
        self.hist: dict[str, collections.deque] = collections.defaultdict(lambda: collections.deque(maxlen=60))
        self.latest: dict[str, dict] = {}
        self.hub = gpsmod.GpsHub()
        self.clients: set[web.WebSocketResponse] = set()
        self.capture = None      # active spot measurement
        self.queue: asyncio.Queue = None
        self.world = None
        if sim:
            from .sim import SimWorld
            s = cfg.get("sim", {})
            self.world = SimWorld(s.get("lat", 41.6820), s.get("lon", -85.9767), s.get("speed_mps", 11.0))
        self.loop = None
        # gains changed from the web page are kept here and override config.yaml
        self.gain_file = data_dir / ("gains-sim.json" if sim else "gains.json")
        self.gain_over = {}
        try:
            self.gain_over = json.loads(self.gain_file.read_text())
        except (OSError, ValueError):
            pass
        for c in cfg.get("channels", []):
            ov = self.gain_over.get(c.get("id"))
            if ov:
                if "gain" in ov:
                    c.pop("gains", None)
                if "gains" in ov:
                    c.pop("gain", None)
                c.update(ov)
        self.channels = build_channels(cfg, self._emit_threadsafe, self.world)
        self.by_id = {c.id: c for c in self.channels}
        for c in self.channels:
            c.on_gain = self._save_gain

    def _save_gain(self, ch_id, upd):
        e = self.gain_over.setdefault(ch_id, {})
        if "gain" in upd:
            e.pop("gains", None)
        if "gains" in upd:
            e.pop("gain", None)
        e.update(upd)
        tmp = self.gain_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.gain_over, indent=1))
        tmp.replace(self.gain_file)

    # ---------------------------------------------------------------
    def _emit_threadsafe(self, layer, d):
        self.loop.call_soon_threadsafe(self.queue.put_nowait, (layer, d, time.time()))

    def layers(self):
        out = []
        for c in self.channels:
            out += [{"id": i, "name": n, "freq": f, "kind": c.kind} for i, n, f in c.layers()]
        return out

    async def consumer(self):
        while True:
            layer, d, t = await self.queue.get()
            fix = self.hub.get(float(self.cfg.get("gps", {}).get("max_age", 3.0)))
            lvl = d.get("level")
            # input-referred level: remove the receiver gain so changing gain
            # mid-drive doesn't shift "level vs baseline"
            lin = lvl - d["gain"] if (lvl is not None and d.get("gain") is not None) else lvl
            self.hist[layer].append(lin)
            base = self.baselines.get(layer)
            rec = {"t": round(t, 2), "ch": layer, **d,
                   "rel": round(lin - base, 2) if (lin is not None and base is not None) else None,
                   "lat": fix["lat"] if fix else None, "lon": fix["lon"] if fix else None,
                   "spd": fix["spd"] if fix else None}
            self.latest[layer] = rec
            self.store.add(rec)
            cap = self.capture
            if cap and t >= cap["t_from"]:
                cap["recs"].setdefault(layer, []).append(rec)
            await self.broadcast({"type": "meas", **rec})

    async def broadcast(self, msg):
        if not self.clients:
            return
        s = json.dumps(msg)
        dead = []
        for ws in self.clients:
            try:
                await ws.send_str(s)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def ticker(self):
        while True:
            await asyncio.sleep(1.0)
            self.store.flush()
            await self.broadcast(self.status())

    def status(self):
        st = {}
        for c in self.channels:
            s = c.status()
            for lid, _, _ in c.layers():
                st[lid] = s
        rx = {c.id: {"name": c.name, "kind": c.kind, **c.status()} for c in self.channels}
        return {"type": "status", "gps": self.hub.status(), "ch": st, "rx": rx,
                "session": self.store.session, "baselines": self.baselines, "t": time.time()}

    # --- screen blanking: the Pi touchscreen radiates 60 Hz-locked noise ------
    def _wl_env(self):
        env = dict(os.environ)
        rt = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        env["XDG_RUNTIME_DIR"] = rt
        if not env.get("WAYLAND_DISPLAY"):
            try:
                socks = sorted(f for f in os.listdir(rt) if f.startswith("wayland-") and not f.endswith(".lock"))
                if socks:
                    env["WAYLAND_DISPLAY"] = socks[0]
            except OSError:
                pass
        return env

    async def _wlr(self, *args):
        exe = shutil.which("wlr-randr")
        if not exe:
            return None
        try:
            p = await asyncio.create_subprocess_exec(exe, *args, env=self._wl_env(),
                                                     stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await asyncio.wait_for(p.communicate(), 5)
            if p.returncode != 0:
                log.warning("wlr-randr %s: %s", " ".join(args), err.decode(errors="ignore").strip())
                return None
            return out.decode(errors="ignore")
        except (OSError, asyncio.TimeoutError) as e:
            log.warning("wlr-randr: %s", e)
            return None

    async def screen(self, on: bool):
        out_name = self.cfg.get("screen", {}).get("output", "auto")
        if out_name == "auto":
            if not getattr(self, "_screen_out", None):
                txt = await self._wlr()
                if txt:
                    for ln in txt.splitlines():
                        if ln and not ln[0].isspace():
                            self._screen_out = ln.split()[0]
                            break
            out_name = getattr(self, "_screen_out", None)
        if not out_name:
            return False
        # wlr-randr output off: proven to remove the panel's 60 Hz noise. (wlopm/DPMS is ignored
        # by the official DSI panel and leaves the compositor thinking the screen is off.)
        # The page reloads itself when the screen comes back, so the browser can't stay frozen.
        method = self.cfg.get("screen", {}).get("method", "output")
        if method == "none":
            return False
        if method == "backlight":
            return await self._backlight(on)
        ok = await self._wlr("--output", out_name, "--on" if on else "--off")
        return ok is not None

    async def _backlight(self, on: bool):
        import glob
        ok = False
        for d in glob.glob("/sys/class/backlight/*"):
            ok = await self._run(["sudo", "-n", "tee", f"{d}/bl_power"], stdin=b"0\n" if on else b"1\n") or ok
        return ok

    async def _run(self, cmd, stdin=None):
        try:
            p = await asyncio.create_subprocess_exec(*cmd, env=self._wl_env(), stdin=asyncio.subprocess.PIPE,
                                                     stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            _, err = await asyncio.wait_for(p.communicate(stdin), 5)
            if p.returncode != 0:
                log.warning("%s: %s", " ".join(cmd), err.decode(errors="ignore").strip())
            return p.returncode == 0
        except (OSError, asyncio.TimeoutError) as e:
            log.warning("%s: %s", cmd[0], e)
            return False

    async def run_capture(self, secs, lat, lon, note, blank=True):
        """Collect `secs` of results from every receiver, summarise, save one spot."""
        if self.capture:
            return
        secs = float(min(60, max(2, secs)))
        t0 = time.time()
        settle = 0.6
        await self.broadcast({"type": "capture", "state": "start", "secs": secs, "t": t0, "blank": blank})
        blanked = False
        try:
            if blank:
                await asyncio.sleep(0.4)            # let the page draw "measuring" first
                blanked = await self.screen(False)
                settle = 2.2 if blanked else 0.6    # switching transient + analysis window
            # skip the first part so every analysis window is clean and post-tap
            self.capture = {"t_from": time.time() + settle, "recs": {}}
            fixes = []
            t_end = time.time() + secs + settle
            while time.time() < t_end:
                await asyncio.sleep(min(0.5, max(0.05, t_end - time.time())))
                f = self.hub.get(3)
                if f and time.time() >= self.capture["t_from"]:
                    fixes.append((f["lat"], f["lon"], f.get("spd")))
            cap, self.capture = self.capture, None
        finally:
            self.capture = None
            if blanked:
                await self.screen(True)
                await asyncio.sleep(0.8)
                await self.broadcast({"type": "screen_back"})
        if lat is None and fixes:
            # position from the middle of the measurement (you keep driving while it measures)
            lat, lon, _ = fixes[len(fixes) // 2]
        elif lat is None:
            fix = self.hub.get(5)
            if fix:
                lat, lon = fix["lat"], fix["lon"]

        def med(v):
            v = [x for x in v if x is not None]
            return round(statistics.median(v), 2) if v else None

        def mx(v):
            v = [x for x in v if x is not None]
            return round(max(v), 5) if v else None
        data = {}
        for layer, recs in cap["recs"].items():
            data[layer] = {
                "n": len(recs),
                "score_med": med([r.get("score") for r in recs]),
                "score_max": mx([r.get("score") for r in recs]),
                "level_med": med([r.get("level") for r in recs]),
                "rel_med": med([r.get("rel") for r in recs]),
                "sync_med": med([r.get("sync") for r in recs]),
                "imp_med": med([r.get("imp") for r in recs]),
                "ovl_max": mx([r.get("ovl") for r in recs]),
                "gain": recs[-1].get("gain"),
                "freq_mhz": round(recs[-1]["freq"] / 1e6, 4) if recs[-1].get("freq") else None,
            }
        if blank:
            for d in data.values():
                d["screen_off"] = blanked
        sid = self.store.add_spot(t0, secs, lat, lon, note, data)
        await self.broadcast({"type": "capture", "state": "done"})
        await self.broadcast({"type": "spot", "spot": {"id": sid, "t": t0, "secs": secs, "lat": lat, "lon": lon,
                                                       "note": note, "data": data}})

    def sim_screenless(self):
        return False

    async def run_autogain(self, ch):
        """Auto gain with the screen off, so the display's own noise doesn't set the gain."""
        if self.capture or getattr(self, "_autogain_busy", False):
            ch.command({"op": "auto"})
            return
        self._autogain_busy = True
        blanked = False
        try:
            await self.broadcast({"type": "capture", "state": "start", "secs": 12, "t": time.time(),
                                  "blank": True, "what": "autogain"})
            await asyncio.sleep(0.4)
            blanked = await self.screen(False)
            await asyncio.sleep(1.5 if blanked else 0)       # let the switch-off transient pass
            ch.command({"op": "auto"})
            await asyncio.sleep(1.0)
            t_end = time.time() + 30
            while time.time() < t_end and ch.ginfo.get("auto"):
                await asyncio.sleep(0.5)
        finally:
            self._autogain_busy = False
            if blanked:
                await self.screen(True)
                await asyncio.sleep(0.8)
                await self.broadcast({"type": "screen_back"})
            else:
                await self.broadcast({"type": "capture", "state": "done"})
            g = (ch.ginfo.get("overall") or {}).get("val")
            await self.broadcast({"type": "autogain_done", "ch": ch.id, "gain": g})

    def set_baseline(self, layer=None):
        done = {}
        for lid, h in self.hist.items():
            if layer and lid != layer:
                continue
            vals = [v for v in list(h)[-20:] if v is not None]
            if len(vals) >= 4:
                b = round(statistics.median(vals), 2)
                self.baselines[lid] = b
                self.store.set_baseline(lid, b)
                done[lid] = b
        return done

    # --- http -------------------------------------------------------
    async def ws_handler(self, req):
        ws = web.WebSocketResponse(heartbeat=15)
        await ws.prepare(req)
        self.clients.add(ws)
        await ws.send_str(json.dumps({"type": "hello", "version": __version__, "layers": self.layers(),
                                      "session": self.store.session, "sim": self.sim,
                                      "baselines": self.baselines}))
        try:
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    continue
                try:
                    msg = json.loads(m.data)
                except ValueError:
                    continue
                typ = msg.get("type")
                if typ == "gps" and not self.sim:
                    self.hub.update(msg.get("lat"), msg.get("lon"), msg.get("spd"), msg.get("hdg"),
                                    msg.get("acc"), "phone-browser")
                elif typ == "mark":
                    fix = self.hub.get(10)
                    mid = self.store.add_mark(fix["lat"] if fix else None, fix["lon"] if fix else None,
                                              (msg.get("note") or "")[:200])
                    await self.broadcast({"type": "mark", "id": mid, "note": msg.get("note"),
                                          "lat": fix["lat"] if fix else None, "lon": fix["lon"] if fix else None,
                                          "t": time.time()})
                elif typ == "baseline":
                    b = self.set_baseline(msg.get("layer"))
                    await ws.send_str(json.dumps({"type": "baseline_set", "values": b}))
                elif typ == "tune":
                    ch = self.by_id.get(str(msg.get("ch", "")))
                    if ch and ch.kind != "sweep":
                        ch.command({"op": "freq", "value": float(msg["mhz"]) * 1e6})
                        # old baseline/history belong to the old frequency
                        self.baselines.pop(ch.id, None)
                        self.hist.pop(ch.id, None)
                        asyncio.get_running_loop().call_later(0.8, lambda: asyncio.ensure_future(
                            self.broadcast({"type": "layers", "layers": self.layers()})))
                elif typ in ("gain", "autogain"):
                    ch = self.by_id.get(str(msg.get("ch", "")).split(":")[0])
                    if ch:
                        if typ == "autogain":
                            if msg.get("blank") and not self.sim_screenless():
                                asyncio.create_task(self.run_autogain(ch))
                            else:
                                ch.command({"op": "auto"})
                        else:
                            ch.command({"op": "set", "value": msg.get("value"), "element": msg.get("element")})
                elif typ == "measure":
                    asyncio.create_task(self.run_capture(float(msg.get("secs", 5)), msg.get("lat"),
                                                         msg.get("lon"), (msg.get("note") or "")[:200],
                                                         bool(msg.get("blank", True))))
                elif typ == "spot_delete":
                    self.store.delete_spot(int(msg["id"]))
                    await self.broadcast({"type": "spot_deleted", "id": int(msg["id"])})
                elif typ == "spot_note":
                    self.store.update_spot_note(int(msg["id"]), (msg.get("note") or "")[:200])
                elif typ == "resume_session":
                    sid = self.store.resume(int(msg.get("id")))
                    await self.broadcast({"type": "session", "session": sid})
                elif typ == "new_session":
                    self.store.flush()
                    sid = self.store.new_session(msg.get("name"))
                    await self.broadcast({"type": "session", "session": sid})
        finally:
            self.clients.discard(ws)
        return ws

    async def index(self, req):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    async def api_points(self, req):
        sid = int(req.query.get("session") or self.store.session)
        self.store.flush()
        pts = self.store.points(sid, req.query.get("ch"))
        return web.json_response({"session": sid, "points": pts, "marks": self.store.marks(sid)})

    async def exit_ui(self, req):
        # close the kiosk browser opened by tools/rfi-launch.sh (receivers keep running)
        killed = []
        if not shutil.which("pkill"):       # Windows: the page is an ordinary browser tab
            return web.json_response({"ok": True, "closed": killed})
        for pat in ("rfi-survey-browser", "rfi-kiosk", "kiosk.*localhost:8080", "app=http://localhost:8080"):
            r = subprocess.run(["pkill", "-f", pat], check=False)
            if r.returncode == 0:
                killed.append(pat)
        if not killed:   # last resort: any browser showing this page in kiosk mode
            for exe in ("chromium", "chromium-browser", "firefox", "firefox-esr"):
                subprocess.run(["pkill", "-f", f"{exe}.*--kiosk"], check=False)
        log.info("exit-ui: closed %s", killed or "kiosk browsers")
        return web.json_response({"ok": True, "closed": killed})

    async def spot_page(self, req):
        return web.FileResponse(STATIC / "spot.html", headers={"Cache-Control": "no-cache"})

    async def api_spots(self, req):
        sid = int(req.query.get("session") or self.store.session)
        return web.json_response({"session": sid, "spots": self.store.spots(sid),
                                  "center": [self.cfg.get("sim", {}).get("lat", 41.682),
                                             self.cfg.get("sim", {}).get("lon", -85.977)]})

    async def api_spots_export(self, req):
        sid = int(req.query.get("session") or self.store.session)
        fmt = req.match_info["fmt"]
        stamp = time.strftime("%Y%m%d-%H%M")
        if fmt == "csv":
            body, ct = self.store.export_spots_csv(sid), "text/csv"
        elif fmt == "kml":
            body, ct = self.store.export_spots_kml(sid, req.query.get("layer")), "application/vnd.google-earth.kml+xml"
        else:
            raise web.HTTPNotFound()
        return web.Response(text=body, content_type=ct,
                            headers={"Content-Disposition": f'attachment; filename="rfi-spots-{sid}-{stamp}.{fmt}"'})

    async def api_sessions(self, req):
        return web.json_response({"current": self.store.session, "sessions": self.store.sessions()})

    async def api_hotspots(self, req):
        sid = int(req.query.get("session") or self.store.session)
        self.store.flush()
        return web.json_response(self.store.hotspots(sid, req.query["ch"], req.query.get("metric", "score"),
                                                     float(req.query.get("cell", 25))))

    async def api_export(self, req):
        sid = int(req.query.get("session") or self.store.session)
        ch = req.query.get("ch") or None
        fmt = req.match_info["fmt"]
        self.store.flush()
        stamp = time.strftime("%Y%m%d-%H%M")
        if fmt == "csv":
            body, ctype = self.store.export_csv(sid), "text/csv"
        elif fmt == "geojson":
            body, ctype = self.store.export_geojson(sid, ch), "application/geo+json"
        elif fmt == "kml":
            body, ctype = self.store.export_kml(sid, ch, req.query.get("metric", "score")), \
                "application/vnd.google-earth.kml+xml"
        else:
            raise web.HTTPNotFound()
        fn = f"rfi-session{sid}-{(ch or 'all').replace(':', '_')}-{stamp}.{fmt}"
        return web.Response(text=body, content_type=ctype,
                            headers={"Content-Disposition": f'attachment; filename="{fn}"'})

    # ---------------------------------------------------------------
    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue()
        for c in self.channels:
            c.start()
        g = self.cfg.get("gps", {})
        tasks = [self.consumer(), self.ticker()]
        if self.sim:
            tasks.append(gpsmod.sim_gps(self.hub, self.world))
        else:
            if g.get("nmea_tcp", {}).get("enabled", True):
                tasks.append(gpsmod.nmea_tcp_client(self.hub, g.get("nmea_tcp", {}).get("host", "auto"),
                                                    int(g.get("nmea_tcp", {}).get("port", 50000))))
            if g.get("nmea_udp", {}).get("enabled", True):
                await gpsmod.nmea_udp_listener(self.hub, int(g.get("nmea_udp", {}).get("port", 10110)))
            bt = g.get("bluetooth", {})
            if bt.get("enabled") and bt.get("mac"):
                tasks.append(gpsmod.bluetooth_nmea(self.hub, bt["mac"], bt.get("channel", "auto")))
            if g.get("gpsd", {}).get("enabled", False):
                tasks.append(gpsmod.gpsd_client(self.hub, g["gpsd"].get("host", "127.0.0.1"),
                                                int(g["gpsd"].get("port", 2947))))
        self._tasks = [asyncio.create_task(t) for t in tasks]
        if not self.sim:
            asyncio.create_task(self._screen_startup())

    async def _screen_startup(self):
        await asyncio.sleep(2)
        if shutil.which("wlopm"):
            out = await self._wlr()   # find output name
            await self.screen(True)
            for ln in (out or "").splitlines():
                if ln and not ln[0].isspace():
                    await self._run(["wlopm", "--on", ln.split()[0]])
        else:
            await self.screen(True)

    def make_web(self):
        @web.middleware
        async def no_cache(request, handler):
            resp = await handler(request)
            # always fetch fresh page/script after an update
            if request.path == "/" or request.path.startswith(("/static/", "/spot", "/api/")):
                if not request.path.startswith("/static/vendor/"):
                    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            return resp

        app = web.Application(middlewares=[no_cache])
        app.router.add_get("/", self.index)
        app.router.add_get("/ws", self.ws_handler)
        app.router.add_get("/spot", self.spot_page)
        app.router.add_post("/api/exit-ui", self.exit_ui)
        app.router.add_get("/api/spots", self.api_spots)
        app.router.add_get("/api/spots/export/{fmt}", self.api_spots_export)
        app.router.add_get("/api/points", self.api_points)
        app.router.add_get("/api/sessions", self.api_sessions)
        app.router.add_get("/api/hotspots", self.api_hotspots)
        app.router.add_get("/api/export/{fmt}", self.api_export)
        app.router.add_static("/static", STATIC)

        async def on_start(_):
            await self.start()
        app.on_startup.append(on_start)

        async def on_stop(_):
            for c in self.channels:
                c.stop()
            self.store.flush()
        app.on_shutdown.append(on_stop)
        return app


# ----------------------------------------------------------------------
def deep_merge(a, b):
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


DEFAULTS = {
    "data_dir": "~/rfi-data",
    "web": {"port": 8080, "https_port": 8443, "cert": "~/rfi-heatmap/cert.pem", "key": "~/rfi-heatmap/key.pem"},
    "gps": {"max_age": 3.0, "nmea_tcp": {"enabled": True, "host": "auto", "port": 50000},
            "nmea_udp": {"enabled": True, "port": 10110}, "gpsd": {"enabled": False}},
    "arc": {},
    "channels": [],
}


def list_devices():
    try:
        import SoapySDR
        SoapySDR.loadModules()
        drv = {os.path.basename(m).lower() for m in SoapySDR.listModules()}
        known = ("rtlsdr", "airspyhf", "airspy", "hackrf", "sdrplay")
        have = [k for k in known if any(k + "support." in m for m in drv)]
        print("SDR drivers:", ", ".join(have) or "none")
        devs = SoapySDR.Device.enumerate()
        print(f"SoapySDR found {len(devs)} device(s):")
        for d in devs:
            kv = {k: d[k] for k in d.keys()}
            args = ",".join(f"{k}={kv[k]}" for k in ("driver", "serial") if k in kv)
            print(f"  device: \"{args}\"   ({kv.get('label', '')})")
    except ImportError:
        print("SoapySDR python module not installed (run install.sh)")
    if shutil.which("hackrf_info"):
        out = subprocess.run(["hackrf_info"], capture_output=True, text=True).stdout
        print("HackRF tools:", "OK" if "version" in out else "installed but not working")
        sers = [ln.split(":")[1].strip() for ln in out.splitlines() if "Serial number" in ln]
        print("HackRF serials (for the sweep channel):", sers or "none")


def example_config() -> Path | None:
    for d in (Path(getattr(sys, "_MEIPASS", HERE)), HERE.parent):
        if (d / "config.example.yaml").exists():
            return d / "config.example.yaml"
    return None


def open_browser(url):
    """Open the page once the server answers."""
    for _ in range(60):
        if is_running(url):
            break
        time.sleep(0.5)
    # a bundled app must not hand its own libraries to the system browser
    saved = os.environ.get("LD_LIBRARY_PATH")
    orig = os.environ.get("LD_LIBRARY_PATH_ORIG")
    if FROZEN and sys.platform != "win32":
        os.environ.pop("LD_LIBRARY_PATH", None)
        if orig:
            os.environ["LD_LIBRARY_PATH"] = orig
    try:
        webbrowser.open(url)
    finally:
        if saved is not None:
            os.environ["LD_LIBRARY_PATH"] = saved


def is_running(url):
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return b"RFI" in r.read()
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser(description="Drive-around RFI / power-line arc heat map")
    ap.add_argument("-c", "--config", default=str(Path.home() / "rfi-heatmap" / "config.yaml"))
    ap.add_argument("--sim", action="store_true", help="fake drive with synthetic signals, no hardware")
    ap.add_argument("--list", action="store_true", help="list attached SDRs and exit")
    ap.add_argument("--desktop", action="store_true",
                    help="create a config on first use and open the survey page in the browser")
    ap.add_argument("--port", type=int, help="web port (default: from the config, else 8080)")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--version", action="version", version=f"rfi-heatmap {__version__}")
    a = ap.parse_args()
    if FROZEN and len(sys.argv) == 1:       # double-clicked
        a.desktop = True
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if a.list:
        list_devices()
        return
    if a.desktop and not a.sim and not os.path.exists(a.config) and example_config():
        Path(a.config).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(example_config(), a.config)
        log.info("created %s - edit it to match your receivers (see --list)", a.config)
    user = {}
    if os.path.exists(a.config):
        with open(a.config, encoding="utf-8") as fh:
            user = yaml.safe_load(fh) or {}
    elif not a.sim:
        raise SystemExit(f"config not found: {a.config}")
    cfg = deep_merge(DEFAULTS, user)
    if a.sim and not cfg["channels"]:
        cfg["channels"] = [{"id": "hf", "name": "HF 3.3 MHz", "freq": 3.3e6},
                           {"id": "vhf", "name": "VHF 140 MHz", "freq": 140e6},
                           {"id": "uhf", "name": "UHF 432 MHz", "freq": 432e6}]
    if a.port:
        cfg["web"]["port"] = a.port
    if a.desktop:
        url = f"http://localhost:{cfg['web']['port']}/spot"
        if is_running(url):
            log.info("already running - opening %s", url)
            open_browser(url)
            return
        threading.Thread(target=open_browser, args=(url,), daemon=True).start()
        log.info("close this window to stop rfi-heatmap")
    app = App(cfg, a.sim)
    wapp = app.make_web()
    w = cfg["web"]

    async def run():
        runner = web.AppRunner(wapp)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", int(w["port"])).start()
        log.info("rfi-heatmap %s  map: http://<pi-address>:%s/", __version__, w["port"])
        cert, key = os.path.expanduser(w.get("cert", "")), os.path.expanduser(w.get("key", ""))
        if w.get("https_port") and os.path.exists(cert) and os.path.exists(key):
            ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
            ctx.load_cert_chain(cert, key)
            await web.TCPSite(runner, "0.0.0.0", int(w["https_port"]), ssl_context=ctx).start()
            log.info("map (https, phone GPS): https://<pi-address>:%s/", w["https_port"])
        while True:
            await asyncio.sleep(3600)

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    except OSError as e:
        log.error("could not start: %s (is port %s already in use? try --port 8081)", e, w["port"])
        if a.desktop and sys.stdin and sys.stdin.isatty():
            input("Press Enter to close. ")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
