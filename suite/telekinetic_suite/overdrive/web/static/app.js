/* TelekineticOverdrive dashboard — nessuna dipendenza esterna, solo canvas. */
"use strict";

const $ = (id) => document.getElementById(id);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const C = {};
["paper", "paper-2", "grid", "grid-strong", "ink", "ink-2", "focus", "relax", "ok", "warn",
 "delta", "theta", "alpha", "beta", "gamma"].forEach((k) => (C[k.replace("-", "")] = css("--" + k)));
const BANDS = ["delta", "theta", "alpha", "beta", "gamma"];
const BAND_LABEL = { delta: "delta", theta: "theta", alpha: "alpha", beta: "beta", gamma: "gamma" };
const CHANNELS = ["TP9", "AF7", "AF8", "TP10"];
const CH_COLOR = [C.delta, C.relax, C.focus, C.theta];
const CURVES = new Set([17, 18, 20, 23]);
const STARTS = new Set([33, 34]);
const HOT_EVENTS = new Set(["turbo", "brake", "uturn", "stress", "signal_lost", "lap", "finish", "ghost"]);
const fmt = (v, d = 2) => {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "–";
  const s = Number(v).toFixed(d);
  return /^-0(\.0+)?$/.test(s) ? s.slice(1) : s;   // niente "-0"
};
const store = {
  get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage non disponibile */ } },
};

let snap = null;
const hist = { t: [], focus: [], relax: [], speed: [], events: [] };
const HIST_S = 60;
const segFocus = {};   // focus medio sull'ultimo passaggio, per pezzo
let lastReport = null;

/* ================================================================ rete */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || (opts.body ? "POST" : "GET"),
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch { /* corpo non JSON */ }
    throw new Error(msg);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("json") ? res.json() : res;
}

function say(text) { $("message").textContent = text; }

function connectWs() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${location.pathname.replace(/[^/]*$/, "")}ws`);
  ws.onopen = () => $("wsDot").className = "dot on";
  ws.onclose = () => { $("wsDot").className = "dot"; setTimeout(connectWs, 1500); };
  ws.onmessage = (ev) => { snap = JSON.parse(ev.data); onSnapshot(); };
  setInterval(() => { if (ws.readyState === 1) ws.send("ping"); }, 15000);
}

/* ================================================================ canvas */
function fit(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function gridLines(ctx, x0, y0, w, h, nx, ny) {
  ctx.strokeStyle = C.grid; ctx.lineWidth = 1;
  ctx.beginPath();
  for (let i = 0; i <= nx; i++) { const x = Math.round(x0 + (w * i) / nx) + 0.5; ctx.moveTo(x, y0); ctx.lineTo(x, y0 + h); }
  for (let j = 0; j <= ny; j++) { const y = Math.round(y0 + (h * j) / ny) + 0.5; ctx.moveTo(x0, y); ctx.lineTo(x0 + w, y); }
  ctx.stroke();
}

function polyline(ctx, xs, ys, color, width) {
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = "round"; ctx.lineCap = "round";
  ctx.beginPath();
  let pen = false;
  for (let i = 0; i < xs.length; i++) {
    if (ys[i] === null || ys[i] === undefined || Number.isNaN(ys[i])) { pen = false; continue; }
    if (!pen) { ctx.moveTo(xs[i], ys[i]); pen = true; } else ctx.lineTo(xs[i], ys[i]);
  }
  ctx.stroke();
}

function ramp(stops, v) {
  v = Math.max(0, Math.min(1, v));
  const n = stops.length - 1, i = Math.min(n - 1, Math.floor(v * n)), f = v * n - i;
  const a = stops[i], b = stops[i + 1];
  return [0, 1, 2].map((k) => Math.round(a[k] + (b[k] - a[k]) * f));
}
const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const HEAT = ["#f3f6f4", "#bfe0d6", "#2a9d8f", "#1b6fa8", "#1d2a44", "#d7263d", "#e09f3e"].map(hex);
const FOCUS_RAMP = ["#1b6fa8", "#c9d6cf", "#d7263d"].map(hex);

/* ================================================================ registratore (gara) */
function drawTrace() {
  const { ctx, w, h } = fit($("traceCanvas"));
  const padL = 8, padR = 44, padT = 10, padB = 26;
  const pw = w - padL - padR, ph = h - padT - padB;
  gridLines(ctx, padL, padT, pw, ph, 12, 8);
  ctx.strokeStyle = C.gridstrong;
  ctx.strokeRect(padL + 0.5, padT + 0.5, pw, ph);
  const now = snap ? snap.t : 0;
  const x = (t) => padL + pw - ((now - t) / HIST_S) * pw;
  const xs = hist.t.map(x);
  const y01 = (v) => (v === null ? null : padT + ph - v * ph);
  const vmax = (snap && snap.limits && snap.limits.max_speed) || 1200;
  polyline(ctx, xs, hist.speed.map((v) => (v === null ? null : padT + ph - (v / vmax) * ph)), C.ink, 3.5);
  polyline(ctx, xs, hist.relax.map(y01), C.relax, 2);
  polyline(ctx, xs, hist.focus.map(y01), C.focus, 2);
  // scala velocità a destra
  ctx.fillStyle = C.ink2; ctx.font = "12px Barlow, sans-serif"; ctx.textAlign = "left";
  [0, 0.5, 1].forEach((f) => ctx.fillText(Math.round(vmax * f), padL + pw + 6, padT + ph - f * ph + 4));
  // tacche degli eventi, come il pennino marcatore di un poligrafo
  ctx.textAlign = "center";
  // dal più recente al più vecchio: un'etichetta solo se non si sovrappone a quella già scritta
  let lastLabelX = Infinity;
  hist.events.slice().sort((a, b) => b.t - a.t).forEach((e) => {
    const ex = x(e.t);
    if (ex < padL) return;
    ctx.strokeStyle = HOT_EVENTS.has(e.type) ? C.focus : C.ink2;
    ctx.beginPath(); ctx.moveTo(ex + 0.5, padT + ph); ctx.lineTo(ex + 0.5, padT + ph + 8); ctx.stroke();
    const tw = ctx.measureText(e.label).width;
    if (ex + tw / 2 + 6 < lastLabelX && ex - tw / 2 > padL) {
      ctx.fillStyle = ctx.strokeStyle;
      ctx.fillText(e.label, ex, h - 4);
      lastLabelX = ex - tw / 2;
    }
  });
  ctx.fillStyle = C.ink2; ctx.textAlign = "right";
  ctx.fillText("ora", padL + pw, padT + 14);
  ctx.textAlign = "left";
  ctx.fillText(`−${HIST_S} s`, padL + 4, padT + 14);
}

/* ================================================================ pista */
function trackGeometry(layout) {
  const ids = layout && layout.length ? layout : [33, 36, 17, 18, 39, 40, 20, 23, 34];
  let x = 0, y = 0, hd = 0;
  const segs = [];
  const R = 0.5;
  for (const id of ids) {
    const pts = [[x, y]];
    if (CURVES.has(id)) {
      // arco di 90° verso destra
      const cx = x + R * Math.cos(hd + Math.PI / 2), cy = y + R * Math.sin(hd + Math.PI / 2);
      const a0 = Math.atan2(y - cy, x - cx);
      for (let k = 1; k <= 12; k++) {
        const a = a0 + (k / 12) * (Math.PI / 2);
        pts.push([cx + R * Math.cos(a), cy + R * Math.sin(a)]);
      }
      [x, y] = pts[pts.length - 1];
      hd += Math.PI / 2;
    } else {
      const L = STARTS.has(id) ? 0.5 : 1;
      x += L * Math.cos(hd); y += L * Math.sin(hd);
      pts.push([x, y]);
    }
    segs.push({ id, pts, kind: CURVES.has(id) ? "curve" : STARTS.has(id) ? "start" : "straight" });
  }
  const closed = Math.hypot(x, y) < 0.3;
  if (!closed) {
    // sequenza di pezzi che non chiude con curve tutte a destra: disegno un anello schematico
    const n = ids.length;
    return ids.map((id, i) => {
      const pts = [];
      for (let k = 0; k <= 8; k++) {
        const a = ((i + k / 8) / n) * Math.PI * 2 - Math.PI / 2;
        pts.push([Math.cos(a) * 1.6, Math.sin(a)]);
      }
      return { id, pts, kind: CURVES.has(id) ? "curve" : STARTS.has(id) ? "start" : "straight" };
    });
  }
  return segs;
}

function drawTrackShape(canvas, layout, colorFor, markers, labels) {
  const { ctx, w, h } = fit(canvas);
  const segs = trackGeometry(layout);
  const all = segs.flatMap((s) => s.pts);
  const minX = Math.min(...all.map((p) => p[0])), maxX = Math.max(...all.map((p) => p[0]));
  const minY = Math.min(...all.map((p) => p[1])), maxY = Math.max(...all.map((p) => p[1]));
  const pad = labels ? 40 : 26;
  const sc =Math.min((w - 2 * pad) / (maxX - minX || 1), (h - 2 * pad) / (maxY - minY || 1));
  const ox = (w - (maxX - minX) * sc) / 2 - minX * sc, oy = (h - (maxY - minY) * sc) / 2 - minY * sc;
  const P = ([px, py]) => [ox + px * sc, oy + py * sc];
  const width = Math.max(14, sc * 0.28);
  // fondo pista
  segs.forEach((s) => polyline(ctx, s.pts.map((p) => P(p)[0]), s.pts.map((p) => P(p)[1]), C.ink, width + 4));
  segs.forEach((s, i) => polyline(ctx, s.pts.map((p) => P(p)[0]), s.pts.map((p) => P(p)[1]), colorFor(i, s), width));
  // linea del traguardo
  const s0 = segs[0], [ax, ay] = P(s0.pts[0]);
  ctx.strokeStyle = "#fff"; ctx.lineWidth = 3; ctx.setLineDash([4, 4]);
  ctx.beginPath(); ctx.moveTo(ax, ay - width / 2); ctx.lineTo(ax, ay + width / 2); ctx.stroke(); ctx.setLineDash([]);
  if (labels) {
    ctx.font = "11px Barlow, sans-serif"; ctx.fillStyle = C.ink2; ctx.textAlign = "center";
    segs.forEach((s, i) => {
      const m = P(s.pts[Math.floor(s.pts.length / 2)]);
      const lab = labels(i, s);
      if (lab) ctx.fillText(lab, m[0], m[1] - width / 2 - 6);
    });
  }
  (markers || []).forEach((mk) => {
    if (mk.seg === null || mk.seg === undefined || !segs[mk.seg]) return;
    const s = segs[mk.seg];
    const [mx, my] = P(s.pts[Math.floor(s.pts.length / 2)]);
    ctx.fillStyle = mk.color; ctx.strokeStyle = "#fff"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(mx, my, width * 0.42, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.fillStyle = "#fff"; ctx.font = "600 11px Barlow, sans-serif"; ctx.textAlign = "center";
    ctx.fillText(mk.label, mx, my + 4);
  });
  return segs.length;
}

function drawLiveTrack() {
  const p = snap.player || {};
  const layout = snap.layout || [];
  const markers = [{ seg: p.segment_index ? p.segment_index - 1 : 0, color: C.focus, label: "TU" }];
  if (snap.ai) markers.push({ seg: snap.ai.segment_index ? snap.ai.segment_index - 1 : 0, color: C.delta, label: "IA" });
  drawTrackShape($("trackCanvas"), layout, (i) => {
    const f = segFocus[i];
    return f === undefined ? C.grid : `rgb(${ramp(FOCUS_RAMP, f).join(",")})`;
  }, markers);
}

/* ================================================================ oscilloscopio e bande */
function drawScope() {
  const { ctx, w, h } = fit($("scopeCanvas"));
  const data = snap.eeg_preview;
  const rowH = h / 4;
  ctx.font = "12px Barlow, sans-serif"; ctx.textAlign = "left";
  for (let c = 0; c < 4; c++) {
    const y0 = rowH * c + rowH / 2;
    ctx.strokeStyle = C.grid; ctx.beginPath(); ctx.moveTo(40, y0 + 0.5); ctx.lineTo(w, y0 + 0.5); ctx.stroke();
    ctx.fillStyle = C.ink2; ctx.fillText(CHANNELS[c], 0, y0 + 4);
    if (!data || !data[c]) continue;
    const d = data[c], n = d.length;
    const xs = d.map((_, i) => 40 + (i / (n - 1)) * (w - 40));
    polyline(ctx, xs, d.map((v) => y0 - (v / 160) * (rowH / 2)), CH_COLOR[c], 1.3);
  }
}

function drawBands() {
  const { ctx, w, h } = fit($("bandsCanvas"));
  const f = snap.features;
  if (!f || !f.band_rel || !f.band_rel.length) return;
  const groupW = w / 4, barW = (groupW - 18) / 5;
  ctx.font = "11px Barlow, sans-serif"; ctx.textAlign = "center";
  for (let c = 0; c < 4; c++) {
    for (let b = 0; b < 5; b++) {
      const v = Math.min(1, f.band_rel[b][c] / 0.6);
      const x = c * groupW + 6 + b * barW;
      ctx.fillStyle = C[BANDS[b]];
      ctx.fillRect(x, h - 16 - v * (h - 20), barW - 2, v * (h - 20));
    }
    ctx.fillStyle = C.ink2; ctx.fillText(CHANNELS[c], c * groupW + groupW / 2, h - 3);
  }
}

/* ================================================================ aggiornamento */
let lastHistT = 0;
let prevState = null;
function onSnapshot() {
  const s = snap;
  const firstSnap = !seenSnap; seenSnap = true;
  if (firstSnap && s.label) {
    // dashboard di un giocatore della gara a due
    $("playerLabel").textContent = " · " + s.label;
    $("duoLink").hidden = false;
    document.title = `${s.label} · TelekineticOverdrive`;
  }
  // storico
  if (s.t - lastHistT >= 0.2) {
    lastHistT = s.t;
    hist.t.push(s.t);
    hist.focus.push(s.features ? s.features.focus : null);
    hist.relax.push(s.features ? s.features.relax : null);
    hist.speed.push(s.player ? s.player.speed_reported : null);
    while (hist.t.length && s.t - hist.t[0] > HIST_S + 1) ["t", "focus", "relax", "speed"].forEach((k) => hist[k].shift());
  }
  (s.events || []).forEach((e) => {
    if (!hist.events.some((x) => x.t === e.t && x.type === e.type)) { hist.events.push(e); if (!firstSnap) commentate(e, s); }
  });
  if (s.state === "countdown" && s.countdown != null) { const n = Math.ceil(s.countdown); if (n !== lastCount && n > 0) { lastCount = n; speak(String(n)); } }
  else lastCount = null;
  hist.events = hist.events.filter((e) => s.t - e.t < HIST_S).filter((e) => e.type !== "blink");
  if (s.features && s.player && s.state === "running") {
    const seg = Math.max(0, (s.player.segment_index || 1) - 1);
    segFocus[seg] = segFocus[seg] === undefined ? s.features.focus : 0.8 * segFocus[seg] + 0.2 * s.features.focus;
  }
  // testata
  $("message").textContent = s.message || "";
  $("museDot").className = "dot " + (s.muse.connected ? (s.muse.stale ? "warn" : "on") : "");
  $("museTxt").textContent = s.muse.simulated ? "Muse simulato" : "Muse";
  $("carDot").className = "dot " + (s.player && s.player.connected ? "on" : "");
  $("carTxt").textContent = s.player && s.player.status === "simulata" ? "Pista simulata" : "Macchinina";
  $("simTabBtn").hidden = !s.muse.simulated;
  // conto alla rovescia
  const cd = $("countdown");
  if (s.state === "countdown" && s.countdown !== null) { cd.hidden = false; cd.textContent = Math.max(1, Math.ceil(s.countdown)); }
  else cd.hidden = true;
  if (prevState === "calibrating" && s.state !== "calibrating") loadProfiles();
  prevState = s.state;
  if (s.last_report && s.last_report !== lastReport) {
    const first = firstSnap;
    lastReport = s.last_report;
    if (!first) {
      // partita finita: il report si apre da solo
      if (s.state === "finished" || s.state === "ready") { showTab("report"); }
      loadSessions(s.last_report);
    }
  }
  if (!$("tab-race").hidden) renderRace();
  if (!$("tab-cal").hidden) renderCal();
  if (!$("tab-sim").hidden) renderSim();
}

function renderRace() {
  const s = snap, f = s.features || {}, c = s.control || {}, p = s.player || {};
  $("speed").textContent = p.speed_reported || 0;
  const chip = $("speedState");
  let st = ["ferma", ""];
  if (s.state === "running") st = c.moving === false ? [`da accendere ${Math.round((c.start_progress || 0) * 100)}%`, "alert"] : ["in gara", ""];
  if (c.cruise) st = ["cruise control", "cruise"];
  if (c.turbo) st = ["turbo", "turbo"];
  if (c.stress_penalty) st = ["slittamento", "alert"];
  if (c.braking) st = ["frenata", "brake"];
  if (c.signal_lost) st = ["segnale perso", "alert"];
  chip.textContent = st[0]; chip.className = "state-chip " + st[1];
  $("focusVal").textContent = fmt(f.focus); $("focusBar").style.width = `${(f.focus || 0) * 100}%`;
  $("relaxVal").textContent = fmt(f.relax); $("relaxBar").style.width = `${(f.relax || 0) * 100}%`;
  const rp = f.relax_parts || {};
  const parts = [["alpha", "alpha"], ["heart", "cuore"], ["hrv", "HRV"]].filter(([k]) => rp[k] !== undefined)
    .map(([k, l]) => `${l} ${fmt(rp[k])}`);
  $("relaxParts").textContent = parts.length ? "Relax da: " + parts.join(", ") : "";
  // corsie
  const lanes = $("lanes").children, aiLane = s.ai ? s.ai.lane_index : -1;
  for (let i = 0; i < lanes.length; i++) lanes[i].className = i === p.lane_index ? "me" : i === aiLane ? "ai" : "";
  $("tiltTxt").textContent = `Testa ${fmt(f.roll_deg, 0)}°, soglia ${fmt(c.tilt_threshold, 0)}°` +
    (c.tilt_armed === false ? ", torna dritto per il prossimo cambio" : "");
  $("energyBar").style.width = `${c.energy || 0}%`;
  $("energyTxt").textContent = c.turbo_ready ? "Turbo pronto: doppio blink" : "Resta calmo per ricaricarla";
  const setCmd = (id, on, alert) => ($(id).className = alert ? "alert" : on ? "active" : "");
  setCmd("cmdTurbo", c.turbo); setCmd("cmdBrake", c.braking, c.braking); setCmd("cmdCruise", c.cruise);
  setCmd("cmdStress", c.stress_penalty, c.stress_penalty); setCmd("cmdSignal", !c.signal_lost, c.signal_lost);
  $("hrVal").textContent = fmt(f.hr, 0); $("hrvVal").textContent = fmt(f.rmssd, 0); $("rollVal").textContent = fmt(f.roll_deg, 0);
  const els = $("electrodes").children, q = f.quality || [];
  for (let i = 0; i < 4; i++) els[i].className = q[i] === undefined ? "" : q[i] > 0.7 ? "good" : q[i] > 0.4 ? "mid" : "bad";
  $("lapNo").textContent = p.laps || 0;
  $("lapNow").textContent = p.lap_elapsed ? fmt(p.lap_elapsed, 1) : "–";
  $("lapLast").textContent = fmt(p.last_lap); $("lapBest").textContent = fmt(p.best_lap);
  const gd = s.ghost ? s.ghost.delta : null;
  const g = $("ghostDelta");
  g.textContent = gd === null || gd === undefined ? "–" : (gd > 0 ? "+" : "") + fmt(gd);
  g.className = "val " + (gd === null || gd === undefined ? "" : gd <= 0 ? "ghost-ahead" : "ghost-behind");
  // eventi
  const evs = (s.events || []).slice().reverse();
  $("events").innerHTML = evs.map((e) =>
    `<li class="${HOT_EVENTS.has(e.type) ? "hot" : ""}"><time>−${fmt(s.t - e.t, 1)} s</time><span>${esc(e.label)}${e.detail ? ": " + esc(e.detail) : ""}</span></li>`).join("");
  $("startGame").disabled = ["running", "countdown", "calibrating"].includes(s.state);
  $("stopGame").disabled = !["running", "countdown"].includes(s.state);
  drawTrace(); drawLiveTrack(); drawScope(); drawBands();
}

const esc = (t) => String(t).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));

/* ================================================================ calibrazione */
function renderCal() {
  const cal = snap.calibration;
  $("calLive").hidden = !cal;
  $("startCal").disabled = snap.state === "calibrating" || snap.state === "running";
  $("cancelCal").disabled = snap.state !== "calibrating";
  if (cal && !cal.done) {
    $("calTitle").textContent = cal.title || "";
    $("calInstr").textContent = cal.instructions || "";
    $("calRemain").textContent = `${Math.ceil(cal.remaining || 0)} s`;
  }
  const phases = (cal && cal.phases) || calPhases;
  $("calSteps").innerHTML = phases.map((p, i) => {
    const cls = cal ? (i < cal.index ? "done" : i === cal.index ? "now" : "") : "";
    return `<li class="${cls}">${esc(p.title)} <span class="hint">${Math.round(p.duration)} s</span></li>`;
  }).join("");
}
let calPhases = [];

async function loadProfiles() {
  try {
    const list = await api("api/profiles");
    $("profileList").innerHTML = list.map((p) => `<option value="${esc(p.name)}">`).join("");
    $("profiles").innerHTML = list.length ? list.map((p) =>
      `<li><span>${esc(p.name)}</span><span class="hint">${p.calibrated ? "calibrato " + esc((p.calibration_date || "").slice(0, 10)) : "da calibrare"}, ${p.sessions} sessioni</span></li>`).join("")
      : `<li class="hint">Nessun giocatore: scrivi un nome e calibra.</li>`;
  } catch (e) { say(e.message); }
}

/* ================================================================ simulatore */
const SIM_SLIDERS = [
  ["focus", "Focus", 0, 1, 0.01], ["relax", "Relax", 0, 1, 0.01], ["heart_rate", "Battito", 45, 130, 1],
  ["stress", "Stress", 0, 1, 0.01], ["head_roll_deg", "Testa °", -35, 35, 1], ["contact", "Contatto", 0, 1, 0.01],
];
function buildSim() {
  $("simSliders").innerHTML = SIM_SLIDERS.map(([k, l, mn, mx, st]) =>
    `<label class="slider">${l}<input type="range" data-sim="${k}" min="${mn}" max="${mx}" step="${st}"><output id="out-${k}"></output></label>`).join("");
  let pending = null;
  document.querySelectorAll("[data-sim]").forEach((el) => el.addEventListener("input", () => {
    $(`out-${el.dataset.sim}`).textContent = el.value;
    clearTimeout(pending);
    pending = setTimeout(() => api("api/sim", { body: { [el.dataset.sim]: Number(el.value) } }).catch((e) => say(e.message)), 60);
  }));
  document.querySelectorAll("[data-sim-blink]").forEach((b) => b.addEventListener("click", () => simBlink(b.dataset.simBlink)));
  document.querySelectorAll("[data-sim-toggle]").forEach((b) => b.addEventListener("click", () => simToggle(b.dataset.simToggle)));
  document.querySelectorAll("[data-sim-roll]").forEach((b) => b.addEventListener("click", () => simSet({ head_roll_deg: Number(b.dataset.simRoll) })));
  $("simAutoCal").addEventListener("click", () => {
    const on = $("simAutoCal").getAttribute("aria-pressed") !== "true";
    $("simAutoCal").setAttribute("aria-pressed", on);
    simSet({ auto_calibration: on });
  });
}
const simSet = (body) => api("api/sim", { body }).catch((e) => say(e.message));
const simBlink = (kind) => simSet({ blink: kind });
function simToggle(key) { if (snap && snap.sim) simSet({ [key]: !snap.sim[key] }); }
function renderSim() {
  const s = snap.sim;
  if (!s) return;
  document.querySelectorAll("[data-sim]").forEach((el) => {
    if (document.activeElement !== el) { el.value = s[el.dataset.sim]; $(`out-${el.dataset.sim}`).textContent = s[el.dataset.sim]; }
  });
  document.querySelectorAll("[data-sim-toggle]").forEach((b) => b.setAttribute("aria-pressed", !!s[b.dataset.simToggle]));
}

/* ================================================================ report */
let report = null;
async function loadSessions(select) {
  try {
    const list = await api("api/sessions");
    const sel = $("sessionSel");
    sel.innerHTML = list.map((s) => {
      const what = s.kind === "calibration" ? "Calibrazione" : (s.mode_title || s.mode || "Partita");
      const when = (s.started || "").replace("T", " ").slice(0, 16);
      return `<option value="${esc(s.id)}">${esc(when)}, ${esc(what)}${s.profile ? ", " + esc(s.profile) : ""}</option>`;
    }).join("");
    if (select) sel.value = select;
    if (list.length && !$("tab-report").hidden) await loadReport(sel.value);
  } catch (e) { say(e.message); }
}

async function loadReport(id) {
  if (!id) return;
  try {
    report = await api(`api/sessions/${encodeURIComponent(id)}/report`);
    renderReport();
  } catch (e) { $("reportBody").innerHTML = `<p class="empty span-12">Report non disponibile: ${esc(e.message)}</p>`; }
}

function scoreBlock(r) {
  const s = r.summary || {}, sc = r.score || {};
  const items = [];
  if (r.kind === "game") {
    items.push([r.meta.mode_title || r.meta.mode, "modalità"]);
    if (sc.laps !== undefined) items.push([`${sc.laps}${sc.target_laps ? "/" + sc.target_laps : ""}`, "giri"]);
    if (sc.best_lap) items.push([fmt(sc.best_lap) + " s", "giro migliore"]);
    if (sc.total_time) items.push([fmt(sc.total_time) + " s", "tempo totale"]);
    if (sc.zen_percent !== undefined) items.push([fmt(sc.zen_percent, 0) + "%", "tempo nella fascia zen"]);
    if (sc.winner) items.push([sc.winner === "tu" ? "Hai vinto" : "Ha vinto l'IA", "duello"]);
    if (sc.segments !== undefined) items.push([sc.segments, "pezzi percorsi"]);
  } else items.push(["Calibrazione", r.meta.profile || ""]);
  items.push([fmt(s.focus_mean), "focus medio"], [fmt(s.relax_mean), "relax medio"]);
  if (s.hr_mean) items.push([fmt(s.hr_mean, 0), "battito medio"]);
  if (s.signal_good_pct !== null && s.signal_good_pct !== undefined) items.push([fmt(s.signal_good_pct, 0) + "%", "contatto buono"]);
  return `<div class="score">${items.map(([v, l]) => `<div><div class="val">${esc(v)}</div><label>${esc(l)}</label></div>`).join("")}</div>`;
}

function renderReport() {
  const r = report;
  const isGame = r.kind === "game";
  const body = $("reportBody");
  body.innerHTML = `
    <div class="panel span-12">${scoreBlock(r)}
      <h3 style="margin-top:14px">Cosa è successo</h3>
      <ul class="insights">${(r.insights || []).map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>
    <div class="panel span-12"><h2>Focus, relax e velocità</h2>
      <canvas id="rTimeline" style="height:240px"></canvas>
      <p class="hint">${isGame ? "Le tacche in basso sono i comandi che hai dato con la mente." : "Le bande colorate in alto sono le fasi della calibrazione."}</p></div>
    <div class="panel span-6"><h2>Gli ingredienti del relax</h2><canvas id="rRelax" style="height:180px"></canvas>
      <div class="legend"><span><i style="background:${C.alpha}"></i>alpha</span><span><i style="background:${C.focus}"></i>cuore</span><span><i style="background:${C.theta}"></i>HRV</span></div></div>
    <div class="panel span-6"><h2>Battito e HRV</h2><canvas id="rHeart" style="height:180px"></canvas>
      <div class="legend"><span><i style="background:${C.focus}"></i>battito bpm</span><span><i style="background:${C.theta}"></i>HRV ms</span></div></div>
    <div class="panel span-12"><h2>Spettrogramma per elettrodo</h2>
      <p class="hint">Potenza da 1 a 45 Hz nel tempo. Le strisce chiare a 8-13 Hz sono il ritmo alpha.</p>
      <div class="spec-grid" id="rSpec"></div></div>
    <div class="panel span-8"><h2>Bande nel tempo</h2>
      <div class="tabs-inline" id="rBandSel"></div><canvas id="rBands" style="height:220px"></canvas>
      <div class="legend">${BANDS.map((b) => `<span><i style="background:${C[b]}"></i>${BAND_LABEL[b]}</span>`).join("")}</div></div>
    <div class="panel span-4"><h2>Mappa degli elettrodi</h2>
      <div class="tabs-inline" id="rHeadSel"></div><canvas id="rHead" style="height:240px"></canvas>
      <p class="hint">Interpolazione da 4 elettrodi: indicativa, non una mappa completa della testa.</p></div>
    ${isGame ? `
    <div class="panel span-6"><h2>Mappa mentale della pista</h2>
      <div class="tabs-inline" id="rTrackSel"></div><canvas id="rTrack" style="height:280px"></canvas>
      <p class="hint" id="rTrackHint"></p></div>
    <div class="panel span-6"><h2>Giri</h2><div id="rLaps"></div>
      <div id="rGhostWrap" hidden><h3 style="margin-top:14px">Contro il tuo ghost</h3><canvas id="rGhost" style="height:150px"></canvas>
      <div class="legend"><span><i style="background:${C.focus}"></i>focus oggi</span><span><i style="background:${C.gridstrong}"></i>focus del ghost</span></div></div></div>` : `
    <div class="panel span-12"><h2>Fasi della calibrazione</h2><div id="rPhases"></div></div>`}
    <div class="panel span-12"><h2>Asimmetria alpha frontale</h2><canvas id="rAsym" style="height:120px"></canvas>
      <p class="hint">ln(alpha AF8) − ln(alpha AF7). Una curiosità molto discussa in letteratura, non una diagnosi.</p></div>`;
  drawTimeline(); drawRelaxParts(); drawHeart(); drawSpectrograms(); setupBandSel(); setupHeadSel(); drawAsym();
  if (isGame) { setupTrackSel(); drawLaps(); drawGhost(); } else drawPhases();
}

function timeAxis(ctx, t, x0, w, y, label) {
  if (!t.length) return;
  const t0 = t[0], t1 = t[t.length - 1];
  ctx.fillStyle = C.ink2; ctx.font = "11px Barlow, sans-serif"; ctx.textAlign = "center";
  for (let i = 0; i <= 6; i++) {
    const tv = t0 + ((t1 - t0) * i) / 6;
    ctx.fillText(label ? label(tv) : `${Math.round(tv)} s`, x0 + (w * i) / 6, y);
  }
}

function lineChart(canvas, t, series, opts = {}) {
  const { ctx, w, h } = fit(canvas);
  const padL = 34, padR = opts.right ? 40 : 10, padT = 8, padB = 22;
  const pw = w - padL - padR, ph = h - padT - padB;
  gridLines(ctx, padL, padT, pw, ph, 12, 4);
  if (!t || t.length < 2) return { ctx, w, h };
  const t0 = t[0], t1 = t[t.length - 1] || 1;
  const X = (v) => padL + ((v - t0) / (t1 - t0 || 1)) * pw;
  const xs = t.map(X);
  if (opts.phases) {
    const pc = { relax: C.relax, eyes_closed: C.delta, focus: C.focus, blink: C.beta, jaw: C.warn, tilt: C.theta };
    for (let i = 0; i < t.length - 1; i++) {
      const p = opts.phases[i]; if (!pc[p]) continue;
      ctx.fillStyle = pc[p]; ctx.globalAlpha = 0.25; ctx.fillRect(xs[i], padT, xs[i + 1] - xs[i] + 1, 8); ctx.globalAlpha = 1;
    }
  }
  series.forEach((s) => {
    const mn = s.min ?? 0, mx = s.max ?? 1;
    polyline(ctx, xs, s.data.map((v) => (v === null || v === undefined ? null : padT + ph - ((v - mn) / (mx - mn || 1)) * ph)), s.color, s.width || 1.6);
  });
  ctx.fillStyle = C.ink2; ctx.font = "11px Barlow, sans-serif"; ctx.textAlign = "right";
  const l = series[0];
  ctx.fillText(fmt(l.max ?? 1, l.dec ?? 1), padL - 4, padT + 8); ctx.fillText(fmt(l.min ?? 0, l.dec ?? 1), padL - 4, padT + ph);
  if (opts.right) {
    const rs = series.find((s) => s.axis === "right");
    if (rs) { ctx.textAlign = "left"; ctx.fillText(fmt(rs.max, 0), padL + pw + 4, padT + 8); ctx.fillText(fmt(rs.min, 0), padL + pw + 4, padT + ph); }
  }
  if (opts.events) {
    ctx.textAlign = "center";
    opts.events.forEach((e) => {
      if (!HOT_EVENTS.has(e.type) && !["lane_left", "lane_right", "cruise_on", "double_blink"].includes(e.type)) return;
      const ex = X(e.t);
      if (ex < padL || ex > padL + pw) return;
      ctx.strokeStyle = HOT_EVENTS.has(e.type) ? C.focus : C.ink2;
      ctx.beginPath(); ctx.moveTo(ex + 0.5, padT + ph - 10); ctx.lineTo(ex + 0.5, padT + ph); ctx.stroke();
    });
  }
  timeAxis(ctx, t, padL, pw, h - 4, opts.xLabel);
  return { ctx, w, h };
}

const range = (arr, pad = 0) => {
  const v = arr.filter((x) => x !== null && x !== undefined);
  if (!v.length) return [0, 1];
  const mn = Math.min(...v), mx = Math.max(...v);
  return [mn - pad, mx + pad];
};

function drawTimeline() {
  const tl = report.timeline;
  const vmax = Math.max(1, ...tl.speed.filter((v) => v !== null));
  lineChart($("rTimeline"), tl.t, [
    { data: tl.focus, color: C.focus, width: 1.8 },
    { data: tl.relax, color: C.relax, width: 1.8 },
    ...(report.kind === "game" ? [{ data: tl.speed, color: C.ink, width: 2.6, min: 0, max: vmax, axis: "right" }] : []),
  ], { events: report.events, phases: report.kind === "calibration" ? tl.phase : null, right: report.kind === "game" });
}
function drawRelaxParts() {
  const tl = report.timeline;
  lineChart($("rRelax"), tl.t, [
    { data: tl.relax_alpha, color: C.alpha }, { data: tl.relax_heart, color: C.focus }, { data: tl.relax_hrv, color: C.theta },
  ]);
}
function drawHeart() {
  const tl = report.timeline;
  const [hmn, hmx] = range(tl.hr, 3), [rmn, rmx] = range(tl.rmssd, 3);
  lineChart($("rHeart"), tl.t, [
    { data: tl.hr, color: C.focus, min: hmn, max: hmx, dec: 0 },
    { data: tl.rmssd, color: C.theta, min: rmn, max: rmx, axis: "right" },
  ], { right: true });
}
function drawAsym() {
  const tl = report.timeline;
  const [a, b] = range(tl.alpha_asymmetry, 0.05);
  const m = Math.max(Math.abs(a), Math.abs(b), 0.1);
  lineChart($("rAsym"), tl.t, [{ data: tl.alpha_asymmetry, color: C.delta, min: -m, max: m, dec: 2 }]);
}

function drawSpectrograms() {
  const sp = report.spectrogram, wrap = $("rSpec");
  if (!sp) { wrap.innerHTML = `<p class="hint">Sessione troppo breve per lo spettrogramma.</p>`; return; }
  wrap.innerHTML = sp.channels.map((ch, i) => `<figure><canvas id="spec${i}"></canvas><figcaption>${ch}</figcaption></figure>`).join("");
  const [lo, hi] = sp.range;
  sp.channels.forEach((ch, ci) => {
    const { ctx, w, h } = fit($(`spec${ci}`));
    const padL = 26, padB = 16, pw = w - padL, ph = h - padB;
    const nf = sp.freqs.length, nt = sp.times.length;
    const img = ctx.createImageData(Math.max(1, nt), nf);
    for (let fi = 0; fi < nf; fi++) for (let ti = 0; ti < nt; ti++) {
      const v = (sp.db[ci][fi][ti] - lo) / (hi - lo || 1);
      const [r, g, b] = ramp(HEAT, v);
      const k = ((nf - 1 - fi) * nt + ti) * 4;
      img.data[k] = r; img.data[k + 1] = g; img.data[k + 2] = b; img.data[k + 3] = 255;
    }
    const off = document.createElement("canvas"); off.width = nt; off.height = nf;
    off.getContext("2d").putImageData(img, 0, 0);
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(off, padL, 0, pw, ph);
    ctx.fillStyle = C.ink2; ctx.font = "10px Barlow, sans-serif"; ctx.textAlign = "right";
    [1, 10, 20, 30, 44].forEach((f) => ctx.fillText(`${f}`, padL - 3, ph - ((f - 1) / (nf - 1)) * ph + 3));
    ctx.textAlign = "center";
    ctx.fillText(`${Math.round(sp.times[0])} s`, padL + 12, h - 3);
    ctx.fillText(`${Math.round(sp.times[nt - 1])} s`, w - 14, h - 3);
    ctx.fillText("Hz", 8, 10);
  });
}

function setupBandSel() {
  const opts = ["media", ...CHANNELS];
  const el = $("rBandSel");
  el.innerHTML = opts.map((o, i) => `<button aria-pressed="${i === 0}" data-v="${o}">${o === "media" ? "Media" : o}</button>`).join("");
  el.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
    el.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b)); drawBandStack(b.dataset.v);
  }));
  drawBandStack("media");
}
function drawBandStack(which) {
  const tl = report.timeline;
  const { ctx, w, h } = fit($("rBands"));
  const padL = 30, padB = 22, pw = w - padL - 6, ph = h - padB - 6;
  const n = tl.t.length;
  if (n < 2) return;
  const get = (b) => (which === "media" ? tl.bands_avg[b] : tl.bands_ch[b][which]);
  const acc = new Array(n).fill(0);
  const X = (i) => padL + (i / (n - 1)) * pw, Y = (v) => 6 + ph - v * ph;
  BANDS.forEach((b) => {
    const d = get(b);
    ctx.fillStyle = C[b];
    ctx.beginPath();
    for (let i = 0; i < n; i++) ctx.lineTo(X(i), Y(acc[i] + (d[i] || 0)));
    for (let i = n - 1; i >= 0; i--) ctx.lineTo(X(i), Y(acc[i]));
    ctx.closePath(); ctx.fill();
    for (let i = 0; i < n; i++) acc[i] += d[i] || 0;
  });
  ctx.fillStyle = C.ink2; ctx.font = "11px Barlow, sans-serif"; ctx.textAlign = "right";
  ctx.fillText("100%", padL - 3, 14); ctx.fillText("0", padL - 3, 6 + ph);
  timeAxis(ctx, tl.t, padL, pw, h - 4);
}

function setupHeadSel() {
  const el = $("rHeadSel");
  el.innerHTML = BANDS.map((b, i) => `<button aria-pressed="${b === "alpha"}" data-v="${b}">${BAND_LABEL[b]}</button>`).join("");
  el.querySelectorAll("button").forEach((btn) => btn.addEventListener("click", () => {
    el.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === btn)); drawHead(btn.dataset.v);
  }));
  drawHead("alpha");
}
function drawHead(band) {
  const e = report.electrodes, vals = e.relative[band];
  const { ctx, w, h } = fit($("rHead"));
  const R = Math.min(w, h) / 2 - 22, cx = w / 2, cy = h / 2 + 6;
  const pos = CHANNELS.map((ch) => e.positions[ch]);
  const valid = vals.filter((v) => v !== null);
  if (!valid.length) return;
  const mn = Math.min(...valid), mx = Math.max(...valid);
  // interpolazione su una griglia piccola, poi ingrandita con lo smoothing del browser
  const N = 96, img = new ImageData(N, N);
  for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
    const px = (i / (N - 1)) * 2 - 1, py = (j / (N - 1)) * 2 - 1;
    let num = 0, den = 0;
    pos.forEach(([ex, ey], k) => {
      if (vals[k] === null) return;
      const d2 = (px - ex) ** 2 + (py - ey) ** 2 + 0.02;
      const wgt = 1 / (d2 * d2); num += wgt * vals[k]; den += wgt;
    });
    const [r, g, b] = ramp(HEAT, 0.1 + ((num / den - mn) / (mx - mn || 1)) * 0.85);
    const o = (j * N + i) * 4;
    img.data[o] = r; img.data[o + 1] = g; img.data[o + 2] = b; img.data[o + 3] = 255;
  }
  const off = document.createElement("canvas"); off.width = off.height = N;
  off.getContext("2d").putImageData(img, 0, 0);
  ctx.save();
  ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.clip();
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(off, cx - R, cy - R, 2 * R, 2 * R);
  ctx.restore();
  ctx.strokeStyle = C.ink; ctx.lineWidth = 2;
  ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(cx - 12, cy - R + 2); ctx.lineTo(cx, cy - R - 14); ctx.lineTo(cx + 12, cy - R + 2); ctx.stroke(); // naso
  ctx.font = "600 12px Barlow, sans-serif"; ctx.textAlign = "center";
  pos.forEach(([ex, ey], i) => {
    const x = cx + ex * R, y = cy + ey * R;
    ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(x, y, 5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.fillStyle = C.ink; ctx.fillText(`${CHANNELS[i]} ${vals[i] === null ? "–" : Math.round(vals[i] * 100) + "%"}`, x, y + (ey < 0 ? -10 : 20));
  });
}

function setupTrackSel() {
  const el = $("rTrackSel");
  const opts = [["focus", "Focus"], ["relax", "Relax"], ["speed", "Velocità"], ["hr", "Battito"]];
  el.innerHTML = opts.map(([k, l], i) => `<button aria-pressed="${i === 0}" data-v="${k}">${l}</button>`).join("");
  el.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
    el.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b)); drawReportTrack(b.dataset.v);
  }));
  drawReportTrack("focus");
}
function drawReportTrack(metric) {
  const tr = report.track;
  if (!tr || !tr.segments.length) { $("rTrackHint").textContent = "Nessun giro completo registrato."; return; }
  const vals = tr.segments.map((s) => s[metric]);
  const [mn, mx] = range(vals);
  const layout = tr.layout.length ? tr.layout : tr.segments.map((s) => s.piece);
  drawTrackShape($("rTrack"), layout, (i) => {
    const v = vals[i];
    if (v === null || v === undefined) return C.grid;
    const n = metric === "focus" || metric === "relax" ? v : (v - mn) / (mx - mn || 1);
    return `rgb(${ramp(metric === "relax" ? ["#e8eeea", "#1b6fa8"].map(hex) : FOCUS_RAMP, n).join(",")})`;
  }, [], (i) => (vals[i] === null || vals[i] === undefined ? "" : metric === "speed" || metric === "hr" ? fmt(vals[i], 0) : fmt(vals[i])));
  const best = tr.segments.reduce((a, s) => (s[metric] !== null && (a === null || s[metric] > a[metric]) ? s : a), null);
  const label = { focus: "focus più alto", relax: "più rilassato", speed: "più veloce", hr: "battito più alto" }[metric];
  $("rTrackHint").textContent = best ? `Punto ${label}: pezzo ${best.segment + 1} (${best.kind === "curve" ? "curva" : best.kind === "start" ? "partenza" : "rettilineo"}).` : "";
}

function drawLaps() {
  const laps = report.laps || [];
  $("rLaps").innerHTML = laps.length ? `<table><thead><tr><th>Giro</th><th>Tempo</th><th>Focus</th><th>Relax</th><th>Velocità</th><th>Turbo</th></tr></thead>
    <tbody>${laps.map((l) => `<tr class="${l.best ? "best" : ""}"><td>${l.number}${l.best ? " (migliore)" : ""}</td><td>${fmt(l.time)} s</td><td>${fmt(l.focus)}</td><td>${fmt(l.relax)}</td><td>${fmt(l.speed, 0)}</td><td>${l.turbos}</td></tr>`).join("")}</tbody></table>`
    : `<p class="hint">Nessun giro completo.</p>`;
}
function drawGhost() {
  const g = report.ghost;
  $("rGhostWrap").hidden = !g;
  if (!g) return;
  const { ctx, w, h } = fit($("rGhost"));
  const n = g.ghost_focus.length, bw = (w - 10) / n;
  for (let i = 0; i < n; i++) {
    const gv = g.ghost_focus[i] || 0, mv = g.my_focus[i] || 0;
    ctx.fillStyle = C.gridstrong; ctx.fillRect(5 + i * bw, h - 18 - gv * (h - 24), bw * 0.42, gv * (h - 24));
    ctx.fillStyle = C.focus; ctx.fillRect(5 + i * bw + bw * 0.46, h - 18 - mv * (h - 24), bw * 0.42, mv * (h - 24));
  }
  ctx.fillStyle = C.ink2; ctx.font = "11px Barlow, sans-serif"; ctx.textAlign = "left";
  ctx.fillText(`Ghost: ${fmt(g.lap_time)} s. Una coppia di barre per ogni pezzo di pista.`, 5, h - 4);
}
function drawPhases() {
  const ph = report.phases || {};
  const names = { relax: "Relax", eyes_closed: "Occhi chiusi", focus: "Concentrazione", blink: "Blink", jaw: "Mascella", tilt: "Testa" };
  const rows = Object.entries(names).filter(([k]) => ph[k]);
  $("rPhases").innerHTML = `<table><thead><tr><th>Fase</th><th>Focus</th><th>Relax</th><th>Alpha relativa</th><th>Battito</th></tr></thead>
    <tbody>${rows.map(([k, l]) => `<tr><td>${l}</td><td>${fmt(ph[k].focus)}</td><td>${fmt(ph[k].relax)}</td><td>${fmt(ph[k].alpha, 3)}</td><td>${fmt(ph[k].hr, 0)}</td></tr>`).join("")}</tbody></table>`;
}

/* ================================================================ interfaccia */
// ================================================================ TELECRONACA
let lastCount = null;
function speak(text) {
  if (!$("voiceOn").checked || !("speechSynthesis" in window)) return;
  const u = new SpeechSynthesisUtterance(text); u.lang = "it-IT"; u.rate = 1.05;
  speechSynthesis.speak(u);
}
const spoken = (v) => String(Math.round(v * 10) / 10).replace(".", ",");
function commentate(e, s) {
  const d = e.detail || "";
  if (e.type === "start") speak("Via!");
  else if (e.type === "lap") { const m = d.match(/giro (\d+) in ([\d.]+) s/); if (m && d.startsWith("Tu")) speak(`Giro ${m[1]} in ${spoken(+m[2])} secondi.`); }
  else if (e.type === "ghost") speak("Nuovo giro record!");
  else if (e.type === "turbo") speak("Turbo!");
  else if (e.type === "go") speak("Partita!");
  else if (e.type === "stall") speak("Ti sei spento. Concentrati per ripartire.");
  else if (e.type === "signal_lost") speak("Segnale perso.");
  else if (e.type === "battery_low") speak("Batteria della macchinina scarica.");
  else if (e.type === "finish") speak(`Partita ${d}. Il report è pronto.`);
}

// ================================================================ STORICO PER PERSONA
let personHist = null;
let seenSnap = false;   // il primo stato ricevuto non apre il report
const TREND = { su: "in crescita", "giù": "in calo", stabile: "stabile" };
async function loadHistory() {
  try {
    const people = (await api("api/profiles")).filter((p) => p.sessions > 0 || p.calibrated);
    const sel = $("historySel");
    const want = sel.value || store.get("tko_history", "") || $("gameProfile").value;
    sel.innerHTML = people.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join("");
    if (!people.length) { $("historyBody").innerHTML = `<p class="empty span-12">Nessun giocatore ancora. Gioca una partita col tuo nome: lo storico compare qui.</p>`; return; }
    sel.value = people.some((p) => p.name === want) ? want : people[0].name;
    personHist = await api(`api/history/${encodeURIComponent(sel.value)}`);
    personHist.records = people.find((p) => p.name === sel.value)?.records || {};
    personHist.board = await api("api/leaderboard");
    renderHistory();
  } catch (e) { say(e.message); }
}

function renderHistory() {
  const h = personHist, st = h.stats, ss = h.sessions;
  if (!ss.length) { $("historyBody").innerHTML = `<p class="empty span-12">${esc(h.name)} non ha ancora partite registrate.</p>`; return; }
  const items = [[st.games, "partite"], [h.level || "–", "livello"], [dur(st.time_s), "tempo in pista"], [st.laps, "giri"],
    [fmt(st.focus_mean), "focus medio"], [fmt(st.best_focus_mean), "miglior focus medio"],
    [st.best_focus_streak_s != null ? fmt(st.best_focus_streak_s, 0) + " s" : "–", "focus continuo record"],
    [st.best_lap ? fmt(st.best_lap) + " s" : "–", "giro migliore"],
    [st.best_time_trial ? fmt(st.best_time_trial) + " s" : "–", "miglior cronometro"],
    [st.best_zen ? fmt(st.best_zen, 0) + "%" : "–", "miglior zen"],
    [st.duels ? `${st.duel_wins}/${st.duels}` : "–", "duelli vinti"],
    [fmt(st.control), "controllo medio"], [st.signal_good_pct != null ? fmt(st.signal_good_pct, 0) + "%" : "–", "contatto buono"]];
  const tr = Object.entries(h.trends).filter(([, v]) => v).map(([k, v]) => `${{ focus_mean: "focus", relax_mean: "relax", best_lap: "giro migliore", focus_speed_corr: "controllo" }[k]}: ${TREND[v]}`);
  const modes = Object.entries(st.by_mode).map(([k, v]) => `${esc(k)} ${v}`).join(" · ");
  const shown = items.filter(([v]) => v !== "–" && v !== null && v !== undefined);
  $("historyBody").innerHTML = `
    <div class="panel span-12"><div class="score">${shown.map(([v, l]) => `<div><div class="val">${esc(v)}</div><label>${esc(l)}</label></div>`).join("")}</div>
      <p class="hint" style="margin-top:12px">${modes}${st.first ? ` · dal ${esc(st.first.slice(0, 10))}` : ""}</p>
      ${tr.length ? `<p class="hint">Ultime 5 partite rispetto alle precedenti: ${esc(tr.join(", "))}.</p>` : ""}</div>
    <div class="panel span-6"><h2>Focus e relax, partita per partita</h2><canvas id="hTrend" style="height:200px"></canvas>
      <div class="legend"><span><i style="background:${C.focus}"></i>focus medio</span><span><i style="background:${C.relax}"></i>relax medio</span><span><i style="background:${C.ink2}"></i>controllo</span></div></div>
    <div class="panel span-6"><h2>Giro migliore, partita per partita</h2><canvas id="hLaps" style="height:200px"></canvas>
      <p class="hint">Più in basso è meglio.</p></div>
    ${h.board && h.board.length ? `<div class="panel span-12"><h2>Classifiche di tutti i giocatori</h2><div class="board">${h.board.map((c) => `<div><h3>${esc(c.label)}</h3><ol>${c.rows.map((r, i) => `<li><span>${["🥇", "🥈", "🥉"][i] || i + 1 + "."} ${esc(r.name)}</span><b>${c.unit === "s" && c.label.includes("pista") ? dur(r.value) : fmt(r.value, c.unit === "s" || c.label === "Controllo medio" || c.label.includes("concentrazione") ? 2 : 0)}${c.unit === "s" && !c.label.includes("pista") ? " s" : ""}</b></li>`).join("")}</ol></div>`).join("")}</div></div>` : ""}
    <div class="panel span-12"><h2>Partite</h2>
      <table><thead><tr><th>Quando</th><th>Modalità</th><th>Durata</th><th>Giri</th><th>Giro migliore</th><th>Focus</th><th>Relax</th><th>Battito</th><th>Controllo</th><th>Contatto</th><th></th></tr></thead>
      <tbody>${[...ss].reverse().map((x) => `<tr>
        <td>${esc((x.started || "").replace("T", " ").slice(0, 16))}</td><td>${esc(x.mode_title || x.mode || "")}${x.simulated ? " (sim)" : ""}</td>
        <td>${dur(x.duration_s)}</td><td>${x.laps ?? "–"}</td><td>${x.best_lap ? fmt(x.best_lap) + " s" : "–"}</td>
        <td>${fmt(x.focus_mean)}</td><td>${fmt(x.relax_mean)}</td><td>${x.hr_mean ? fmt(x.hr_mean, 0) : "–"}</td>
        <td>${x.focus_speed_corr != null ? fmt(x.focus_speed_corr) : "–"}</td><td>${x.signal_good_pct != null ? fmt(x.signal_good_pct, 0) + "%" : "–"}</td>
        <td><button class="secondary small" data-open="${esc(x.id)}">Report</button> <button class="secondary small" data-del="${esc(x.id)}">Elimina</button></td></tr>`).join("")}</tbody></table></div>`;
  const n = ss.map((_, i) => i + 1);
  lineChart($("hTrend"), n, [
    { data: ss.map((x) => x.focus_mean), color: C.focus, min: 0, max: 1, dec: 1 },
    { data: ss.map((x) => x.relax_mean), color: C.relax, min: 0, max: 1 },
    { data: ss.map((x) => x.focus_speed_corr), color: C.ink2, min: 0, max: 1, width: 1 },
  ], { xLabel: (v) => (Math.abs(v - Math.round(v)) < 0.02 ? "#" + Math.round(v) : "") });
  const laps = ss.map((x) => x.best_lap ?? null), [lo, hi] = range(laps, 0.3);
  lineChart($("hLaps"), n, [{ data: laps, color: C.ok, min: Math.max(0, lo), max: hi, dec: 1 }], { xLabel: (v) => (Math.abs(v - Math.round(v)) < 0.02 ? "#" + Math.round(v) : "") });
  $("historyBody").querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", async () => {
    showTab("report"); await loadSessions(b.dataset.open); await loadReport(b.dataset.open);
  }));
  $("historyBody").querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Eliminare questa partita e i suoi dati registrati?")) return;
    try { await api(`api/sessions/${encodeURIComponent(b.dataset.del)}`, { method: "DELETE" }); loadHistory(); } catch (e) { say(e.message); }
  }));
}
const dur = (s) => (s == null ? "–" : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);

function showTab(name) {
  document.querySelectorAll("nav button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
  ["race", "cal", "report", "history", "sim"].forEach((t) => ($(`tab-${t}`).hidden = t !== name));
  if (name === "report") loadSessions($("sessionSel").value || lastReport);
  if (name === "history") loadHistory();
  if (name === "cal") loadProfiles();
  if (snap) onSnapshot();
}

async function init() {
  document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  const name = store.get("tko_profile", "");
  $("gameProfile").value = name; $("calProfile").value = name;
  try {
    const modes = await api("api/modes");
    $("gameMode").innerHTML = modes.map((m) => `<option value="${m.key}">${esc(m.title)}</option>`).join("");
    const desc = () => { const m = modes.find((x) => x.key === $("gameMode").value); $("modeDesc").textContent = m ? m.description : ""; };
    $("gameMode").addEventListener("change", desc); desc();
    $("gameMode").value = store.get("tko_mode", "time_trial"); desc();
    calPhases = await api("api/calibration/phases");
  } catch (e) { say(e.message); }
  $("quickCal").checked = store.get("tko_quick", false) === true;
  $("voiceOn").checked = store.get("tko_voice", true) !== false;
  // impostazioni passate dall'interfaccia grafica: ?nome=&modalita=&giri=&accelera=&difficolta=&voce=&rapida=
  const q = new URLSearchParams(location.search);
  if (q.get("nome")) { $("gameProfile").value = q.get("nome"); $("calProfile").value = q.get("nome"); store.set("tko_profile", q.get("nome")); }
  if (q.get("modalita") && [...$("gameMode").options].some((o) => o.value === q.get("modalita"))) {
    $("gameMode").value = q.get("modalita"); $("gameMode").dispatchEvent(new Event("change"));
  }
  if (q.get("giri")) $("gameLaps").value = q.get("giri");
  if (q.get("accelera")) $("gameDrive").value = q.get("accelera");
  $("gameDifficulty").value = store.get("tko_difficulty", "facile");
  if (q.get("difficolta")) $("gameDifficulty").value = q.get("difficolta");
  $("gameDifficulty").addEventListener("change", () => store.set("tko_difficulty", $("gameDifficulty").value));
  if (q.has("voce")) $("voiceOn").checked = q.get("voce") === "1";
  if (q.has("rapida")) $("quickCal").checked = q.get("rapida") === "1";
  if (q.get("calibra") === "1") showTab("cal");
  $("quickCal").addEventListener("change", () => store.set("tko_quick", $("quickCal").checked));
  $("voiceOn").addEventListener("change", () => store.set("tko_voice", $("voiceOn").checked));
  $("printReport").addEventListener("click", () => window.print());
  $("startGame").addEventListener("click", async () => {
    const profile = $("gameProfile").value.trim();
    store.set("tko_profile", profile); store.set("tko_mode", $("gameMode").value);
    Object.keys(segFocus).forEach((k) => delete segFocus[k]);
    try {
      if ($("quickCal").checked && profile) {
        // calibrazione rapida: solo se il giocatore ha già una calibrazione completa
        const r = await api("api/calibration/start", { body: { profile, quick: true } });
        if (r.quick) {
          speak("Calibrazione rapida: rilassati, poi conta all'indietro.");
          await new Promise((res) => { const iv = setInterval(() => { if (snap && snap.state !== "calibrating") { clearInterval(iv); res(); } }, 300); });
        } else await api("api/calibration/cancel", { body: {} });
      }
      await api("api/game/start", { body: { mode: $("gameMode").value, laps: Number($("gameLaps").value) || null, profile: profile || null, drive_with: $("gameDrive").value, difficulty: $("gameDifficulty").value } });
    } catch (e) { say(e.message); }
  });
  $("stopGame").addEventListener("click", () => api("api/game/stop", { body: {} }).catch((e) => say(e.message)));
  $("estop").addEventListener("click", () => api("api/estop", { body: {} }).catch((e) => say(e.message)));
  $("startCal").addEventListener("click", async () => {
    const profile = $("calProfile").value.trim();
    if (!profile) { say("Scrivi il nome del giocatore da calibrare."); $("calProfile").focus(); return; }
    store.set("tko_profile", profile); $("gameProfile").value = profile;
    try { const r = await api("api/calibration/start", { body: { profile } }); calPhases = r.phases; }
    catch (e) { say(e.message); }
  });
  $("cancelCal").addEventListener("click", () => api("api/calibration/cancel", { body: {} }).catch((e) => say(e.message)));
  $("sessionSel").addEventListener("change", () => loadReport($("sessionSel").value));
  $("historySel").addEventListener("change", () => { store.set("tko_history", $("historySel").value); loadHistory(); });
  $("reloadHistory").addEventListener("click", () => loadHistory());
  $("reloadSessions").addEventListener("click", () => loadSessions($("sessionSel").value));
  $("exportMl").addEventListener("click", () => {
    const id = $("sessionSel").value;
    if (id) location.href = `api/sessions/${encodeURIComponent(id)}/export`;
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.target.matches("input, select, textarea")) return;
    if (ev.key === "Escape") { api("api/estop", { body: {} }); return; }
    if (!snap || !snap.muse.simulated) return;
    if (ev.key === "b") simBlink("double");
    else if (ev.key === "j") simToggle("jaw_clench");
    else if (ev.key === "e") simToggle("eyes_closed");
    else if (ev.key === "ArrowLeft") simSet({ head_roll_deg: -28 });
    else if (ev.key === "ArrowRight") simSet({ head_roll_deg: 28 });
    else if (ev.key === "ArrowUp" || ev.key === "ArrowDown") simSet({ head_roll_deg: 0 });
  });
  buildSim();
  loadProfiles();
  window.addEventListener("resize", () => {
    if (snap) onSnapshot();
    if (report && !$("tab-report").hidden) renderReport();
    if (personHist && !$("tab-history").hidden) renderHistory();
  });
  connectWs();
}

init();
