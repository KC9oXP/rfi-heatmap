/* RFI heat map - phone UI */
"use strict";

const $ = (id) => document.getElementById(id);
const store = {
  get(k, d) { try { const v = localStorage.getItem("rfi_" + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("rfi_" + k, JSON.stringify(v)); } catch (e) {} },
};

// ---------------------------------------------------------------- state
const S = {
  layers: [],            // [{id,name,freq,kind}]
  layer: store.get("layer", null),
  metric: store.get("metric", "score"),
  cell: store.get("cell", 25),
  points: {},            // layer -> [rec]
  latest: {},            // layer -> rec
  status: {},
  baselines: {},
  session: null,         // live session
  viewSession: null,     // session being displayed
  follow: true,
  marks: [],
  sim: false,
};

const RANGES = {
  score: [0, 100, "arc score", ""],
  rel: [0, 20, "dB above baseline", " dB"],
  level: [null, null, "raw level", " dB"],
  sync: [3, 25, "120 Hz lock", " dB"],
  imp: [1, 18, "impulsiveness", " dB"],
};

// ---------------------------------------------------------------- map
const map = L.map("map", { zoomControl: false, preferCanvas: true, touchZoom: true, bounceAtZoomLimits: false, tapTolerance: 20, zoomSnap: 0.25 }).setView([41.682, -85.977], 15);
const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
  { maxZoom: 19, attribution: "© OpenStreetMap" });
const sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
  { maxZoom: 20, maxNativeZoom: 19, attribution: "Esri World Imagery" });
(store.get("base", "osm") === "sat" ? sat : osm).addTo(map);
L.control.layers({ "Streets": osm, "Satellite (see poles)": sat }, null, { position: "bottomright" }).addTo(map);
map.on("baselayerchange", (e) => store.set("base", e.layer === sat ? "sat" : "osm"));
L.control.zoom({ position: "bottomleft" }).addTo(map);
const renderer = L.canvas({ padding: 0.3 });
const cellLayer = L.layerGroup().addTo(map);
const trackLayer = L.layerGroup().addTo(map);
const hotLayer = L.layerGroup().addTo(map);
const markLayer = L.layerGroup().addTo(map);
const spotLayer = L.layerGroup().addTo(map);   // tap-to-measure spots from the Survey page
let spots = [];
function drawSpotsOnMap() {
  spotLayer.clearLayers();
  const m = S.metric;   // score | rel | level | sync | imp
  const key = { score: "score_med", rel: "rel_med", level: "level_med", sync: "sync_med", imp: "imp_med" }[m] || "score_med";
  const dOf = (s) => (s.data || {})[S.layer] || Object.values(s.data || {})[0] || {};
  // only compare spots taken on the same frequency (the most-used one in this survey)
  const cnt = {}; spots.forEach(s => { const f = dOf(s).freq_mhz; if (f != null) cnt[f] = (cnt[f] || 0) + 1; });
  const mainF = Object.keys(cnt).sort((x, y) => cnt[y] - cnt[x])[0];
  const same = (s) => mainF == null || String(dOf(s).freq_mhz) === mainF || dOf(s).freq_mhz == null;
  const get = (s) => same(s) ? dOf(s)[key] : null;
  const vals = spots.map(get).filter(v => v != null);
  // fixed scale for score; for everything else stretch across this survey's own min..max so differences show
  let lo = 0, hi = 100;
  if (m !== "score" && vals.length) { lo = Math.min(...vals); hi = Math.max(...vals); if (hi - lo < 0.5) hi = lo + 0.5; }
  spotRange = [lo, hi, m, mainF];
  spots.forEach((s, i) => {
    if (s.lat == null) return;
    const raw = get(s), v = raw == null ? null : (raw - lo) / (hi - lo);
    const col = v == null ? "#777" : turbo(v), sz = 22 + Math.round((v || 0) * 14);
    L.marker([s.lat, s.lon], { icon: L.divIcon({ className: "", iconSize: [sz, sz],
      html: `<div style="width:${sz}px;height:${sz}px;border-radius:50%;background:${col};border:2px solid #fff;color:#000;font-weight:800;font-size:12px;display:flex;align-items:center;justify-content:center;box-shadow:0 1px 4px #000a">${i + 1}</div>` }),
      zIndexOffset: Math.round((v || 0) * 1000) })
      .bindPopup(`<b>Spot #${i + 1}</b>${s.note ? " – " + s.note : ""}<br>${new Date(s.t * 1000).toLocaleString()}<br>` +
        Object.entries(s.data || {}).map(([k, x]) => `${layerName(k)}${x.freq_mhz ? " @ " + x.freq_mhz + " MHz" : ""}: score <b>${fmt(x.score_med, 0)}</b>, level <b>${fmt(x.level_med, 1)} dB</b>, 120 Hz lock <b>${fmt(x.sync_med, 1)}</b>, imp ${fmt(x.imp_med, 1)}, gain ${fmt(x.gain, 1)}`).join("<br>"))
      .addTo(spotLayer);
  });
  if (spots.length) drawLegend();
}
let spotRange = null;
const truck = L.marker([0, 0], { icon: L.divIcon({ className: "", html: '<div class="truck"></div>', iconSize: [22, 22] }),
  interactive: false, zIndexOffset: 1000 });
let trackLine = L.polyline([], { color: "#1e90ff", weight: 2, opacity: 0.5, renderer }).addTo(trackLayer);
map.on("dragstart", () => setFollow(false));

// ---------------------------------------------------------------- colours
function turbo(x) {  // 0..1 -> blue..red
  x = Math.max(0, Math.min(1, x));
  const r = Math.round(255 * Math.max(0, Math.min(1, 1.5 - Math.abs(4 * x - 3))));
  const g = Math.round(255 * Math.max(0, Math.min(1, 1.5 - Math.abs(4 * x - 2))));
  const b = Math.round(255 * Math.max(0, Math.min(1, 1.5 - Math.abs(4 * x - 1))));
  return `rgb(${r},${g},${b})`;
}
function range(metric, layer) {
  let [lo, hi] = RANGES[metric];
  if (lo === null) {
    const pts = (S.points[layer] || []).map(p => p[metric]).filter(v => v != null);
    if (pts.length) { pts.sort((a, b) => a - b); lo = pts[Math.floor(pts.length * 0.05)]; hi = pts[Math.floor(pts.length * 0.995)]; }
    else { lo = -60; hi = -20; }
    if (hi - lo < 3) hi = lo + 3;
  }
  return [lo, hi];
}
function metricFor(layer) {
  // sweep layers have no arc score -> fall back to level
  const L_ = S.layers.find(l => l.id === layer);
  if (L_ && L_.kind === "sweep" && (S.metric === "score" || S.metric === "sync" || S.metric === "imp"))
    return S.baselines[layer] != null ? "rel" : "level";
  if (S.metric === "rel" && S.baselines[layer] == null) return "level";
  return S.metric;
}

// ---------------------------------------------------------------- grid
let cells = new Map();
function cellKey(lat, lon) {
  const dlat = S.cell / 111320, dlon = S.cell / (111320 * Math.cos(lat * Math.PI / 180));
  const i = Math.floor(lat / dlat), j = Math.floor(lon / dlon);
  return [i + ":" + j, [[i * dlat, j * dlon], [(i + 1) * dlat, (j + 1) * dlon]]];
}
function addToGrid(p, redrawOne) {
  if (p.lat == null || p.ch !== S.layer) return;
  const m = metricFor(S.layer);
  const v = p[m];
  if (v == null) return;
  const [k, b] = cellKey(p.lat, p.lon);
  let c = cells.get(k);
  if (!c) { c = { v: -Infinity, n: 0, b, rect: null, best: null }; cells.set(k, c); }
  c.n++;
  if (v > c.v) { c.v = v; c.best = p; if (redrawOne) drawCell(c, m); }
}
function drawCell(c, m) {
  const [lo, hi] = range(m, S.layer);
  const col = turbo((c.v - lo) / (hi - lo));
  if (c.rect) { c.rect.setStyle({ fillColor: col }); return; }
  c.rect = L.rectangle(c.b, { renderer, stroke: false, fillColor: col, fillOpacity: 0.65, interactive: true })
    .on("click", () => {
      const p = c.best;
      L.popup().setLatLng(c.rect.getCenter()).setContent(
        `<b>${layerName(p.ch)}</b><br>${new Date(p.t * 1000).toLocaleTimeString()}<br>` +
        `arc score ${fmt(p.score, 0)} &middot; level ${fmt(p.level, 1)} dB` +
        (p.rel != null ? ` (+${fmt(p.rel, 1)})` : "") +
        `<br>impulse ${fmt(p.imp, 1)} dB &middot; ${p.sync_hz || 120} Hz lock ${fmt(p.sync, 1)} dB` +
        `<br>${c.n} samples in cell`).openOn(map);
    }).addTo(cellLayer);
}
function rebuildGrid() {
  cellLayer.clearLayers();
  cells = new Map();
  const pts = S.points[S.layer] || [];
  for (const p of pts) addToGrid(p, false);
  const m = metricFor(S.layer);
  for (const c of cells.values()) drawCell(c, m);
  drawLegend();
}
let rangeTimer = null;
function maybeRescale() {  // raw-level layer has data-driven range; refresh now and then
  if (metricFor(S.layer) !== "level" || rangeTimer) return;
  rangeTimer = setTimeout(() => { rangeTimer = null; rebuildGrid(); }, 5000);
}
function drawLegend() {
  let m = metricFor(S.layer);
  let [lo, hi] = range(m, S.layer);
  let note = "";
  if (spotRange && spots.length && !(S.points[S.layer] || []).some(p => p.lat != null)) { [lo, hi, m] = spotRange; if (spotRange[3]) note = ` @ ${spotRange[3]} MHz (grey = other freq)`; }
  const stops = [0, .25, .5, .75, 1].map(x => turbo(x)).join(",");
  $("legend").innerHTML = `<div>${RANGES[m][2]}${note}</div><div class="bar" style="background:linear-gradient(90deg,${stops})"></div>` +
    `<div class="ends"><span>${fmt(lo, 0)}</span><span>${fmt(hi, 0)}${RANGES[m][3]}</span></div>`;
}

// ---------------------------------------------------------------- tiles
function fmt(v, d) { return v == null || isNaN(v) ? "–" : Number(v).toFixed(d); }
function layerName(id) { const l = S.layers.find(x => x.id === id); return l ? l.name : id; }
function buildTiles() {
  const t = $("tiles");
  t.innerHTML = "";
  for (const l of S.layers) {
    const d = document.createElement("div");
    d.className = "tile" + (l.id === S.layer ? " sel" : "");
    d.id = "tile_" + l.id;
    d.innerHTML = `<div class="nm">${l.name}</div><div class="big">–</div><div class="sub">–</div><div class="bar"><div></div></div>`;
    d.onclick = () => selectLayer(l.id);
    t.appendChild(d);
  }
}
function updateTile(id) {
  const d = document.getElementById("tile_" + id);
  if (!d) return;
  const p = S.latest[id] || {};
  const l = S.layers.find(x => x.id === id) || {};
  const st = (S.status.ch || {})[id] || {};
  const sweep = l.kind === "sweep";
  let big, frac, sub;
  if (sweep) {
    big = p.rel != null ? (p.rel >= 0 ? "+" : "") + fmt(p.rel, 1) : fmt(p.level, 0);
    frac = p.rel != null ? p.rel / 20 : 0;
    sub = `level ${fmt(p.level, 1)} dB`;
  } else {
    big = fmt(p.score, 0);
    frac = (p.score || 0) / 100;
    sub = `${p.rel != null ? (p.rel >= 0 ? "+" : "") + fmt(p.rel, 1) + " dB · " : fmt(p.level, 0) + " dB · "}` +
      `sync ${fmt(p.sync, 0)} · imp ${fmt(p.imp, 0)}`;
  }
  let flag = "";
  if (p.ovl > 1e-4) flag = ' <span class="flag">OVERLOAD</span>';
  if (st.state === "error") flag = ' <span class="flag">ERR</span>';
  d.querySelector(".big").innerHTML = big + flag;
  d.querySelector(".nm").textContent = l.name + (p.gain != null ? ` · G ${fmt(p.gain, 1)}` : "");
  d.querySelector(".sub").textContent = st.state === "error" ? (st.err || "error") : sub;
  const bar = d.querySelector(".bar > div");
  bar.style.width = Math.max(2, Math.min(100, frac * 100)) + "%";
  bar.style.background = turbo(frac);
  d.classList.toggle("err", st.state === "error");
}

// ---------------------------------------------------------------- selection
function fillLayerSel() {
  const s = $("layerSel");
  s.innerHTML = S.layers.map(l => `<option value="${l.id}">${l.name}</option>`).join("");
  if (!S.layers.find(l => l.id === S.layer)) S.layer = S.layers.length ? S.layers[0].id : null;
  s.value = S.layer;
}
function selectLayer(id) {
  setTimeout(drawSpotsOnMap, 0);
  S.layer = id; store.set("layer", id);
  $("layerSel").value = id;
  document.querySelectorAll(".tile").forEach(t => t.classList.toggle("sel", t.id === "tile_" + id));
  hotLayer.clearLayers();
  rebuildGrid(); updateExports();
}
$("layerSel").onchange = (e) => selectLayer(e.target.value);
$("metricSel").value = S.metric;
$("metricSel").onchange = (e) => { S.metric = e.target.value; store.set("metric", S.metric); rebuildGrid(); drawSpotsOnMap(); };
$("cellSel").value = String(S.cell);
$("cellSel").onchange = (e) => { S.cell = Number(e.target.value); store.set("cell", S.cell); rebuildGrid(); };

function setFollow(on) { S.follow = on; $("btnFollow").classList.toggle("on", on); }
$("btnFollow").onclick = () => { setFollow(!S.follow); if (S.follow && S.status.gps && S.status.gps.lat) map.panTo([S.status.gps.lat, S.status.gps.lon]); };

// ---------------------------------------------------------------- websocket
let ws = null;
function connect() {
  ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  ws.onopen = () => { $("conn").className = "pill ok"; $("conn").textContent = "live"; };
  ws.onclose = () => { $("conn").className = "pill bad"; $("conn").textContent = "offline"; setTimeout(connect, 2000); };
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.type === "hello") onHello(m);
    else if (m.type === "meas") onMeas(m);
    else if (m.type === "status") onStatus(m);
    else if (m.type === "mark") addMark(m);
    else if (m.type === "layers") { S.layers = m.layers; fillLayerSel(); buildTiles(); }
    else if (m.type === "baseline_set") { Object.assign(S.baselines, m.values); toast(`Baseline set on ${Object.keys(m.values).length} layer(s)`); rebuildGrid(); }
    else if (m.type === "session") { S.session = m.session; loadSession(m.session); }
  };
}
function send(o) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(o)); }

async function onHello(m) {
  S.layers = m.layers; S.session = m.session; S.sim = m.sim; S.baselines = m.baselines || {};
  fillLayerSel(); buildTiles();
  await loadSession(m.session);
}
async function loadSession(sid) {
  S.viewSession = sid;
  const r = await fetch("/api/points?session=" + sid).then(r => r.json());
  try { spots = (await fetch("/api/spots?session=" + sid).then(r => r.json())).spots || []; } catch (e) { spots = []; }
  S.points = {};
  for (const p of r.points) (S.points[p.ch] = S.points[p.ch] || []).push(p);
  markLayer.clearLayers(); hotLayer.clearLayers();
  r.marks.forEach(addMark);
  const tr = (S.points[S.layer] || []).map(p => [p.lat, p.lon]);
  trackLine.setLatLngs(tr);
  rebuildGrid(); updateExports(); drawSpotsOnMap();
  const spotPts = spots.filter(s => s.lat != null).map(s => [s.lat, s.lon]);
  if (sid !== S.session && (tr.length || spotPts.length)) {
    setFollow(false);
    map.fitBounds(L.latLngBounds(tr.concat(spotPts)), { padding: [40, 40] });
  }
}
function onMeas(p) {
  S.latest[p.ch] = p;
  updateTile(p.ch);
  if (p.ch === S.layer) clicker.value = clickValue(p);
  if (S.viewSession !== S.session || p.lat == null) return;
  (S.points[p.ch] = S.points[p.ch] || []).push(p);
  if (p.ch === S.layer) { addToGrid(p, true); trackLine.addLatLng([p.lat, p.lon]); maybeRescale(); }
}
function onStatus(m) {
  S.status = m;
  if (m.baselines) S.baselines = m.baselines;
  const g = m.gps || {};
  const gl = $("gpsline");
  if (g.lat != null) {
    truck.setLatLng([g.lat, g.lon]);
    if (!map.hasLayer(truck)) { truck.addTo(map); map.setView([g.lat, g.lon], 16); }
    if (S.follow) map.panTo([g.lat, g.lon], { animate: true, duration: 0.5 });
  }
  const ok = g.ok;
  gl.innerHTML = `GPS ${ok ? '<b style="color:#2ecc71">OK</b>' : '<b style="color:#e74c3c">NO FIX</b>'}` +
    ` · ${g.src || "no source"}${g.age != null ? " · " + g.age + "s" : ""}` +
    `${g.spd != null ? " · " + fmt(g.spd * 2.237, 0) + " mph" : ""}${g.acc != null ? " · ±" + fmt(g.acc, 0) + " m" : ""}` +
    ` · session ${m.session}${S.viewSession !== S.session ? " (viewing " + S.viewSession + ")" : ""}${S.sim ? " · SIMULATION" : ""}`;
  for (const id in (m.ch || {})) updateTile(id);
  renderGain();
}

// ---------------------------------------------------------------- marks / hotspots
function addMark(m) {
  if (m.lat == null) return;
  L.marker([m.lat, m.lon], { icon: L.divIcon({ className: "markpin", html: "📍", iconSize: [24, 24], iconAnchor: [12, 22] }) })
    .bindPopup(`<b>${m.note || "Mark"}</b><br>${new Date(m.t * 1000).toLocaleTimeString()}`).addTo(markLayer);
}
$("btnMark").onclick = () => {
  const note = prompt("Note for this mark (optional):", "") ;
  if (note === null) return;
  send({ type: "mark", note });
};
$("btnHot").onclick = async () => {
  const m = metricFor(S.layer);
  const r = await fetch(`/api/hotspots?session=${S.viewSession}&ch=${encodeURIComponent(S.layer)}&metric=${m}&cell=${S.cell}`).then(r => r.json());
  hotLayer.clearLayers();
  r.forEach((h, i) => L.marker([h.lat, h.lon], { icon: L.divIcon({ className: "", html: `<div class="hot">${i + 1}</div>`, iconSize: [26, 26] }) })
    .bindPopup(`#${i + 1} ${m} ${fmt(h.v, 1)}<br>${new Date(h.t * 1000).toLocaleTimeString()}`).addTo(hotLayer));
  if (r.length) { setFollow(false); map.fitBounds(L.latLngBounds(r.map(h => [h.lat, h.lon])).pad(0.3)); }
  closeMenu();
};
$("btnClearHot").onclick = () => hotLayer.clearLayers();

// ---------------------------------------------------------------- menu
function openMenu() { $("menu").classList.remove("hidden"); loadSessions(); }
function closeMenu() { $("menu").classList.add("hidden"); }
$("btnMenu").onclick = openMenu;
$("btnClose").onclick = closeMenu;
$("menu").onclick = (e) => { if (e.target.id === "menu") closeMenu(); };
$("btnBaseline").onclick = () => { send({ type: "baseline" }); closeMenu(); };
$("btnNewSess").onclick = () => {
  const name = prompt("Name for the new drive:", "Drive " + new Date().toLocaleString());
  if (name !== null) send({ type: "new_session", name });
  closeMenu();
};
async function loadSessions() {
  const r = await fetch("/api/sessions").then(r => r.json());
  $("sessName").textContent = "#" + S.viewSession;
  $("sessList").innerHTML = r.sessions.map(s =>
    `<div class="s ${s.id === S.viewSession ? "cur" : ""}" data-id="${s.id}">${s.name} ${s.id === r.current ? "<b>(live)</b>" : ""}<br>` +
    `<small>#${s.id} · ${new Date(s.started * 1000).toLocaleString()} · ${s.n} samples · ${s.spots} spots</small></div>`).join("");
  document.querySelectorAll("#sessList .s").forEach(el => el.onclick = () => { send({ type: "resume_session", id: Number(el.dataset.id) }); closeMenu(); });
}
function updateExports() {
  const q = `session=${S.viewSession}&ch=${encodeURIComponent(S.layer || "")}`;
  $("exKmlScore").href = `/api/export/kml?${q}&metric=score`;
  $("exKmlRel").href = `/api/export/kml?${q}&metric=${S.baselines[S.layer] != null ? "rel" : "level"}`;
  $("exGeo").href = `/api/export/geojson?${q}`;
  $("exCsv").href = `/api/export/csv?session=${S.viewSession}`;
}

// ---------------------------------------------------------------- phone GPS
let geoWatch = null;
function setPhoneGps(on) {
  store.set("phonegps", on);
  $("chkPhoneGps").checked = on;
  if (geoWatch !== null) { navigator.geolocation.clearWatch(geoWatch); geoWatch = null; }
  if (!on) return;
  if (!window.isSecureContext || !navigator.geolocation) {
    $("gpsHint").textContent = "This page isn't a secure origin, so the browser blocks GPS. Open the https:// address " +
      "(port 8443) or add this address under chrome://flags → 'Insecure origins treated as secure'. See README.";
    return;
  }
  $("gpsHint").textContent = "Sending phone GPS to the Pi.";
  geoWatch = navigator.geolocation.watchPosition(
    (pos) => send({ type: "gps", lat: pos.coords.latitude, lon: pos.coords.longitude, acc: pos.coords.accuracy,
      spd: pos.coords.speed, hdg: pos.coords.heading }),
    (err) => { $("gpsHint").textContent = "GPS error: " + err.message; },
    { enableHighAccuracy: true, maximumAge: 0, timeout: 10000 });
}
$("chkPhoneGps").onchange = (e) => setPhoneGps(e.target.checked);

let wakeLock = null;
async function setWake(on) {
  store.set("wake", on);
  $("chkWake").checked = on;
  try {
    if (on && "wakeLock" in navigator) wakeLock = await navigator.wakeLock.request("screen");
    else if (!on && wakeLock) { await wakeLock.release(); wakeLock = null; }
  } catch (e) { }
}
$("chkWake").onchange = (e) => setWake(e.target.checked);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && store.get("wake", false)) setWake(true); });

// ---------------------------------------------------------------- Geiger clicks
function clickValue(p) {
  const l = S.layers.find(x => x.id === p.ch) || {};
  if (l.kind === "sweep") return p.rel != null ? Math.max(0, Math.min(1, p.rel / 20)) : 0;
  return Math.max(0, Math.min(1, (p.score || 0) / 100));
}
const clicker = {
  ctx: null, on: false, value: 0, timer: null,
  start() {
    this.ctx = this.ctx || new (window.AudioContext || window.webkitAudioContext)();
    this.ctx.resume(); this.on = true; this.loop();
  },
  stop() { this.on = false; clearTimeout(this.timer); },
  loop() {
    if (!this.on) return;
    const v = this.value;
    if (v > 0.08) this.click(v);
    const rate = 1 + v * 35;                            // clicks per second
    const wait = -Math.log(1 - Math.random()) / rate;   // Poisson spacing
    this.timer = setTimeout(() => this.loop(), Math.min(1000, wait * 1000));
  },
  click(v) {
    const c = this.ctx, n = Math.floor(c.sampleRate * 0.004);
    const buf = c.createBuffer(1, n, c.sampleRate), d = buf.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.exp(-i / (n / 5));
    const src = c.createBufferSource(), g = c.createGain();
    g.gain.value = 0.3 + 0.7 * v;
    src.buffer = buf; src.connect(g); g.connect(c.destination); src.start();
  },
};
$("btnClick").onclick = () => {
  if (clicker.on) { clicker.stop(); $("btnClick").textContent = "🔇"; $("btnClick").classList.remove("on"); }
  else { clicker.start(); $("btnClick").textContent = "🔊"; $("btnClick").classList.add("on"); }
};

// ---------------------------------------------------------------- gain panel
const gp = { built: "", dragging: null };
function openGain() { $("gainPanel").classList.remove("hidden"); gp.built = ""; renderGain(); }
$("btnGain").onclick = () => $("gainPanel").classList.contains("hidden") ? openGain() : $("gainPanel").classList.add("hidden");
$("btnGainClose").onclick = () => $("gainPanel").classList.add("hidden");

function ovlOf(rxId) {
  // newest overload fraction from any layer of this receiver
  let o = null;
  for (const id in S.latest) if (id === rxId || id.startsWith(rxId + ":")) { const v = S.latest[id].ovl; if (v != null) o = Math.max(o || 0, v); }
  return o;
}
function gainSend(ch, value, element) { send({ type: "gain", ch, value: Number(value), element: element || null }); }

function renderGain() {
  if ($("gainPanel").classList.contains("hidden")) return;
  const rx = S.status.rx || {};
  const sig = Object.keys(rx).map(k => k + (rx[k].gain && rx[k].gain.overall ? "o" : "") +
    Object.keys((rx[k].gain || {}).elements || {}).join(",")).join("|");
  if (sig !== gp.built) { buildGain(rx); gp.built = sig; }
  for (const id in rx) {
    const g = rx[id].gain || {};
    const card = document.getElementById("rx_" + id);
    if (!card) continue;
    const o = ovlOf(id);
    card.querySelector(".nm").textContent = rx[id].name;
    card.querySelector(".stat").innerHTML = rx[id].state === "error" ? `<span class="ovl">ERR</span>` :
      (o == null ? "" : o > 1e-4 ? `<span class="ovl">OVERLOAD</span>` : `<span class="ok">clean</span>`);
    if (g.overall) {
      const sl = card.querySelector("input.ov");
      if (gp.dragging !== sl) sl.value = g.overall.val;
      card.querySelector(".val").textContent = fmt(gp.dragging === sl ? sl.value : g.overall.val, 1) + " dB";
      const ab = card.querySelector(".auto");
      ab.classList.toggle("busy", !!g.auto); ab.textContent = g.auto ? "AUTO…" : "Auto";
    }
    for (const name in (g.elements || {})) {
      const e = g.elements[name], row = card.querySelector(`.el[data-el="${name}"]`);
      if (!row) continue;
      const sl = row.querySelector("input");
      if (gp.dragging !== sl) sl.value = e.val;
      row.querySelector(".ev").textContent = fmt(gp.dragging === sl ? sl.value : e.val, name === "IFGR" || name === "RFGR" ? 0 : 1);
    }
  }
}
function buildGain(rx) {
  const list = $("gainList");
  list.innerHTML = "";
  for (const id in rx) {
    const r = rx[id], g = r.gain || {};
    const d = document.createElement("div");
    d.className = "rx"; d.id = "rx_" + id;
    let html = `<div class="top"><span class="nm">${r.name}</span><span class="stat"></span>`;
    if (g.overall) html += `<span class="val">–</span>`;
    html += `</div>`;
    if (r.tunable) html += `<div class="row"><input class="fin" type="number" inputmode="decimal" step="0.001" placeholder="MHz" style="width:110px;font-size:18px;padding:6px;background:#222a36;color:#e8ecf2;border:1px solid #39465a;border-radius:8px"><button class="go">TUNE</button>` +
      [3.3, 7.2, 14.2, 28.5, 50.3, 140, 432].map(f => `<button class="pf" data-f="${f}">${f}</button>`).join("") + `</div>`;
    if (g.overall) {
      const o = g.overall;
      html += `<div class="row"><button class="step dn">−</button>` +
        `<input class="ov" type="range" min="${o.min}" max="${o.max}" step="${o.step}" value="${o.val}">` +
        `<button class="step up">+</button><button class="auto">Auto</button></div>`;
    }
    const els = Object.keys(g.elements || {});
    if (els.length) {
      html += g.overall ? `<details><summary>Individual stages</summary>` : `<div>`;
      for (const n of els) {
        const e = g.elements[n];
        html += `<div class="el" data-el="${n}"><span>${n}</span><input type="range" min="${e.min}" max="${e.max}" step="${e.step}" value="${e.val}"><span class="ev">${e.val}</span></div>`;
      }
      html += g.overall ? `</details>` : `</div>`;
      if (r.kind === "sweep") html += `<div class="hint" style="font-size:12px;color:var(--mut)">Sweep restarts (~1 s) when changed.</div>`;
    }
    d.innerHTML = html;
    if (r.tunable) {
      const tune = (mhz) => { if (mhz > 0.1) send({ type: "tune", ch: id, mhz: Math.round(mhz * 10000) / 10000 }); };
      d.querySelector(".go").onclick = () => tune(Number(d.querySelector(".fin").value));
      d.querySelectorAll(".pf").forEach(b => b.onclick = () => tune(Number(b.dataset.f)));
    }
    if (g.overall) {
      const sl = d.querySelector("input.ov");
      const bump = (dir) => { const v = Math.min(g.overall.max, Math.max(g.overall.min, Number(sl.value) + dir * 3)); sl.value = v; gainSend(id, v); };
      d.querySelector(".dn").onclick = () => bump(-1);
      d.querySelector(".up").onclick = () => bump(+1);
      d.querySelector(".auto").onclick = () => send({ type: "autogain", ch: id });
      hookSlider(sl, (v) => gainSend(id, v), (v) => d.querySelector(".val").textContent = fmt(v, 1) + " dB");
    }
    d.querySelectorAll(".el").forEach(row => {
      const sl = row.querySelector("input");
      hookSlider(sl, (v) => gainSend(id, v, row.dataset.el), (v) => row.querySelector(".ev").textContent = v);
    });
    list.appendChild(d);
  }
}
function hookSlider(sl, commit, preview) {
  sl.addEventListener("pointerdown", () => gp.dragging = sl);
  sl.addEventListener("input", () => { gp.dragging = sl; preview(sl.value); });
  sl.addEventListener("change", () => { commit(sl.value); setTimeout(() => { if (gp.dragging === sl) gp.dragging = null; }, 1500); });
}

// ---------------------------------------------------------------- misc
function toast(t) {
  const d = document.createElement("div");
  d.textContent = t;
  d.style.cssText = "position:absolute;left:50%;top:70px;transform:translateX(-50%);background:#ffb020;color:#000;padding:8px 14px;border-radius:10px;z-index:3000;font-weight:700";
  document.body.appendChild(d);
  setTimeout(() => d.remove(), 2500);
}

setPhoneGps(store.get("phonegps", false));
setWake(store.get("wake", false));
connect();
