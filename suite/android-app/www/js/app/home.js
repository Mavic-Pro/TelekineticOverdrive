// Home di un gioco, uguale per Ollie e Overdrive: 1 o 2 giocatori → "Cerca e collega" (fasce e robot in automatico)
// → modalità → Gioca. Tutto il resto sta in "Opzioni avanzate" (chiuso all'inizio).
import { t } from '../i18n.js';
import { $, $$, go, onScreen } from './ui.js';
import { canScan, scanDevices, deviceFromId } from './native.js';
import { MODE_LABEL, MODE_HINT } from './modes.js';

const MUSE_UUID = '0000fe8d-0000-1000-8000-00805f9b34fb';
export const isMuseAdvert = (d) => /^muse/i.test(d.name || '') || (d.uuids || []).includes(MUSE_UUID);

/**
 * cfg: { S (impostazioni salvate), slots, robot: { one, many, thing, notFound, notConnected, isAdvert(d) }, raceHint, rename(s, name), onPlayers(), onAccel(a) }
 * Ogni slot ha: i, name, enabled, hb (Headband), robot: { label, connected(), simulated(), id(), useSim(on), connect(all, device) }
 */
/** cfg.onScan(cars): dopo ogni ricerca, i robot trovati (per l'avversaria IA del duello) */
export function setupHome(cfg) {
  const { S, slots, robot } = cfg;
  const active = () => slots.filter((s) => s.enabled);
  const pname = (s) => s.name || t('Giocatore {n}', { n: s.i + 1 });
  let busy = false, tried = false;   // tried: la ricerca è già stata fatta (prima non propongo alternative)

  // ---------------------------------------------------------------- quanti giocatori
  function setPlayers(n) {
    slots[1].enabled = n === 2; S.two = n === 2;
    $$('#np [data-np]').forEach((b) => b.classList.toggle('on', +b.dataset.np === n));
    $$('.p2only').forEach((x) => { x.hidden = n !== 2; });
    $$('.p1only').forEach((x) => { x.hidden = n !== 1; });
    // le modalità solo per un giocatore (Duello contro l'IA) spariscono con due giocatori
    $$('#modes [data-solo]').forEach((b) => { b.hidden = n !== 1; });
    if (n !== 1 && $(`#modes [data-mode="${S.gameMode}"]`)?.hasAttribute('data-solo')) setMode('race');
    $('#connect').textContent = t(n === 2 ? 'Cerca e collega fasce e {r}' : 'Cerca e collega fascia e {r}', { r: t(robot.one) });
    cfg.onPlayers?.();
    render();
  }
  $$('#np [data-np]').forEach((b) => { b.onclick = () => setPlayers(+b.dataset.np); });

  // ---------------------------------------------------------------- modalità e "accelera con"
  function setMode(m) {
    S.gameMode = m;
    $$('#modes [data-mode]').forEach((b) => b.classList.toggle('on', b.dataset.mode === m));
    $('#mode-desc').textContent = t(m === 'race' ? cfg.raceHint : MODE_HINT[m]);
  }
  $$('#modes [data-mode]').forEach((b) => { b.onclick = () => setMode(b.dataset.mode); });
  function setAccel(a) {
    S.accel = a;
    $$('#accel [data-accel]').forEach((b) => b.classList.toggle('on', b.dataset.accel === a));
    cfg.onAccel?.(a);
  }
  $$('#accel [data-accel]').forEach((b) => { b.onclick = () => setAccel(b.dataset.accel); });

  // ---------------------------------------------------------------- registro della ricerca
  const logBox = $('#conn-log'), offer = $('#conn-offer');
  function log(text, cls = '') { const li = document.createElement('li'); li.textContent = text; if (cls) li.className = cls; logBox.appendChild(li); logBox.hidden = false; return li; }

  /** indirizzi già usati dagli altri giocatori (così ognuno ha il suo dispositivo) */
  function takenBy(other, kind) {
    const ids = new Set();
    for (const s of slots) if (s !== other) { const id = kind === 'band' ? s.hb.id : s.robot.id(); if (id) ids.add(id); }
    return ids;
  }
  const missing = () => active().flatMap((s) => [!s.hb.active ? { s, kind: 'band' } : null, !s.robot.connected() ? { s, kind: 'robot' } : null]).filter(Boolean);
  const what = (kind) => (kind === 'band' ? t('la fascia') : t(robot.thing));

  async function connectOne(s, kind, dev) {
    const li = log(t('{p}: collego {n}...', { p: pname(s), n: dev ? dev.name || dev.id : what(kind) }));
    let ok = false;
    const d = dev ? deviceFromId(dev.id, dev.name) : null;
    if (d) d.onRetry = (n, e) => { li.textContent = t('{p}: {n} non risponde ({e}), riprovo ({i}/3)...', { p: pname(s), n: dev.name || dev.id, e: e?.message || e, i: n + 1 }); };
    if (kind === 'band') ok = await s.hb.connect(d);
    else { await s.robot.connect(false, d); ok = s.robot.connected(); }
    // nel browser si sceglie dall'elenco: se è lo stesso dispositivo dell'altro giocatore, lo rifiuto
    if (ok && !dev) {
      const id = kind === 'band' ? s.hb.id : s.robot.id();
      if (id && takenBy(s, kind).has(id)) {
        li.textContent = t('{p}: quel dispositivo è già dell\'altro giocatore, scegline un altro.', { p: pname(s) }); li.className = 'bad';
        if (kind === 'band') s.hb.engine.useSimulator(); else s.robot.disconnect?.();
        if (kind === 'band') s.hb.wantSim = false;
        return false;
      }
    }
    li.textContent = ok ? `✓ ${pname(s)}: ${kind === 'band' ? s.hb.status() : s.robot.status()}` : `✗ ${pname(s)}: ${kind === 'band' ? t('fascia non collegata') : t(robot.notConnected)} (${kind === 'band' ? s.hb.status() : s.robot.status()})`;
    li.className = ok ? 'ok' : 'bad';
    return ok;
  }

  async function connectAll() {
    if (busy) return;
    busy = true; tried = true; logBox.innerHTML = ''; offer.innerHTML = '';
    $('#connect').disabled = true;
    try {
      const need = missing();
      if (!need.length) { log(t('Tutto collegato: premi Gioca.'), 'ok'); return; }
      if (canScan()) {
        const sec = 7;
        const li = log(t('Cerco fasce Muse e {r} qui vicino ({s} s)...', { r: t(robot.many), s: sec }));
        let found = [];
        try {
          found = await scanDevices(sec * 1000, (d) => {
            if (isMuseAdvert(d)) log(t('Trovata la fascia {n}', { n: d.name || d.id }));
            else if (robot.isAdvert(d)) log(t('Trovato: {n}', { n: d.name || d.id }));
          });
        } catch (e) { log(t('Ricerca non riuscita: {e}. Controlla che il Bluetooth sia acceso e che l\'app abbia il permesso "Dispositivi nelle vicinanze".', { e: e?.message || e }), 'bad'); }
        const pools = { band: found.filter(isMuseAdvert), robot: found.filter((d) => !isMuseAdvert(d) && robot.isAdvert(d)) };
        log(t('Ricerca finita: {a} fasce e {b} {r}.', { a: pools.band.length, b: pools.robot.length, r: t(robot.many) }));
        cfg.onScan?.(pools.robot);
        void li;
        // gli indirizzi scelti a mano in "Opzioni avanzate" sono riservati a quel giocatore
        const used = new Set(), reserved = (s, kind) => new Set(active().filter((x) => x !== s).map((x) => String(S.addr?.[x.i]?.[kind] || '').trim().toUpperCase()).filter(Boolean));
        for (const { s, kind } of need) {
          const want = String(S.addr?.[s.i]?.[kind] || '').trim().toUpperCase();
          const taken = takenBy(s, kind);
          let dev = null;
          if (want) {
            dev = pools[kind].find((d) => d.id.toUpperCase() === want) || null;
            if (!dev) { log(t('{p}: l\'indirizzo {a} scelto in "Opzioni avanzate" non è stato trovato.', { p: pname(s), a: want }), 'bad'); continue; }
          } else { const res = reserved(s, kind); dev = pools[kind].find((d) => !used.has(d.id) && !taken.has(d.id) && !res.has(d.id.toUpperCase())) || null; }
          if (!dev) { log(kind === 'band' ? t('{p}: non ho trovato una fascia libera.', { p: pname(s) }) : t(robot.notFound, { p: pname(s) }), 'bad'); continue; }
          used.add(dev.id);
          await connectOne(s, kind, dev);
        }
      } else if (navigator.bluetooth) {
        // Chrome sul computer: niente ricerca automatica, ogni dispositivo si sceglie dall'elenco con un tocco
        log(t('In questo browser ogni dispositivo si sceglie da un elenco: tocca i pulsanti qui sotto, uno alla volta.'));
      } else {
        log(t('Qui il Bluetooth non c\'è (serve l\'app Android o Chrome): puoi giocare col simulatore.'), 'bad');
      }
    } finally {
      busy = false; $('#connect').disabled = false;
      renderOffer(); render();
    }
  }
  $('#connect').onclick = connectAll;

  /** pulsanti per quello che manca: scelta manuale (Chrome), simulatore, nuova ricerca */
  function renderOffer() {
    offer.innerHTML = '';
    const need = missing();
    if (!need.length || !tried) return;
    const btn = (label, cls, fn) => { const b = document.createElement('button'); b.className = 'btn ' + cls; b.textContent = label; b.onclick = fn; offer.appendChild(b); return b; };
    if (!canScan() && navigator.bluetooth) {
      const { s, kind } = need[0];
      btn(t('{p}: scegli {w} dall\'elenco', { p: pname(s), w: what(kind) }), '', async () => { await connectOne(s, kind, null); renderOffer(); render(); });
    }
    for (const { s, kind } of need) {
      btn(kind === 'band' ? t('{p}: usa la fascia simulata', { p: pname(s) }) : t('{p}: usa {r}', { p: pname(s), r: t(robot.sim) }), 'ghost', () => {
        if (kind === 'band') s.hb.useSim(true); else s.robot.useSim(true);
        log(kind === 'band' ? t('{p}: fascia simulata (comandi sullo schermo durante il gioco).', { p: pname(s) }) : `${pname(s)}: ${t(robot.sim)}.`, 'ok');
        renderOffer(); render();
      });
    }
    if (need.length > 1) btn(t('Usa il simulatore per tutto quello che manca'), 'ghost', () => { useSimForMissing(); });
    if (canScan()) btn(t('Cerca di nuovo'), 'link', connectAll);
  }
  function useSimForMissing() {
    for (const { s, kind } of missing()) { if (kind === 'band') s.hb.useSim(true); else s.robot.useSim(true); }
    log(t('Simulatore attivo per quello che mancava.'), 'ok');
    renderOffer(); render();
  }
  $('#try-sim').onclick = (e) => { e.preventDefault(); useSimForMissing(); };

  // ---------------------------------------------------------------- stato e pulsante Gioca
  function render() {
    const box = $('#conn-status');
    box.innerHTML = active().map((s) => {
      const b = s.hb.active, r = s.robot.connected();
      const bandTxt = b ? t('Fascia') + ': ' + s.hb.status() + (s.hb.id ? ` · ${s.hb.id}` : '') : t('fascia da collegare');
      const robTxt = r ? s.robot.label + ': ' + s.robot.status() + (s.robot.id() ? ` · ${s.robot.id()}` : '') : t('{r} da collegare', { r: t(robot.one) });
      return `<div class="pst" style="--c:${s.i ? 'var(--p2)' : 'var(--p1)'}"><b>${esc(pname(s))}</b><span class="${b ? 'ok' : 'bad'}">${b ? '✓' : '✗'} ${esc(bandTxt)}</span><span class="${r ? 'ok' : 'bad'}">${r ? '✓' : '✗'} ${esc(robTxt)}</span></div>`;
    }).join('');
    const ready = !missing().length;
    $('#playBtn').disabled = !ready;
    $('#play-why').textContent = ready ? '' : t('Per giocare collega prima fascia e {r} di ogni giocatore con il pulsante "Cerca e collega" qui sopra, oppure usa il simulatore.', { r: t(robot.one) });
  }
  const esc = (x) => String(x ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  setInterval(() => { if (document.body.dataset.at === 'home' && !busy) render(); }, 700);
  onScreen((name) => { if (name === 'home') { render(); if (!busy) renderOffer(); } });
  $('#playBtn').onclick = () => go('play');

  // ---------------------------------------------------------------- opzioni avanzate: nomi e indirizzi
  S.addr ||= [{ band: '', robot: '' }, { band: '', robot: '' }];
  for (const s of slots) {
    const n = $(`#name${s.i}`);
    n.value = s.name;
    n.oninput = () => { cfg.rename(s, n.value.trim() || t('Giocatore {n}', { n: s.i + 1 })); render(); };
    for (const kind of ['band', 'robot']) {
      const a = $(`#addr${s.i}${kind}`);
      a.value = S.addr[s.i]?.[kind] || '';
      a.onchange = () => { const v = S.addr.map((x) => ({ ...x })); v[s.i][kind] = a.value.trim(); S.addr = v; };
    }
  }
  const syncNames = () => { for (const s of slots) { const n = $(`#name${s.i}`); if (document.activeElement !== n) n.value = s.name; } };
  onScreen((name) => { if (name === 'home') syncNames(); });

  setPlayers(S.two ? 2 : 1);
  setMode(MODE_LABEL[S.gameMode] && $(`#modes [data-mode="${S.gameMode}"]`) && !(S.two && S.gameMode === 'duel') ? S.gameMode : 'drive');
  setAccel(S.accel === 'calm' ? 'calm' : 'focus');
  return { render, active };
}
