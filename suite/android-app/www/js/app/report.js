// Report di fine partita e storico per persona, comuni alle due app.
// Ogni giocatore ha un Recorder: 10 campioni al secondo (mente, battito, velocità, eventi).
// A fine partita il report viene salvato nello storico di quella persona (localStorage).
import { t, lang } from '../i18n.js';
import { shareFile, pickTextFile } from './native.js';
import { kindLabel, ZEN_BAND } from './modes.js';

const KEEP_FULL = 60;      // partite con la timeline completa per persona
const KEEP_MAX = 400;      // partite in tutto (le più vecchie solo con i numeri)
const POINTS = 240;        // punti della timeline salvata

const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const mean = (a) => { const v = a.filter((x) => x != null && Number.isFinite(x)); return v.length ? v.reduce((p, q) => p + q, 0) / v.length : null; };
const r = (v, d = 2) => (v == null || !Number.isFinite(v) ? null : +v.toFixed(d));
const num = (v, d = 2) => (v == null ? '—' : Number(v).toLocaleString(lang === 'en' ? 'en-GB' : 'it-IT', { minimumFractionDigits: d, maximumFractionDigits: d }));
const pct = (v) => (v == null ? '—' : Math.round(v) + '%');
const dur = (s) => (s == null ? '—' : s >= 60 ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : Math.round(s) + ' s');
const when = (iso) => new Date(iso).toLocaleString(lang === 'en' ? 'en-GB' : 'it-IT', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

function corr(a, b) {
  const p = a.map((x, i) => [x, b[i]]).filter(([x, y]) => x != null && y != null);
  if (p.length < 20) return null;
  const mx = mean(p.map((q) => q[0])), my = mean(p.map((q) => q[1]));
  let sxy = 0, sx = 0, sy = 0;
  for (const [x, y] of p) { sxy += (x - mx) * (y - my); sx += (x - mx) ** 2; sy += (y - my) ** 2; }
  return sx > 1e-9 && sy > 1e-9 ? sxy / Math.sqrt(sx * sy) : null;
}
function streak(vals, thr, dt) {
  let best = 0, cur = 0;
  for (const v of vals) { cur = v != null && v >= thr ? cur + dt : 0; best = Math.max(best, cur); }
  return best;
}

/** "Gara · 5 giri", "Zen", "Resistenza del focus"... */
export function kindText(rep) {
  const n = rep.kind === 'race' ? rep.result?.laps : rep.kind === 'duel' ? rep.result?.target_laps : null;
  return t(kindLabel(rep.kind)) + (n ? ' · ' + t('{n} giri', { n }) : '');
}
/** risultato della modalità in una riga: tempo di gara, % nella fascia Zen, strada o giri della Resistenza */
export function scoreText(rep, cfg) {
  const x = rep.result || {};
  if (rep.kind === 'race') return x.time != null ? num(x.time) + ' s' : x.unfinished ? t('non arrivato') : null;
  if (rep.kind === 'zen') return x.zen_pct != null ? t('{p} in fascia', { p: pct(x.zen_pct) }) : null;
  if (rep.kind === 'endurance') return x.score != null ? cfg.enduranceText(x) : null;
  if (rep.kind === 'duel') return x.winner === 'tu' ? t('vinto contro l\'IA') : x.winner === 'IA' ? t('vince l\'IA') : t('duello non finito');
  if (rep.kind === 'drive' && x.score != null) return t('{s} di {k} media', { s: num(x.score), k: t(rep.mode === 'calm' ? 'calma' : 'concentrazione') });
  return null;
}
/** su cosa si vince in ogni modalità (per la frase del vincitore) */
export function winRule(kind, mode, cfg) {
  return t({ drive: mode === 'calm' ? 'più calma in media' : 'più concentrazione in media', race: cfg.raceRule || 'primo al traguardo', zen: 'più tempo nella fascia Zen', endurance: cfg.enduranceRule, duel: 'primo a finire i giri contro l\'IA' }[kind] || '');
}

// ================================================================== registrazione
export class Recorder {
  /**
   * app: 'to' | 'tod'; info: { name, kind: 'drive'|'race'|'zen'|'endurance', mode: 'focus'|'calm' (con cosa si accelera), settings }
   */
  constructor(app, info) {
    Object.assign(this, { app, info, rows: [], events: {}, eventTimes: [], t0: performance.now(), laps: [], extra: {} });
    this.started = new Date().toISOString();
  }
  get elapsed() { return (performance.now() - this.t0) / 1000; }
  /** m = pacchetto della fascia (o null); x = { speed (0-1), agitation, ... } */
  add(m, x = {}) {
    if (!this.rows.length) { this.t0 = performance.now(); this.eventTimes = []; this.events = {}; }   // dopo un'eventuale calibrazione rapida
    this.rows.push({
      t: +this.elapsed.toFixed(1), focus: m ? r(m.focus, 3) : null, relax: m ? r(m.relax, 3) : null, hr: m?.hr ?? null, rmssd: m?.rmssd ?? null,
      roll: m ? r(m.roll, 1) : null, bad: m ? (m.bad ?? 0) : 4, speed: r(x.speed ?? 0, 3), agit: r(x.agitation, 3), jaw: !!m?.jaw, eyes: !!m?.eyes_closed,
    });
  }
  ev(type) { this.events[type] = (this.events[type] || 0) + 1; this.eventTimes.push([+this.elapsed.toFixed(1), type]); }
  lap(s) { this.laps.push(+s.toFixed(3)); }

  /** chiude la partita: crea il report, lo salva nello storico e lo restituisce (null se troppo breve).
   *  decorate(rep) può aggiungere campi (livello, ghost, percorso) prima del salvataggio */
  finish(result = {}, decorate = null) {
    const rows = this.rows, d = rows.length ? Math.max(rows.at(-1).t, 0.1) : this.elapsed;
    if (d < 10 || rows.length < 50) return null;
    const dt = d / rows.length;
    const col = (k) => rows.map((x) => x[k]);
    const focus = col('focus'), relax = col('relax'), speed = col('speed'), hr = col('hr').filter((v) => v != null);
    const valid = rows.filter((x) => x.focus != null);
    const third = (k, a, b) => mean(rows.slice(Math.floor(rows.length * a), Math.floor(rows.length * b)).map((x) => x[k]));
    const sum = {
      duration: r(d, 1),
      focus_mean: r(mean(focus), 3), relax_mean: r(mean(relax), 3),
      focus_high_pct: valid.length ? r((100 * valid.filter((x) => x.focus >= 0.7).length) / valid.length, 1) : null,
      relax_high_pct: valid.length ? r((100 * valid.filter((x) => x.relax >= 0.7).length) / valid.length, 1) : null,
      focus_streak: r(streak(focus, 0.7, dt), 1), relax_streak: r(streak(relax, 0.7, dt), 1),
      focus_thirds: [third('focus', 0, 1 / 3), third('focus', 1 / 3, 2 / 3), third('focus', 2 / 3, 1)].map((v) => r(v, 3)),
      hr_mean: r(mean(hr), 1), hr_min: hr.length ? r(Math.min(...hr), 0) : null, hr_max: hr.length ? r(Math.max(...hr), 0) : null,
      rmssd_mean: r(mean(col('rmssd')), 1),
      signal_pct: r((100 * rows.filter((x) => x.bad < 3).length) / rows.length, 1),
      speed_mean: r(mean(speed), 3), speed_max: r(Math.max(...speed), 3),
      moving_pct: r((100 * speed.filter((v) => v > 0.02).length) / rows.length, 1),
      agitation_mean: r(mean(col('agit')), 3), agitation_max: r(Math.max(...col('agit').filter((v) => v != null), 0), 3),
      control: r(corr(this.info.mode === 'calm' ? relax : focus, speed), 2),   // il segnale con cui si accelera
      jaw_s: r(rows.filter((x) => x.jaw).length * dt, 1), eyes_s: r(rows.filter((x) => x.eyes).length * dt, 1),
    };
    const peakAt = rows.reduce((b, x) => (x.agit != null && x.agit > (b?.agit ?? -1) ? x : b), null);
    sum.agitation_peak_t = peakAt?.t ?? null;
    if (this.laps.length) { sum.laps = this.laps.length; sum.best_lap = Math.min(...this.laps); sum.avg_lap = r(mean(this.laps), 3); }
    // timeline ridotta
    const step = Math.max(1, Math.ceil(rows.length / POINTS)), tl = { t: [], focus: [], relax: [], speed: [], hr: [], agit: [] };
    for (let i = 0; i < rows.length; i += step) {
      const chunk = rows.slice(i, i + step);
      tl.t.push(chunk[0].t);
      for (const k of ['focus', 'relax', 'speed', 'hr', 'agit']) tl[k].push(r(mean(chunk.map((x) => x[k])), k === 'hr' ? 0 : 3));
    }
    const rep = {
      id: `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, app: this.app, v: 1,
      name: this.info.name, date: this.started, kind: this.info.kind, mode: this.info.mode, settings: this.info.settings || {},
      device: this.info.device || {}, summary: sum, events: this.events, event_times: this.eventTimes.slice(-400), laps: this.laps,
      result: result, timeline: tl,
    };
    decorate?.(rep);
    History.add(this.app, rep);
    return rep;
  }
}

// ================================================================== storico
export const History = {
  key: (app, name) => `${app}_hist_${name.trim().toLowerCase()}`,
  people(app) {
    try { return JSON.parse(localStorage.getItem(`${app}_people`) || '[]'); } catch { return []; }
  },
  list(app, name) {
    try { return JSON.parse(localStorage.getItem(this.key(app, name)) || '[]'); } catch { return []; }
  },
  save(app, name, list) {
    for (let i = 0; i < list.length - KEEP_FULL; i++) delete list[i].timeline;   // le più vecchie senza timeline
    list = list.slice(-KEEP_MAX);
    try { localStorage.setItem(this.key(app, name), JSON.stringify(list)); }
    catch { // spazio pieno: tolgo le timeline più vecchie e riprovo
      list.slice(0, Math.floor(list.length / 2)).forEach((x) => delete x.timeline);
      try { localStorage.setItem(this.key(app, name), JSON.stringify(list)); } catch { /* */ }
    }
    let ppl = this.people(app).filter((p) => p.toLowerCase() !== name.trim().toLowerCase());
    if (list.length) ppl.push(name.trim());
    try { localStorage.setItem(`${app}_people`, JSON.stringify(ppl.sort((a, b) => a.localeCompare(b)))); } catch { /* */ }
  },
  add(app, rep) { const l = this.list(app, rep.name); l.push(rep); this.save(app, rep.name, l); },
  remove(app, name, id) { this.save(app, name, this.list(app, name).filter((x) => x.id !== id)); },
  clear(app, name) { this.save(app, name, []); },
  get(app, name, id) { return this.list(app, name).find((x) => x.id === id) || null; },
};

const bestOf = (v) => { const ok = v.filter((x) => x != null && Number.isFinite(x)); return ok.length ? Math.max(...ok) : null; };
/** record e medie di una persona, opzionalmente escludendo una partita (per i confronti) */
export function stats(list, excludeId) {
  const l = list.filter((x) => x.id !== excludeId);
  const s = (k) => l.map((x) => x.summary?.[k]).filter((v) => v != null);
  const best = (k, dir = 1) => { const v = s(k); return v.length ? (dir > 0 ? Math.max(...v) : Math.min(...v)) : null; };
  const races = l.filter((x) => x.result?.time != null).map((x) => x.result.time);
  return {
    games: l.length, time: l.reduce((a, x) => a + (x.summary?.duration || 0), 0),
    focus_mean: mean(s('focus_mean')), relax_mean: mean(s('relax_mean')), control: mean(s('control')),
    best_focus: best('focus_mean'), best_streak: best('focus_streak'), best_relax_streak: best('relax_streak'),
    best_lap: best('best_lap', -1), best_race: races.length ? Math.min(...races) : null,
    best_zen: bestOf(l.filter((x) => x.kind === 'zen').map((x) => x.result?.zen_pct)),
    best_endurance: bestOf(l.filter((x) => x.kind === 'endurance').map((x) => x.result?.score)),
    best_endurance_rep: l.filter((x) => x.kind === 'endurance' && x.result?.score != null).sort((a, b) => b.result.score - a.result.score)[0] || null,
    wins: l.filter((x) => x.kind !== 'duel' && x.result?.position === 1 && (x.result?.of || 1) > 1).length,
    duels: l.filter((x) => x.kind === 'duel').length, duel_wins: l.filter((x) => x.kind === 'duel' && x.result?.winner === 'tu').length,
    first: l[0]?.date, last: l.at(-1)?.date,
  };
}

// ================================================================== osservazioni
export function insights(rep, cfg, list) {
  const s = rep.summary, out = [];
  if (s.signal_pct != null && s.signal_pct < 80) out.push(t('Contatto buono solo nel {p} del tempo: inumidisci gli elettrodi e sposta i capelli.', { p: pct(s.signal_pct) }));
  if (s.focus_high_pct != null) out.push(t('Concentrazione alta (sopra 0,7) per il {p} del tempo; la serie più lunga è durata {s}.', { p: pct(s.focus_high_pct), s: dur(s.focus_streak) }));
  const th = s.focus_thirds || [];
  if (th.every((v) => v != null)) {
    const k = th.indexOf(Math.max(...th)), parts = [t("all'inizio"), t('a metà'), t('verso la fine')];
    if (Math.max(...th) - Math.min(...th) > 0.05) out.push(t('Eri più concentrato {w} della partita ({a} → {b} → {c}).', { w: parts[k], a: num(th[0]), b: num(th[1]), c: num(th[2]) }));
  }
  if (s.control != null) {
    const q = s.control > 0.6 ? t('molto bene') : s.control > 0.3 ? t('abbastanza') : t('poco');
    out.push(t(rep.mode === 'calm' ? '{r} ti ha seguito {q}: correlazione {c} tra calma e velocità.' : '{r} ti ha seguito {q}: correlazione {c} tra concentrazione e velocità.', { r: t(cfg.robot), q, c: num(s.control) }) + (s.control < 0.3 ? ' ' + t('Una nuova calibrazione può aiutare.') : ''));
  }
  if (s.hr_min != null) out.push(t('Battito tra {a} e {b} bpm (media {m}).', { a: s.hr_min, b: s.hr_max, m: Math.round(s.hr_mean) }));
  if (s.agitation_max != null && s.agitation_max > 0.6 && s.agitation_peak_t != null) out.push(t("Momento più agitato dopo {t}: lì il battito è salito o hai stretto i denti.", { t: dur(s.agitation_peak_t) }));
  const res = rep.result || {};
  if (rep.kind === 'zen' && res.zen_pct != null) out.push(t('Sei rimasto nella fascia Zen (dal {a}% al {b}% della velocità massima) per il {p} del tempo.', { a: Math.round(ZEN_BAND[0] * 100), b: Math.round(ZEN_BAND[1] * 100), p: pct(res.zen_pct) }));
  if (rep.kind === 'endurance' && res.score != null) out.push(t('Il carburante è durato {d}: risultato {s}.', { d: dur(res.fuel_s), s: cfg.enduranceText(res) }));
  if (rep.kind === 'duel') {
    if (res.winner === 'tu') out.push(t('Hai battuto l\'IA: {k} giri in {e}; l\'IA era a {a}.', { k: res.target_laps, e: dur(res.elapsed), a: res.ai_laps }));
    else if (res.winner === 'IA') out.push(t('L\'IA ha finito i {k} giri per prima; tu eri a {l}.', { k: res.target_laps, l: res.laps }));
    if (res.best_lap != null && res.ai_best_lap != null) out.push(t('Giro migliore: tu {a} s, l\'IA {b} s.', { a: num(res.best_lap), b: num(res.ai_best_lap) }));
  } else if (res.position && res.of > 1) out.push(res.position === 1 ? t('Hai vinto la sfida ({w}).', { w: winRule(rep.kind, rep.mode, cfg) }) : t('Sei arrivato {p}° su {n} ({w}).', { p: res.position, n: res.of, w: winRule(rep.kind, rep.mode, cfg) }));
  const evs = Object.entries(rep.events || {}).filter(([k]) => cfg.events[k]).map(([k, n]) => `${n} ${t(cfg.events[k])}`);
  if (evs.length) out.push(t('Comandi dati con la mente: {l}.', { l: evs.join(', ') }));
  if (s.best_lap != null && rep.laps.length > 1) {
    const sorted = [...rep.laps].map((v, i) => [v, i + 1]).sort((a, b) => a[0] - b[0]);
    out.push(t('Giro migliore: il {n}° ({s} s); il più lento: il {m}° ({w} s).', { n: sorted[0][1], s: num(sorted[0][0]), m: sorted.at(-1)[1], w: num(sorted.at(-1)[0]) }));
  }
  // confronto con le partite precedenti della stessa persona
  const prev = list.filter((x) => x.date < rep.date);
  if (prev.length >= 2) {
    const st = stats(prev);
    const d = s.focus_mean != null && st.focus_mean != null ? s.focus_mean - st.focus_mean : null;
    if (d != null) out.push(t('Rispetto alla tua media su {n} partite la concentrazione è {v} ({d}).', { n: prev.length, v: Math.abs(d) < 0.03 ? t('uguale') : d > 0 ? t('più alta') : t('più bassa'), d: (d > 0 ? '+' : '') + num(d) }));
    if (s.best_lap != null && st.best_lap != null && s.best_lap < st.best_lap) out.push(t('Nuovo record personale sul giro: {s} s (prima {p} s).', { s: num(s.best_lap), p: num(st.best_lap) }));
    if (rep.result?.time != null && st.best_race != null && rep.result.time < st.best_race) out.push(t('Nuovo record personale in gara: {s} s.', { s: num(rep.result.time) }));
    if (s.focus_streak != null && st.best_streak != null && s.focus_streak > st.best_streak) out.push(t('Nuovo record di concentrazione continua: {s}.', { s: dur(s.focus_streak) }));
    if (prev.length >= 3 && s.control != null && st.control != null && s.control < st.control - 0.2) out.push(t('Il controllo è sceso rispetto al solito ({a} contro {b}): conviene ricalibrare.', { a: num(s.control), b: num(st.control) }));
  } else out.push(t('Gioca ancora qualche partita: lo storico ti dirà se stai migliorando.'));
  // record di tutti i giocatori
  const mine = cfg.timeOf?.(rep);
  if (mine != null) {
    const rec = recordToBeat(cfg, rep.name, rep.id);
    if (rec && mine < rec.value) out.push(t('Hai battuto il record di {n} ({v} s)!', { n: rec.name, v: num(rec.value) }));
  }
  if (rep.level && rep.level.after !== rep.level.before) out.push(rep.level.after > rep.level.before
    ? t('Sali al livello {l}: la velocità massima aumenta.', { l: rep.level.after }) : t('Torni al livello {l}: velocità più bassa per riprendere il controllo.', { l: rep.level.after }));
  if (rep.ghost?.best != null && rep.ghost.before != null) out.push(rep.ghost.best < rep.ghost.before
    ? t('Hai battuto il tuo ghost di {d} s.', { d: num(rep.ghost.before - rep.ghost.best) }) : t('Il ghost è ancora davanti di {d} s.', { d: num(rep.ghost.best - rep.ghost.before) }));
  if (rep.path?.distance != null) out.push(t('Strada percorsa: {d} m{e}.', { d: num(rep.path.distance, 1), e: rep.path.source === 'stima' ? ' ' + t('(stimata da velocità e direzione)') : '' }));
  for (const w of rep.alerts || []) out.push(t(w));
  return out;
}

// ================================================================== grafici
function canvasFit(c, size) {
  const dpr = size ? 1 : window.devicePixelRatio || 1, w = size?.w || c.clientWidth || 300, h = size?.h || c.clientHeight || 160;
  if (size) { const ctx = c.getContext('2d'); ctx.save(); ctx.translate(size.x, size.y); return { ctx, w, h, restore: () => ctx.restore() }; }
  c.width = w * dpr; c.height = h * dpr;
  const ctx = c.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h };
}
/** series: [{ data, color, min, max, dash }], x: valori dell'asse orizzontale, opts.label(x) */
export function chart(c, x, series, opts = {}) {
  const { ctx, w, h, restore } = canvasFit(c, opts.size);
  const L = 30, R = 8, T = 8, B = 20, pw = w - L - R, ph = h - T - B;
  if (!opts.size) ctx.clearRect(0, 0, w, h);
  try { drawChart(ctx, w, h, L, R, T, B, pw, ph, x, series, opts); } finally { restore?.(); }
}
function drawChart(ctx, w, h, L, R, T, B, pw, ph, x, series, opts) {
  ctx.strokeStyle = '#253040'; ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) { const y = T + (ph * i) / 4 + 0.5; ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(L + pw, y); ctx.stroke(); }
  if (!x.length) return;
  const x0 = x[0], x1 = x.at(-1) === x0 ? x0 + 1 : x.at(-1);
  const X = (v) => L + ((v - x0) / (x1 - x0)) * pw;
  for (const b of opts.bands || []) { ctx.fillStyle = b.color; ctx.globalAlpha = 0.25; ctx.fillRect(X(b.from), T, Math.max(2, X(b.to) - X(b.from)), ph); ctx.globalAlpha = 1; }
  for (const s of series) {
    const mn = s.min ?? 0, mx = s.max ?? 1;
    ctx.strokeStyle = s.color; ctx.lineWidth = s.width || 2; ctx.setLineDash(s.dash || []);
    ctx.beginPath(); let on = false;
    s.data.forEach((v, i) => {
      if (v == null) { on = false; return; }
      const px = X(x[i]), py = T + ph - ((v - mn) / (mx - mn || 1)) * ph;
      if (on) ctx.lineTo(px, py); else ctx.moveTo(px, py); on = true;
      if (s.dots) ctx.fillStyle = s.color, ctx.fillRect(px - 2, py - 2, 4, 4);
    });
    ctx.stroke(); ctx.setLineDash([]);
  }
  for (const m of opts.marks || []) { ctx.fillStyle = m.color; ctx.fillRect(X(m.x) - 1, T + ph - 8, 2, 8); }
  ctx.fillStyle = '#93a1b0'; ctx.font = `${opts.fontPx || 11}px system-ui, sans-serif`; ctx.textAlign = 'right';
  const s0 = series[0];
  ctx.fillText(opts.yLabel ? opts.yLabel(s0.max ?? 1) : String(s0.max ?? 1), L - 4, T + 9); ctx.fillText(opts.yLabel ? opts.yLabel(s0.min ?? 0) : String(s0.min ?? 0), L - 4, T + ph);
  ctx.textAlign = 'center';
  const lab = opts.label || ((v) => dur(v));
  const ticks = opts.ticks || [0, 1, 2, 3, 4].map((i) => x0 + ((x1 - x0) * i) / 4);
  for (const v of ticks) ctx.fillText(lab(v), X(v), h - 5);
}

// ================================================================== schermata del report
const C = { focus: '#f472b6', relax: '#60a5fa', speed: 'var(--c)', hr: '#f87171', agit: '#fbbf24' };
const css = (v) => (v.startsWith('var(') ? getComputedStyle(document.documentElement).getPropertyValue(v.slice(4, -1)).trim() || '#2dd4bf' : v);

/** reports: uno per giocatore. cfg: { app, robot, speedLabel(v), events: {tipo: etichetta}, colors: [c1, c2] } */
export function renderReports(box, reports, cfg) {
  box.innerHTML = '';
  if (!reports.length) { box.innerHTML = `<p class="empty">${t('Partita troppo breve per un report (servono almeno 10 secondi).')}</p>`; return; }
  if (reports.length > 1) {
    const podium = [...reports].sort((a, b) => (a.result?.position ?? 9) - (b.result?.position ?? 9));
    const el = document.createElement('div'); el.className = 'rcompare';
    const raced = reports.some((x) => x.result?.position || scoreText(x, cfg));
    const first = reports.filter((x) => x.result?.position === 1);
    const win = !first.length ? t('Nessun vincitore') : first.length > 1 ? t('Pareggio!') : t('Vince {n}!', { n: first[0].name });
    el.innerHTML = `<p class="winner">🏆 ${esc(win)} <small>${esc(kindText(reports[0]))} · ${esc(winRule(reports[0].kind, reports[0].mode, cfg))}</small></p>
      <h3>${t('Confronto')}</h3><table><tr><th></th>${podium.map((x) => `<th>${esc(x.name)}</th>`).join('')}</tr>${[
      raced ? [t('Risultato'), (x) => [x.result?.position ? `${x.result.position}°` : '', scoreText(x, cfg)].filter(Boolean).join(' · ') || '—'] : null,
      reports.some((x) => x.summary.best_lap != null) ? [t('Giro migliore'), (x) => (x.summary.best_lap != null ? num(x.summary.best_lap) + ' s' : '—')] : null,
      [t('Concentrazione media'), (x) => num(x.summary.focus_mean)], [t('Calma media'), (x) => num(x.summary.relax_mean)],
      [t('Concentrazione alta'), (x) => pct(x.summary.focus_high_pct)], [t('Battito medio'), (x) => (x.summary.hr_mean ? Math.round(x.summary.hr_mean) : '—')],
      [t('Controllo'), (x) => num(x.summary.control)],
    ].filter(Boolean).map(([l, f]) => `<tr><td>${l}</td>${podium.map((x) => `<td>${f(x)}</td>`).join('')}</tr>`).join('')}</table>`;
    box.appendChild(el);
  }
  reports.forEach((rep) => box.appendChild(reportCard(rep, cfg)));
}

export function reportCard(rep, cfg, opts = {}) {
  const s = rep.summary, list = History.list(cfg.app, rep.name);
  const el = document.createElement('article');
  el.className = 'rcard';
  el.style.setProperty('--c', rep.color || 'var(--accent)');
  const kpi = [
    [dur(s.duration), t('durata')],
    rep.result?.position ? [`${rep.result.position}°${rep.result.of > 1 ? '/' + rep.result.of : ''}`, t('posizione')] : null,
    rep.result?.time != null ? [num(rep.result.time) + ' s', t('tempo di gara')] : null,
    rep.kind === 'zen' && rep.result?.zen_pct != null ? [pct(rep.result.zen_pct), t('tempo nella fascia Zen')] : null,
    rep.kind === 'endurance' && rep.result?.score != null ? [cfg.enduranceText(rep.result), t('con un serbatoio')] : null,
    rep.kind === 'endurance' && rep.result?.fuel_s != null ? [dur(rep.result.fuel_s), t('durata del carburante')] : null,
    rep.kind === 'duel' ? [rep.result?.winner === 'tu' ? t('tu') : rep.result?.winner === 'IA' ? t('IA') : '—', t('vincitore')] : null,
    rep.kind === 'duel' ? [`${rep.result?.ai_laps ?? 0}/${rep.result?.target_laps ?? '—'}`, t('giri dell\'IA')] : null,
    rep.kind === 'duel' && rep.result?.ai_best_lap != null ? [num(rep.result.ai_best_lap) + ' s', t('giro migliore dell\'IA')] : null,
    s.best_lap != null ? [num(s.best_lap) + ' s', t('giro migliore')] : null,
    s.laps != null ? [s.laps, t('giri')] : null,
    [num(s.focus_mean), t('concentrazione media')], [num(s.relax_mean), t('calma media')],
    [pct(s.focus_high_pct), t('tempo concentrato')], [dur(s.focus_streak), t('serie più lunga')],
    [cfg.speedLabel(s.speed_mean), t('velocità media')], [pct(s.moving_pct), t('tempo in movimento')],
    s.hr_mean != null ? [Math.round(s.hr_mean) + ' bpm', t('battito medio')] : null,
    s.rmssd_mean != null ? [Math.round(s.rmssd_mean) + ' ms', 'HRV'] : null,
    [num(s.control), t('controllo')], [pct(s.signal_pct), t('contatto buono')],
  ].filter(Boolean);
  const laps = rep.laps?.length ? `<h3>${t('Giri')}</h3><div class="laps-tbl">${rep.laps.map((v, i) => `<span class="${v === s.best_lap ? 'best' : ''}">${i + 1}° <b>${num(v)}</b></span>`).join('')}</div>` : '';
  const evs = Object.entries(rep.events || {}).filter(([k]) => cfg.events[k]);
  el.innerHTML = `
    <header><b>${esc(rep.name)}</b><span>${esc(when(rep.date))} · ${esc(kindText(rep))}${rep.mode ? ' · ' + esc(t(cfg.modes?.[rep.mode] || rep.mode)) : ''}</span></header>
    <div class="kpis">${kpi.map(([v, l]) => `<div><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join('')}</div>
    ${rep.timeline ? `<h3>${t('Mente e velocità nel tempo')}</h3><canvas class="c-main"></canvas>
    <p class="legend"><i style="--k:${C.focus}"></i>${t('concentrazione')} <i style="--k:${C.relax}"></i>${t('calma')} <i style="--k:${css(rep.color || cfg.colors?.[0] || 'var(--accent)')}"></i>${t('velocità')} <i style="--k:${C.agit}"></i>${t('agitazione')}</p>
    ${rep.timeline.hr.some((v) => v != null) ? `<h3>${t('Battito')}</h3><canvas class="c-hr small"></canvas>` : ''}` : ''}
    ${laps}
    ${rep.path?.pts?.length > 2 ? `<h3>${t('Percorso')}${rep.path.source === 'stima' ? ' ' + t('(stimato)') : ''}</h3><canvas class="c-path"></canvas>` : ''}
    ${rep.level ? `<p class="lvl">${t('Livello')} <b>${rep.level.before}</b>${rep.level.after !== rep.level.before ? ` → <b>${rep.level.after}</b>` : ''}</p>` : ''}
    ${evs.length ? `<h3>${t('Comandi con la mente')}</h3><div class="chips">${evs.map(([k, n]) => `<span class="chip">${esc(t(cfg.events[k]))} <b>${n}</b></span>`).join('')}</div>` : ''}
    <h3>${t('Cosa è successo')}</h3><ul class="insights">${insights(rep, cfg, list).map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
    <div class="btns"><button class="btn ghost r-copy">${t('Copia il riepilogo')}</button><button class="btn ghost r-img">${t('Immagine')}</button><button class="btn ghost r-pdf">PDF</button>${cfg.recalibrate && list.length >= 3 && s.control != null && stats(list, rep.id).control != null && s.control < stats(list, rep.id).control - 0.2 ? `<button class="btn ghost r-cal">${t('Ricalibra')}</button>` : ''}${opts.history ? `<button class="btn link r-del">${t('Elimina questa partita')}</button>` : `<button class="btn ghost r-hist">${t('Storico di {n}', { n: esc(rep.name) })}</button>`}</div>`;
  requestAnimationFrame(() => {
    const tl = rep.timeline; if (!tl) return;
    const sp = css(rep.color || cfg.colors?.[0] || 'var(--accent)');
    const marks = (rep.event_times || []).filter(([, k]) => cfg.events[k]).map(([x]) => ({ x, color: '#eef2f5' }));
    chart(el.querySelector('.c-main'), tl.t, [
      { data: tl.agit, color: C.agit, width: 1, dash: [3, 3] }, { data: tl.relax, color: C.relax }, { data: tl.focus, color: C.focus }, { data: tl.speed, color: sp, width: 2.5 },
    ], { marks, yLabel: (v) => num(v, 1) });
    const pc = el.querySelector('.c-path');
    if (pc) { const { ctx, w, h } = canvasFit(pc); drawPath(ctx, rep.path.pts, 0, 0, w, h, sp); }
    const hc = el.querySelector('.c-hr');
    if (hc) { const v = tl.hr.filter((x) => x != null); chart(hc, tl.t, [{ data: tl.hr, color: C.hr, min: Math.floor(Math.min(...v) - 3), max: Math.ceil(Math.max(...v) + 3) }], { yLabel: (x) => Math.round(x) }); }
  });
  el.querySelector('.r-copy').onclick = async (e) => {
    const txt = summaryText(rep, cfg);
    try { await navigator.clipboard.writeText(txt); e.target.textContent = t('Copiato!'); } catch { prompt(t('Copia il testo:'), txt); }
  };
  el.querySelector('.r-img').onclick = async () => { const c = reportCanvas(rep, cfg); c.toBlob((b) => shareFile(`${fileBase(rep, cfg)}.png`, b, 'image/png', t('Report di {n}', { n: rep.name })), 'image/png'); };
  el.querySelector('.r-pdf').onclick = () => { const c = reportCanvas(rep, cfg); shareFile(`${fileBase(rep, cfg)}.pdf`, canvasPdf(c), 'application/pdf', t('Report di {n}', { n: rep.name })); };
  el.querySelector('.r-cal')?.addEventListener('click', () => cfg.recalibrate(rep.name));
  el.querySelector('.r-hist')?.addEventListener('click', () => cfg.openHistory?.(rep.name));
  el.querySelector('.r-del')?.addEventListener('click', () => { if (confirm(t('Eliminare questa partita dallo storico?'))) { History.remove(cfg.app, rep.name, rep.id); opts.onDelete?.(); } });
  return el;
}

export function summaryText(rep, cfg) {
  const s = rep.summary;
  return [
    `${t(cfg.title)} · ${rep.name} · ${when(rep.date)}`,
    `${kindText(rep)}, ${dur(s.duration)}` + (rep.result?.position ? ` · ${rep.result.position}°` : '') + (scoreText(rep, cfg) ? ` · ${scoreText(rep, cfg)}` : ''),
    s.best_lap != null ? `${t('giro migliore')}: ${num(s.best_lap)} s (${s.laps} ${t('giri')})` : null,
    `${t('concentrazione media')}: ${num(s.focus_mean)} · ${t('calma media')}: ${num(s.relax_mean)} · ${t('tempo concentrato')}: ${pct(s.focus_high_pct)}`,
    s.hr_mean != null ? `${t('battito medio')}: ${Math.round(s.hr_mean)} bpm (${s.hr_min}-${s.hr_max})` : null,
    ...insights(rep, cfg, History.list(cfg.app, rep.name)).map((x) => '• ' + x),
  ].filter(Boolean).join('\n');
}

// ================================================================== schermata dello storico
export function renderHistory(box, cfg, name, view = 'player') {
  const people = History.people(cfg.app);
  box.innerHTML = '';
  const tabs = document.createElement('div');
  tabs.className = 'htabs';
  tabs.innerHTML = `<button class="btn ghost ${view === 'player' ? 'on' : ''}" data-v="player">${t('Giocatore')}</button><button class="btn ghost ${view === 'board' ? 'on' : ''}" data-v="board">${t('Classifiche')}</button><button class="btn ghost ${view === 'data' ? 'on' : ''}" data-v="data">${t('Backup')}</button>`;
  tabs.querySelectorAll('button').forEach((b) => (b.onclick = () => renderHistory(box, cfg, name, b.dataset.v)));
  box.appendChild(tabs);
  if (view === 'board') return renderBoard(box, cfg);
  if (view === 'data') return renderBackup(box, cfg, () => renderHistory(box, cfg, name, 'data'));
  if (!people.length) { box.insertAdjacentHTML('beforeend', `<p class="empty">${t('Ancora nessuna partita salvata. Gioca una partita di almeno 10 secondi e la trovi qui.')}</p>`); return; }
  if (!name || !people.some((p) => p.toLowerCase() === name.toLowerCase())) name = people[0];
  const list = History.list(cfg.app, name), st = stats(list);
  const head = document.createElement('div');
  head.className = 'hhead';
  head.innerHTML = `<label>${t('Giocatore')} <select class="h-who">${people.map((p) => `<option ${p.toLowerCase() === name.toLowerCase() ? 'selected' : ''}>${esc(p)}</option>`).join('')}</select> <span class="chip h-lvl"></span></label>
    <div class="kpis">${[
      [st.games, t('partite')], [dur(st.time), t('tempo totale')], [num(st.focus_mean), t('concentrazione media')], [num(st.best_focus), t('miglior concentrazione media')],
      [dur(st.best_streak), t('serie concentrata più lunga')], st.best_lap != null ? [num(st.best_lap) + ' s', t('giro migliore')] : null,
      st.best_race != null ? [num(st.best_race) + ' s', t('gara migliore')] : null,
      st.best_zen != null ? [pct(st.best_zen), t('miglior Zen')] : null, st.best_endurance_rep ? [cfg.enduranceText(st.best_endurance_rep.result), t('miglior Resistenza')] : null,
      st.wins ? [st.wins, t('vittorie')] : null, st.duels ? [`${st.duel_wins}/${st.duels}`, t('duelli vinti')] : null,
      [num(st.control), t('controllo medio')],
    ].filter(Boolean).map(([v, l]) => `<div><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join('')}</div>
    <h3>${t('Andamento partita per partita')}</h3><canvas class="h-trend"></canvas>
    <p class="legend"><i style="--k:${C.focus}"></i>${t('concentrazione media')} <i style="--k:${C.relax}"></i>${t('calma media')} <i style="--k:#eef2f5"></i>${t('tempo concentrato')}</p>
    ${list.some((x) => cfg.timeOf(x) != null) ? `<h3>${t(cfg.timeTrend)}</h3><canvas class="h-times small"></canvas>` : ''}
    <div class="btns"><button class="btn ghost h-export">${t('Esporta lo storico (JSON)')}</button><button class="btn ghost h-csv">${t('Esporta tabella (CSV)')}</button><button class="btn link h-clear">${t('Cancella lo storico di {n}', { n: esc(name) })}</button></div>
    <h3>${t('Partite')}</h3>`;
  box.appendChild(head);
  head.querySelector('.h-who').onchange = (e) => renderHistory(box, cfg, e.target.value);
  head.querySelector('.h-lvl').textContent = t('Livello {l}', { l: Levels.get(cfg.app, name) });
  head.querySelector('.h-clear').onclick = () => { if (confirm(t('Cancellare tutto lo storico di {n}?', { n: name }))) { History.clear(cfg.app, name); renderHistory(box, cfg); } };
  head.querySelector('.h-export').onclick = () => shareFile(`${cfg.app}-${name}.json`, JSON.stringify(list, null, 1), 'application/json');
  head.querySelector('.h-csv').onclick = () => shareFile(`${cfg.app}-${name}.csv`, csv(list), 'text/csv');
  requestAnimationFrame(() => {
    const idx = list.map((_, i) => i + 1);
    const lab = (v) => String(Math.round(v));
    const n = idx.length, ticks = n <= 8 ? idx : [0, 1, 2, 3, 4].map((i) => Math.round(1 + ((n - 1) * i) / 4));
    chart(head.querySelector('.h-trend'), idx, [
      { data: list.map((x) => x.summary.focus_mean), color: C.focus, dots: true }, { data: list.map((x) => x.summary.relax_mean), color: C.relax, dots: true },
      { data: list.map((x) => (x.summary.focus_high_pct ?? null) / 100), color: '#eef2f5', width: 1, dash: [4, 3] },
    ], { label: lab, ticks, yLabel: (v) => num(v, 1) });
    const tc = head.querySelector('.h-times');
    if (tc) {
      const v = list.map(cfg.timeOf), ok = v.filter((x) => x != null);
      const lo = Math.min(...ok), hi = Math.max(...ok), pad = Math.max(0.1, (hi - lo) * 0.15);
      chart(tc, idx, [{ data: v, color: css(cfg.colors?.[0] || 'var(--accent)'), dots: true, min: Math.max(0, lo - pad), max: hi + pad }], { label: lab, ticks, yLabel: (x) => num(x, 1) + ' s' });
    }
  });
  const ul = document.createElement('ul'); ul.className = 'hlist';
  [...list].reverse().forEach((rep) => {
    const s = rep.summary, li = document.createElement('li');
    const sc = scoreText(rep, cfg);
    li.innerHTML = `<button><b>${esc(when(rep.date))}</b><span>${esc(kindText(rep))} · ${dur(s.duration)}${rep.result?.position ? ` · ${rep.result.position}°${rep.result.of > 1 ? '/' + rep.result.of : ''}` : ''}${sc ? ' · ' + esc(sc) : ''}${s.best_lap != null ? ` · ${t('giro')} ${num(s.best_lap)} s` : ''}</span><span>${t('conc.')} ${num(s.focus_mean)} · ${t('calma')} ${num(s.relax_mean)}</span></button>`;
    li.querySelector('button').onclick = () => {
      box.innerHTML = '';
      const back = document.createElement('button'); back.className = 'btn ghost'; back.textContent = t('Torna allo storico'); back.onclick = () => renderHistory(box, cfg, name);
      box.appendChild(back);
      box.appendChild(reportCard(rep, cfg, { history: true, onDelete: () => renderHistory(box, cfg, name) }));
      window.scrollTo(0, 0);
    };
    ul.appendChild(li);
  });
  box.appendChild(ul);
}

function csv(list) {
  const cols = ['date', 'kind', 'mode', 'duration', 'focus_mean', 'relax_mean', 'focus_high_pct', 'focus_streak', 'hr_mean', 'hr_min', 'hr_max', 'rmssd_mean', 'speed_mean', 'control', 'signal_pct', 'laps', 'best_lap', 'position', 'race_time', 'zen_pct', 'endurance_score', 'fuel_s', 'duel_winner', 'ai_laps', 'ai_best_lap'];
  const rows = list.map((x) => [x.date, x.kind, x.mode, ...cols.slice(3, 17).map((k) => x.summary[k] ?? ''), x.result?.position ?? '', x.result?.time ?? '', x.result?.zen_pct ?? '', x.kind === 'endurance' ? x.result?.score ?? '' : '', x.result?.fuel_s ?? '', x.kind === 'duel' ? x.result?.winner ?? '' : '', x.kind === 'duel' ? x.result?.ai_laps ?? '' : '', x.kind === 'duel' ? x.result?.ai_best_lap ?? '' : '']);
  return [cols.join(';'), ...rows.map((rw) => rw.map((v) => String(v ?? '').replace(/;/g, ',')).join(';'))].join('\n');
}

// ================================================================== livelli (allenamento progressivo)
export const LEVEL_MAX = 10;
export const Levels = {
  key: (app, name) => `${app}_level_${name.trim().toLowerCase()}`,
  get(app, name) { const v = +localStorage.getItem(this.key(app, name)); return v >= 1 ? Math.min(LEVEL_MAX, v) : 1; },
  set(app, name, v) { try { localStorage.setItem(this.key(app, name), String(Math.max(1, Math.min(LEVEL_MAX, v)))); } catch { /* */ } },
  /** dopo una partita di almeno 30 s: sali se il robot ti seguiva bene e sei stato concentrato, scendi se era fuori controllo */
  update(app, rep) {
    const s = rep.summary, before = this.get(app, rep.name);
    let after = before;
    if (s.duration >= 30) {
      if ((s.control ?? 0) >= 0.5 && (s.focus_high_pct ?? 0) >= 25 && (s.signal_pct ?? 0) >= 80) after = Math.min(LEVEL_MAX, before + 1);
      else if (s.control != null && s.control < 0.15 && before > 1) after = before - 1;
    }
    this.set(app, rep.name, after);
    return { before, after };
  },
};

// ================================================================== classifiche
/** il record di tempo (giro o gara) degli altri giocatori: { name, value } */
export function recordToBeat(cfg, except = '', excludeId = null) {
  let best = null;
  for (const p of History.people(cfg.app)) {
    if (p.toLowerCase() === except.trim().toLowerCase()) continue;
    for (const r of History.list(cfg.app, p)) {
      const v = r.id === excludeId ? null : cfg.timeOf(r);
      if (v != null && (!best || v < best.value)) best = { name: p, value: v };
    }
  }
  return best;
}
function renderBoard(box, cfg) {
  const ppl = History.people(cfg.app).map((n) => ({ name: n, st: stats(History.list(cfg.app, n)), level: Levels.get(cfg.app, n) }));
  if (!ppl.length) { box.insertAdjacentHTML('beforeend', `<p class="empty">${t('Ancora nessuna partita salvata. Gioca una partita di almeno 10 secondi e la trovi qui.')}</p>`); return; }
  const cats = [
    { label: cfg.timeTrend, val: (p) => (cfg.app === 'tod' ? p.st.best_lap : p.st.best_race), lower: true, fmt: (v) => num(v) + ' s' },
    { label: 'Zen: tempo nella fascia', val: (p) => p.st.best_zen, fmt: pct },
    { label: 'Resistenza del focus', val: (p) => p.st.best_endurance, fmt: (v, p) => cfg.enduranceText(p.st.best_endurance_rep.result) },
    { label: 'Miglior concentrazione media', val: (p) => p.st.best_focus, fmt: (v) => num(v) },
    { label: 'Serie concentrata più lunga', val: (p) => p.st.best_streak, fmt: dur },
    { label: 'Controllo medio', val: (p) => p.st.control, fmt: (v) => num(v) },
    { label: 'Vittorie', val: (p) => p.st.wins || null, fmt: String },
    { label: 'Duelli vinti contro l\'IA', val: (p) => p.st.duel_wins || null, fmt: (v, p) => `${v}/${p.st.duels}` },
    { label: 'Livello', val: (p) => p.level, fmt: (v) => String(v) },
    { label: 'Partite giocate', val: (p) => p.st.games, fmt: String },
    { label: 'Tempo di guida', val: (p) => p.st.time, fmt: dur },
  ];
  const el = document.createElement('div'); el.className = 'board';
  el.innerHTML = cats.map((c) => {
    const rows = ppl.filter((p) => c.val(p) != null).sort((a, b) => (c.lower ? c.val(a) - c.val(b) : c.val(b) - c.val(a))).slice(0, 5);
    if (!rows.length) return '';
    return `<section class="hhead"><h3>${esc(t(c.label))}</h3><ol>${rows.map((p, i) => `<li><span>${['🥇', '🥈', '🥉'][i] || i + 1 + '.'} ${esc(p.name)}</span><b>${esc(c.fmt(c.val(p), p))}</b></li>`).join('')}</ol></section>`;
  }).join('');
  box.appendChild(el);
}

// ================================================================== backup e ripristino
function renderBackup(box, cfg, refresh) {
  // solo le chiavi di questo gioco ('to_' e 'tod_' non si confondono) più le calibrazioni, che sono comuni ai due giochi
  const keys = Object.keys(localStorage).filter((k) => k.startsWith(cfg.app + '_') || k.startsWith('na_cal_'));
  const el = document.createElement('div'); el.className = 'hhead';
  el.innerHTML = `<h3>${t('Backup completo')}</h3><p class="hint">${t("Storico, calibrazioni, livelli, ghost e impostazioni di tutti i giocatori in un solo file. Salvalo su Drive o mandatelo: serve se cambi telefono o reinstalli l'app.")}</p>
    <div class="btns"><button class="btn b-save">${t('Salva il backup')}</button><button class="btn ghost b-load">${t('Ripristina da un file')}</button></div><p class="st b-msg">${t('{n} voci salvate sul telefono.', { n: keys.length })}</p>`;
  el.querySelector('.b-save').onclick = () => {
    const data = Object.fromEntries(keys.map((k) => [k, localStorage.getItem(k)]));
    const stamp = new Date().toISOString().slice(0, 10);
    shareFile(`${cfg.app}-backup-${stamp}.json`, JSON.stringify({ app: cfg.app, v: 1, date: new Date().toISOString(), data }), 'application/json', t('Backup'));
  };
  el.querySelector('.b-load').onclick = async () => {
    const txt = await pickTextFile();
    if (!txt) return;
    const n = restoreBackup(cfg, txt);
    el.querySelector('.b-msg').textContent = n < 0 ? t('Questo file non è un backup di questa app.') : t('Ripristinate {n} voci. Le partite già presenti non sono state duplicate.', { n });
    if (n >= 0) setTimeout(refresh, 1500);
  };
  box.appendChild(el);
}
/** unisce un backup a quello che c'è: gli storici si sommano (senza doppioni), il resto viene sovrascritto */
export function restoreBackup(cfg, txt) {
  let b;
  try { b = JSON.parse(txt); } catch { return -1; }
  if (!b || b.app !== cfg.app || typeof b.data !== 'object') return -1;
  let n = 0;
  for (const [k, v] of Object.entries(b.data)) {
    try {
      if (k.includes('_hist_')) {
        const cur = JSON.parse(localStorage.getItem(k) || '[]'), add = JSON.parse(v || '[]');
        const ids = new Set(cur.map((x) => x.id));
        const merged = [...cur, ...add.filter((x) => !ids.has(x.id))].sort((a, c) => (a.date < c.date ? -1 : 1));
        localStorage.setItem(k, JSON.stringify(merged));
      } else if (k.endsWith('_people')) {
        const set = new Set([...JSON.parse(localStorage.getItem(k) || '[]'), ...JSON.parse(v || '[]')]);
        localStorage.setItem(k, JSON.stringify([...set].sort((a, c) => a.localeCompare(c))));
      } else localStorage.setItem(k, v);
      n++;
    } catch { /* voce rovinata: la salto */ }
  }
  return n;
}

// ================================================================== percorso
export function drawPath(ctx, pts, x, y, w, h, color = '#2dd4bf') {
  ctx.fillStyle = '#0f141a'; ctx.fillRect(x, y, w, h);
  if (!pts || pts.length < 2) return;
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const minX = Math.min(...xs, 0), maxX = Math.max(...xs, 0), minY = Math.min(...ys, 0), maxY = Math.max(...ys, 0);
  const span = Math.max(maxX - minX, maxY - minY, 50), pad = 14;
  const k = Math.min(w - 2 * pad, h - 2 * pad) / span;
  const ox = x + w / 2 - ((minX + maxX) / 2) * k, oy = y + h / 2 + ((minY + maxY) / 2) * k;
  const P = (p) => [ox + p[0] * k, oy - p[1] * k];
  // griglia da 1 metro
  ctx.strokeStyle = '#1c2530'; ctx.lineWidth = 1;
  const step = 100 * k;
  if (step > 8) {
    for (let gx = x + (((ox - x) % step) + step) % step; gx < x + w; gx += step) { ctx.beginPath(); ctx.moveTo(gx, y); ctx.lineTo(gx, y + h); ctx.stroke(); }
    for (let gy = y + (((oy - y) % step) + step) % step; gy < y + h; gy += step) { ctx.beginPath(); ctx.moveTo(x, gy); ctx.lineTo(x + w, gy); ctx.stroke(); }
  }
  ctx.strokeStyle = color; ctx.lineWidth = 2.5; ctx.lineJoin = 'round'; ctx.beginPath();
  pts.forEach((p, i) => { const [a, b] = P(p); if (i) ctx.lineTo(a, b); else ctx.moveTo(a, b); });
  ctx.stroke();
  const [sx, sy] = P(pts[0]), [ex, ey] = P(pts.at(-1));
  ctx.fillStyle = '#eef2f5'; ctx.beginPath(); ctx.arc(sx, sy, 5, 0, 7); ctx.fill();
  ctx.fillStyle = color; ctx.beginPath(); ctx.arc(ex, ey, 6, 0, 7); ctx.fill();
  ctx.fillStyle = '#93a1b0'; ctx.font = '11px system-ui, sans-serif'; ctx.textAlign = 'left';
  if (step > 8) ctx.fillText('1 m', x + 6, y + h - 6);
}

// ================================================================== immagine e PDF del report
const fileBase = (rep, cfg) => `${cfg.app === 'tod' ? 'overdrive' : 'ollie'}-${rep.name.replace(/[^\w-]+/g, '_')}-${rep.date.slice(0, 16).replace(/[:T]/g, '-')}`;

function wrapText(ctx, text, maxW) {
  const words = text.split(' '), lines = [];
  let cur = '';
  for (const w of words) { const tst = cur ? cur + ' ' + w : w; if (ctx.measureText(tst).width > maxW && cur) { lines.push(cur); cur = w; } else cur = tst; }
  if (cur) lines.push(cur);
  return lines;
}
/** disegna tutto il report su una tela larga 1080 px (per immagine e PDF) */
export function reportCanvas(rep, cfg) {
  const s = rep.summary, W = 1080, M = 48, list = History.list(cfg.app, rep.name);
  const c = document.createElement('canvas'); c.width = W; c.height = 3200;
  const color = css(rep.color || cfg.colors?.[0] || 'var(--accent)');
  const draw = () => {
    const ctx = c.getContext('2d');
    let y = M;
    ctx.fillStyle = '#0d1116'; ctx.fillRect(0, 0, W, c.height);
    ctx.fillStyle = '#eef2f5'; ctx.font = '800 44px system-ui, sans-serif'; ctx.textAlign = 'left';
    ctx.fillText(t(cfg.title), M, y + 40); y += 70;
    ctx.fillStyle = color; ctx.fillRect(M, y, 80, 6); y += 34;
    ctx.fillStyle = '#eef2f5'; ctx.font = '700 36px system-ui, sans-serif'; ctx.fillText(rep.name, M, y + 10); y += 44;
    ctx.fillStyle = '#93a1b0'; ctx.font = '24px system-ui, sans-serif';
    ctx.fillText(`${when(rep.date)} · ${kindText(rep)}`, M, y + 6); y += 40;
    const kp = [[dur(s.duration), t('durata')], rep.result?.position ? [`${rep.result.position}°`, t('posizione')] : null,
      rep.result?.time != null ? [num(rep.result.time) + ' s', t('tempo di gara')] : null,
      rep.kind === 'zen' && rep.result?.zen_pct != null ? [pct(rep.result.zen_pct), t('tempo nella fascia Zen')] : null,
      rep.kind === 'endurance' && rep.result?.score != null ? [cfg.enduranceText(rep.result), t('con un serbatoio')] : null,
      rep.kind === 'duel' ? [rep.result?.winner === 'tu' ? t('tu') : rep.result?.winner === 'IA' ? t('IA') : '—', t('vincitore')] : null, s.best_lap != null ? [num(s.best_lap) + ' s', t('giro migliore')] : null,
      [num(s.focus_mean), t('concentrazione media')], [num(s.relax_mean), t('calma media')], [pct(s.focus_high_pct), t('tempo concentrato')],
      [dur(s.focus_streak), t('serie più lunga')], s.hr_mean != null ? [Math.round(s.hr_mean) + ' bpm', t('battito medio')] : null,
      [num(s.control), t('controllo')], [pct(s.signal_pct), t('contatto buono')], rep.level ? [String(rep.level.after), t('livello')] : null,
      rep.path?.distance != null ? [num(rep.path.distance, 1) + ' m', t('strada percorsa')] : null].filter(Boolean);
    const cw = (W - 2 * M - 2 * 16) / 3;
    kp.forEach(([v, l], i) => {
      const x = M + (i % 3) * (cw + 16), yy = y + Math.floor(i / 3) * 112;
      ctx.fillStyle = '#151b22'; ctx.fillRect(x, yy, cw, 96);
      ctx.fillStyle = '#eef2f5'; ctx.font = '700 38px system-ui, sans-serif'; ctx.fillText(v, x + 18, yy + 50);
      ctx.fillStyle = '#93a1b0'; ctx.font = '21px system-ui, sans-serif'; ctx.fillText(l, x + 18, yy + 80);
    });
    y += Math.ceil(kp.length / 3) * 112 + 20;
    const tl = rep.timeline;
    if (tl) {
      ctx.fillStyle = '#93a1b0'; ctx.font = '600 22px system-ui, sans-serif'; ctx.fillText(t('Mente e velocità nel tempo').toUpperCase(), M, y + 20); y += 36;
      ctx.fillStyle = '#151b22'; ctx.fillRect(M, y, W - 2 * M, 340);
      chart(c, tl.t, [{ data: tl.agit, color: C.agit, width: 2, dash: [6, 6] }, { data: tl.relax, color: C.relax, width: 3 }, { data: tl.focus, color: C.focus, width: 3 }, { data: tl.speed, color, width: 4 }],
        { size: { x: M + 10, y: y + 10, w: W - 2 * M - 20, h: 320 }, fontPx: 18, yLabel: (v) => num(v, 1) });
      y += 352;
      ctx.font = '22px system-ui, sans-serif'; ctx.textAlign = 'left';
      let lx = M;
      for (const [col, lab] of [[C.focus, t('concentrazione')], [C.relax, t('calma')], [color, t('velocità')], [C.agit, t('agitazione')]]) {
        ctx.fillStyle = col; ctx.fillRect(lx, y + 4, 28, 6); ctx.fillStyle = '#93a1b0'; ctx.fillText(lab, lx + 36, y + 14); lx += 64 + ctx.measureText(lab).width;
      }
      y += 40;
    }
    if (rep.path?.pts?.length > 2) {
      ctx.fillStyle = '#93a1b0'; ctx.font = '600 22px system-ui, sans-serif'; ctx.textAlign = 'left'; ctx.fillText(t('Percorso').toUpperCase(), M, y + 20); y += 36;
      drawPath(ctx, rep.path.pts, M, y, W - 2 * M, 420, color); y += 440;
    }
    ctx.fillStyle = '#93a1b0'; ctx.font = '600 22px system-ui, sans-serif'; ctx.textAlign = 'left'; ctx.fillText(t('Cosa è successo').toUpperCase(), M, y + 20); y += 50;
    ctx.fillStyle = '#eef2f5'; ctx.font = '25px system-ui, sans-serif';
    for (const line of insights(rep, cfg, list)) {
      const ls = wrapText(ctx, line, W - 2 * M - 30);
      ctx.fillText('•', M, y); ls.forEach((l, i) => ctx.fillText(l, M + 30, y + i * 34));
      y += ls.length * 34 + 12;
    }
    y += 20;
    ctx.fillStyle = '#5b6878'; ctx.font = '20px system-ui, sans-serif'; ctx.fillText(t('Non è un dispositivo medico.'), M, y); y += M;
    return y;
  };
  const h = draw();
  c.height = Math.ceil(h); draw();   // seconda passata con l'altezza giusta
  return c;
}

/** PDF di una sola pagina con l'immagine del report (JPEG), senza librerie */
export function canvasPdf(c) {
  const jpg = atob(c.toDataURL('image/jpeg', 0.9).split(',')[1]);
  const img = new Uint8Array(jpg.length); for (let i = 0; i < jpg.length; i++) img[i] = jpg.charCodeAt(i);
  const pw = 595, ph = Math.round((c.height * pw) / c.width);
  const enc = new TextEncoder(), parts = [], offs = [];
  let len = 0;
  const push = (x) => { const b = typeof x === 'string' ? enc.encode(x) : x; parts.push(b); len += b.length; };
  const obj = (n, body, stream) => {
    offs[n] = len;
    push(`${n} 0 obj\n${body}\n`);
    if (stream) { push('stream\n'); push(stream); push('\nendstream\n'); }
    push('endobj\n');
  };
  push('%PDF-1.4\n');
  const content = `q ${pw} 0 0 ${ph} 0 0 cm /Im0 Do Q`;
  obj(1, '<< /Type /Catalog /Pages 2 0 R >>');
  obj(2, '<< /Type /Pages /Kids [3 0 R] /Count 1 >>');
  obj(3, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pw} ${ph}] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>`);
  obj(4, `<< /Type /XObject /Subtype /Image /Width ${c.width} /Height ${c.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${img.length} >>`, img);
  obj(5, `<< /Length ${content.length} >>`, content);
  const xref = len;
  push(`xref\n0 6\n0000000000 65535 f \n${[1, 2, 3, 4, 5].map((n) => String(offs[n]).padStart(10, '0') + ' 00000 n \n').join('')}`);
  push(`trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
  const out = new Uint8Array(len); let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return new Blob([out], { type: 'application/pdf' });
}
