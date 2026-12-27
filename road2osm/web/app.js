// road2osm - Copyright (C) 2026 Ejderhan Sarp Bayram
// SPDX-License-Identifier: GPL-3.0-only
"use strict";

const $ = (id) => document.getElementById(id);
const KINDS = {
  bump: "M1 12h2.5C6 12 6 5 8 5s2 7 4.500 7H15",
  pothole: "M1 5h3c2 0 2 7 4 7s2-7 4-7h3",
  "surface change": "M1 11h7V6h7",
  "rough road": "M1 9l2-3 2.500 6L8 4l2.500 7L13 6l2 3",
  turn: "M4 14V9a4 4 0 0 1 4-4h5M10 2l3 3-3 3",
  waiting: "M5.500 3.500v9M10.500 3.500v9",
  unsure: "M5.500 6a2.500 2.500 0 1 1 3.700 2.200C8.300 8.700 8 9.200 8 10M8 12.800v.1",
};
const RATING_ICON = "M8 2l1.800 3.900 4.200.5-3.100 2.900.8 4.200L8 11.400l-3.700 2.100.8-4.200L2 6.400l4.200-.5z";
const RATINGS = ["Smooth", "Small flaws", "Shaky", "Slow down", "Crawl"];
const RATE_M = 100;
const METRICS = {
  score: { name: "Score", unit: "", max: 1.25, digits: 2 },
  tilt: { name: "Tilt", unit: "°", max: 2.5, digits: 1 },
  speed: { name: "Speed", unit: "", max: 50, digits: 0 },
};
const RAMP = ["#b6d5f8", "#84b9f3", "#519ced", "#257de0", "#1b64be", "#0e3d7e"];
const MISSING = "#8a8a8a";

const state = {
  recordings: [], ids: [], active: 0, length: 25, metric: "score", mode: "review", tab: "labels",
  data: null, labels: [], moved: new Map(), view: [0, 1], selection: null, editing: null, hover: null, rate: 0,
};

/* ---------- sunucu ---------- */

let waiting = 0;
async function api(path, body) {
  waiting++;
  // Kısa isteklerde çubuk yanıp sönmesin.
  const slow = setTimeout(() => ($("busy").hidden = false), 300);
  try {
    const options = body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const answer = await fetch("/api/" + path, options);
    const data = await answer.json();
    if (!answer.ok) throw new Error(data.error);
    return data;
  } finally {
    clearTimeout(slow);
    if (--waiting === 0) $("busy").hidden = true;
  }
}

let toastTimer;
function toast(text, undo) {
  $("toast").firstElementChild.textContent = text;
  const button = $("toast").lastElementChild;
  button.hidden = !undo;
  button.onclick = () => { $("toast").hidden = true; undo(); };
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").hidden = true), undo ? 7000 : 3000);
}

/** Telefondan gelen işaretler onaylanana dek sunucuda yer değiştirmez; kaydırılan yer burada tutulur. */
function receive(labels) {
  state.labels = labels.map((label) => {
    const place = label.pending && state.moved.get(label.id);
    return place ? { ...label, start_m: place[0], end_m: place[1] } : label;
  });
}

/** Hata olursa kullanıcıya gösterir. */
const guard = (action) => (...args) => Promise.resolve().then(() => action(...args)).catch((error) => {
  toast(error instanceof TypeError ? "road2osm is not running" : error.message);
});

let request = 0;
async function load(keepView) {
  const mine = ++request;
  document.body.classList.add("loading");
  try {
    const query = new URLSearchParams(state.ids.map((id) => ["id", id]));
    query.set("length", state.length);
    const [data, labels] = await Promise.all([
      api("review?" + query), api("labels?" + new URLSearchParams({ id: state.ids[0] })),
    ]);
    if (mine !== request) return;
    state.data = data;
    if (!keepView) state.moved.clear();
    receive(labels);
    state.active = Math.min(state.active, state.ids.length - 1);
    data.passes.forEach((pass) => (pass.by = new Map(pass.segments.map((s) => [s.index, s]))));
    if (!keepView) {
      state.view = [0, data.length_m];
      select(null);
      fitMap();
      state.rate = 0;
    }
    render();
  } finally {
    if (mine === request) document.body.classList.remove("loading");
  }
}

/* ---------- yardımcılar ---------- */

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const title = (id) => id.replace(/\.zip$/i, "");
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const range = (a, b) => (Math.round(a) === Math.round(b) ? `${Math.round(a)}` : `${Math.round(a)}–${Math.round(b)}`);

function element(tag, text, properties = {}) {
  const node = Object.assign(document.createElement(tag), properties);
  if (text != null) node.textContent = text;
  return node;
}

function icon(path) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
  line.setAttribute("d", path);
  svg.append(line);
  return svg;
}

function place(metre) {
  const { line, line_step_m: step, length_m: length } = state.data;
  const i = Math.min(Math.floor(metre / step), line.length - 2);
  const span = Math.min(step, length - i * step) || 1;
  const t = clamp((metre - i * step) / span, 0, 1);
  return [line[i][0] + t * (line[i + 1][0] - line[i][0]), line[i][1] + t * (line[i + 1][1] - line[i][1])];
}

function stretch(a, b) {
  const step = state.data.line_step_m, points = [place(a)];
  for (let k = Math.floor(a / step) + 1; k * step < b; k++) points.push(state.data.line[k]);
  points.push(place(b));
  return points;
}

function press(box, value) {
  for (const button of box.querySelectorAll("button")) button.setAttribute("aria-pressed", button.dataset.value === String(value));
}

/* ---------- harita ---------- */

const map = L.map("map", { zoomControl: false, preferCanvas: true, maxZoom: 19 }).setView([0, 0], 3);
L.control.zoom({ position: "topright" }).addTo(map);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
}).addTo(map);
const roadLayer = L.layerGroup().addTo(map), selectionLayer = L.layerGroup().addTo(map), pinLayer = L.layerGroup().addTo(map);
const cursor = L.circleMarker([0, 0], { radius: 7, color: "#191919", weight: 3, fillColor: "#fff", fillOpacity: 1, interactive: false });

function fitMap() {
  map.fitBounds(L.latLngBounds(state.data.line), { padding: [30, 30], animate: false });
}

function shade(value, metric) {
  if (value == null) return MISSING;
  return RAMP[Math.min(RAMP.length - 1, Math.floor((value / METRICS[metric].max) * RAMP.length))];
}

function drawRoad() {
  roadLayer.clearLayers();
  if (!state.data) return;
  L.polyline(state.data.line, { color: "#fff", weight: 10, opacity: 0.95, interactive: false }).addTo(roadLayer);
  const total = state.data.length_m;
  const draw = (a, b, color) => L.polyline(stretch(a, b), { color, weight: 6, lineCap: "butt", interactive: false }).addTo(roadLayer);
  if (state.mode === "osm") return draw(0, total, MISSING);
  if (state.mode === "rate") {
    draw(0, total, MISSING);
    for (let k = 0; k * RATE_M < total; k++) if (rating(k)) draw(k * RATE_M, Math.min((k + 1) * RATE_M, total), "#191919");
    return;
  }
  const size = state.data.segment_m, pass = state.data.passes[state.active];
  for (let k = 0; k * size < total; k++) draw(k * size, Math.min((k + 1) * size, total), shade(pass.by.get(k)?.[state.metric], state.metric));
}

function drawPins() {
  pinLayer.clearLayers();
  if (state.mode === "rate") return;
  if (state.mode === "osm") return drawOsm();
  if (state.mode === "bumps") return drawSpots();
  for (const label of state.labels) {
    if (label.kind === "rating") continue;
    const box = element("div", null, { className: "pin" + (label.id === state.editing ? " active" : "") + (label.pending ? " pending" : "") });
    box.append(icon(KINDS[label.kind]));
    L.marker(place((label.start_m + label.end_m) / 2), {
      icon: L.divIcon({ html: box, className: "", iconSize: [24, 24] }), title: label.kind, keyboard: false,
      zIndexOffset: label.id === state.editing ? 1000 : 0,
    }).on("click", () => pick(label)).addTo(pinLayer);
  }
}

function drawSelection() {
  selectionLayer.clearLayers();
  if (state.mode === "rate") {
    const [a, b] = ratePlace();
    L.polyline(stretch(a, b), { color: "#fff", weight: 16, interactive: false }).addTo(selectionLayer);
    L.polyline(stretch(a, b), { color: css("--pass-2"), weight: 9, interactive: false }).addTo(selectionLayer);
  } else if (state.selection) {
    const [a, b] = state.selection;
    if (b - a >= 1) L.polyline(stretch(a, b), { color: "#191919", weight: 14, opacity: 0.45, interactive: false }).addTo(selectionLayer);
    else L.circleMarker(place(a), { radius: 9, color: "#191919", weight: 3, fillColor: "#fff", fillOpacity: 1, interactive: false }).addTo(selectionLayer);
  }
}

/** Haritadaki noktaya en yakın rota metresi; rota oradan iki kez geçiyorsa grafikte görünen seçilir. */
function nearestMetre(latlng, reach) {
  const point = map.latLngToLayerPoint(latlng), { line, line_step_m: step, length_m: total } = state.data;
  let best = null;
  for (let i = 0; i + 1 < line.length; i++) {
    const a = map.latLngToLayerPoint(line[i]), b = map.latLngToLayerPoint(line[i + 1]);
    const dx = b.x - a.x, dy = b.y - a.y, size = dx * dx + dy * dy;
    const t = size ? clamp(((point.x - a.x) * dx + (point.y - a.y) * dy) / size, 0, 1) : 0;
    const distance = Math.hypot(point.x - a.x - t * dx, point.y - a.y - t * dy);
    const metre = i * step + t * Math.min(step, total - i * step);
    const cost = distance + (metre < state.view[0] || metre > state.view[1] ? 12 : 0);
    if (distance <= reach && (!best || cost < best.cost)) best = { metre, cost };
  }
  return best && best.metre;
}

map.on("click", (event) => {
  if (!state.data) return;
  const metre = nearestMetre(event.latlng, 25);
  if (state.mode === "rate") {
    if (metre != null) goRate(Math.floor(metre / RATE_M));
  } else if (state.mode === "marks") {
    if (metre != null) moveMark(metre);
  } else if (state.mode === "review") {
    select(metre == null ? null : [metre, metre]);
    if (metre != null) reveal(metre, metre);
  }
});
map.on("mousemove", (event) => {
  if (state.data && ["review", "marks", "bumps"].includes(state.mode)) hover(nearestMetre(event.latlng, 25));
});
map.on("mouseout", () => hover(null));

/* ---------- grafik ---------- */

const canvas = $("chart"), pen = canvas.getContext("2d");
const LEFT = 108, RIGHT = 14, TOP = 30, BOTTOM = 34;
const TRACKS = [
  // least: eksenin en küçük üst sınırı; düz yolda gürültü büyük görünmesin
  { name: "Shaking", unit: "m/s²", share: 1.5, key: "shake", least: 2 },
  { name: "Score", unit: "", share: 1, key: "score", least: 0.5 },
  { name: "Tilt", unit: "degrees", share: 1, key: "tilt", least: 1 },
  { name: "Speed", unit: "km/h", share: 1, key: "speed", least: 20 },
];
const width = () => canvas.clientWidth - LEFT - RIGHT;
const xOf = (metre) => LEFT + ((metre - state.view[0]) / (state.view[1] - state.view[0])) * width();
const metreAt = (x) => state.view[0] + ((x - LEFT) / width()) * (state.view[1] - state.view[0]);
const passColor = (i) => css(`--pass-${i + 1}`);

function setView(a, b) {
  const total = state.data.length_m, size = clamp(b - a, Math.min(40, total), total);
  const start = clamp((a + b) / 2 - size / 2, 0, total - size);
  state.view = [start, start + size];
  drawChart();
}

function reveal(a, b) {
  const [low, high] = state.view;
  if (a < low || b > high) setView((a + b) / 2 - (high - low) / 2, (a + b) / 2 + (high - low) / 2);
}

function nice(value) {
  const power = 10 ** Math.floor(Math.log10(value || 1));
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].map((m) => m * power).find((m) => m >= value * 0.999);
}

let drawing = 0;
function drawChart() {
  cancelAnimationFrame(drawing);
  drawing = requestAnimationFrame(paint);
}

function paint() {
  const ratio = devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
  if (!state.data || !w) return;
  canvas.width = Math.round(w * ratio);
  canvas.height = Math.round(h * ratio);
  pen.setTransform(ratio, 0, 0, ratio, 0, 0);
  pen.font = "11px system-ui, sans-serif";
  const ink = css("--ink"), faint = css("--ink-2"), line = css("--line"), surface = css("--surface");
  const [low, high] = state.view, gap = 12, plot = h - TOP - BOTTOM, shares = TRACKS.reduce((sum, t) => sum + t.share, 0);
  const size = state.data.segment_m;

  if (state.selection) {
    const [a, b] = state.selection.map(xOf);
    pen.fillStyle = css("--select");
    pen.fillRect(Math.max(LEFT, a - 1), TOP - 6, Math.max(2, Math.min(b, w - RIGHT) - Math.max(LEFT, a)), plot + 6);
  }

  let y = TOP;
  for (const track of TRACKS) {
    const height = (plot - gap * (TRACKS.length - 1)) * (track.share / shares), base = y + height;
    const values = [];
    for (const pass of state.data.passes) {
      if (track.key === "shake") for (let m = Math.floor(low); m < Math.min(high, pass.shake.length); m++) values.push(pass.shake[m] ?? 0);
      else for (const s of pass.segments) if ((s.index + 1) * size > low && s.index * size < high) values.push(s[track.key] ?? 0);
    }
    const top = nice(values.reduce((a, b) => Math.max(a, b), track.least)), yOf = (v) => base - (v / top) * height;
    pen.strokeStyle = line;
    pen.lineWidth = 1;
    for (const at of [y, base]) { pen.beginPath(); pen.moveTo(LEFT, Math.round(at) + 0.5); pen.lineTo(w - RIGHT, Math.round(at) + 0.5); pen.stroke(); }
    pen.fillStyle = faint;
    pen.textAlign = "right"; pen.textBaseline = "middle";
    pen.fillText(String(+top.toPrecision(2)), LEFT - 6, y + 4);
    pen.fillText("0", LEFT - 6, base - 3);

    pen.save();
    pen.beginPath(); pen.rect(LEFT, y - 2, w - LEFT - RIGHT, height + 4); pen.clip();
    const order = state.data.passes.map((_, i) => i).filter((i) => i !== state.active).concat(state.active);
    for (const i of order) {
      const pass = state.data.passes[i];
      pen.strokeStyle = pen.fillStyle = passColor(i);
      if (track.key === "shake") paintShake(pass.shake, base, yOf);
      else paintSteps(pass, track.key, size, yOf, base, i === state.active && faint);
    }
    pen.restore();
    pen.textAlign = "left"; pen.textBaseline = "top";
    pen.fillStyle = ink;
    pen.fillText(track.name, 14, y);
    pen.fillStyle = faint;
    pen.fillText(track.unit, 14, y + 15);
    y = base + gap;
  }

  // yol metresi
  const bottom = h - BOTTOM, step = nice((high - low) / Math.max(3, width() / 110));
  pen.textAlign = "center"; pen.textBaseline = "top"; pen.fillStyle = faint;
  for (let m = Math.ceil(low / step) * step; m <= high; m += step) pen.fillText(`${+m.toFixed(1)} m`, clamp(xOf(m), LEFT + 8, w - RIGHT - 18), bottom + 5);

  // kaydırma çubuğu
  const total = state.data.length_m, zoomed = high - low < total - 1;
  $("fit").hidden = !zoomed;
  if (zoomed) {
    pen.fillStyle = line; round(LEFT, h - 9, width(), 5); pen.fill();
    pen.fillStyle = faint; round(LEFT + (low / total) * width(), h - 9, Math.max(16, ((high - low) / total) * width()), 5); pen.fill();
  }

  for (const label of state.labels) {
    if (label.kind === "rating" || label.end_m < low || label.start_m > high) continue;
    const a = xOf(label.start_m), b = xOf(label.end_m), active = label.id === state.editing;
    if (b - a > 4) { pen.fillStyle = faint; round(Math.max(a, LEFT), 24, Math.min(b, w - RIGHT) - Math.max(a, LEFT), 3); pen.fill(); }
    const x = labelX(label);
    pen.strokeStyle = active ? ink : line; pen.lineWidth = 1;
    if (b - a <= 4) { pen.beginPath(); pen.moveTo(x, 22); pen.lineTo(x, bottom); pen.stroke(); }
    pen.fillStyle = active ? ink : surface;
    pen.beginPath(); pen.arc(x, 12, 10, 0, 7); pen.fill();
    if (label.pending) { pen.strokeStyle = passColor(1); pen.lineWidth = 2; pen.stroke(); }
    pen.save();
    pen.translate(x - 7, 5); pen.scale(0.875, 0.875);
    pen.strokeStyle = active ? surface : ink; pen.lineWidth = 1.8; pen.lineCap = pen.lineJoin = "round";
    pen.stroke(new Path2D(KINDS[label.kind]));
    pen.restore();
  }

  if (state.hover != null && state.hover >= low && state.hover <= high) {
    const x = Math.round(xOf(state.hover)) + 0.5;
    pen.strokeStyle = ink; pen.lineWidth = 1;
    pen.beginPath(); pen.moveTo(x, TOP - 4); pen.lineTo(x, bottom); pen.stroke();
  }
}

const labelX = (label) => clamp(xOf((label.start_m + label.end_m) / 2), LEFT, canvas.clientWidth - RIGHT);
function round(x, y, w, h) { pen.beginPath(); pen.roundRect(x, y, Math.max(1, w), h, h / 2); }

function paintShake(values, base, yOf) {
  const [low, high] = state.view, from = Math.max(0, Math.floor(low)), to = Math.min(values.length, Math.ceil(high));
  const wide = width() / (high - low); // bir metrenin genişliği, piksel
  if (wide >= 3) {
    for (let m = from; m < to; m++) if (values[m] != null) pen.fillRect(xOf(m) + 0.5, yOf(values[m]), wide - 1, base - yOf(values[m]));
    return;
  }
  const columns = new Map();
  for (let m = from; m < to; m++) {
    if (values[m] == null) continue;
    const x = Math.floor(xOf(m));
    columns.set(x, Math.max(columns.get(x) ?? 0, values[m]));
  }
  for (const [x, value] of columns) pen.fillRect(x, yOf(value), Math.max(1, wide), base - yOf(value));
}

function paintSteps(pass, key, size, yOf, base, noteColor) {
  pen.lineWidth = 2; pen.lineJoin = "round"; pen.lineCap = "round";
  pen.beginPath();
  let last = null;
  for (const s of pass.segments) {
    const a = xOf(s.index * size), b = xOf(Math.min((s.index + 1) * size, state.data.length_m));
    if (s[key] == null) { last = null; continue; }
    const y = yOf(s[key]);
    if (last === s.index - 1) pen.lineTo(a, y); else pen.moveTo(a, y);
    pen.lineTo(b, y);
    last = s.index;
  }
  pen.stroke();
  if (key !== "tilt" || !noteColor) return;
  pen.save();
  pen.fillStyle = noteColor; pen.textAlign = "center"; pen.textBaseline = "bottom";
  for (const s of pass.segments) if (s.turning && (size / (state.view[1] - state.view[0])) * width() > 28) pen.fillText("turn", xOf((s.index + 0.5) * size), base - 3);
  pen.restore();
}

function hover(metre) {
  if (metre === state.hover) return;
  state.hover = metre;
  if (metre == null) { cursor.remove(); $("tooltip").hidden = true; drawChart(); return; }
  cursor.setLatLng(place(metre)).addTo(map);
  drawChart();
  const [low, high] = state.view;
  if (metre < low || metre > high) { $("tooltip").hidden = true; return; }
  const box = $("tooltip"), table = element("table"), passes = state.data.passes;
  if (passes.length > 1) {
    const head = element("tr");
    head.append(element("th"));
    passes.forEach((_, i) => { const cell = element("th"), key = element("i"); key.style.background = passColor(i); cell.append(key); head.append(cell); });
    table.append(head);
  }
  const index = Math.floor(metre / state.data.segment_m);
  const row = (name, read) => {
    const line = element("tr");
    line.append(element("td", name));
    for (const pass of passes) line.append(element("td", read(pass) ?? "–"));
    table.append(line);
  };
  row("Shaking", (pass) => pass.shake[Math.floor(metre)]?.toFixed(1));
  for (const key of ["score", "tilt", "speed"]) {
    row(METRICS[key].name, (pass) => {
      const s = pass.by.get(index);
      if (key === "tilt" && s?.turning) return "turn";
      return s?.[key] == null ? null : s[key].toFixed(METRICS[key].digits) + METRICS[key].unit;
    });
  }
  box.replaceChildren(element("div", `${Math.round(metre)} m`, { className: "metre" }), table);
  box.hidden = false;
  const x = xOf(metre);
  box.style.left = `${x + 14 + box.offsetWidth > canvas.clientWidth ? x - 14 - box.offsetWidth : x + 14}px`;
}

let drag = null;
const local = (event) => { const box = canvas.getBoundingClientRect(); return [event.clientX - box.left, event.clientY - box.top]; };
const inside = (x) => clamp(metreAt(x), 0, state.data.length_m);

canvas.addEventListener("pointerdown", (event) => {
  if (!state.data || event.button) return;
  const [x, y] = local(event);
  if (y < 24 && state.mode !== "bumps") {
    const near = state.labels.filter((l) => l.kind !== "rating" && l.end_m >= state.view[0] && l.start_m <= state.view[1])
      .map((l) => [Math.abs(labelX(l) - x), l]).sort((a, b) => a[0] - b[0])[0];
    if (near && near[0] <= 12 && (state.mode !== "marks" || near[1].pending)) {
      // Seçili işaret sürüklenirken görünüm yerinden oynamasın.
      if (state.mode !== "marks" || near[1].id !== state.editing) pick(near[1]);
      canvas.setPointerCapture(event.pointerId);
      drag = { x, label: near[1], moved: false };
      return;
    }
  }
  canvas.setPointerCapture(event.pointerId);
  drag = { x, bar: y > canvas.clientHeight - 14 && !$("fit").hidden, view: [...state.view], from: inside(x), moved: false };
});
canvas.addEventListener("pointermove", (event) => {
  if (!state.data) return;
  const [x] = local(event);
  if (drag?.bar) {
    const shift = ((x - drag.x) / width()) * state.data.length_m;
    return setView(drag.view[0] + shift, drag.view[1] + shift);
  }
  if (drag && (drag.moved || Math.abs(x - drag.x) > 4)) {
    drag.moved = true;
    if (drag.label) {
      const { start_m: a, end_m: b } = drag.label, [low, high] = state.view;
      const shift = clamp(((x - drag.x) / width()) * (high - low), -a, state.data.length_m - b), note = $("note").value;
      state.labels = state.labels.map((l) => (l.id === drag.label.id ? { ...l, start_m: a + shift, end_m: b + shift } : l));
      select([a + shift, b + shift], drag.label.id);
      $("note").value = note;
      return hover(a + shift);
    }
    const to = inside(x);
    if (state.mode === "marks") moveMark(to, drag.from);
    else select([Math.min(drag.from, to), Math.max(drag.from, to)]);
  }
  hover(x >= LEFT && x <= canvas.clientWidth - RIGHT ? inside(x) : null);
});
canvas.addEventListener("pointerup", () => {
  if (drag?.label) { if (drag.moved) update(); }
  else if (state.mode === "marks") { if (drag && !drag.bar && !drag.moved) moveMark(drag.from); }
  else if (drag && !drag.bar && !drag.moved) select([drag.from, drag.from]);
  drag = null;
});
canvas.addEventListener("pointercancel", () => (drag = null));
canvas.addEventListener("pointerleave", () => { if (!drag) hover(null); });
canvas.addEventListener("dblclick", (event) => { const m = inside(local(event)[0]), s = (state.view[1] - state.view[0]) / 8; setView(m - s, m + s); });
canvas.addEventListener("wheel", (event) => {
  if (!state.data) return;
  event.preventDefault();
  const [low, high] = state.view, size = high - low;
  const sideways = event.shiftKey ? event.deltaX || event.deltaY : Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : 0;
  if (sideways) return setView(low + (sideways / width()) * size, high + (sideways / width()) * size);
  const at = inside(local(event)[0]), next = clamp(size * Math.exp(event.deltaY * 0.0015), 40, state.data.length_m);
  const start = at - ((at - low) / size) * next;
  setView(start, start + next);
}, { passive: false });
$("fit").onclick = () => { setView(0, state.data.length_m); fitMap(); };

/* ---------- seçim ve işaretler ---------- */

function select(place, id = null) {
  state.selection = place;
  state.editing = id;
  const label = id && state.labels.find((l) => l.id === id);
  $("from").value = place ? Math.round(place[0]) : "";
  $("to").value = place ? Math.round(place[1]) : "";
  $("note").value = label?.note ?? "";
  $("delete").hidden = !label;
  for (const button of $("kinds").children) {
    button.disabled = !place;
    button.setAttribute("aria-pressed", button.dataset.value === label?.kind);
  }
  if (!state.data) return;
  for (const row of document.querySelectorAll("#labels .item")) row.setAttribute("aria-pressed", row.dataset.id === id);
  drawSelection();
  drawPins();
  drawChart();
}

function edit(label) {
  select([label.start_m, label.end_m], label.id);
  reveal(label.start_m, label.end_m);
}

function goTo(a, b) {
  const pad = Math.max(120, (b - a) * 0.7), middle = (a + b) / 2;
  setView(middle - pad, middle + pad);
  map.flyToBounds(L.latLngBounds(stretch(Math.max(0, a - 40), Math.min(state.data.length_m, b + 40))), { maxZoom: 18, duration: 0.5 });
}

let saving = false;
/** Kaydeder ve işaretin kimliğini verir; önceki kayıt sürüyorsa hiçbir şey yapmaz. */
async function save(label) {
  if (saving) return null;
  saving = true;
  try {
    const answer = await api("labels", { recording: state.ids[0], ...label });
    receive(answer.labels);
    return answer.id;
  } finally {
    saving = false;
  }
}

const setKind = guard(async (kind) => {
  if (!state.selection) return;
  const [start_m, end_m] = state.selection;
  const pending = state.labels.find((l) => l.id === state.editing)?.pending;
  const id = await save({ [pending ? "mark" : "id"]: state.editing ?? undefined, kind, start_m, end_m, note: $("note").value.trim() });
  if (!id) return;
  select([start_m, end_m], id);
  renderLabels();
});

const remove = guard(async () => {
  const label = state.labels.find((l) => l.id === state.editing);
  if (!label) return;
  const recording = state.ids[0], path = label.pending ? "marks" : "labels/delete";
  receive((await api(path, { recording, id: label.id, mark: label.pending ? label.id : undefined })).labels);
  select(null);
  renderLabels();
  toast(`${label.kind} deleted`, guard(async () => {
    if (label.pending) {
      receive((await api("marks", { recording, mark: label.id, undo: true })).labels);
      return render();
    }
    const { kind, value, note, start_m, end_m } = label;
    await save({ kind, value, note, start_m, end_m });
    render();
  }));
});

/** Seçili işaretin yeri ya da notu değişince kaydeder. */
const update = guard(async () => {
  const label = state.labels.find((l) => l.id === state.editing);
  if (!label) return;
  if (!label.pending) return setKind(label.kind);
  state.moved.set(label.id, [...state.selection]);
  receive(state.labels);
  renderLabels();
  if (state.mode === "marks") showMark();
});

function readPlace() {
  const from = $("from").valueAsNumber, to = $("to").valueAsNumber, total = state.data.length_m;
  if (Number.isNaN(from) && Number.isNaN(to)) return select(null);
  const a = clamp(Number.isNaN(from) ? to : from, 0, total);
  const b = clamp(Number.isNaN(to) || (to < a && document.activeElement === $("from")) ? a : to, 0, total);
  const note = $("note").value;
  select([Math.min(a, b), Math.max(a, b)], state.editing);
  $("note").value = note;
  goTo(...state.selection);
  update();
}

for (const [i, [kind, path]] of Object.entries(KINDS).entries()) {
  const button = element("button", null, { disabled: true });
  button.dataset.value = kind;
  button.append(icon(path), element("span", kind[0].toUpperCase() + kind.slice(1)), element("kbd", i + 1));
  button.onclick = () => setKind(kind);
  $("kinds").append(button);
}
$("from").onchange = $("to").onchange = readPlace;
$("note").onchange = update;
$("clear").onclick = () => select(null);
$("delete").onclick = remove;

function renderLabels() {
  const shown = state.labels.filter((label) => label.kind !== "rating");
  $("label-count").textContent = shown.length || "";
  $("mark-count").textContent = marks().length || "";
  $("labels").replaceChildren(...shown.map((label) => {
    const row = element("button", null, { className: "item" });
    row.dataset.id = label.id;
    row.setAttribute("aria-pressed", label.id === state.editing);
    const name = element("span", label.kind[0].toUpperCase() + label.kind.slice(1));
    if (label.pending) name.append(element("em", "New"));
    row.append(icon(KINDS[label.kind]), name,
      element("span", range(label.start_m, label.end_m) + " m", { className: "metres" }));
    if (label.note) row.append(element("small", label.note));
    row.onclick = () => { edit(label); goTo(label.start_m, label.end_m); };
    return row;
  }));
  drawPins();
  drawChart();
}

function renderSegments() {
  const size = state.data.segment_m, total = state.data.length_m;
  $("segments").querySelector("tbody").replaceChildren(...state.data.passes[state.active].segments.map((s) => {
    const row = element("tr"), a = s.index * size, b = Math.min(a + size, total);
    row.append(element("td", range(a, b)), element("td", s.score.toFixed(2)),
      element("td", s.turning ? "turn" : s.tilt == null ? "–" : s.tilt.toFixed(1) + "°"), element("td", s.speed.toFixed(0)));
    row.onclick = () => { select([a, b]); goTo(a, b); };
    return row;
  }));
}

/* ---------- telefon işaretlerini onaylama ---------- */

const marks = () => state.labels.filter((label) => label.pending);
const mark = () => marks().find((label) => label.id === state.editing);
const pick = (label) => (state.mode !== "marks" ? edit(label) : label.pending && goMark(label));
let markKind = null;

function goMark(label) {
  hover(null);
  select(label ? [label.start_m, label.end_m] : null, label?.id ?? null);
  markKind = label?.kind ?? null;
  showMark();
  if (label) goTo(label.start_m, label.end_m);
}

function showMark() {
  const all = marks(), now = mark(), index = all.indexOf(now);
  $("mark-place").textContent = now ? `${range(...state.selection)} m` : "No marks left";
  const near = now && state.labels.filter((l) => !l.pending && l.kind !== "rating")
    .map((l) => [Math.max(l.start_m - state.selection[1], state.selection[0] - l.end_m, 0), l])
    .filter(([distance]) => distance <= 40).sort((a, b) => a[0] - b[0])[0]?.[1];
  $("mark-near").textContent = !now ? "" : `${index + 1} / ${all.length}` + (near ? ` · ${near.kind} at ${range(near.start_m, near.end_m)}` : "");
  press($("mark-kinds"), markKind);
  for (const button of $("mark-box").querySelectorAll("button")) button.disabled = !now;
  $("mark-snap").disabled = !now || now.end_m - now.start_m >= 1;
}

const isRange = () => state.selection[1] - state.selection[0] >= 1;

/** Noktayı oraya taşır; uzun yerde yakın ucu taşır ya da sürüklenen aralığı alır. */
function moveMark(metre, from = null) {
  const now = mark();
  if (!now) return;
  let next = [metre, metre];
  // Kötü yol uzun olur: nokta olarak gelen işaret de tıklayınca ya da sürükleyince uzar.
  if (isRange() || markKind === "rough road") {
    const [a, b] = state.selection;
    if (from != null) next = [from, metre];
    else next = Math.abs(metre - a) < Math.abs(metre - b) ? [metre, b] : [a, metre];
    next.sort((x, y) => x - y);
    if (next[1] - next[0] < 1) return;
  }
  state.moved.set(now.id, next);
  receive(state.labels);
  select(next, now.id);
  showMark();
}

/** Yolcu biraz geç basar: hemen öncesindeki en güçlü sarsıntıya taşır. */
function snapMark() {
  if (!mark() || isRange()) return;
  const shake = state.data.passes[state.active].shake, at = Math.round(state.selection[0]);
  let best = null;
  for (let m = Math.max(0, at - 35); m <= Math.min(shake.length - 1, at + 8); m++) if (shake[m] != null && (best == null || shake[m] > shake[best])) best = m;
  if (best != null) moveMark(best + 0.5);
}

const stepMark = (step) => { const all = marks(), i = all.indexOf(mark()) + step; if (all[i]) goMark(all[i]); };

/** İşaret işlendikten sonra yoldaki sıradakine geçer. */
function followingMark(start) {
  renderLabels();
  goMark(marks().find((label) => label.start_m >= start) ?? marks()[0]);
}

const acceptMark = guard(async () => {
  const now = mark();
  if (!now) return;
  const [start_m, end_m] = state.selection, kind = markKind, recording = state.ids[0], before = new Set(state.labels.map((l) => l.id));
  const id = await save({ mark: now.id, kind, start_m, end_m, note: "" });
  if (!id) return;
  followingMark(now.start_m);
  toast(`${kind} accepted`, guard(async () => {
    // Aynı yerde zaten var olan bir işaretle birleştiyse o işaret silinmemeli.
    if (!before.has(id)) await api("labels/delete", { recording, id });
    await restoreMark(recording, now.id);
  }));
});

const deleteMark = guard(async () => {
  const now = mark(), recording = state.ids[0];
  if (!now) return;
  receive((await api("marks", { recording, mark: now.id })).labels);
  followingMark(now.start_m);
  toast(`${now.kind} deleted`, guard(() => restoreMark(recording, now.id)));
});

async function restoreMark(recording, id) {
  receive((await api("marks", { recording, mark: id, undo: true })).labels);
  renderLabels();
  if (state.mode === "marks") goMark(marks().find((label) => label.id === id));
}

function setMarkKind(kind) {
  if (!mark()) return;
  markKind = kind;
  showMark();
}

for (const [kind, path] of Object.entries(KINDS)) {
  const button = element("button");
  button.dataset.value = kind;
  button.append(icon(path), element("span", kind[0].toUpperCase() + kind.slice(1)));
  button.onclick = () => setMarkKind(kind);
  $("mark-kinds").append(button);
}
$("mark-previous").onclick = () => stepMark(-1);
$("mark-next").onclick = () => stepMark(1);
$("mark-snap").onclick = snapMark;
$("mark-delete").onclick = deleteMark;
$("mark-accept").onclick = acceptMark;
// Tıklanan düğme odağı almasın; Enter hep onaylasın.
$("mark-box").addEventListener("pointerdown", (event) => event.preventDefault());

/* ---------- gözle not verme ---------- */

const rateCount = () => Math.ceil(state.data.length_m / RATE_M);
const ratePlace = (k = state.rate) => [k * RATE_M, Math.min((k + 1) * RATE_M, state.data.length_m)];
function rating(k) {
  const [a, b] = ratePlace(k), middle = (a + b) / 2;
  return state.labels.find((l) => l.kind === "rating" && l.start_m <= middle && l.end_m >= middle);
}

function goRate(k) {
  state.rate = clamp(k, 0, rateCount() - 1);
  const [a, b] = ratePlace(), done = Array.from({ length: rateCount() }, (_, i) => i).filter(rating).length;
  $("rate-place").textContent = `${range(a, b)} m`;
  $("rate-progress").textContent = `${done} / ${rateCount()}`;
  const given = rating(state.rate);
  press($("ratings"), given?.value);
  $("unrate").disabled = !given;
  drawSelection();
  map.flyToBounds(L.latLngBounds(stretch(a, b)), { maxZoom: 18, padding: [80, 80], duration: 0.4 });
}

const rate = guard(async (value) => {
  const k = state.rate, [start_m, end_m] = ratePlace(k), old = rating(k);
  // Başka bir kayıttan gelen not parçaya tam oturmayabilir; yerini değiştirmeden yalnızca değerini güncelle.
  const where = old ? { id: old.id, start_m: old.start_m, end_m: old.end_m } : { start_m, end_m };
  if (!(await save({ kind: "rating", value, ...where }))) return;
  drawRoad();
  if (k !== state.rate) return goRate(state.rate);
  let next = k + 1;
  while (next < rateCount() && rating(next)) next++;
  goRate(next < rateCount() ? next : k);
});

/** Notu siler ve aynı parçada kalır; yanlış not hemen yeniden verilebilsin. */
const unrate = guard(async () => {
  const k = state.rate, old = rating(k);
  if (!old) return;
  const show = () => { drawRoad(); if (state.mode === "rate") goRate(state.rate); };
  receive((await api("labels/delete", { recording: state.ids[0], id: old.id })).labels);
  show();
  toast("Rating deleted", guard(async () => {
    const { kind, value, note, start_m, end_m } = old;
    // Bu arada yeni not verildiyse yanına ikinci bir not eklenmesin; onun yerine geçsin.
    await save({ id: rating(k)?.id, kind, value, note, start_m, end_m });
    show();
  }));
});

RATINGS.forEach((name, i) => {
  const button = element("button");
  button.dataset.value = i + 1;
  button.append(element("b", i + 1), element("span", name));
  button.onclick = () => rate(i + 1);
  $("ratings").append(button);
});
$("previous").onclick = () => goRate(state.rate - 1);
$("next").onclick = () => goRate(state.rate + 1);
$("unrate").onclick = unrate;

function setMode(mode) {
  state.mode = mode;
  document.body.dataset.mode = mode;
  press($("mode"), mode);
  hover(null);
  map.invalidateSize();
  if (!state.data) return;
  render();
  if (mode === "rate") {
    const first = Array.from({ length: rateCount() }, (_, i) => i).find((k) => !rating(k));
    goRate(first ?? 0);
  } else if (mode === "marks") {
    goMark(mark() ?? marks()[0]);
  } else if (mode === "osm") {
    select(null);
    openOsm();
  } else if (mode === "bumps") {
    select(null);
    openBumps();
  } else {
    select(null);
    setView(0, state.data.length_m);
    fitMap();
  }
}

/* ---------- kasis adayları ---------- */

let bumps = null, spot = null;

const openBumps = guard(async () => {
  const id = state.ids[0];
  bumps = spot = null;
  renderBumps();
  setView(0, state.data.length_m);
  fitMap();
  const found = await api("bumps?" + new URLSearchParams({ id }));
  if (state.ids[0] !== id || state.mode !== "bumps") return;
  bumps = found;
  renderBumps();
});

const passes = () => `${bumps.passes.length} ${bumps.passes.length === 1 ? "pass" : "passes"}`;
const foundText = () => (bumps.bumps ? `${bumps.found} of ${bumps.bumps} labelled bumps (${bumps.by_chance} by chance)` : "");

function drawSpots() {
  for (const [i, item] of (bumps?.spots ?? []).entries()) {
    const box = element("div", item.label ? null : i + 1, { className: "pin" + (item.label ? "" : " spot") + (item === spot ? " active" : "") });
    if (item.label) box.append(icon(KINDS[item.label]));
    L.marker(place(item.metre), { icon: L.divIcon({ html: box, className: "", iconSize: [24, 24] }), title: item.label ?? "", keyboard: false, zIndexOffset: item === spot ? 1000 : -i })
      .on("click", () => goSpot(item)).addTo(pinLayer);
  }
}

function goSpot(item) {
  if (!item) return;
  spot = item;
  select([item.metre, item.metre]);
  goTo(item.metre, item.metre);
  renderBumps();
  document.querySelector("#bump-list [aria-pressed=true]")?.scrollIntoView({ block: "nearest" });
}

function stepSpot(step) {
  if (bumps) goSpot(bumps.spots[spot ? bumps.spots.indexOf(spot) + step : 0]);
}

/** Adayı etiketlemek için aynı yer seçili olarak inceleme sayfasına geçer. */
function labelSpot() {
  const metre = spot.metre;
  setMode("review");
  select([metre, metre]);
  goTo(metre, metre);
}

function renderBumps() {
  $("bump-count").textContent = bumps ? `${bumps.spots.length} possible bumps` : "";
  $("bump-found").textContent = bumps ? foundText() : "";
  $("bump-passes").textContent = bumps ? `${passes()}: ${bumps.passes.map(title).join(", ")}` : "";
  $("bump-list").replaceChildren(...(bumps?.spots ?? []).map((item, i) => {
    const row = element("div", null, { className: "item", tabIndex: 0 });
    row.setAttribute("role", "button");
    row.setAttribute("aria-pressed", item === spot);
    row.append(element("span", i + 1, { className: "rank" }), element("span", `${Math.round(item.metre)} m`),
      item.label ? icon(KINDS[item.label]) : element("span"), element("span", `${item.contrast.toFixed(1)}×`, { className: "strength", title: "Compared with the road around it" }));
    if (item === spot) {
      const detail = element("div", null, { className: "detail" });
      detail.append(element("span", [item.label, item.speed_kmh == null ? null : `${item.speed_kmh.toFixed(0)} km/h`].filter(Boolean).join(" · ")));
      if (!item.label) {
        const button = element("button", "Label", { className: "quiet" });
        button.onclick = (event) => { event.stopPropagation(); labelSpot(); };
        detail.append(button);
      }
      row.append(detail);
    }
    row.onclick = () => goSpot(item);
    row.onkeydown = (event) => { if (event.key === "Enter" && event.target === row) goSpot(item); };
    return row;
  }));
  drawPins();
}

function bumpReport() {
  const number = (value, digits) => (value == null ? "-" : value.toFixed(digits));
  const line = (s) => [Math.round(s.metre), number(s.contrast, 1), s.each.map((v) => number(v, 1)).join(" "), number(s.peak, 1), number(s.speed_kmh, 0), number(s.slowing, 2), number(s.tilt_deg, 1), s.label ?? "-"].join(" | ");
  return [
    `road2osm bumps, route ${Math.round(state.data.length_m)} m, ${passes()}, ${bumps.spots.length} spots`, foundText(),
    "", "metre | contrast | each pass | peak m/s² | km/h | slowing | tilt | label", ...bumps.spots.map(line),
    ...(bumps.missed.length ? ["", "labelled bumps not found:", ...bumps.missed.map((s) => line({ ...s, label: "bump" }))] : []),
  ].join("\n");
}

/* ---------- OSM karşılaştırması ---------- */

let osm = null, osmActive = null;
const editor = ([lat, lon]) => `https://www.openstreetmap.org/edit?editor=id#map=20/${lat.toFixed(6)}/${lon.toFixed(6)}`;
const link = (text, href) => element("a", text, { href, target: "_blank", rel: "noopener" });

function drawOsm() {
  for (const group of osm?.groups ?? []) {
    // Birden çok etiket varsa seçilince tek tek gösterilir; birleştirmeye bakarak karar verilsin.
    if (group === osmActive && group.labels.length > 1) {
      for (const label of group.labels) L.circleMarker(label.place, { radius: 7, color: "#191919", weight: 3, fillColor: "#fff", fillOpacity: 1, interactive: false }).addTo(pinLayer);
      continue;
    }
    const box = element("div", null, { className: "pin" + (group.status === "in osm" ? " known" : "") + (group === osmActive ? " active" : "") });
    box.append(icon(KINDS.bump));
    L.marker(group.place, { icon: L.divIcon({ html: box, className: "", iconSize: [24, 24] }), keyboard: false, zIndexOffset: group === osmActive ? 1000 : 0 })
      .on("click", () => goOsm(group)).addTo(pinLayer);
  }
}

function goOsm(group) {
  osmActive = group;
  renderOsm();
  drawPins();
  document.querySelector(".bump.active")?.scrollIntoView({ block: "nearest" });
  map.flyTo(group.place, 18, { duration: 0.5 });
}

function renderOsm() {
  if (state.mode !== "osm") return;
  const groups = osm?.groups ?? [], missing = groups.filter((g) => g.status === "missing").length;
  $("osm-count").textContent = !groups.length ? "No bumps" : osm.checked ? `${missing} missing of ${groups.length}` : `${groups.length} bumps`;
  $("osm-check").disabled = !groups.length;
  $("osm-list").replaceChildren(...groups.map((group) => {
    const row = element("div", null, { className: "bump" + (group === osmActive ? " active" : "") }), top = element("button", null, { className: "top" });
    top.append(icon(KINDS.bump), element("span", group.labels.length > 1 ? `Bump · ${group.labels.length} labels, ${group.spread_m} m apart` : "Bump"));
    if (group.status !== "unknown") top.append(element("em", group.status === "missing" ? "Missing" : "In OSM", { className: group.status === "missing" ? "missing" : "" }));
    top.onclick = () => goOsm(group);
    row.append(top);
    const notes = group.labels.map((label) => label.note).filter(Boolean);
    if (notes.length) row.append(element("small", notes.join("; ")));
    const actions = element("div", null, { className: "actions" });
    if (group.labels.length > 1) {
      const merge = element("button", "Merge");
      merge.onclick = guard(async () => {
        osm = await api("osm/merge", { ids: group.labels.map((label) => label.id) });
        osmActive = null;
        await reloadLabels();
        renderOsm();
        drawPins();
      });
      actions.append(merge);
    }
    if (group.osm) actions.append(link(`${group.osm.value} · ${group.osm.distance_m} m`, `https://www.openstreetmap.org/${group.osm.type}/${group.osm.id}`));
    else if (group.status === "missing") actions.append(link("Open editor", editor(group.place)));
    if (actions.childElementCount) row.append(actions);
    return row;
  }));
}

async function reloadLabels() {
  receive(await api("labels?" + new URLSearchParams({ id: state.ids[0] })));
  renderLabels();
}

const openOsm = guard(async () => {
  osm = await api("osm");
  osmActive = null;
  renderOsm();
  drawPins();
  if (osm.groups.length) map.fitBounds(L.latLngBounds(osm.groups.map((g) => g.place)), { padding: [50, 50], maxZoom: 17, animate: false });
});

$("osm-check").onclick = guard(async () => {
  $("osm-check").disabled = true;
  try {
    osm = await api("osm/check", {});
    osmActive = null;
    drawPins();
  } finally {
    renderOsm();
  }
});

/* ---------- üst çubuk ---------- */

function renderPasses() {
  $("passes").replaceChildren(...state.data.passes.map((pass, i) => {
    const button = element("button"), key = element("i");
    key.style.background = passColor(i);
    const all = Math.ceil(state.data.length_m / state.data.segment_m), some = pass.segments.length < all * 0.9;
    button.append(key, element("span", title(pass.id) + (some ? ` · ${Math.round((100 * pass.segments.length) / all)}% of route` : "")));
    button.setAttribute("aria-pressed", i === state.active);
    button.onclick = () => { state.active = i; render(); };
    return button;
  }));
  $("compare-list").replaceChildren(...state.data.others.map((r) => {
    const label = element("label"), box = element("input", null, { type: "checkbox", checked: state.ids.includes(r.id) });
    box.disabled = !box.checked && state.ids.length >= 3;
    box.onchange = guard(() => {
      state.ids = box.checked ? [...state.ids, r.id] : state.ids.filter((id) => id !== r.id);
      return load(true);
    });
    label.append(box, element("span", title(r.id)));
    const note = r.same_drive ? "same drive" : r.share >= 0.1 ? `${Math.round(100 * r.share)}%` : "";
    if (note) label.append(element("em", note));
    return label;
  }));
  $("compare").hidden = state.recordings.length < 2;
}

function renderLegend() {
  const metric = METRICS[state.metric];
  $("ramp").style.background = `linear-gradient(90deg, ${RAMP.map((c, i) => `${c} ${(i * 100) / RAMP.length}% ${((i + 1) * 100) / RAMP.length}%`).join(", ")})`;
  $("ramp-max").textContent = `${metric.max}${metric.unit}+`;
}

function render() {
  if (!state.data) return;
  press($("length"), state.length);
  renderPasses();
  renderLegend();
  drawRoad();
  drawSelection();
  renderLabels();
  renderSegments();
}

function report() {
  const { data } = state, point = !state.selection || state.selection[1] - state.selection[0] < 1;
  const [a, b] = point ? state.view : state.selection, size = data.segment_m;
  const lines = [`road2osm, route ${Math.round(data.length_m)} m, showing ${range(a, b)} m, ${size} m segments`];
  data.passes.forEach((p, i) => lines.push(`pass ${i + 1}: ${p.vehicle}, ${p.segments.length} segments, shaking while stopped ${p.stopped_shake ?? "-"} m/s² (${p.stopped_s} s)`));
  lines.push("", ["metres", ...data.passes.map((_, i) => `pass ${i + 1}: score (km/h, tilt) peak m/s²`)].join(" | "));
  for (let k = Math.floor(a / size); k * size < b; k++) {
    const from = k * size, to = Math.min(from + size, data.length_m);
    lines.push([`${range(from, to)}`, ...data.passes.map((p) => {
      const s = p.by.get(k);
      if (!s) return "-";
      const peak = Math.max(0, ...p.shake.slice(from, Math.ceil(to)).map((v) => v ?? 0));
      return `${s.score.toFixed(2)} (${s.speed.toFixed(0)}, ${s.turning ? "turn" : s.tilt == null ? "-" : s.tilt.toFixed(1) + "°"}) ${peak.toFixed(1)}`;
    })].join(" | "));
  }
  const labels = state.labels.filter((l) => !l.pending && l.end_m >= a && l.start_m <= b);
  if (labels.length) lines.push("", "labels:", ...labels.map((l) => `${range(l.start_m, l.end_m)} m ${l.kind}${l.value ? " " + l.value : ""}${l.note ? ` (${l.note})` : ""}`));
  return { text: lines.join("\n"), place: `${range(a, b)} m` };
}

$("copy").onclick = guard(async () => {
  if (!state.data || (state.mode === "bumps" && !bumps)) return;
  const { text, place } = state.mode === "bumps" ? { text: bumpReport(), place: "the list" } : report();
  await navigator.clipboard.writeText(text).catch(() => { throw new Error("The browser blocked copying"); });
  toast(`Copied ${place}`);
});
$("recording").onchange = guard((event) => { $("toast").hidden = true; state.ids = [event.target.value]; state.active = 0; remember(); renderRecordings(); return load().then(() => state.mode !== "review" && setMode(state.mode)); });
$("metric").onchange = (event) => { state.metric = event.target.value; renderLegend(); drawRoad(); };
for (const button of $("length").children) button.onclick = guard(() => { state.length = +button.dataset.value; remember(); return load(true); });
for (const button of $("mode").children) button.onclick = () => setMode(button.dataset.value);
function setTab(tab) {
  state.tab = tab;
  press($("tabs"), tab);
  $("labels").hidden = tab !== "labels";
  $("segments").hidden = tab !== "segments";
}
for (const button of $("tabs").children) button.onclick = () => setTab(button.dataset.value);

document.addEventListener("click", (event) => { for (const menu of [$("compare"), $("naming")]) if (!menu.contains(event.target)) menu.open = false; });

/* ---------- yollar ---------- */

const current = () => state.recordings.find((r) => r.id === state.ids[0]);

/** Kayıt listesi, yollara göre gruplu. */
function renderRecordings() {
  const roads = Map.groupBy(state.recordings, (r) => r.road);
  $("recording").replaceChildren(...[...roads].map(([road, items]) => {
    const group = element("optgroup", null, { label: road == null ? "No route" : items[0].name ?? `Road ${road}` });
    group.append(...items.map((r) => element("option", title(r.id), { value: r.id })));
    return group;
  }));
  $("recording").value = state.ids[0];
  $("naming").hidden = current().road == null;
  $("road-label").textContent = current().name ?? "";
}

$("naming").querySelector("summary").prepend(icon("M2.500 13.500l.8-3.300 7.700-7.700 2.500 2.500-7.700 7.700z"));
$("naming").ontoggle = () => { if ($("naming").open) { $("road-name").value = current().name ?? ""; $("road-name").focus(); } };
$("road-name").onchange = guard(async () => {
  state.recordings = await api("roads", { recording: state.ids[0], name: $("road-name").value });
  renderRecordings();
});
document.addEventListener("keydown", (event) => {
  if (!state.data || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.matches("input, select")) {
    if (event.key === "Enter" || event.key === "Escape") { event.target.blur(); $("naming").open = false; }
    return;
  }
  const number = +event.key;
  if (state.mode === "rate") {
    if (number >= 1 && number <= 5) rate(number);
    else if (event.key === "Delete") unrate();
    else if (event.key === "ArrowLeft") goRate(state.rate - 1);
    else if (event.key === "ArrowRight") goRate(state.rate + 1);
    else return;
  } else if (state.mode === "marks") {
    if (event.key === "Enter") { if (event.target.closest("#mark-box button")) return; acceptMark(); }
    else if (number >= 1 && number <= Object.keys(KINDS).length) setMarkKind(Object.keys(KINDS)[number - 1]);
    else if (event.key.toLowerCase() === "s") snapMark();
    else if (event.key === "Delete") deleteMark();
    else if (event.key === "ArrowLeft") stepMark(-1);
    else if (event.key === "ArrowRight") stepMark(1);
    else return;
  } else if (state.mode === "bumps") {
    if (["ArrowDown", "ArrowRight"].includes(event.key)) stepSpot(1);
    else if (["ArrowUp", "ArrowLeft"].includes(event.key)) stepSpot(-1);
    else return;
  } else if (state.mode === "osm") {
    return;
  } else {
    const [low, high] = state.view, step = (high - low) / 10;
    if (number >= 1 && number <= Object.keys(KINDS).length) setKind(Object.keys(KINDS)[number - 1]);
    else if (event.key === "Escape") select(null);
    else if (event.key === "Delete") remove();
    else if (event.key === "ArrowLeft") setView(low - step, high - step);
    else if (event.key === "ArrowRight") setView(low + step, high + step);
    else if (event.key === "+" || event.key === "=") setView(low + step, high - step);
    else if (event.key === "-") setView(low - step, high + step);
    else return;
  }
  event.preventDefault();
});
new ResizeObserver(drawChart).observe($("chart-box"));
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", render);

function remember() {
  localStorage.setItem("road2osm", JSON.stringify({ id: state.ids[0], length: state.length }));
}

guard(async () => {
  setTab("labels");
  press($("mode"), "review");
  state.recordings = await api("recordings");
  if (!state.recordings.length) {
    $("empty").textContent = "No recordings in data";
    $("empty").hidden = false;
    return;
  }
  let last = {};
  try { last = JSON.parse(localStorage.getItem("road2osm")) ?? {}; } catch { /* bozuk kayıt yok sayılır */ }
  state.length = [10, 25, 100].includes(last.length) ? last.length : 25;
  state.ids = [state.recordings.some((r) => r.id === last.id) ? last.id : state.recordings[0].id];
  renderRecordings();
  await load();
})();
