// Telekinetic Overdrive: fino a due giocatori, ognuno con la sua fascia e la sua macchinina Anki (vere o simulate).
// Modalità: Libera, Gara (a giri), Zen, Resistenza del focus e, con un giocatore, Duello contro l'IA.
import { keepAwake, voice, canScan, deviceFromId } from '../app/native.js';
import { t, addDict, translateDOM, lang, setLang } from '../i18n.js';
import COMMON from '../app/lang-common.js';
import EN from './lang-en.js';
import { $, store, go, onScreen, onHomeBack, playerCard, simPad, Agitation } from '../app/ui.js';
import { Recorder, renderReports, renderHistory, Levels, recordToBeat } from '../app/report.js';
import { Headband } from '../app/headband.js';
import { AnkiCar, isAnkiAdvert } from '../engine/anki.js';
import { SimCar } from '../engine/sim-robots.js';
import { MindController, DEFAULTS, DIFFICULTY_HINT } from './controller.js';
import { AIDriver, AI_DEFAULT_DIFFICULTY } from './ai-driver.js';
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

const S = store('tod_settings', { minSpeed: 250, maxSpeed: 900, laneInvert: false, energy: true, uturn: true, leds: true, voice: true, progressive: false, quickCal: false, ghost: true,
  names: [t('Giocatore {n}', { n: 1 }), t('Giocatore {n}', { n: 2 })], two: false, accel: 'focus', difficulty: 'facile', gameMode: 'drive', laps: 5, zenDur: 90, aiCar: 'auto', aiDiff: Math.round(AI_DEFAULT_DIFFICULTY * 100), addr: [{ band: '', robot: '' }, { band: '', robot: '' }] });
/** velocità massima: con l'allenamento progressivo dipende dal livello del giocatore */
const maxFor = (name) => (S.progressive && name ? Math.min(S.maxSpeed, 420 + Levels.get('tod', name) * 70) : S.maxSpeed);
const cfg = (name) => ({ ...DEFAULTS, minSpeed: S.minSpeed, maxSpeed: Math.max(maxFor(name), S.minSpeed + 50), laneInvert: S.laneInvert, energy: S.energy, uturn: S.uturn, leds: S.leds, accelWith: S.accel, difficulty: S.difficulty });

// ------------------------------------------------------------------ giocatori
const slots = [0, 1].map((i) => {
  const hb = new Headband('tod' + i);
  const real = new AnkiCar(), sim = new SimCar();
  const slot = {
    i, hb, real, sim, car: real, name: S.names[i], enabled: i === 0 || S.two, ctrl: new MindController(cfg(S.names[i])), ag: new Agitation(), rec: null, paused: false, lastSpeed: null, msg: '', msgT: 0,
    done: false, zen: null, fuel: null, lvl: 0, alerts: [],
    robot: {
      label: t('Macchinina'),
      status: () => {
        const c = slot.car;
        if (!c.connected) return t(c.status);
        return `${c.name}${c.simulated ? '' : ' · ' + t('collegata')}${!c.simulated && c.battery ? ` · ${(c.battery / 1000).toFixed(2)} V${c.battery < LOW_BATTERY ? ' (' + t('scarica') + ')' : ''}` : ''}`;
      },
      connected: () => slot.car.connected,
      simulated: () => slot.car === sim,
      id: () => (slot.car === real && real.connected ? real.id : ''),
      useSim: (on) => {
        if (on) { if (real.connected) real.disconnect(); slot.car = sim; sim.connect(); } else { sim.disconnect(); slot.car = real; }
        cards[i]?.render();
      },
      disconnect: () => real.disconnect(),
      connect: async (all, device) => {
        if (slot.car === sim) { sim.disconnect(); slot.car = real; }
        try { await real.connect(all, device); } catch (e) { real.status = t('non collegata: {e}', { e: e.message || e }); }
      },
    },
  };
  hb.loadProfile(slot.name);
  for (const car of [real, sim]) {
    car.onchange = () => cards[i]?.render();
    car.onlap = (lap, splits) => { if (car === slot.car) onCarLap(slot, lap, splits); };
    car.onpiece = (k, tl) => { const g = S.ghost && ghostOf(slot.name); if (g && g.splits[k] != null) slot.ghostDelta = tl - g.splits[k]; };
  }
  return slot;
});
window.__app = slots;

// ------------------------------------------------------------------ avversaria IA (Duello contro l'IA, solo con un giocatore)
// Automatica: se la ricerca ha trovato una seconda macchinina la guida l'IA, altrimenti corre la macchinina simulata sulla pista virtuale.
let foundCars = [];   // macchinine trovate dall'ultima ricerca automatica
const ai = { real: new AnkiCar(), sim: new SimCar(), car: null, driver: null, speed: 0, paused: false, status: '' };
ai.sim.name = t('IA simulata');
for (const c of [ai.real, ai.sim]) c.onlap = (lap) => { if (c === ai.car) onAiLap(lap); };
const playerCarId = () => (slots[0].car === slots[0].real && slots[0].real.connected ? slots[0].real.id : '');
const aiChoices = () => foundCars.filter((d) => d.id && d.id !== playerCarId());
const aiCfg = () => ({ minSpeed: S.minSpeed, maxSpeed: cfg(slots[0].name).maxSpeed, accel: DEFAULTS.accel, laneSpeed: DEFAULTS.laneSpeed, laneAccel: DEFAULTS.laneAccel });
function renderAiSelect() {
  const sel = $('#aiCar'); if (!sel) return;
  const opts = [['auto', t('automatica')], ['sim', t('simulata (pista virtuale)')], ...aiChoices().map((d) => [d.id, d.name ? `${d.name} · ${d.id}` : d.id])];
  // un indirizzo scelto prima e non trovato in quest'ultima ricerca resta nell'elenco (non se è la tua macchinina)
  if (S.aiCar && !opts.some((o) => o[0] === S.aiCar) && S.aiCar !== playerCarId()) opts.push([S.aiCar, `${S.aiCar} (${t('non trovata ora')})`]);
  sel.innerHTML = opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
  sel.value = opts.some((o) => o[0] === S.aiCar) && S.aiCar !== playerCarId() ? S.aiCar : 'auto';
}
/** collega (o sceglie) la macchinina dell'IA; alla peggio quella simulata */
async function ensureAi() {
  const want = S.aiCar || 'auto';
  let dev = null;
  if (want === 'auto') dev = aiChoices()[0] || null;
  else if (want !== 'sim' && want !== playerCarId()) dev = aiChoices().find((d) => d.id === want) || (canScan() ? { id: want, name: '' } : null);
  if (dev) {
    if (!(ai.real.connected && ai.real.id === dev.id)) {
      ai.status = t('Avversaria IA: collego {n}...', { n: dev.name || dev.id }); showAiStatus();
      try { await ai.real.connect(false, deviceFromId(dev.id, dev.name)); } catch (e) { ai.real.status = String(e?.message || e); }
    }
    if (ai.real.connected) {
      if (ai.sim.connected) ai.sim.disconnect();
      ai.car = ai.real; ai.status = t('Avversaria IA: {n} (macchinina vera)', { n: ai.real.name }); showAiStatus();
      return ai.car;
    }
    ai.status = t('Avversaria IA: {n} non collegata, uso la macchinina simulata.', { n: dev.name || dev.id });
  } else ai.status = '';
  if (ai.real.connected) { ai.real.speed(0, 3000); ai.real.disconnect(); }
  if (!ai.sim.connected) await ai.sim.connect();
  ai.car = ai.sim;
  ai.status = (ai.status ? ai.status + ' ' : '') + t('Avversaria IA: macchinina simulata sulla pista virtuale.');
  showAiStatus();
  return ai.car;
}
function showAiStatus() { const el = $('#ai-status'); if (el) el.textContent = game?.mode === 'duel' ? ai.status : ''; }
function stopAi() { if (ai.car?.connected && ai.speed !== 0) ai.car.speed(0, 3000); ai.speed = 0; ai.driver?.stopped(); }
/** l'IA guida solo a partita in corso; altrimenti sta ferma */
function driveAi(now) {
  if (!ai.car?.connected) return;
  const on = game?.mode === 'duel' && game.phase === 'go' && !ai.paused && ai.driver && document.body.dataset.at === 'play';
  if (on) ai.speed = ai.driver.update(now, slots[0].car.connected ? slots[0].car.lane : null);
  else if (ai.speed !== 0) stopAi();
}
function onAiLap(lap) {
  if (game?.mode !== 'duel' || game.phase !== 'go') return;
  say(slots[0], t('IA: giro in {s} s', { s: lap.toFixed(2) }));
  if (ai.car.laps.length >= game.laps) endDuel('IA');
  else voice.say(t('L\'IA ha fatto il giro {n}.', { n: ai.car.laps.length }));
}
/** posizione in pista: giri fatti più la parte del giro in corso */
function progress(car) {
  const per = Math.max(2, (car.lastSplits?.length || 7) + 1);
  return car.laps.length + (car.lapStart != null ? Math.min(0.99, car.segments / per) : 0);
}
function endDuel(winner) {
  if (!game || game.phase !== 'go' || game.winner) return;
  game.winner = winner;
  finishGame();
}
voice.on = S.voice; voice.lang = lang === 'en' ? 'en-GB' : 'it-IT';
const spoken = (v) => v.toFixed(1).replace('.', lang === 'en' ? '.' : ',');
const LOW_BATTERY = 3550;   // mV: sotto questa tensione l'auto rallenta e poi si spegne
const active = () => slots.filter((s) => s.enabled);
// ghost: il giro migliore di ogni persona, con i tempi di passaggio su ogni pezzo
const ghostKey = (n) => `tod_ghost_${n.trim().toLowerCase()}`;
function ghostOf(n) { try { return JSON.parse(localStorage.getItem(ghostKey(n)) || 'null'); } catch { return null; } }
function saveGhost(n, g) { try { localStorage.setItem(ghostKey(n), JSON.stringify(g)); } catch { /* */ } }
function onCarLap(slot, lap, splits) {
  say(slot, t('Giro: {s} s', { s: lap.toFixed(2) }));
  if (!slot.done) slot.rec?.lap(lap);
  const g = ghostOf(slot.name);
  if (S.ghost && splits.length >= 2 && (!g || lap < g.lap)) {
    if (g) { say(slot, t('Nuovo giro record: {s} s!', { s: lap.toFixed(2) })); voice.say(t('{n}, giro record: {s} secondi!', { n: slot.name, s: spoken(lap) }), { force: true }); }
    saveGhost(slot.name, { lap: +lap.toFixed(3), splits, date: new Date().toISOString() });
    slot.ghostBeat = true;
  } else voice.say(t('{n}, giro in {s} secondi.', { n: slot.name, s: spoken(lap) }));
  onLap(slot);
}
function quickCalibrate() {
  if (!S.quickCal) return Promise.resolve();
  const list = active().filter((s) => s.hb.quickCalibrate());
  if (!list.length) return Promise.resolve();
  voice.say(t('Calibrazione rapida: rilassati, poi conta all\'indietro.'));
  return new Promise((res) => { const iv = setInterval(() => { if (list.every((s) => !s.hb.calibrating)) { clearInterval(iv); res(); } }, 200); });
}
setInterval(() => {   // batteria scarica: avviso una volta per partita
  for (const s of slots) {
    if (s.car.connected && s.car.battery && s.car.battery < LOW_BATTERY && !s.batWarned) {
      s.batWarned = true; say(s, t('Batteria dell\'auto scarica: mettila in carica.')); voice.say(t('{n}: batteria dell\'auto scarica.', { n: s.name }));
      s.alerts?.push('Batteria dell\'auto scarica durante la partita.');
    }
  }
}, 5000);
function rename(s, name) {
  s.name = name; s.hb.loadProfile(name);
  S.names = slots.map((x) => x.name);
  cards[s.i]?.render();
}
const cards = slots.map((s) => playerCard(s, (n) => { if (n) rename(s, n); home?.render(); }));
cards.forEach((c) => $('#cards').appendChild(c));

const RACE_HINT = 'Gara a giri: vince chi completa per primo i giri scelti. I giri si contano da soli quando la macchinina ripassa sul pezzo del via.';
const home = setupHome({
  S, slots, rename,
  robot: { one: 'macchinina', sim: 'la macchinina simulata', many: 'macchinine', thing: 'la macchinina', notFound: '{p}: non ho trovato una macchinina libera.', notConnected: 'macchinina non collegata', isAdvert: isAnkiAdvert },
  raceHint: RACE_HINT,
  onPlayers: () => cards.forEach((c) => c.render()),
  onScan: (cars) => { foundCars = cars; renderAiSelect(); },
});

// ------------------------------------------------------------------ cruscotti
const esc = (x) => String(x ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
function dash(s) {
  const el = document.createElement('article');
  el.className = 'dash'; el.style.setProperty('--c', s.i ? 'var(--p2)' : 'var(--p1)');
  el.innerHTML = `
    <header><b>${esc(s.name)}</b><span class="d-state"></span><i class="led"></i></header>
    <p class="speed"><span class="d-speed">0</span><small>mm/s</small></p>
    ${modeMeterHTML(t)}
    ${s.i === 0 ? `<div class="duel-box" hidden><p class="d-pos"></p><p class="d-ai"></p><div class="lanes ai-lanes">${'<i></i>'.repeat(4)}</div></div>` : ''}
    <div class="lanes">${'<i></i>'.repeat(4)}</div>
    <div class="bars">
      <p><span>${t('Concentrazione')}</span><i class="bar-i"><i class="d-focus"></i></i></p>
      <p><span>${t('Calma')}</span><i class="bar-i"><i class="d-relax"></i></i></p>
      <p><span>${t('Energia')}</span><i class="bar-i"><i class="d-energy"></i></i></p>
    </div>
    <div class="chips d-chips"></div>
    <div class="laps"><div><b class="d-laps">0</b><span>${t('giri')}</span></div><div><b class="d-last">—</b><span>${t('ultimo')}</span></div><div><b class="d-best">—</b><span>${t('migliore')}</span></div><div><b class="d-ghost">—</b><span>${t('sul ghost')}</span></div></div>
    <p class="evt d-evt"></p>
    <div class="btns"><button class="btn ghost d-pause">${t('Ferma')}</button></div>`;
  el.querySelector('.d-pause').onclick = () => { if (!s.done && game?.phase !== 'countdown') pause(s, !s.paused); };
  if (s.hb.wantSim) el.appendChild(simPad(s.hb));
  s.dashEl = el;
  return el;
}
function buildDashes() { const box = $('#dashes'); box.innerHTML = ''; for (const s of active()) box.appendChild(dash(s)); }

// ------------------------------------------------------------------ partite, report e storico
const endText = (r) => t((r.laps ?? 0) === 1 ? '1 giro ({p} pezzi)' : '{l} giri ({p} pezzi)', { l: r.laps ?? 0, p: r.pieces ?? r.score ?? 0 });
const REPORT = {
  app: 'tod', title: 'Telekinetic Overdrive', robot: 'La macchinina', timeTrend: 'Giro migliore', timeOf: (x) => x.summary.best_lap ?? null,
  speedLabel: (v) => (v == null ? '—' : Math.round(v * 1200) + ' mm/s'),
  events: { turbo: 'turbo', brake: 'frenate', uturn: 'inversioni a U', cruise_on: 'cruise control', stress: 'slittamenti da stress',
    lane_left: 'corsie a sinistra', lane_right: 'corsie a destra', turbo_denied: 'turbo senza energia', signal_lost: 'perdite di segnale' },
  modes: { focus: 'accelera con la concentrazione', calm: 'accelera con la calma' },
  colors: ['var(--p1)', 'var(--p2)'],
  enduranceText: endText,
  raceRule: 'primo a completare i giri', enduranceRule: 'più pezzi di pista con un serbatoio',
  openHistory: (n) => { go('history'); renderHistory($('#history-box'), REPORT, n); },
  recalibrate: () => go('players'),
};
let game = null;         // { mode, phase: 'ready' | 'countdown' | 'go' | 'over', t0, dur, laps, done: [] }
let session = null;      // { kind }
function startSession(kind) {
  endSession(false);
  session = { kind };
  for (const s of active()) {
    s.rec = new Recorder('tod', { name: s.name, kind, mode: S.accel,
      settings: { minSpeed: S.minSpeed, maxSpeed: S.maxSpeed, energy: S.energy, uturn: S.uturn, accel: S.accel, ...(kind === 'race' || kind === 'duel' ? { laps: game?.laps } : {}), ...(kind === 'duel' ? { aiDifficulty: S.aiDiff / 100, aiCar: ai.car?.simulated ? 'sim' : ai.car?.name || '' } : {}), ...(kind === 'zen' ? { zenDur: +S.zenDur } : {}) },
      device: { muse: s.hb.simulated ? 'sim' : s.hb.info.model, car: s.car.connected ? s.car.name : '' } });
    s.ag = new Agitation(); s.alerts = []; s.batWarned = false; s.ghostDelta = null; s.ghostBeat = false;
    s.ghostBefore = ghostOf(s.name)?.lap ?? null;
    s.zen = new ZenScore(); s.fuel = new Fuel(); s.done = false;
  }
}
function resultFor(kind, s) {
  if (kind === 'race') {
    const k = game?.laps || +S.laps, finished = game?.done?.includes(s);
    return finished ? { time: +s.car.laps.slice(0, k).reduce((a, b) => a + b, 0).toFixed(3), laps: k } : { laps: k, unfinished: true };
  }
  if (kind === 'duel') {
    const a = ai.car, w = game?.winner ?? null, end = game?.tEnd ?? performance.now();
    return { winner: w, laps: s.car.laps.length, ai_laps: a ? a.laps.length : 0, target_laps: game?.laps || +S.laps,
      best_lap: s.car.best != null ? +s.car.best.toFixed(3) : null, ai_best_lap: a?.best != null ? +a.best.toFixed(3) : null,
      elapsed: game?.t0 ? +((end - game.t0) / 1000).toFixed(1) : null,
      position: w === 'tu' ? 1 : w === 'IA' ? 2 : null, of: 2, ai_car: a?.simulated ? 'sim' : a?.name || '', ai_difficulty: S.aiDiff / 100 };
  }
  if (kind === 'zen') return { zen_pct: +s.zen.pct.toFixed(1), zen_s: +s.zen.total.toFixed(1) };
  if (kind === 'endurance') return { score: s.car.pieceCount, pieces: s.car.pieceCount, laps: s.car.laps.length, fuel_s: +s.fuel.time.toFixed(1), fuel_left: Math.round(s.fuel.v) };
  const k = S.accel === 'calm' ? 'relax' : 'focus', v = s.rec.rows.map((x) => x[k]).filter((x) => x != null);
  return { score: v.length ? +(v.reduce((a, b) => a + b, 0) / v.length).toFixed(3) : null };
}
/** punteggio per la classifica: in gara conta l'ordine d'arrivo, negli altri casi il numero più alto */
const scoreOf = (kind, s, r) => (kind === 'race' ? (game?.done?.includes(s) ? game.done.indexOf(s) : null) : kind === 'zen' ? r.zen_pct : r.score);
/** chiude la partita in corso: report per ogni giocatore e, se show, schermata del report */
function endSession(show = true) {
  if (!session) return [];
  const kind = session.kind; session = null;
  const players = active().filter((s) => s.rec);
  const res = new Map(players.map((s) => [s, resultFor(kind, s)]));
  const pos = rank(players.map((s) => ({ key: s, score: scoreOf(kind, s, res.get(s)) })), kind !== 'race');
  for (const s of players) {
    const r = res.get(s);
    if (players.length > 1 || (kind === 'race' && r.time != null)) { r.position = pos.get(s) ?? null; r.of = players.length; }
  }
  const reps = [];
  for (const s of players) {
    const rep = s.rec.finish(res.get(s), (r) => {
      if (S.progressive) r.level = Levels.update('tod', r);
      if (S.ghost && r.laps.length) r.ghost = { before: s.ghostBefore, best: Math.min(...r.laps) };
      r.alerts = [...(s.alerts || [])];
    });
    s.rec = null;
    if (rep) { rep.color = s.i ? 'var(--p2)' : 'var(--p1)'; reps.push(rep); }
  }
  if (show) { renderReports($('#report-box'), reps, REPORT); setTimeout(() => go('report'), 0); }
  return reps;
}
function finishGame() {
  if (!game || game.phase !== 'go') return;
  game.phase = 'over'; game.tEnd = performance.now();
  stopAll(false);
  const kind = game.mode, players = active();
  let text = t('Fine!');
  if (kind === 'duel') {
    text = game.winner === 'tu' ? t('Hai vinto!') : game.winner === 'IA' ? t('Vince l\'IA!') : text;
    const li = document.createElement('li'); li.textContent = text; $('#results').appendChild(li);
  }
  if (players.length > 1) {
    const pos = rank(players.map((s) => ({ key: s, score: scoreOf(kind, s, resultFor(kind, s)) })), kind !== 'race');
    text = winnerText(players.map((s) => ({ name: s.name, position: pos.get(s) })), t);
  }
  $('#count').textContent = text;
  voice.say(text, { force: true });
  setTimeout(() => { if (session) endSession(true); }, 1800);
}
$('#endGame').onclick = () => { if (game) game.phase = 'over'; stopAll(false); endSession(true); };

function enterPlay() {
  let mode = MODE_LABEL[S.gameMode] ? S.gameMode : 'drive';
  if (mode === 'duel' && active().length > 1) mode = 'race';   // il duello è solo per un giocatore
  game = { mode, phase: mode === 'drive' ? 'go' : 'ready', done: [], laps: +S.laps, winner: null };
  ai.paused = false; ai.driver = null;
  for (const s of slots) { s.paused = false; s.done = false; s.zen = null; s.fuel = null; s.ctrl = new MindController(cfg(s.name)); s.lastSpeed = null; }
  $('#play-title').textContent = t(MODE_LABEL[mode]) + (S.accel === 'calm' ? ' · ' + t('calma') : '');
  $('#mode-rules').textContent = t(mode === 'race' ? RACE_HINT : MODE_HINT[mode]) + (mode !== 'drive' ? ' ' + t('Prima del via potete muovervi liberamente.') : '');
  $('#opt-laps').hidden = mode !== 'race' && mode !== 'duel'; $('#laps').value = String(S.laps);
  $('#opt-zen').hidden = mode !== 'zen'; $('#zenDur').value = String(S.zenDur);
  $('#go').hidden = mode === 'drive';
  $('#go').disabled = false; $('#go').textContent = t('Pronti, partenza, via');
  $('#results').innerHTML = '';
  $('#count').textContent = mode === 'drive' ? '' : '—';
  const rec = mode === 'race' ? recordToBeat(REPORT, '') : null;
  $('#to-beat').textContent = rec ? t('Giro record da battere: {n}, {v} s', { n: rec.name, v: rec.value.toFixed(2) }) : '';
  buildDashes();
  showAiStatus();
  if (mode === 'duel') {
    const g = game; $('#go').disabled = true;
    ensureAi().then(() => { if (game === g) { $('#go').disabled = false; showAiStatus(); } });
  }
  if (mode === 'drive') { for (const s of active()) s.car.resetLaps(); startSession('drive'); quickCalibrate(); }
}
$('#laps').onchange = (e) => { S.laps = +e.target.value; if (game && game.phase !== 'go') game.laps = S.laps; };
$('#zenDur').onchange = (e) => { S.zenDur = +e.target.value; };
$('#go').onclick = async () => {
  const g = game;
  if (!g || g.phase === 'countdown') return;
  if (session) endSession(false);
  if (g.mode === 'duel' && !ai.car?.connected) { $('#go').disabled = true; await ensureAi(); $('#go').disabled = false; if (game !== g) return; }
  g.phase = 'countdown'; g.done = []; g.laps = +S.laps; g.winner = null; $('#go').hidden = true; $('#opt-zen').hidden = true; $('#opt-laps') && ($('#opt-laps').hidden = true);   // durante la partita niente pulsante del via (si ricomincia da Indietro)
  $('#results').innerHTML = '';
  for (const s of slots) { s.done = false; s.paused = false; s.ctrl = new MindController(cfg(s.name)); }
  if (S.quickCal) { $('#count').textContent = t('Calibrazione...'); await quickCalibrate(); }
  for (let n = 3; n > 0; n--) { if (game !== g) return; $('#count').textContent = n; voice.say(String(n), { force: true }); await new Promise((r) => setTimeout(r, 900)); }
  if (game !== g) return;
  $('#count').textContent = t('Via!'); voice.say(t('Via!'), { force: true });
  for (const s of slots) s.car.resetLaps();
  if (g.mode === 'duel') { ai.car.resetLaps(); ai.paused = false; ai.speed = 0; ai.driver = new AIDriver(ai.car, aiCfg(), S.aiDiff / 100); }
  startSession(g.mode);
  g.phase = 'go'; g.t0 = performance.now(); g.dur = g.mode === 'zen' ? +S.zenDur : null;
};
onScreen((name) => {
  if (name === 'history') renderHistory($('#history-box'), REPORT, active()[0]?.name);
  if (session && name !== 'play' && name !== 'report') { if (game) game.phase = 'over'; endSession(true); }
  if (name === 'players') cards.forEach((c) => c.render());
  if (name === 'play') enterPlay();
  else { for (const s of slots) { s.ctrl = new MindController(cfg(s.name)); s.lastSpeed = null; } }
  keepAwake(name === 'play');
  if (name !== 'play') { stopAll(false); game = null; }
});

function say(s, text) { s.msg = text; s.msgT = 2.5; }
function pause(s, on) { s.paused = on; if (on && s.car.connected) { s.car.speed(0, 3000); s.lastSpeed = 0; } }
function stopAll(mark = true) { for (const s of slots) { pause(s, true); if (mark) say(s, t('fermo')); } ai.paused = true; stopAi(); }
$('#stop').onclick = () => stopAll();
$('#resume').onclick = () => { if (game?.phase === 'countdown' || game?.phase === 'over') return; slots.forEach((s) => { if (!s.done) pause(s, false); }); ai.paused = false; };

const SPOKEN = { go: '{n}: partita!', stall: '{n}: ti sei spento.', turbo: '{n}: turbo!', signal_lost: '{n}: segnale perso.', uturn: '{n}: inversione!', stress: '{n}: battito alto, slittamento.' };
const EVENTS = { turbo: 'Turbo!', turbo_denied: 'Turbo non pronto', brake: 'Freno', uturn: 'Inversione a U', cruise_on: 'Cruise control', cruise_timeout: 'Cruise finito: riapri gli occhi',
  stress: 'Battito alto: slittamento', signal_lost: 'Segnale perso: mi fermo', signal_ok: 'Segnale tornato', lane_left: '◀ corsia', lane_right: 'corsia ▶',
  go: 'Partita!', stall: 'Ti sei spento: concentrati per ripartire' };

// ------------------------------------------------------------------ guida, 10 volte al secondo
let lastT = performance.now() / 1000;
setInterval(() => {
  const now = performance.now() / 1000, at = document.body.dataset.at, dt = Math.min(0.3, now - lastT); lastT = now;
  for (const s of slots) drive(s, now, dt, at === 'play');
  driveAi(now);
}, 100);

function drive(s, now, dt, driving) {
  const { m, ev } = s.hb.read();
  s.msgT = Math.max(0, s.msgT - 0.1);
  if (!driving || !s.enabled) return;
  const playing = game?.phase === 'go' && !s.done;
  const out = s.ctrl.update(m, ev, now);
  for (const e of out.events) {
    if (EVENTS[e]) say(s, t(EVENTS[e]));
    s.rec?.ev(e);
    if (SPOKEN[e]) voice.say(t(SPOKEN[e], { n: s.name }));
  }
  // Resistenza del focus: serbatoio che si svuota, velocità proporzionale al carburante
  if (playing && game.mode === 'endurance') {
    s.fuel.drain(!m ? null : S.accel === 'calm' ? m.relax : m.focus, dt);
    if (s.fuel.empty) {
      s.done = true; pause(s, true);
      say(s, t('Serbatoio vuoto: {r}', { r: endText({ laps: s.car.laps.length, pieces: s.car.pieceCount }) }));
      voice.say(t('{n}: serbatoio vuoto.', { n: s.name }), { force: true });
      if (active().every((x) => x.done)) finishGame();
    }
  }
  const car = s.car, stop = s.paused || s.done || s.hb.calibrating || game?.phase === 'countdown' || game?.phase === 'over';
  let speed = stop ? 0 : out.speed;
  if (!stop && game?.mode === 'endurance' && s.fuel && speed > 0) speed = Math.max(200, Math.round(speed * s.fuel.factor));
  s.lvl = speed / Math.max(1, cfg(s.name).maxSpeed);       // velocità rispetto alla massima (per lo Zen)
  if (playing && game.mode === 'zen' && !s.hb.calibrating) s.zen.add(s.lvl, dt);
  if (s.rec && !s.hb.calibrating && !s.done) s.rec.add(m, { speed: speed / 1200, agitation: s.ag.update(m, 0.1) });
  if (car.connected) {
    if (!stop) {
      if (out.lane) car.changeLane(car.lane + out.lane, DEFAULTS.laneSpeed, DEFAULTS.laneAccel);
      if (out.uturn) car.uturn();
    }
    if (s.lastSpeed == null || Math.abs(speed - s.lastSpeed) >= 25 || now - (s.speedT || 0) > 1 || (speed === 0 && s.lastSpeed !== 0)) {
      car.speed(speed, DEFAULTS.accel); s.lastSpeed = speed; s.speedT = now;
    }
    if (out.color) car.color(...out.color);
  }
  // cruscotto
  const el = s.dashEl; if (!el || !el.isConnected) return;
  const st = s.ctrl.st;
  el.querySelector('.d-speed').textContent = speed;
  el.querySelectorAll('.lanes i').forEach((x, k) => x.classList.toggle('on', k === car.lane));
  el.querySelector('.d-focus').style.width = Math.round((m?.focus ?? 0) * 100) + '%';
  el.querySelector('.d-relax').style.width = Math.round((m?.relax ?? 0) * 100) + '%';
  el.querySelector('.d-energy').style.width = Math.round(st.energy) + '%';
  const db = el.querySelector('.duel-box');
  if (db) {
    db.hidden = game?.mode !== 'duel' || !ai.car;
    if (!db.hidden) {
      const a = ai.car, ahead = progress(car) >= progress(a);
      el.querySelector('.d-pos').textContent = game.phase === 'go' || game.phase === 'over'
        ? (ahead ? t('Sei 1°: davanti all\'IA') : t('Sei 2°: dietro all\'IA')) : t('Avversaria: {n}', { n: a.simulated ? t('IA simulata') : a.name });
      el.querySelector('.d-pos').className = 'd-pos ' + (game.phase === 'go' || game.phase === 'over' ? (ahead ? 'ahead' : 'behind') : '');
      el.querySelector('.d-ai').textContent = t('IA: {l} giri su {k} · ultimo {u} · migliore {b} · {v} mm/s', {
        l: a.laps.length, k: game.laps, u: a.laps.length ? a.laps.at(-1).toFixed(2) + ' s' : '—', b: a.best ? a.best.toFixed(2) + ' s' : '—', v: ai.speed });
      el.querySelectorAll('.ai-lanes i').forEach((x, k) => x.classList.toggle('on', k === a.lane));
    }
  }
  updateModeMeter(el, game?.mode, { lvl: s.lvl, zen: s.zen, fuel: s.fuel, scoreText: endText({ laps: car.laps.length, pieces: car.pieceCount }) });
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
  const gd = el.querySelector('.d-ghost');
  gd.textContent = s.ghostDelta == null ? (ghostOf(s.name) ? ghostOf(s.name).lap.toFixed(2) : '—') : (s.ghostDelta > 0 ? '+' : '') + s.ghostDelta.toFixed(2);
  gd.style.color = s.ghostDelta == null ? '' : s.ghostDelta <= 0 ? '#4ade80' : '#f87171';
  const cp = s.hb.calibrating && s.hb.progress?.title ? s.hb.progress : null;
  el.querySelector('.d-evt').textContent = cp ? `${t('Calibrazione rapida')}: ${t(cp.title)} · ${t(cp.instructions)} (${Math.max(0, Math.ceil(cp.duration - cp.elapsed))} s)` : s.msgT > 0 ? s.msg : (!m ? t('fascia non collegata') : !car.connected ? t('auto non collegata') : s.done ? t('partita finita') : s.paused ? t('in pausa') : '');
  el.querySelector('.d-pause').textContent = s.paused ? t('Riparti') : t('Ferma');
  el.querySelector('.d-state').textContent = m?.hr ? `♥ ${Math.round(m.hr)}` : '';
  const led = s.ctrl.lastColor ? `rgb(${s.ctrl.lastColor[0] * 18},${s.ctrl.lastColor[1] * 18},${s.ctrl.lastColor[2] * 18})` : '#333';
  el.querySelector('.led').style.background = led; el.querySelector('.led').style.setProperty('--glow', led);
}

// ------------------------------------------------------------------ gara a giri
function onLap(s) {
  if (game?.mode === 'duel' && game.phase === 'go' && s === slots[0] && s.car.laps.length >= game.laps) { endDuel('tu'); return; }
  if (!game || game.mode !== 'race' || game.phase !== 'go' || game.done.includes(s)) return;
  if (s.car.laps.length >= game.laps) {
    game.done.push(s); s.done = true;
    const tot = s.car.laps.slice(0, game.laps).reduce((a, b) => a + b, 0);
    const li = document.createElement('li');
    li.textContent = t('{n} — {t} s (miglior giro {b} s)', { n: s.name, t: tot.toFixed(2), b: s.car.best.toFixed(2) });
    voice.say(t('{n} arriva {p}° in {s} secondi.', { n: s.name, p: game.done.length, s: spoken(tot) }), { force: true });
    $('#results').appendChild(li);
    pause(s, true);
    if (game.done.length === active().length) finishGame();
  }
}
// orologio: giro attuale (Gara), tempo che resta (Zen), cronometro (Resistenza)
setInterval(() => {
  if (!game || game.phase !== 'go' || game.mode === 'drive') return;
  const el = (performance.now() - game.t0) / 1000;
  if (game.mode === 'race' || game.mode === 'duel') {
    if (game.done.length === active().length) return;
    const lead = Math.max(...active().map((s) => s.car.laps.length), game.mode === 'duel' && ai.car ? ai.car.laps.length : 0);
    $('#count').textContent = t('Giro {a} di {b}', { a: Math.min(game.laps, lead + 1), b: game.laps });
  } else if (game.mode === 'zen') {
    const left = Math.max(0, game.dur - el);
    $('#count').textContent = `${Math.floor(left / 60)}:${String(Math.floor(left % 60)).padStart(2, '0')}`;
    if (left <= 0) finishGame();
  } else if (active().some((s) => !s.done)) $('#count').textContent = el.toFixed(1) + ' s';
}, 300);

// ------------------------------------------------------------------ opzioni avanzate (in fondo alla home)
function bindSettings() {
  const r = (id, key) => { const el = $('#' + id); el.value = S[key]; const upd = () => { S[key] = +el.value; $(`#${id}-n`).textContent = el.value + ' mm/s'; }; el.oninput = upd; upd(); };
  r('min', 'minSpeed'); r('max', 'maxSpeed');
  const d = $('#aiDiff'); d.value = S.aiDiff; const updD = () => { S.aiDiff = +d.value; $('#aiDiff-n').textContent = d.value + '%'; }; d.oninput = updD; updD();
  renderAiSelect(); $('#aiCar').onchange = (e) => { S.aiCar = e.target.value; };
  for (const k of ['laneInvert', 'energy', 'uturn', 'leds', 'voice', 'progressive', 'quickCal', 'ghost']) { $('#' + k).checked = S[k]; $('#' + k).onchange = (e) => { S[k] = e.target.checked; voice.on = S.voice; }; }
}
bindSettings();
// difficoltà (solo Overdrive)
function setDifficulty(k) {
  S.difficulty = DIFFICULTY_HINT[k] ? k : 'facile';
  document.querySelectorAll('#difficulty [data-diff]').forEach((b) => b.classList.toggle('on', b.dataset.diff === S.difficulty));
  $('#diff-desc').textContent = t(DIFFICULTY_HINT[S.difficulty]);
}
document.querySelectorAll('#difficulty [data-diff]').forEach((b) => { b.onclick = () => setDifficulty(b.dataset.diff); });
setDifficulty(S.difficulty);
// per le prove automatiche nel browser (stato della partita)
window.__tk = { get game() { return game; }, get session() { return session; }, S, ai, setFound: (c) => { foundCars = c; renderAiSelect(); } };
onScreen((name) => { if (name === 'home') renderAiSelect(); });
go('home');
