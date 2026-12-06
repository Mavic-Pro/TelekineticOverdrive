// Telekinetic Ollie: due giocatori, ognuno con la sua fascia e il suo Ollie (veri o simulati).
// Modalità: Libera, Gara (a tempo, fino al traguardo), Zen, Resistenza del focus.
import { keepAwake, voice } from '../app/native.js';
import { t, addDict, translateDOM, lang, setLang } from '../i18n.js';
import COMMON from '../app/lang-common.js';
import EN from './lang-en.js';
import { $, clamp, store, go, onScreen, onHomeBack, playerCard, simPad, stateColor, Agitation } from '../app/ui.js';
import { Recorder, renderReports, renderHistory, Levels, recordToBeat, drawPath } from '../app/report.js';
import { Headband } from '../app/headband.js';
import { Ollie, isOllieAdvert } from '../engine/sphero.js';
import { SimOllie } from '../engine/sim-robots.js';
import { setupHome } from '../app/home.js';
import { MODE_LABEL, MODE_HINT, ZenScore, Fuel, rank, winnerText, modeMeterHTML, updateModeMeter } from '../app/modes.js';

addDict(COMMON); addDict(EN);
translateDOM();
document.documentElement.lang = lang;
$('#lang').textContent = lang === 'it' ? 'English' : 'Italiano';
$('#lang').onclick = () => { setLang(lang === 'it' ? 'en' : 'it'); location.reload(); };
const toLauncher = () => location.replace('index.html');
$('#toLauncher').onclick = toLauncher;
onHomeBack(toLauncher);

const S = store('to_settings', { max: 35, accel: 'focus', steer: 90, invert: false, color: true, safety: true, voice: true, progressive: false, quickCal: false, maxDist: 0,
  names: [t('Giocatore {n}', { n: 1 }), t('Giocatore {n}', { n: 2 })], two: false, gameMode: 'drive', zenDur: 90, addr: [{ band: '', robot: '' }, { band: '', robot: '' }] });
const fmt1 = (v) => Number(v).toLocaleString(lang === 'en' ? 'en-GB' : 'it-IT', { minimumFractionDigits: 1, maximumFractionDigits: 1 });

// ------------------------------------------------------------------ giocatori
const slots = [0, 1].map((i) => {
  const hb = new Headband('to' + i);
  const real = new Ollie(), sim = new SimOllie();
  const slot = {
    i, hb, real, sim, ollie: real, name: S.names[i], enabled: i === 0 || S.two,
    heading: 0, speed: 0, aiming: false, paused: false, boost: 0, busy: 0, ag: new Agitation(), msg: '', msgT: 0, lastSent: null, lastColor: '', colT: 0, badFor: 0, finish: null, rec: null, wasJaw: false, wasUnsafe: false, path: newPath(), alerts: [], batWarned: false, far: false,
    done: false, zen: null, fuel: null, lvl: 0,
    robot: {
      label: 'Ollie',
      status: () => {
        const o = slot.ollie;
        if (!o.connected) return t(o.status);
        return `${o.name}${o.simulated ? '' : ' · ' + t('collegato')}${!o.simulated && o.battery ? ` · ${t('batteria')} ${o.battery.volts.toFixed(2)} V${o.battery.state !== 'ok' ? ' (' + t(o.battery.state) + ')' : ''}` : ''}`;
      },
      connected: () => slot.ollie.connected,
      simulated: () => slot.ollie === sim,
      id: () => (slot.ollie === real && real.connected ? real.id : ''),
      useSim: (on) => {
        if (on) { if (real.connected) real.disconnect(); slot.ollie = sim; sim.connect(); slot.heading = 0; } else { sim.disconnect(); slot.ollie = real; }
        cards[i]?.render();
      },
      disconnect: () => real.disconnect(),
      connect: async (all, device) => {
        if (slot.ollie === sim) { sim.disconnect(); slot.ollie = real; }
        try { await real.connect(all, device); slot.heading = 0; } catch (e) { real.status = t('non collegato: {e}', { e: e.message || e }); }
      },
    },
  };
  hb.loadProfile(slot.name);
  real.onchange = sim.onchange = () => cards[i]?.render();
  return slot;
});
window.__app = slots;
voice.on = S.voice; voice.lang = lang === 'en' ? 'en-GB' : 'it-IT';
function newPath() { return { pts: [[0, 0]], x: 0, y: 0, dist: 0, src: 'stima', lastLoc: 0 }; }
/** velocità massima: con l'allenamento progressivo dipende dal livello del giocatore */
const maxFor = (s) => (S.progressive ? Math.min(S.max, 15 + Levels.get('to', s.name) * 7) : S.max);
const active = () => slots.filter((s) => s.enabled);
/** calibrazione rapida di tutti quelli che hanno una calibrazione salvata; finisce quando hanno finito tutti */
function quickCalibrate() {
  if (!S.quickCal) return Promise.resolve();
  const list = active().filter((s) => s.hb.quickCalibrate());
  if (!list.length) return Promise.resolve();
  voice.say(t('Calibrazione rapida: rilassati, poi conta all\'indietro.'));
  return new Promise((res) => { const iv = setInterval(() => { if (list.every((s) => !s.hb.calibrating)) { clearInterval(iv); res(); } }, 200); });
}
function rename(s, name) {
  s.name = name; s.hb.loadProfile(name);
  S.names = slots.map((x) => x.name);
  cards[s.i]?.render();
}
const cards = slots.map((s) => playerCard(s, (n) => { if (n) rename(s, n); home?.render(); }));
cards.forEach((c) => $('#cards').appendChild(c));

const home = setupHome({
  S, slots, rename,
  robot: { one: 'Ollie', sim: "l'Ollie simulato", many: 'Ollie', thing: "l'Ollie", notFound: "{p}: non ho trovato un Ollie libero. Se dorme (luce spenta) non si fa trovare: mettilo in carica qualche secondo e staccalo, finché si accende la luce, poi cerca di nuovo.", notConnected: 'Ollie non collegato', isAdvert: isOllieAdvert },
  raceHint: 'Gara a tempo: preparate un percorso sul pavimento. Al via partono i cronometri: toccate "arrivato" col vostro nome quando l\'Ollie taglia il traguardo. Vince il tempo più basso.',
  onPlayers: () => cards.forEach((c) => c.render()),
});

// ------------------------------------------------------------------ cruscotti di guida
function dash(s) {
  const el = document.createElement('article');
  el.className = 'dash'; el.style.setProperty('--c', s.i ? 'var(--p2)' : 'var(--p1)');
  el.innerHTML = `
    <header><b>${esc(s.name)}</b><span class="d-state"></span><i class="led"></i></header>
    <div class="gauge"><p class="speed"><span class="d-speed">0</span><small>%</small></p>
      <svg viewBox="-50 -50 100 100" width="96" height="96" aria-hidden="true"><circle r="46" fill="#0f141a" stroke="#253040" stroke-width="2"/><path class="d-arrow" d="M0 -38 L10 6 L0 0 L-10 6 Z" fill="currentColor" style="color:var(--c)"/></svg></div>
    ${modeMeterHTML(t)}
    <div class="bars">
      <p><span>${t('Concentrazione')}</span><i class="bar-i"><i class="d-focus"></i></i></p>
      <p><span>${t('Calma')}</span><i class="bar-i"><i class="d-relax"></i></i></p>
    </div>
    <canvas class="d-path" aria-label="${t('Percorso')}"></canvas>
    <p class="evt d-evt"></p>
    <div class="btns"><button class="btn ghost d-aim">${t('Mira')}</button><button class="btn ghost d-pause">${t('Ferma')}</button></div>`;
  el.querySelector('.d-aim').onclick = () => aim(s);
  el.querySelector('.d-pause').onclick = () => { if (!s.done && game?.phase !== 'countdown') pause(s, !s.paused); };
  if (s.hb.wantSim) el.appendChild(simPad(s.hb));
  s.dashEl = el;
  return el;
}
const esc = (x) => String(x ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
function buildDashes() { const box = $('#dashes'); box.innerHTML = ''; for (const s of active()) box.appendChild(dash(s)); }

// ------------------------------------------------------------------ partite, report e storico
const REPORT = {
  app: 'to', title: 'Telekinetic Ollie', robot: "L'Ollie", timeTrend: 'Tempo di gara', timeOf: (x) => x.result?.time ?? null,
  speedLabel: (v) => (v == null ? '—' : Math.round(v * 100) + '%'),
  events: { boost: 'scatti', spin: 'giravolte', brake: 'frenate', unsafe: 'stop per contatto scarso', aim: 'mire' },
  modes: { focus: 'accelera con la concentrazione', calm: 'accelera con la calma' },
  colors: ['var(--p1)', 'var(--p2)'],
  enduranceText: (r) => `${fmt1(r.distance ?? r.score ?? 0)} m`,
  raceRule: 'tempo più basso al traguardo', enduranceRule: 'più strada con un serbatoio',
  openHistory: (n) => { go('history'); renderHistory($('#history-box'), REPORT, n); },
  recalibrate: () => go('players'),
};

let game = null;         // { mode, phase: 'ready' | 'countdown' | 'go' | 'over', t0, dur }
let session = null;      // { kind }: partita registrata
function startSession(kind) {
  endSession(false);
  session = { kind };
  for (const s of active()) {
    s.rec = new Recorder('to', { name: s.name, kind, mode: S.accel, settings: { max: S.max, steer: S.steer, accel: S.accel, ...(kind === 'zen' ? { zenDur: +S.zenDur } : {}) },
      device: { muse: s.hb.simulated ? 'sim' : s.hb.info.model, ollie: s.ollie.connected ? s.ollie.name : '' } });
    s.ag = new Agitation(); s.path = newPath(); s.alerts = []; s.far = false; s.batWarned = false;
    s.zen = new ZenScore(); s.fuel = new Fuel(); s.done = false;
    if (s.ollie.connected) s.ollie.resetLocator();
  }
}
/** risultato della modalità per un giocatore (le posizioni si aggiungono dopo, confrontando i giocatori) */
function resultFor(kind, s) {
  if (kind === 'race') return s.finish != null ? { time: +s.finish.toFixed(3) } : { unfinished: true };
  if (kind === 'zen') return { zen_pct: +s.zen.pct.toFixed(1), zen_s: +s.zen.total.toFixed(1) };
  if (kind === 'endurance') return { score: +s.path.dist.toFixed(1), distance: +s.path.dist.toFixed(1), fuel_s: +s.fuel.time.toFixed(1), fuel_left: Math.round(s.fuel.v) };
  const k = S.accel === 'calm' ? 'relax' : 'focus', v = s.rec.rows.map((x) => x[k]).filter((x) => x != null);
  return { score: v.length ? +(v.reduce((a, b) => a + b, 0) / v.length).toFixed(3) : null };
}
const scoreOf = (kind, r) => (kind === 'race' ? r.time ?? null : kind === 'zen' ? r.zen_pct : r.score);
function endSession(show = true) {
  if (!session) return [];
  const kind = session.kind; session = null;
  const players = active().filter((s) => s.rec);
  const res = new Map(players.map((s) => [s, resultFor(kind, s)]));
  const pos = rank(players.map((s) => ({ key: s, score: scoreOf(kind, res.get(s)) })), kind !== 'race');
  for (const s of players) {
    const r = res.get(s);
    if (players.length > 1 || (kind === 'race' && r.time != null)) { r.position = pos.get(s) ?? null; r.of = players.length; }
  }
  const reps = [];
  for (const s of players) {
    const rep = s.rec.finish(res.get(s), (r) => {
      if (S.progressive) r.level = Levels.update('to', r);
      const pts = s.path.pts, step = Math.max(1, Math.ceil(pts.length / 400));
      if (s.path.dist > 0.2) r.path = { pts: pts.filter((_, k) => k % step === 0 || k === pts.length - 1).map(([a, b]) => [Math.round(a), Math.round(b)]), distance: +s.path.dist.toFixed(1), source: s.path.src };
      r.alerts = [...s.alerts];
    });
    s.rec = null;
    if (rep) { rep.color = s.i ? 'var(--p2)' : 'var(--p1)'; reps.push(rep); }
  }
  if (show) { renderReports($('#report-box'), reps, REPORT); setTimeout(() => go('report'), 0); }
  return reps;
}
/** fine della partita (tempo Zen finito, serbatoi vuoti, tutti arrivati): dice chi ha vinto e apre il report */
function finishGame() {
  if (!game || game.phase !== 'go') return;
  game.phase = 'over';
  stopAll(false);
  const kind = game.mode, players = active();
  let text = t('Fine!');
  if (players.length > 1) {
    const pos = rank(players.map((s) => ({ key: s, score: scoreOf(kind, resultFor(kind, s)) })), kind !== 'race');
    text = winnerText(players.map((s) => ({ name: s.name, position: pos.get(s) })), t);
  }
  $('#count').textContent = text;
  voice.say(text, { force: true });
  setTimeout(() => { if (session) endSession(true); }, 1800);
}
$('#endGame').onclick = () => { if (game) game.phase = 'over'; stopAll(false); endSession(true); };

function enterPlay() {
  const mode = MODE_LABEL[S.gameMode] ? S.gameMode : 'drive';
  game = { mode, phase: mode === 'drive' ? 'go' : 'ready' };
  for (const s of slots) { s.paused = false; s.done = false; s.finish = null; s.zen = null; s.fuel = null; }
  $('#play-title').textContent = t(MODE_LABEL[mode]) + (S.accel === 'calm' ? ' · ' + t('calma') : '');
  $('#mode-rules').textContent = t(mode === 'race' ? 'Gara a tempo: preparate un percorso sul pavimento. Al via partono i cronometri: toccate "arrivato" col vostro nome quando l\'Ollie taglia il traguardo. Vince il tempo più basso.' : MODE_HINT[mode])
    + (mode !== 'drive' ? ' ' + t('Prima del via potete muovervi liberamente e fare la mira.') : '');
  $('#opt-zen').hidden = mode !== 'zen';
  $('#zenDur').value = String(S.zenDur);
  $('#go').hidden = mode === 'drive';
  $('#go').disabled = false; $('#go').textContent = t('Pronti, partenza, via');
  $('#results').innerHTML = ''; $('#finish').innerHTML = '';
  $('#count').textContent = mode === 'drive' ? '' : '—';
  const rec = mode === 'race' ? recordToBeat(REPORT, '') : null;
  $('#to-beat').textContent = rec ? t('Record da battere: {n}, {v} s', { n: rec.name, v: rec.value.toFixed(2) }) : '';
  buildDashes();
  if (mode === 'drive') { startSession('drive'); quickCalibrate(); }
}
$('#zenDur').onchange = (e) => { S.zenDur = +e.target.value; };
$('#go').onclick = async () => {
  const g = game;
  if (!g || g.phase === 'countdown') return;
  if (session) endSession(false);
  g.phase = 'countdown'; $('#go').hidden = true; $('#opt-zen').hidden = true; $('#opt-laps') && ($('#opt-laps').hidden = true);   // durante la partita niente pulsante del via (si ricomincia da Indietro)
  $('#results').innerHTML = '';
  slots.forEach((s) => { s.finish = null; s.done = false; pause(s, true); });
  if (S.quickCal) { $('#count').textContent = t('Calibrazione...'); await quickCalibrate(); }
  for (let n = 3; n > 0; n--) { if (game !== g) return; $('#count').textContent = n; voice.say(String(n), { force: true }); await new Promise((r) => setTimeout(r, 800)); }
  if (game !== g) return;
  $('#count').textContent = t('Via!'); voice.say(t('Via!'), { force: true });
  startSession(g.mode);
  g.phase = 'go'; g.t0 = performance.now(); g.dur = g.mode === 'zen' ? +S.zenDur : null;
  slots.forEach((s) => pause(s, false));
  if (g.mode === 'race') renderFinish();
};

onScreen((name) => {
  if (name === 'history') renderHistory($('#history-box'), REPORT, active()[0]?.name);
  if (session && name !== 'play' && name !== 'report') { if (game) game.phase = 'over'; endSession(true); }
  if (name === 'play') enterPlay();
  if (name === 'players') cards.forEach((c) => c.render());
  keepAwake(name === 'play');
  if (name !== 'play') { stopAll(false); game = null; }
});

function say(s, text) { s.msg = text; s.msgT = 2.5; }
function pause(s, on) {
  s.paused = on;
  if (on && s.ollie.connected) s.ollie.stop(s.heading);
}
function stopAll(mark = true) { for (const s of slots) { pause(s, true); if (mark) say(s, t('fermo')); } }
$('#stop').onclick = () => stopAll();
$('#resume').onclick = () => { if (game?.phase === 'countdown' || game?.phase === 'over') return; slots.forEach((s) => { if (!s.done) pause(s, false); }); };
function aim(s) {
  s.aiming = !s.aiming;
  if (s.aiming) s.rec?.ev('aim');
  s.dashEl?.querySelector('.d-aim') && (s.dashEl.querySelector('.d-aim').textContent = s.aiming ? t('Fatto') : t('Mira'));
  if (!s.ollie.connected) return;
  if (s.aiming) { s.ollie.stop(s.heading); s.ollie.backLed(255); say(s, t('Inclina la testa finché la luce di coda guarda verso di te')); }
  else { s.ollie.setHeading(); s.ollie.backLed(0); s.heading = 0; say(s, t('Mira fatta: avanti è lontano da te')); }
}

// ------------------------------------------------------------------ guida, 10 volte al secondo
let last = performance.now();
setInterval(() => {
  const now = performance.now(), dt = Math.min(0.3, (now - last) / 1000); last = now;
  const at = document.body.dataset.at;
  for (const s of slots) drive(s, dt, at === 'play');
}, 100);

function drive(s, dt, driving) {
  const { m, ev } = s.hb.read();
  const ar = s.ag.update(m, dt);
  s.msgT = Math.max(0, s.msgT - dt);
  if (!driving || !s.enabled) return;
  const playing = game?.phase === 'go' && !s.done;
  // sicurezza: con 3-4 elettrodi staccati i numeri non valgono niente
  s.badFor = m && m.bad >= 3 && !s.hb.simulated ? s.badFor + dt : 0;
  const unsafe = S.safety && (s.badFor > 1 || (m && m.stale));
  const thr = m?.tilt_thr || 14, roll = (m?.roll || 0) * (S.invert ? -1 : 1);
  const steer = Math.abs(roll) > thr * 0.6 ? Math.sign(roll) * Math.min(1, (Math.abs(roll) - thr * 0.6) / thr) : 0;
  const ready = s.ollie.connected;
  if (ev.includes('nod')) { s.boost = 1.5; say(s, t('Scatto!')); s.rec?.ev('boost'); }
  if (ev.includes('double_blink') && s.busy <= 0 && ready && !s.aiming && !s.paused && !unsafe) { s.busy = 1.3; s.ollie.spin(); say(s, t('Giravolta!')); s.rec?.ev('spin'); }
  if (!!m?.jaw && !s.wasJaw) s.rec?.ev('brake');
  if (unsafe && !s.wasUnsafe) { s.rec?.ev('unsafe'); voice.say(t('{n}: contatto scarso, mi fermo.', { n: s.name })); }
  s.wasJaw = !!m?.jaw; s.wasUnsafe = unsafe;
  s.boost = Math.max(0, s.boost - dt); s.busy = Math.max(0, s.busy - dt);
  let speed = 0;
  const signal = !m ? null : S.accel === 'calm' ? m.relax : m.focus;
  // Resistenza del focus: il serbatoio si svuota (più in fretta col segnale basso) e la velocità cala col carburante
  if (playing && game.mode === 'endurance') {
    s.fuel.drain(signal, dt);
    if (s.fuel.empty) {
      s.done = true; pause(s, true);
      say(s, t('Serbatoio vuoto: {d} m', { d: fmt1(s.path.dist) }));
      voice.say(t('{n}: serbatoio vuoto.', { n: s.name }), { force: true });
      if (active().every((x) => x.done)) finishGame();
    }
  }
  s.heading = (s.heading + steer * S.steer * dt + 360) % 360;
  if (s.aiming) {
    if (ready) s.ollie.roll(0, s.heading, true);
  } else {
    const drv = signal == null ? 0 : clamp((signal - 0.5) / 0.4);          // a riposo (circa 0,5) resta fermo
    const fuel = game?.mode === 'endurance' && s.fuel ? s.fuel.factor : 1;
    speed = m?.jaw || unsafe || s.hb.calibrating || s.far ? 0 : clamp(drv * (maxFor(s) / 100) * (s.boost > 0 ? 1.6 : 1) * fuel);
    if (m?.jaw && drv > 0.1 && s.msgT <= 0) say(s, t('Freno'));
    if (unsafe && s.msgT <= 0) say(s, t('Contatto scarso su più elettrodi: sistema la fascia.'));
    if (ready && !s.paused && s.busy <= 0) {
      const cmd = [Math.round(speed * 255), Math.round(s.heading)], p = s.lastSent;
      if (!p || Math.abs(p[0] - cmd[0]) > 3 || Math.abs(p[1] - cmd[1]) > 2 || performance.now() - p[2] > 1000) {
        s.ollie.roll(cmd[0], cmd[1], cmd[0] > 2);
        s.lastSent = [...cmd, performance.now()];
      }
    }
  }
  s.speed = s.paused ? 0 : speed;
  s.lvl = s.speed / Math.max(0.01, maxFor(s) / 100);     // velocità rispetto alla massima del giocatore (per lo Zen)
  if (playing && game.mode === 'zen' && !s.hb.calibrating) s.zen.add(s.lvl, dt);
  // percorso: dal localizzatore dell'Ollie se risponde, altrimenti stimato da velocità e direzione
  const P = s.path;
  if (performance.now() - P.lastLoc > 1500 && !s.aiming && !s.paused && s.busy <= 0) {
    const v = s.speed * OLLIE_CM_S * dt, h = (s.heading * Math.PI) / 180;
    if (v > 0) { P.x += Math.sin(h) * v; P.y += Math.cos(h) * v; P.dist += v / 100; addPoint(P); }
  }
  // sicurezza: troppo lontano dal punto di partenza
  if (S.maxDist > 0 && Math.hypot(P.x, P.y) / 100 > S.maxDist) {
    if (!s.far) { s.far = true; say(s, t('Troppo lontano: fermo. Premi Riparti dopo averlo riavvicinato.')); voice.say(t('{n}: troppo lontano, mi fermo.', { n: s.name })); s.rec?.ev('far'); s.alerts.push('Fermato perché troppo lontano dal punto di partenza.'); pause(s, true); }
  }
  if (s.rec && !s.hb.calibrating && !s.done) s.rec.add(m, { speed: s.speed, agitation: ar });
  const rgb = stateColor(ar), key = rgb.join(',');
  if (S.color && ready && key !== s.lastColor && performance.now() - s.colT > 400) { s.ollie.color(...rgb); s.lastColor = key; s.colT = performance.now(); }
  // cruscotto
  const el = s.dashEl; if (!el || !el.isConnected) return;
  el.querySelector('.d-speed').textContent = Math.round(s.speed * 100);
  el.querySelector('.d-arrow').setAttribute('transform', `rotate(${s.heading})`);
  el.querySelector('.d-focus').style.width = Math.round((m?.focus ?? 0) * 100) + '%';
  el.querySelector('.d-relax').style.width = Math.round((m?.relax ?? 0) * 100) + '%';
  updateModeMeter(el, game?.mode, { lvl: s.lvl, zen: s.zen, fuel: s.fuel, scoreText: t('Strada: {d} m', { d: fmt1(s.path.dist) }) });
  const cp = s.hb.calibrating && s.hb.progress?.title ? s.hb.progress : null;
  if (performance.now() - (s.pathT || 0) > 300) { s.pathT = performance.now(); const c = el.querySelector('.d-path'); const r = window.devicePixelRatio || 1; c.width = c.clientWidth * r; c.height = c.clientHeight * r; const ctx = c.getContext('2d'); ctx.scale(r, r); drawPath(ctx, s.path.pts, 0, 0, c.clientWidth, c.clientHeight, s.i ? '#fbbf24' : '#2dd4bf'); }
  el.querySelector('.d-evt').textContent = cp ? `${t('Calibrazione rapida')}: ${t(cp.title)} · ${t(cp.instructions)} (${Math.max(0, Math.ceil(cp.duration - cp.elapsed))} s)` : s.msgT > 0 ? s.msg : (!m ? t('fascia non collegata') : !ready ? t('Ollie non collegato') : s.done ? t('partita finita') : s.paused ? t('in pausa') : '');
  el.querySelector('.d-pause').textContent = s.paused ? t('Riparti') : t('Ferma');
  el.querySelector('.d-state').textContent = s.aiming ? t('mira') : m?.hr ? `♥ ${Math.round(m.hr)}` : '';
  el.querySelector('.led').style.background = `rgb(${key})`; el.querySelector('.led').style.setProperty('--glow', `rgb(${key})`);
}

const OLLIE_CM_S = 450;     // velocità dell'Ollie a tutto gas, per la stima del percorso
function addPoint(P) {
  const l = P.pts.at(-1);
  if (Math.hypot(P.x - l[0], P.y - l[1]) >= 4) { P.pts.push([P.x, P.y]); if (P.pts.length > 4000) P.pts = P.pts.filter((_, k) => k % 2 === 0); }
}
// localizzatore (posizione vera, se il firmware risponde) 3 volte al secondo, batteria ogni 30 secondi
setInterval(async () => {
  if (document.body.dataset.at !== 'play') return;
  for (const s of active()) {
    if (!s.ollie.connected || s.locBusy) continue;
    s.locBusy = true;
    const loc = await s.ollie.readLocator().catch(() => null);
    s.locBusy = false;
    if (!loc) continue;
    const P = s.path;
    if (P.src !== 'locator') { P.src = 'locator'; P.pts = [[loc.x, loc.y]]; P.dist = 0; }
    P.dist += Math.hypot(loc.x - P.x, loc.y - P.y) / 100;
    P.x = loc.x; P.y = loc.y; P.lastLoc = performance.now(); addPoint(P);
  }
}, 330);
setInterval(async () => {
  for (const s of slots) {
    if (!s.ollie.connected) continue;
    const b = await s.ollie.readPower().catch(() => null);
    cards[s.i]?.render();
    if (b && (b.state === 'low' || b.state === 'critical') && !s.batWarned) {
      s.batWarned = true;
      say(s, t('Batteria dell\'Ollie scarica: mettilo in carica.')); voice.say(t('{n}: batteria dell\'Ollie scarica.', { n: s.name }));
      s.alerts.push('Batteria dell\'Ollie scarica durante la partita.');
    }
  }
}, 30000);

// ------------------------------------------------------------------ gara a tempo: "arrivato"
function renderFinish() {
  const box = $('#finish'); box.innerHTML = '';
  for (const s of active()) {
    const b = document.createElement('button'); b.className = 'btn ghost'; b.textContent = t('{n}: arrivato', { n: s.name });
    b.onclick = () => {
      if (game?.mode !== 'race' || game.phase !== 'go' || s.finish != null) return;
      s.finish = (performance.now() - game.t0) / 1000; s.done = true; pause(s, true); b.disabled = true;
      const li = document.createElement('li');
      const key = 'to_best_' + s.name, best = +localStorage.getItem(key) || Infinity;
      li.textContent = `${s.name} — ${s.finish.toFixed(2)} s` + (s.finish < best ? ' · ' + t('record!') : '');
      if (s.finish < best) localStorage.setItem(key, s.finish.toFixed(2));
      $('#results').appendChild(li);
      const pos = active().filter((x) => x.finish != null).length;
      voice.say(t('{n} arriva {p}° in {s} secondi.', { n: s.name, p: pos, s: s.finish.toFixed(1).replace('.', lang === 'en' ? '.' : ',') }) + (s.finish < best ? ' ' + t('Record!') : ''), { force: true });
      if (active().every((x) => x.finish != null)) finishGame();
    };
    box.appendChild(b);
  }
}
// orologio della partita: cronometro (Gara, Resistenza) o tempo che resta (Zen)
setInterval(() => {
  if (!game || game.phase !== 'go' || game.mode === 'drive') return;
  const el = (performance.now() - game.t0) / 1000;
  if (game.mode === 'zen') {
    const left = Math.max(0, game.dur - el);
    $('#count').textContent = `${Math.floor(left / 60)}:${String(Math.floor(left % 60)).padStart(2, '0')}`;
    if (left <= 0) finishGame();
  } else if (active().some((s) => !s.done)) $('#count').textContent = el.toFixed(1) + ' s';
}, 100);

// ------------------------------------------------------------------ opzioni avanzate (in fondo alla home)
function bindSettings() {
  const r = (id, key, fmt) => { const el = $('#' + id); el.value = S[key]; const out = $(`#${id}-n`); const upd = () => { S[key] = +el.value; if (out) out.textContent = fmt(el.value); }; el.oninput = upd; upd(); };
  r('max', 'max', (v) => v + '%');
  r('steer', 'steer', (v) => v + '°/s');
  r('maxDist', 'maxDist', (v) => (+v ? v + ' m' : t('nessuno')));
  for (const k of ['invert', 'color', 'safety', 'voice', 'progressive', 'quickCal']) { $('#' + k).checked = S[k]; $('#' + k).onchange = (e) => { S[k] = e.target.checked; voice.on = S.voice; }; }
}
bindSettings();
// per le prove automatiche nel browser (stato della partita)
window.__tk = { get game() { return game; }, get session() { return session; }, S };
go('home');
