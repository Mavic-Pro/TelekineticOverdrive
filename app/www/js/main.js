// Telekinetic Overdrive, app: fino a due giocatori, ognuno con la sua fascia e la sua macchinina Anki.
import { isNative, keepAwake } from './app/native.js';
import { t, addDict, translateDOM, lang, setLang } from './i18n.js';
import COMMON from './app/lang-common.js';
import EN from './lang-en.js';
import { $, store, go, onScreen, playerCard, simPad, Agitation } from './app/ui.js';
import { Recorder, renderReports, renderHistory } from './app/report.js';
import { Headband } from './app/headband.js';
import { AnkiCar } from './engine/anki.js';
import { MindController, DEFAULTS } from './controller.js';

addDict(COMMON); addDict(EN);
translateDOM();
document.documentElement.lang = lang;
$('#lang').textContent = lang === 'it' ? 'EN' : 'IT';
$('#lang').onclick = () => { setLang(lang === 'it' ? 'en' : 'it'); location.reload(); };

const S = store('tod_settings', { minSpeed: 250, maxSpeed: 900, laneInvert: false, energy: true, uturn: true, leds: true,
  names: [t('Giocatore {n}', { n: 1 }), t('Giocatore {n}', { n: 2 })], two: false });
const cfg = () => ({ ...DEFAULTS, minSpeed: S.minSpeed, maxSpeed: Math.max(S.maxSpeed, S.minSpeed + 50), laneInvert: S.laneInvert, energy: S.energy, uturn: S.uturn, leds: S.leds });

// ------------------------------------------------------------------ giocatori
const slots = [0, 1].map((i) => {
  const hb = new Headband('tod' + i);
  const car = new AnkiCar();
  const slot = {
    i, hb, car, name: S.names[i], enabled: i === 0 || S.two, ctrl: new MindController(cfg()), ag: new Agitation(), rec: null, paused: false, lastSpeed: null, msg: '', msgT: 0,
    robot: {
      label: t('Macchinina'),
      status: () => (car.connected ? `${car.name} · ${t('collegata')}${car.battery ? ` · ${(car.battery / 1000).toFixed(2)} V` : ''}` : t(car.status)),
      connected: () => car.connected,
      connect: async (all) => { try { await car.connect(all); } catch (e) { car.status = t('non collegata: {e}', { e: e.message || e }); } },
    },
  };
  hb.loadProfile(slot.name);
  car.onchange = () => cards[i]?.render();
  car.onlap = (lap) => { say(slot, t('Giro: {s} s', { s: lap.toFixed(2) })); if (!race?.done?.includes(slot)) slot.rec?.lap(lap); onLap(slot); };
  return slot;
});
window.__app = slots;
const cards = slots.map((s) => playerCard(s, () => { S.names = slots.map((x) => x.name); S.two = slots[1].enabled; renderReady(); }));
cards.forEach((c) => $('#cards').appendChild(c));
const active = () => slots.filter((s) => s.enabled);
function renderReady() {
  const ok = active().filter((s) => s.hb.active && s.car.connected).length;
  $('#ready').textContent = isNative || navigator.bluetooth ? t('Pronti: {n} di {m}', { n: ok, m: active().length }) : t("Questo browser non ha il Bluetooth: usa l'app o Chrome.");
}
renderReady();

// ------------------------------------------------------------------ cruscotti
function dash(s) {
  const el = document.createElement('article');
  el.className = 'dash'; el.style.setProperty('--c', s.i ? 'var(--p2)' : 'var(--p1)');
  el.innerHTML = `
    <header><b>${s.name}</b><span class="d-state"></span><i class="led"></i></header>
    <p class="speed"><span class="d-speed">0</span><small>mm/s</small></p>
    <div class="lanes">${'<i></i>'.repeat(4)}</div>
    <div class="bars">
      <p><span>${t('Concentrazione')}</span><i class="bar-i"><i class="d-focus"></i></i></p>
      <p><span>${t('Calma')}</span><i class="bar-i"><i class="d-relax"></i></i></p>
      <p><span>${t('Energia')}</span><i class="bar-i"><i class="d-energy"></i></i></p>
    </div>
    <div class="chips d-chips"></div>
    <div class="laps"><div><b class="d-laps">0</b><span>${t('giri')}</span></div><div><b class="d-last">—</b><span>${t('ultimo')}</span></div><div><b class="d-best">—</b><span>${t('migliore')}</span></div></div>
    <p class="evt d-evt"></p>
    <div class="btns"><button class="btn ghost d-pause">${t('Ferma')}</button></div>`;
  el.querySelector('.d-pause').onclick = () => pause(s, !s.paused);
  if (s.hb.wantSim) el.appendChild(simPad(s.hb));
  s.dashEl = el;
  return el;
}
function buildDashes(box) { box.innerHTML = ''; for (const s of active()) box.appendChild(dash(s)); }
// ------------------------------------------------------------------ partite, report e storico
const REPORT = {
  app: 'tod', title: 'Telekinetic Overdrive', robot: 'La macchinina', timeTrend: 'Giro migliore', timeOf: (x) => x.summary.best_lap ?? null,
  speedLabel: (v) => (v == null ? '—' : Math.round(v * 1200) + ' mm/s'),
  events: { turbo: 'turbo', brake: 'frenate', uturn: 'inversioni a U', cruise_on: 'cruise control', stress: 'slittamenti da stress',
    lane_left: 'corsie a sinistra', lane_right: 'corsie a destra', turbo_denied: 'turbo senza energia', signal_lost: 'perdite di segnale' },
  colors: ['var(--p1)', 'var(--p2)'],
  openHistory: (n) => { go('history'); renderHistory($('#history-box'), REPORT, n); },
};
let session = null;      // { kind: 'drive' | 'race', screen }
function startSession(kind, screen) {
  endSession(false);
  session = { kind, screen };
  for (const s of active()) {
    s.rec = new Recorder('tod', { name: s.name, kind, mode: kind === 'race' ? `${race?.laps} giri` : '',
      settings: { minSpeed: S.minSpeed, maxSpeed: S.maxSpeed, energy: S.energy, uturn: S.uturn },
      device: { muse: s.hb.simulated ? 'sim' : s.hb.info.model, car: s.car.connected ? s.car.name : '' } });
    s.ag = new Agitation();
  }
}
/** chiude la partita in corso: report per ogni giocatore e, se show, schermata del report */
function endSession(show = true) {
  if (!session) return [];
  const kind = session.kind; session = null;
  const reps = [];
  for (const s of slots) {
    if (!s.rec) continue;
    let result = {};
    if (kind === 'race' && race) {
      const pos = race.done.indexOf(s), of = race.players || active().length;
      const tot = s.car.laps.slice(0, race.laps).reduce((a, b) => a + b, 0);
      result = pos >= 0 ? { position: pos + 1, of, time: +tot.toFixed(3), laps: race.laps } : { position: null, of, laps: race.laps, unfinished: true };
    }
    const rep = s.rec.finish(result); s.rec = null;
    if (rep) { rep.color = s.i ? 'var(--p2)' : 'var(--p1)'; reps.push(rep); }
  }
  if (show && reps.length) { renderReports($('#report-box'), reps, REPORT); setTimeout(() => go('report'), 0); }
  return reps;
}
$('#endGame').onclick = () => endSession(true);
onScreen((name) => {
  if (name === 'history') renderHistory($('#history-box'), REPORT, active()[0]?.name);
  if (session && name !== session.screen && name !== 'report') endSession(true);
  const driving = name === 'play' || name === 'race';
  if (name === 'play') { buildDashes($('#dashes')); startSession('drive', 'play'); }
  if (name === 'race') buildDashes($('#race-dashes'));
  if (name === 'players') cards.forEach((c) => c.render());
  if (name === 'home') renderReady();
  for (const s of slots) { s.ctrl = new MindController(cfg()); s.lastSpeed = null; }
  keepAwake(driving);
  if (!driving) stopAll(false);
  else if (name === 'play') slots.forEach((s) => { s.paused = false; });
});

function say(s, text) { s.msg = text; s.msgT = 2.5; }
function pause(s, on) { s.paused = on; if (on && s.car.connected) { s.car.speed(0, 3000); s.lastSpeed = 0; } }
function stopAll(mark = true) { for (const s of slots) { pause(s, true); if (mark) say(s, t('fermo')); } }
$('#stop').onclick = () => stopAll(); $('#stop2').onclick = () => stopAll();
$('#resume').onclick = () => slots.forEach((s) => pause(s, false));

const EVENTS = { turbo: 'Turbo!', turbo_denied: 'Turbo non pronto', brake: 'Freno', uturn: 'Inversione a U', cruise_on: 'Cruise control', cruise_timeout: 'Cruise finito: riapri gli occhi',
  stress: 'Battito alto: slittamento', signal_lost: 'Segnale perso: mi fermo', signal_ok: 'Segnale tornato', lane_left: '◀ corsia', lane_right: 'corsia ▶' };

// ------------------------------------------------------------------ guida, 10 volte al secondo
setInterval(() => {
  const now = performance.now() / 1000, at = document.body.dataset.at;
  for (const s of slots) drive(s, now, at === 'play' || at === 'race');
}, 100);

function drive(s, now, driving) {
  const { m, ev } = s.hb.read();
  s.msgT = Math.max(0, s.msgT - 0.1);
  if (!driving || !s.enabled) return;
  const out = s.ctrl.update(m, ev, now);
  for (const e of out.events) { if (EVENTS[e]) say(s, t(EVENTS[e])); s.rec?.ev(e); }
  const car = s.car, stop = s.paused || s.hb.calibrating || (race && !race.go);
  if (s.rec && !(session?.kind === 'race' && (!race?.go || race.done.includes(s)))) s.rec.add(m, { speed: (stop ? 0 : out.speed) / 1200, agitation: s.ag.update(m, 0.1) });
  if (car.connected) {
    if (!stop) {
      if (out.lane) car.changeLane(car.lane + out.lane, DEFAULTS.laneSpeed, DEFAULTS.laneAccel);
      if (out.uturn) car.uturn();
    }
    const speed = stop ? 0 : out.speed;
    if (s.lastSpeed == null || Math.abs(speed - s.lastSpeed) >= 25 || now - (s.speedT || 0) > 1 || (speed === 0 && s.lastSpeed !== 0)) {
      car.speed(speed, DEFAULTS.accel); s.lastSpeed = speed; s.speedT = now;
    }
    if (out.color) car.color(...out.color);
  }
  // cruscotto
  const el = s.dashEl; if (!el || !el.isConnected) return;
  const st = s.ctrl.st;
  el.querySelector('.d-speed').textContent = stop ? 0 : out.speed;
  el.querySelectorAll('.lanes i').forEach((x, k) => x.classList.toggle('on', k === car.lane));
  el.querySelector('.d-focus').style.width = Math.round((m?.focus ?? 0) * 100) + '%';
  el.querySelector('.d-relax').style.width = Math.round((m?.relax ?? 0) * 100) + '%';
  el.querySelector('.d-energy').style.width = Math.round(st.energy) + '%';
  const chips = [];
  if (st.turbo) chips.push(['go', t('TURBO')]); else if (st.turboReady) chips.push(['', t('turbo pronto')]);
  if (st.braking) chips.push(['hot', t('FRENO')]);
  if (st.cruise) chips.push(['cool', t('CRUISE')]);
  if (st.stress) chips.push(['hot', t('SLITTAMENTO')]);
  if (st.lost) chips.push(['hot', t('SEGNALE PERSO')]);
  if (car.delocalized) chips.push(['hot', t('fuori pista')]);
  el.querySelector('.d-chips').innerHTML = chips.map(([c, x]) => `<span class="chip ${c}">${x}</span>`).join('');
  el.querySelector('.d-laps').textContent = car.laps.length;
  el.querySelector('.d-last').textContent = car.laps.length ? car.laps.at(-1).toFixed(2) : '—';
  el.querySelector('.d-best').textContent = car.best ? car.best.toFixed(2) : '—';
  el.querySelector('.d-evt').textContent = s.msgT > 0 ? s.msg : (!m ? t('fascia non collegata') : !car.connected ? t('auto non collegata') : s.paused ? t('in pausa') : '');
  el.querySelector('.d-pause').textContent = s.paused ? t('Riparti') : t('Ferma');
  el.querySelector('.d-state').textContent = m?.hr ? `♥ ${Math.round(m.hr)}` : '';
  const led = s.ctrl.lastColor ? `rgb(${s.ctrl.lastColor[0] * 18},${s.ctrl.lastColor[1] * 18},${s.ctrl.lastColor[2] * 18})` : '#333';
  el.querySelector('.led').style.background = led; el.querySelector('.led').style.setProperty('--glow', led);
}

// ------------------------------------------------------------------ gara a giri
let race = null;
$('#race-go').onclick = async () => {
  const laps = +$('#laps').value;
  if (race && !race.over && race.go) endSession(false);
  race = { go: false, laps, done: [], players: active().length };
  $('#results').innerHTML = '';
  for (const s of slots) { s.car.resetLaps(); s.paused = false; s.ctrl = new MindController(cfg()); }
  for (let n = 3; n > 0; n--) { $('#count').textContent = n; await new Promise((r) => setTimeout(r, 900)); }
  $('#count').textContent = t('Via!');
  race.go = true; race.t0 = performance.now();
  startSession('race', 'race');
};
function onLap(s) {
  if (!race?.go || race.done.includes(s)) return;
  if (s.car.laps.length >= race.laps) {
    race.done.push(s);
    const tot = s.car.laps.slice(0, race.laps).reduce((a, b) => a + b, 0);
    const li = document.createElement('li');
    li.textContent = t('{n} — {t} s (miglior giro {b} s)', { n: s.name, t: tot.toFixed(2), b: s.car.best.toFixed(2) });
    $('#results').appendChild(li);
    pause(s, true);
    if (race.done.length === active().length) { $('#count').textContent = t('Fine!'); race.over = true; setTimeout(() => endSession(true), 1500); }
  }
}
setInterval(() => {
  if (!race?.go || race.done.length === active().length) return;
  const lead = Math.max(...active().map((s) => s.car.laps.length));
  $('#count').textContent = t('Giro {a} di {b}', { a: Math.min(race.laps, lead + 1), b: race.laps });
}, 300);

// ------------------------------------------------------------------ impostazioni
function bindSettings() {
  const r = (id, key) => { const el = $('#' + id); el.value = S[key]; const upd = () => { S[key] = +el.value; $(`#${id}-n`).textContent = el.value + ' mm/s'; }; el.oninput = upd; upd(); };
  r('min', 'minSpeed'); r('max', 'maxSpeed');
  for (const k of ['laneInvert', 'energy', 'uturn', 'leds']) { $('#' + k).checked = S[k]; $('#' + k).onchange = (e) => { S[k] = e.target.checked; }; }
}
bindSettings();
go('home');
