// Pezzi d'interfaccia comuni alle due app: schermate, schede dei giocatori, comandi touch del simulatore.
import { t } from '../i18n.js';
import { onBackButton } from './native.js';

export const $ = (s, root = document) => root.querySelector(s);
export const $$ = (s, root = document) => [...root.querySelectorAll(s)];
export const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));

// ---------------------------------------------------------------- impostazioni salvate
export function store(key, defaults) {
  let data = { ...defaults };
  try { Object.assign(data, JSON.parse(localStorage.getItem(key) || '{}')); } catch { /* */ }
  return new Proxy(data, {
    set(o, k, v) { o[k] = v; try { localStorage.setItem(key, JSON.stringify(o)); } catch { /* */ } return true; },
  });
}

// ---------------------------------------------------------------- schermate
const listeners = [];
export function onScreen(fn) { listeners.push(fn); }
export function go(name) {
  for (const s of $$('[data-screen]')) s.hidden = s.dataset.screen !== name;
  document.body.dataset.at = name;
  listeners.forEach((fn) => fn(name));
  window.scrollTo(0, 0);
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-go]');
  if (b) { e.preventDefault(); go(b.dataset.go); }
});
// tasto Indietro di Android (o del browser): da una schermata torna alla home del gioco,
// dalla home del gioco torna alla scelta del gioco (onHomeBack)
let homeBack = null;
export function onHomeBack(fn) { homeBack = fn; }
function back() {
  const at = document.body.dataset.at;
  if (at && at !== 'home') { go('home'); return true; }
  homeBack?.();
  return false;
}
if (!onBackButton(back)) {
  window.addEventListener('popstate', () => { if (back()) history.pushState(null, ''); });
  history.pushState(null, '');
}

// ---------------------------------------------------------------- scheda di un giocatore
/**
 * slot: { i, hb (Headband), name, enabled, robot: { label, status(), connected(), simulated(), useSim(on), connect(all) } }
 * Il numero di giocatori si sceglie nella home del gioco: qui la scheda del giocatore 2 si vede solo se gioca.
 */
export function playerCard(slot, onChange) {
  const el = document.createElement('article');
  el.className = 'pcard';
  el.style.setProperty('--c', slot.i ? 'var(--p2)' : 'var(--p1)');
  el.innerHTML = `
    <header>
      <input class="pname" maxlength="16" aria-label="${t('Nome')}">

    </header>
    <div class="pbody">
      <section>
        <h3>${t('Fascia')}</h3>
        <p class="st st-band"></p>
        <div class="btns">
          <button class="btn b-muse">${t('Collega il Muse')}</button>
          <button class="btn ghost b-sim">${t('Simulatore')}</button>
          <button class="btn ghost b-cal">${t('Calibra (1 minuto)')}</button>
        </div>
        <p class="st st-cal"></p>
      </section>
      <section>
        <h3>${slot.robot.label}</h3>
        <p class="st st-robot"></p>
        <div class="btns">
          <button class="btn b-robot">${t('Collega')}</button>
          <button class="btn ghost b-rsim">${t('Simulatore')}</button>
          <button class="btn link b-all">${t('Non lo trovo')}</button>
        </div>
      </section>
    </div>`;
  const hb = slot.hb;
  const name = $('.pname', el);
  name.value = slot.name;
  name.oninput = () => { onChange(name.value.trim() || slot.name); render(); };
  $('.b-muse', el).onclick = async () => { $('.st-band', el).textContent = t('scegli la fascia nell\'elenco...'); await hb.connect(); render(); };
  $('.b-sim', el).onclick = () => { hb.useSim(!hb.wantSim); render(); };
  $('.b-cal', el).onclick = () => { if (hb.calibrating) hb.cancelCalibration(); else hb.calibrate(); render(); };
  $('.b-robot', el).onclick = async () => { await slot.robot.connect(false); render(); };
  $('.b-all', el).onclick = async () => { await slot.robot.connect(true); render(); };
  $('.b-rsim', el).onclick = () => { slot.robot.useSim(!slot.robot.simulated()); onChange(); render(); };
  function render() {
    el.hidden = slot.i > 0 && !slot.enabled;
    $('.st-band', el).textContent = hb.status();
    $('.b-sim', el).classList.toggle('on', hb.wantSim);
    $('.b-cal', el).textContent = hb.calibrating ? t('Annulla la calibrazione') : t('Calibra (1 minuto)');
    $('.b-cal', el).disabled = !hb.active && !hb.calibrating;
    const p = hb.progress;
    $('.st-cal', el).textContent = hb.calibrating && p && p.title
      ? `${t('Calibrazione')} ${p.index + 1}/${p.phases.length} · ${t(p.title)}: ${t(p.instructions)} (${Math.ceil(p.duration - p.elapsed)} s)`
      : hb.note;
    $('.st-robot', el).textContent = slot.robot.status();
    $('.b-robot', el).disabled = slot.robot.connected() && !slot.robot.simulated();
    $('.b-rsim', el).classList.toggle('on', slot.robot.simulated());
    if (document.activeElement !== name && name.value !== slot.name) name.value = slot.name;

  }
  hb.onchange = render;
  render();
  el.render = render;
  return el;
}

// ---------------------------------------------------------------- comandi touch del simulatore
/** pulsanti da tenere premuti (stato) o da toccare (gesti), per provare senza fascia anche sul telefono */
export function simPad(hb) {
  const el = document.createElement('div');
  el.className = 'simpad';
  const held = new Set();
  const HOLD = { focus: { focus: 0.85, relax: 0.3 }, calm: { relax: 0.92, focus: 0.15 }, left: { head_roll_deg: -25 }, right: { head_roll_deg: 25 }, jaw: { jaw_clench: true } };
  const push = () => { const st = { focus: 0.4, relax: 0.5, jaw_clench: false, head_roll_deg: 0 }; for (const k of held) Object.assign(st, HOLD[k]); hb.sim(st); };
  const B = [['focus', t('Concentrato')], ['calm', t('Calmo')], ['left', '◀'], ['right', '▶'], ['jaw', t('Denti')], ['nod', t('Sì')], ['double_blink', t('Doppio blink')]];
  for (const [k, label] of B) {
    const b = document.createElement('button');
    b.className = 'sp'; b.textContent = label; b.dataset.k = k;
    if (HOLD[k]) {
      b.addEventListener('pointerdown', (e) => { e.preventDefault(); held.add(k); b.classList.add('on'); push(); });
      for (const ev of ['pointerup', 'pointercancel', 'pointerleave']) b.addEventListener(ev, () => { if (held.delete(k)) { b.classList.remove('on'); push(); } });
    } else b.addEventListener('pointerdown', (e) => { e.preventDefault(); hb.simAction(k); });
    el.appendChild(b);
  }
  return el;
}

/** colore da verde (calmo) a rosso (agitato) */
export function stateColor(ar) {
  const h = 120 * (1 - clamp((ar - 0.15) / 0.6));
  const s = 1, l = 0.5, a = s * Math.min(l, 1 - l);
  const f = (n) => { const k = (n + h / 30) % 12; return Math.round((l - a * Math.max(-1, Math.min(k - 3, Math.min(9 - k, 1)))) * 255); };
  return [f(0), f(8), f(4)];
}

/** agitazione 0-1 rispetto ai primi 8 secondi: battito che sale, mascella, calo del relax */
export class Agitation {
  constructor() { this.t = 0; this.base = null; this.v = 0.2; }
  update(m, dt) {
    this.t += dt;
    if (!m) return this.v;
    if (this.t < 8) {
      if (!this.base) this.base = { hr: m.hr ?? null, relax: m.relax ?? 0.5 };
      else { if (this.base.hr == null) this.base.hr = m.hr ?? null; this.base.relax = this.base.relax * 0.9 + (m.relax ?? 0.5) * 0.1; }
    }
    const b = this.base || { hr: null, relax: 0.5 };
    let a = 0.15;
    if (m.hr != null && b.hr != null) a += clamp((m.hr - b.hr) / 12, -0.3, 1) * 0.45;
    if (m.jaw) a += 0.2;
    a += clamp((b.relax - (m.relax ?? 0.5)) * 1.2, -0.2, 0.6) * 0.3;
    this.v += (clamp(a) - this.v) * Math.min(1, dt * 2.5);
    return this.v;
  }
}
