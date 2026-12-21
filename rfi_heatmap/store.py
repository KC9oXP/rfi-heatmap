"""SQLite log of every measurement, plus CSV / GeoJSON / KML export."""
from __future__ import annotations

import csv
import io
import json
import math
import sqlite3
import time
from xml.sax.saxutils import escape

COLS = ["t", "ch", "lat", "lon", "spd", "level", "rel", "floor", "imp", "rate",
        "sync", "sync_hz", "rich", "score", "ovl", "gain", "freq"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, started REAL, name TEXT);
CREATE TABLE IF NOT EXISTS meas(session INTEGER, t REAL, ch TEXT, lat REAL, lon REAL, spd REAL,
  level REAL, rel REAL, floor REAL, imp REAL, rate REAL, sync REAL, sync_hz INTEGER,
  rich REAL, score REAL, ovl REAL, gain REAL, freq REAL);
CREATE INDEX IF NOT EXISTS meas_s ON meas(session, ch, t);
CREATE TABLE IF NOT EXISTS marks(id INTEGER PRIMARY KEY, session INTEGER, t REAL,
  lat REAL, lon REAL, note TEXT);
CREATE TABLE IF NOT EXISTS spots(id INTEGER PRIMARY KEY, session INTEGER, t REAL, secs REAL,
  lat REAL, lon REAL, note TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS baselines2(ch TEXT PRIMARY KEY, level REAL, t REAL);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        for col in ("gain", "freq"):           # older databases: add new columns
            try:
                self.db.execute(f"ALTER TABLE meas ADD COLUMN {col} REAL")
            except sqlite3.OperationalError:
                pass
        self.pending = []
        self.session = None

    # sessions -------------------------------------------------------------
    def new_session(self, name=None):
        now = time.time()
        name = name or time.strftime("Drive %Y-%m-%d %H:%M", time.localtime(now))
        cur = self.db.execute("INSERT INTO sessions(started,name) VALUES(?,?)", (now, name))
        self.db.commit()
        self.session = cur.lastrowid
        return self.session

    def sessions(self):
        rows = self.db.execute(
            "SELECT s.id, s.started, s.name, "
            "(SELECT COUNT(*) FROM meas m WHERE m.session=s.id) AS n, "
            "(SELECT COUNT(*) FROM spots p WHERE p.session=s.id) AS spots, "
            "(SELECT MAX(t) FROM meas m WHERE m.session=s.id) AS last "
            "FROM sessions s ORDER BY s.id DESC").fetchall()
        return [dict(r) for r in rows]

    def resume_latest(self):
        """Reopen the most recent survey (so a restart doesn't hide your points)."""
        r = self.db.execute("SELECT id FROM sessions ORDER BY id DESC LIMIT 1").fetchone()
        if r is None:
            return self.new_session()
        self.session = r["id"]
        return self.session

    def resume(self, sid):
        if self.db.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone():
            self.flush()
            self.session = sid
        return self.session

    # baselines ------------------------------------------------------------
    def baselines(self):
        return {r["ch"]: r["level"] for r in self.db.execute("SELECT ch, level FROM baselines2")}

    def set_baseline(self, ch, level):
        self.db.execute("INSERT OR REPLACE INTO baselines2(ch,level,t) VALUES(?,?,?)", (ch, level, time.time()))
        self.db.commit()

    # data -----------------------------------------------------------------
    def add(self, rec: dict):
        self.pending.append(tuple(rec.get(c) for c in COLS))

    def flush(self):
        if self.pending:
            self.db.executemany(
                f"INSERT INTO meas(session,{','.join(COLS)}) VALUES(?,{','.join('?' * len(COLS))})",
                [(self.session,) + p for p in self.pending])
            self.db.commit()
            self.pending = []

    def add_mark(self, lat, lon, note):
        cur = self.db.execute("INSERT INTO marks(session,t,lat,lon,note) VALUES(?,?,?,?,?)",
                              (self.session, time.time(), lat, lon, note))
        self.db.commit()
        return cur.lastrowid

    # spot measurements ------------------------------------------------------
    def add_spot(self, t, secs, lat, lon, note, data):
        cur = self.db.execute("INSERT INTO spots(session,t,secs,lat,lon,note,data) VALUES(?,?,?,?,?,?,?)",
                              (self.session, t, secs, lat, lon, note, json.dumps(data)))
        self.db.commit()
        return cur.lastrowid

    def spots(self, session):
        out = []
        for r in self.db.execute("SELECT * FROM spots WHERE session=? ORDER BY id", (session,)):
            d = dict(r)
            d["data"] = json.loads(d["data"] or "{}")
            out.append(d)
        return out

    def delete_spot(self, sid):
        self.db.execute("DELETE FROM spots WHERE id=?", (sid,))
        self.db.commit()

    def update_spot_note(self, sid, note):
        self.db.execute("UPDATE spots SET note=? WHERE id=?", (note, sid))
        self.db.commit()

    def export_spots_csv(self, session):
        buf = io.StringIO()
        w = csv.writer(buf)
        sp = self.spots(session)
        layers = sorted({k for s in sp for k in s["data"]})
        fields = ["freq_mhz", "score_med", "score_max", "level_med", "rel_med", "sync_med", "imp_med", "ovl_max", "gain"]
        w.writerow(["spot", "time", "lat", "lon", "note"] + [f"{l}.{f}" for l in layers for f in fields])
        for i, s in enumerate(sp, 1):
            row = [i, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s["t"])), s["lat"], s["lon"], s["note"]]
            for l in layers:
                d = s["data"].get(l, {})
                row += [d.get(f) for f in fields]
            w.writerow(row)
        return buf.getvalue()

    def export_spots_kml(self, session, layer=None):
        sp = self.spots(session)
        out = ['<?xml version="1.0" encoding="UTF-8"?>', '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
               f"<name>RFI spots session {session}</name>"]
        for i, s in enumerate(sp, 1):
            if s["lat"] is None:
                continue
            lines = []
            for l, d in s["data"].items():
                lines.append(f"{l}: score {d.get('score_med')} (max {d.get('score_max')}), level {d.get('level_med')} dB"
                             + (f", +{d.get('rel_med')} dB vs baseline" if d.get('rel_med') is not None else ""))
            title = f"#{i}" + (f" {s['note']}" if s["note"] else "")
            if layer and layer in s["data"] and s["data"][layer].get("score_med") is not None:
                title += f" ({layer} {s['data'][layer]['score_med']:.0f})"
            out.append(f"<Placemark><name>{escape(title)}</name><description>{escape(chr(10).join(lines))}</description>"
                       f"<Point><coordinates>{s['lon']:.7f},{s['lat']:.7f}</coordinates></Point></Placemark>")
        out.append("</Document></kml>")
        return "\n".join(out)

    def points(self, session, ch=None, with_pos=True):
        q = f"SELECT {','.join(COLS)} FROM meas WHERE session=?"
        a = [session]
        if ch:
            q += " AND ch=?"
            a.append(ch)
        if with_pos:
            q += " AND lat IS NOT NULL"
        return [dict(r) for r in self.db.execute(q + " ORDER BY t", a)]

    def marks(self, session):
        return [dict(r) for r in self.db.execute("SELECT * FROM marks WHERE session=? ORDER BY t", (session,))]

    # exports --------------------------------------------------------------
    def export_csv(self, session):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["time_iso"] + COLS)
        for p in self.points(session, with_pos=False):
            w.writerow([time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(p["t"]))] + [p[c] for c in COLS])
        return buf.getvalue()

    def export_geojson(self, session, ch=None):
        feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]},
                  "properties": p} for p in self.points(session, ch)]
        feats += [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [m["lon"], m["lat"]]},
                   "properties": {"mark": m["note"], "t": m["t"]}} for m in self.marks(session) if m["lat"]]
        return json.dumps({"type": "FeatureCollection", "features": feats})

    def hotspots(self, session, ch, metric="score", cell_m=25.0, top=10):
        cells = {}
        for p in self.points(session, ch):
            v = p.get(metric)
            if v is None:
                continue
            key = grid_key(p["lat"], p["lon"], cell_m)
            c = cells.get(key)
            if c is None or v > c["v"]:
                cells[key] = {"v": v, "lat": p["lat"], "lon": p["lon"], "t": p["t"], "n": (c or {}).get("n", 0)}
            cells[key]["n"] = cells[key].get("n", 0) + 1
        best = sorted(cells.values(), key=lambda c: -c["v"])
        if not best:
            return []
        # only cells that are genuinely hot relative to the hottest one
        top_v = best[0]["v"]
        floor = top_v * 0.3 if metric == "score" else top_v - 10.0
        if metric == "score":
            floor = max(floor, 15.0)
        best = [c for c in best if c["v"] >= floor]
        # keep hotspots at least 3 cells apart
        out = []
        for c in best:
            if all(_dist(c, o) > cell_m * 3 for o in out):
                out.append(c)
            if len(out) >= top:
                break
        return out

    def export_kml(self, session, ch=None, metric="score"):
        name = dict((s["id"], s["name"]) for s in self.sessions()).get(session, f"Session {session}")
        lo, hi = (0, 100) if metric == "score" else (None, None)
        pts = self.points(session, ch)
        vals = [p[metric] for p in pts if p.get(metric) is not None]
        if vals and lo is None:
            lo, hi = min(vals), max(vals)
        styles = []
        colors = ["ffff0000", "ffffff00", "ff00ff00", "ff00ffff", "ff0080ff", "ff0000ff"]  # aabbggrr
        for i, col in enumerate(colors):
            styles.append(f'<Style id="s{i}"><IconStyle><color>{col}</color><scale>0.6</scale>'
                          f'<Icon><href>http://maps.google.com/mapfiles/kml/shapes/shaded_dot.png</href></Icon>'
                          f'</IconStyle><LabelStyle><scale>0</scale></LabelStyle></Style>')
        out = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
               f"<name>{escape(name)} - {escape(ch or 'all')} ({metric})</name>"] + styles
        out.append("<Folder><name>Measurements</name>")
        for p in pts:
            v = p.get(metric)
            if v is None:
                continue
            k = int(min(5, max(0, (v - lo) / max(1e-9, hi - lo) * 6)))
            ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(p["t"]))
            desc = ", ".join(f"{c}={p[c]}" for c in ("ch", "level", "rel", "imp", "sync", "score") if p.get(c) is not None)
            out.append(f"<Placemark><styleUrl>#s{k}</styleUrl><TimeStamp><when>{ts}</when></TimeStamp>"
                       f"<description>{escape(desc)}</description>"
                       f"<Point><coordinates>{p['lon']:.7f},{p['lat']:.7f}</coordinates></Point></Placemark>")
        out.append("</Folder><Folder><name>Hotspots</name>")
        if ch:
            for i, h in enumerate(self.hotspots(session, ch, metric), 1):
                out.append(f"<Placemark><name>#{i} {metric} {h['v']:.1f}</name>"
                           f"<Point><coordinates>{h['lon']:.7f},{h['lat']:.7f}</coordinates></Point></Placemark>")
        out.append("</Folder><Folder><name>Marks</name>")
        for m in self.marks(session):
            if m["lat"] is None:
                continue
            out.append(f"<Placemark><name>{escape(m['note'] or 'Mark')}</name>"
                       f"<Point><coordinates>{m['lon']:.7f},{m['lat']:.7f}</coordinates></Point></Placemark>")
        out.append("</Folder></Document></kml>")
        return "\n".join(out)


def grid_key(lat, lon, cell_m):
    dlat = cell_m / 111320.0
    dlon = cell_m / (111320.0 * math.cos(math.radians(lat)))
    return (int(math.floor(lat / dlat)), int(math.floor(lon / dlon)))


def _dist(a, b):
    dy = (a["lat"] - b["lat"]) * 111320
    dx = (a["lon"] - b["lon"]) * 111320 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)
