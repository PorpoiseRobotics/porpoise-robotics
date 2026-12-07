/*
  mapview.js -- the arithmetic behind the dashboard map.

  The map has no fixed field any more. Everything on it (vehicles, marks,
  the target, a route) is a GPS position, and each laptop works out for
  itself what part of the world to show:

    "Follow me"    the view is centred on this station's own vehicle.
    "Whole field"  the view fits everything worth showing, and only grows.

  North is always at the top. Positions are turned into metres east (x)
  and north (y) of one reference point, with the same length for a metre
  in both directions (the cos(latitude) correction).

  Nothing here touches the page, so test_dashboard.py can run it in a
  browser on its own. Students may read this code: it is commented to be read.
*/
(function (root) {
"use strict";

const M_PER_DEG = 111320;      // metres per degree of latitude
const MIN_SIZE_M = 30;         // the Whole field view is never smaller than 30 x 30 m
const MARGIN_M = 5;            // room around the items
const EDGE_FRAC = 0.10;        // an item this close to the edge (10%) makes the view grow
const GROW = 1.25;             // ...by at least 25% at a time
const MIN_SATS = 4;            // fewer satellites than this: do not trust the position
const STALE_S = 10;            // not heard for this long: not on the map
const MAX_SPEED_MS = 8;        // faster than any vehicle here (about 18 mph)
const JUMP_SLACK_M = 15;       // GPS wobble we always allow
const CONFIRM = 3;             // a big jump is believed after this many readings agree
const FAR_M = 1000;            // items further than this from us never stretch the view
const MARK_SESSION_S = 6 * 3600; // own marks older than this are from another day
const DEADBAND_M = 1.5;        // Follow me moves the view only after this much movement
const SMOOTH = 0.35;           // how quickly the smoothed position follows the GPS
const ZOOMS = [10, 20, 40, 80, 160, 320]; // Follow me view widths, in metres
const DEFAULT_ZOOM = 2;        // 40 m across

/* ---------- positions ---------- */
// A GPS spot at (or very near) 0,0 is what a GPS sends before it knows
// better. Nobody plays Find the Target in the Gulf of Guinea.
function nearZero(lat, lon) {
  return !isFinite(lat) || !isFinite(lon) || (Math.abs(lat) < 0.5 && Math.abs(lon) < 0.5);
}
function validLatLon(lat, lon) {
  return isFinite(lat) && isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180 && !nearZero(lat, lon);
}
// Metres east (x) and north (y) of the point lat0, lon0, and back.
function projection(lat0, lon0) {
  const k = Math.cos(lat0 * Math.PI / 180);
  return {
    lat0, lon0,
    toXY: (lat, lon) => ({ x: (lon - lon0) * M_PER_DEG * k, y: (lat - lat0) * M_PER_DEG }),
    toLatLon: (x, y) => ({ lat: lat0 + y / M_PER_DEG, lon: lon0 + x / (M_PER_DEG * k) }),
  };
}
function distanceM(a, b) {
  const k = Math.cos((a.lat + b.lat) / 2 * Math.PI / 180);
  return Math.hypot((b.lat - a.lat) * M_PER_DEG, (b.lon - a.lon) * M_PER_DEG * k);
}

/* ---------- is this GPS reading believable? ---------- */
// v is one telemetry reading ({gps_fix, sats, lat, lon, _at in seconds}).
// track is what we believed about this vehicle last time (or null).
// Returns {ok, track, why}: ok = put the vehicle here; track = keep for next time.
function checkFix(v, track, nowS) {
  if (!v.gps_fix) return { ok: false, track, why: "no fix" };
  if ((v.sats || 0) < MIN_SATS) return { ok: false, track, why: "too few satellites" };
  if (nearZero(v.lat, v.lon)) return { ok: false, track, why: "at 0,0" };
  if (nowS - v._at > STALE_S) return { ok: false, track, why: "not heard lately" };
  const p = { lat: v.lat, lon: v.lon, at: v._at };
  const fits = (a, b) => distanceM(a, b) <= JUMP_SLACK_M + MAX_SPEED_MS * Math.max(1, Math.abs(b.at - a.at));
  if (!track || fits(track, p)) return { ok: true, track: { ...p, pending: [] } };
  // A sudden long jump. Keep the old spot, unless the next readings all
  // agree with the new one (someone really did carry the vehicle away).
  const pending = track.pending || [];
  const next = pending.length && fits(pending[pending.length - 1], p) ? [...pending, p] : [p];
  if (next.length >= CONFIRM) return { ok: true, track: { ...p, pending: [] } };
  return { ok: false, track: { ...track, pending: next }, why: "jumped too far" };
}

/* ---------- boxes: what part of the world is on screen ---------- */
// A box is {cx, cy, w, h} in metres: its centre, width and height.
// aspect = width / height of the map on the screen.
function withAspect(box, aspect) {     // only ever makes a box bigger
  let { w, h } = box;
  if (w / h < aspect) w = h * aspect; else h = w / aspect;
  return { cx: box.cx, cy: box.cy, w, h };
}
function bounds(points) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const p of points) {
    minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x);
    minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
  }
  return { minX, minY, maxX, maxY };
}
// The smallest box that shows every point well inside the edges.
function fitBox(points, aspect) {
  if (!points.length) return null;
  const b = bounds(points), room = 1 - 2 * EDGE_FRAC;
  return withAspect({
    cx: (b.minX + b.maxX) / 2, cy: (b.minY + b.maxY) / 2,
    w: Math.max(MIN_SIZE_M, (b.maxX - b.minX + 2 * MARGIN_M) / room),
    h: Math.max(MIN_SIZE_M, (b.maxY - b.minY + 2 * MARGIN_M) / room),
  }, aspect);
}
// Is any point within 10% of the edge (or past it)?
function nearEdge(box, points) {
  return points.some(p => Math.abs(p.x - box.cx) > box.w * (0.5 - EDGE_FRAC) ||
                          Math.abs(p.y - box.cy) > box.h * (0.5 - EDGE_FRAC));
}
// A bigger box: the old view plus every point, at least 25% bigger.
function growBox(box, points, aspect) {
  const b = bounds(points.concat([
    { x: box.cx - box.w / 2, y: box.cy - box.h / 2 }, { x: box.cx + box.w / 2, y: box.cy + box.h / 2 }]));
  const cx = (b.minX + b.maxX) / 2, cy = (b.minY + b.maxY) / 2;
  let w = Math.max(b.maxX - b.minX, box.w * GROW), h = Math.max(b.maxY - b.minY, box.h * GROW);
  for (const p of points) {            // every point must end up away from the edge
    w = Math.max(w, 2 * (Math.abs(p.x - cx) + MARGIN_M) / (1 - 2 * EDGE_FRAC));
    h = Math.max(h, 2 * (Math.abs(p.y - cy) + MARGIN_M) / (1 - 2 * EDGE_FRAC));
  }
  return withAspect({ cx, cy, w, h }, aspect);
}
// The Whole field rule: fit once, then only grow, and only when needed.
function updateFieldBox(box, points, aspect) {
  if (!points.length) return { box, changed: false };
  if (!box) return { box: fitBox(points, aspect), changed: true };
  box = withAspect(box, aspect);
  if (!nearEdge(box, points)) return { box, changed: false };
  return { box: growBox(box, points, aspect), changed: true };
}

/* ---------- what counts for the Whole field view ---------- */
// items: {target, vehicles:[{lat,lon}], marks:[{lat,lon,mine,made}], route:[{lat,lon}],
//         trail:[{lat,lon}], anchor:{lat,lon} or null, nowS}
// Vehicles must already have passed checkFix. Returns points in metres.
function fieldPoints(proj, items) {
  const out = [], anchor = items.anchor, nowS = items.nowS;
  const add = (lat, lon) => {
    if (!validLatLon(lat, lon)) return;
    if (anchor && distanceM(anchor, { lat, lon }) > FAR_M) return;
    out.push(proj.toXY(lat, lon));
  };
  if (items.target) add(items.target.lat, items.target.lon);
  for (const v of items.vehicles || []) add(v.lat, v.lon);
  for (const m of items.marks || []) {
    // Our own marks are kept on this laptop between games: only today's count.
    if (m.mine && !(m.made && nowS - m.made < MARK_SESSION_S)) continue;
    add(m.lat, m.lon);
  }
  for (const w of items.route || []) add(w.lat, w.lon);
  for (const t of items.trail || []) add(t.lat, t.lon);
  return out;
}

/* ---------- which vehicles are on this laptop's map ---------- */
// st: the vehicle's station. me: this laptop's station. settings: the
// Setup page's show_other_vehicles and hidden_vehicles (stations someone
// here chose to hide, for example because that vehicle's GPS has gone
// wrong and put it a mile away). Our own vehicle is always on the map.
function vehicleOnMap(st, me, settings) {
  if (st === me) return true;
  if (!settings.show_other_vehicles) return false;
  return !(settings.hidden_vehicles || []).includes(st);
}

/* ---------- Follow me ---------- */
function smooth(prev, p) {
  if (!prev) return { x: p.x, y: p.y };
  return { x: prev.x + SMOOTH * (p.x - prev.x), y: prev.y + SMOOTH * (p.y - prev.y) };
}
// Keep the view still until the vehicle has really moved.
function followCenter(center, smoothed) {
  if (!smoothed) return center;
  if (!center || Math.hypot(smoothed.x - center.x, smoothed.y - center.y) > DEADBAND_M)
    return { x: smoothed.x, y: smoothed.y };
  return center;
}

/* ---------- drawing helpers ---------- */
// A round number of metres for the grid and the scale bar: about a fifth of the view.
function niceStep(widthM) {
  const raw = widthM / 5, p = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 5, 10]) if (m * p >= raw) return m * p;
  return 10 * p;
}
function ease(t) { return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; }
function tween(a, b, t) {
  const e = ease(Math.min(1, Math.max(0, t)));
  return { cx: a.cx + (b.cx - a.cx) * e, cy: a.cy + (b.cy - a.cy) * e,
           w: a.w + (b.w - a.w) * e, h: a.h + (b.h - a.h) * e };
}

/* ---------- a route from a spreadsheet ---------- */
// rows[0] is the header. Returns {points:[{name,lat,lon}]} or {error}.
function parseRoute(rows) {
  if (!rows || !rows.length) return { error: "That file is empty." };
  const h = rows[0].map(x => String(x).toLowerCase().trim());
  const col = names => h.findIndex(x => names.includes(x));
  const iN = col(["name"]), iLa = col(["lat", "latitude"]), iLo = col(["lon", "lng", "long", "longitude"]);
  if (iLa < 0 || iLo < 0) {
    if (col(["x_ft", "x"]) >= 0 || col(["y_ft", "y"]) >= 0)
      return { error: "This route is in feet (x_ft, y_ft). The map has no field corner any more, " +
                      "so feet cannot be placed on it. Make the spreadsheet with the columns " +
                      "name, lat, lon instead (see route-examples/waypoints_example.xlsx)." };
    return { error: "The first row must name the columns: name, lat, lon." };
  }
  const points = [];
  let skipped = 0;
  for (const row of rows.slice(1)) {
    if (row[iLa] === "" || row[iLa] == null) continue;
    const lat = Number(row[iLa]), lon = Number(row[iLo]);
    if (validLatLon(lat, lon)) points.push({ name: iN >= 0 ? String(row[iN] || "") : "", lat, lon });
    else skipped++;
  }
  if (!points.length) return { error: "No usable lat, lon rows were found in that file." };
  return { points, skipped };
}

root.MapView = {
  MIN_SIZE_M, MARGIN_M, EDGE_FRAC, GROW, MIN_SATS, STALE_S, FAR_M, MARK_SESSION_S,
  DEADBAND_M, ZOOMS, DEFAULT_ZOOM,
  nearZero, validLatLon, projection, distanceM, checkFix,
  withAspect, fitBox, nearEdge, growBox, updateFieldBox, fieldPoints, vehicleOnMap,
  smooth, followCenter, niceStep, tween, parseRoute,
};
})(typeof window !== "undefined" ? window : globalThis);
