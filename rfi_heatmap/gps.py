"""Position sources.

All sources feed one GpsHub; the freshest valid fix wins.

  browser   the phone's own GPS via the map page (navigator.geolocation)
  nmea_tcp  connect to an Android NMEA-server app over the hotspot
            (host "auto" = the phone, i.e. the Pi's default gateway)
  nmea_udp  listen for NMEA sentences sent by an app (default port 10110)
  gpsd      a local gpsd (e.g. if you add a USB/Bluetooth GPS later)
  sim       fake drive (bench test)
"""
from __future__ import annotations

import asyncio
import json
import logging
import socket
import struct
import time

log = logging.getLogger("gps")


class GpsHub:
    def __init__(self):
        self.fix = None
        self.counts: dict[str, int] = {}

    def update(self, lat, lon, speed=None, hdg=None, acc=None, src="?", sats=None):
        if lat is None or lon is None:
            return
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return
        self.fix = {"lat": lat, "lon": lon, "spd": speed, "hdg": hdg, "acc": acc,
                    "src": src, "sats": sats, "t": time.time()}
        self.counts[src] = self.counts.get(src, 0) + 1

    def get(self, max_age=3.0):
        if self.fix and time.time() - self.fix["t"] <= max_age:
            return self.fix
        return None

    def status(self):
        f = self.fix
        if not f:
            return {"ok": False, "src": None, "age": None}
        age = time.time() - f["t"]
        return {"ok": age < 3, "src": f["src"], "age": round(age, 1), "lat": f["lat"], "lon": f["lon"],
                "spd": f["spd"], "acc": f["acc"], "sats": f["sats"]}


# ----------------------------------------------------------------------
def _nmea_ok(s: str) -> bool:
    if "*" not in s:
        return True
    body, _, cs = s[1:].partition("*")
    try:
        c = 0
        for ch in body:
            c ^= ord(ch)
        return c == int(cs[:2], 16)
    except ValueError:
        return False


def _coord(v, hemi):
    if not v:
        return None
    dot = v.index(".") if "." in v else len(v)
    deg = float(v[:dot - 2])
    mins = float(v[dot - 2:])
    x = deg + mins / 60.0
    return -x if hemi in ("S", "W") else x


class NmeaParser:
    def __init__(self, hub: GpsHub, src: str):
        self.hub = hub
        self.src = src
        self.sats = None

    def line(self, s: str):
        s = s.strip()
        if not s.startswith("$") or not _nmea_ok(s):
            return
        f = s.split("*")[0].split(",")
        typ = f[0][3:]
        try:
            if typ == "GGA" and len(f) > 7:
                if f[6] and f[6] != "0":
                    self.sats = int(f[7] or 0)
            elif typ == "RMC" and len(f) > 8 and f[2] == "A":
                lat = _coord(f[3], f[4]); lon = _coord(f[5], f[6])
                spd = float(f[7]) * 0.514444 if f[7] else None
                hdg = float(f[8]) if f[8] else None
                self.hub.update(lat, lon, spd, hdg, None, self.src, self.sats)
        except (ValueError, IndexError):
            pass


def default_gateway() -> str | None:
    try:
        with open("/proc/net/route") as fh:
            for ln in fh.readlines()[1:]:
                p = ln.split()
                if p[1] == "00000000" and int(p[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(p[2], 16)))
    except OSError:
        pass
    return None


async def nmea_tcp_client(hub: GpsHub, host: str, port: int):
    parser = NmeaParser(hub, "nmea-tcp")
    while True:
        h = default_gateway() if host == "auto" else host
        if not h:
            await asyncio.sleep(3)
            continue
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(h, port), 5)
            log.info("NMEA TCP connected to %s:%d", h, port)
            while True:
                ln = await asyncio.wait_for(r.readline(), 10)
                if not ln:
                    break
                parser.line(ln.decode("ascii", "ignore"))
            w.close()
        except (OSError, asyncio.TimeoutError):
            pass
        await asyncio.sleep(3)


class _UdpProto(asyncio.DatagramProtocol):
    def __init__(self, parser):
        self.parser = parser

    def datagram_received(self, data, addr):
        for ln in data.decode("ascii", "ignore").splitlines():
            self.parser.line(ln)


async def nmea_udp_listener(hub: GpsHub, port: int):
    loop = asyncio.get_running_loop()
    await loop.create_datagram_endpoint(lambda: _UdpProto(NmeaParser(hub, "nmea-udp")),
                                        local_addr=("0.0.0.0", port))
    log.info("NMEA UDP listening on %d", port)


async def gpsd_client(hub: GpsHub, host="127.0.0.1", port=2947):
    while True:
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
            w.write(b'?WATCH={"enable":true,"json":true};\n')
            await w.drain()
            while True:
                ln = await asyncio.wait_for(r.readline(), 10)
                if not ln:
                    break
                try:
                    m = json.loads(ln)
                except ValueError:
                    continue
                if m.get("class") == "TPV" and m.get("mode", 0) >= 2:
                    hub.update(m.get("lat"), m.get("lon"), m.get("speed"), m.get("track"),
                               m.get("eph"), "gpsd")
            w.close()
        except (OSError, asyncio.TimeoutError):
            pass
        await asyncio.sleep(5)


def _bt_reader(hub: GpsHub, loop, mac: str, channel, stop):
    """Blocking Bluetooth RFCOMM (SPP) reader, run in a thread.

    The phone runs an app that serves NMEA over Bluetooth SPP. channel 'auto'
    tries RFCOMM channels 1..30 and keeps the first one that delivers NMEA.
    """
    import socket as s
    parser = NmeaParser(hub, "bluetooth")
    good = None if channel in (None, "auto") else int(channel)

    def feed(line):
        loop.call_soon_threadsafe(parser.line, line)

    while not stop.is_set():
        chans = [good] if good else list(range(1, 31))
        for ch in chans:
            if stop.is_set():
                return
            sock = None
            try:
                sock = s.socket(s.AF_BLUETOOTH, s.SOCK_STREAM, s.BTPROTO_RFCOMM)
                sock.settimeout(8)
                sock.connect((mac, ch))
                buf = b""
                got_nmea = False
                while not stop.is_set():
                    data = sock.recv(1024)
                    if not data:
                        break
                    buf += data
                    while b"\n" in buf:
                        ln, buf = buf.split(b"\n", 1)
                        txt = ln.decode("ascii", "ignore")
                        if txt.startswith("$"):
                            if not got_nmea:
                                got_nmea = True
                                good = ch
                                log.info("Bluetooth NMEA on %s channel %d", mac, ch)
                            feed(txt)
                    if not got_nmea and len(buf) > 4096:
                        break           # not NMEA on this channel
                if got_nmea:
                    break               # lost connection: retry same channel
            except OSError as e:
                if good:
                    log.debug("bluetooth %s ch%d: %s", mac, ch, e)
            finally:
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass
        stop.wait(5)


async def bluetooth_nmea(hub: GpsHub, mac: str, channel="auto"):
    import threading
    loop = asyncio.get_running_loop()
    stop = threading.Event()
    t = threading.Thread(target=_bt_reader, args=(hub, loop, mac, channel, stop), daemon=True, name="bt-gps")
    t.start()
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        stop.set()


async def sim_gps(hub: GpsHub, world):
    while True:
        lat, lon, spd, hdg = world.position()
        hub.update(lat, lon, spd, hdg, 4.0, "sim", 12)
        await asyncio.sleep(0.5)
