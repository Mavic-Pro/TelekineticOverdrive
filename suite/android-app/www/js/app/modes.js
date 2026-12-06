// Modalità di gioco, uguali nei due giochi: Libera, Gara, Zen, Resistenza del focus.
// In più, solo per Overdrive con un giocatore: Duello contro l'IA (vedi overdrive/ai-driver.js).
// Qui ci sono le regole comuni (fascia Zen, serbatoio, classifica tra due giocatori); la guida vera è in ogni main.js.
import { clamp } from './ui.js';

export const MODES = ['drive', 'race', 'zen', 'endurance', 'duel'];
export const MODE_LABEL = { drive: 'Libera', race: 'Gara', zen: 'Zen', endurance: 'Resistenza del focus', duel: "Duello contro l'IA" };
export const MODE_HINT = {
  drive: 'Guida senza traguardo: quando vuoi premi "Fine e report" in basso.',
  race: '',   // diverso per i due giochi (vedi main.js)
  zen: 'Tieni la velocità dentro la fascia verde (dal 40% al 70% della velocità massima) fino alla fine del tempo. Punteggio: la percentuale di tempo dentro la fascia.',
  endurance: 'Il serbatoio si svuota col tempo, e più in fretta quando il segnale con cui acceleri è basso; la velocità cala col carburante. Quando è vuoto la partita finisce.',
  duel: "Sfida una macchinina guidata dall'IA: chi finisce prima i giri vince.",
};
export const ACCEL_LABEL = { focus: 'concentrazione', calm: 'calma' };
export const kindLabel = (k) => MODE_LABEL[k] || 'Libera';

// ------------------------------------------------------------------ Zen
export const ZEN_BAND = [0.4, 0.7];
export class ZenScore {
  constructor() { this.inside = 0; this.total = 0; this.now = false; }
  /** lvl = velocità attuale divisa per la velocità massima del giocatore (0-1) */
  add(lvl, dt) {
    this.total += dt;
    this.now = lvl >= ZEN_BAND[0] && lvl <= ZEN_BAND[1];
    if (this.now) this.inside += dt;
  }
  get pct() { return this.total > 0 ? (100 * this.inside) / this.total : 0; }
}

// ------------------------------------------------------------------ Resistenza del focus
/**
 * Serbatoio da 100: perde 0,6 al secondo col segnale alto (0,8 o più) e fino a 2,2 al secondo col segnale basso (0,3 o meno).
 * Il "segnale" è quello con cui acceleri: la concentrazione, oppure la calma se hai scelto "Accelera con: calma".
 * Senza segnale dalla fascia si svuota alla velocità massima.
 */
export const FUEL = { base: 0.6, extra: 1.6, lo: 0.3, hi: 0.8, minFactor: 0.3 };
export class Fuel {
  constructor() { this.v = 100; this.time = 0; }
  drain(signal, dt) {
    if (this.v <= 0) return 0;
    const good = signal == null ? 0 : clamp((signal - FUEL.lo) / (FUEL.hi - FUEL.lo));
    this.v = Math.max(0, this.v - (FUEL.base + FUEL.extra * (1 - good)) * dt);
    this.time += dt;
    return this.v;
  }
  get empty() { return this.v <= 0; }
  /** quanto della velocità resta: dal 100% col pieno al 30% a serbatoio quasi vuoto (0 se vuoto) */
  get factor() { return this.v <= 0 ? 0 : FUEL.minFactor + (1 - FUEL.minFactor) * (this.v / 100); }
}

// ------------------------------------------------------------------ chi vince
/**
 * items: [{ key, score }] (score null = non classificato). Restituisce Map key → posizione (1 = primo; pari merito = stessa posizione).
 * higher: true se vince il punteggio più alto.
 */
export function rank(items, higher = true) {
  const ok = items.filter((x) => x.score != null && Number.isFinite(x.score)).sort((a, b) => (higher ? b.score - a.score : a.score - b.score));
  const pos = new Map();
  ok.forEach((x, i) => { const prev = ok[i - 1]; pos.set(x.key, prev && Math.abs(prev.score - x.score) < 1e-9 ? pos.get(prev.key) : i + 1); });
  return pos;
}
/** testo del vincitore per la fine della partita a due: { text, names } */
export function winnerText(entries, t) {
  const first = entries.filter((e) => e.position === 1);
  if (!first.length) return t('Nessun vincitore');
  if (first.length > 1) return t('Pareggio!');
  return t('Vince {n}!', { n: first[0].name });
}

// ------------------------------------------------------------------ disegno della fascia Zen e del serbatoio nei cruscotti
export function modeMeterHTML(t) {
  return `<div class="mm mm-zen" hidden><p><span>${t('Fascia Zen')}</span><b class="mm-zen-pct">0%</b></p><i class="zen-bar"><i class="zen-band" style="left:${ZEN_BAND[0] * 100}%;width:${(ZEN_BAND[1] - ZEN_BAND[0]) * 100}%"></i><i class="zen-dot"></i></i></div>
    <div class="mm mm-fuel" hidden><p><span>${t('Carburante')}</span><b class="mm-fuel-v">100%</b></p><i class="bar-i fuel"><i class="mm-fuel-bar" style="width:100%"></i></i><p class="mm-fuel-score"></p></div>`;
}
/** aggiorna i misuratori della modalità nel cruscotto el */
export function updateModeMeter(el, mode, { lvl = 0, zen = null, fuel = null, scoreText = '' }) {
  const z = el.querySelector('.mm-zen'), f = el.querySelector('.mm-fuel');
  if (!z || !f) return;
  z.hidden = mode !== 'zen'; f.hidden = mode !== 'endurance';
  if (mode === 'zen') {
    el.querySelector('.zen-dot').style.left = Math.round(clamp(lvl, 0, 1) * 100) + '%';
    el.querySelector('.zen-dot').classList.toggle('in', lvl >= ZEN_BAND[0] && lvl <= ZEN_BAND[1]);
    el.querySelector('.mm-zen-pct').textContent = zen ? Math.round(zen.pct) + '%' : '—';
  }
  if (mode === 'endurance') {
    const v = fuel ? fuel.v : 100;
    el.querySelector('.mm-fuel-v').textContent = Math.ceil(v) + '%';
    const bar = el.querySelector('.mm-fuel-bar');
    bar.style.width = v + '%'; bar.style.background = v > 50 ? '#4ade80' : v > 20 ? '#fbbf24' : '#ef4444';
    el.querySelector('.mm-fuel-score').textContent = scoreText;
  }
}
