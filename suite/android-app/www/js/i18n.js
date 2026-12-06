// Italiano / inglese per la pagina, i telefoni e tutti i giochi.
// Le stringhe nel codice restano in italiano: t('Testo') le traduce se la lingua è l'inglese.
const param = new URLSearchParams(location.search).get('lang');
let stored = null;
try { stored = localStorage.getItem('na_lang'); } catch { /* storage non disponibile */ }
const guess = (navigator.language || 'it').slice(0, 2).toLowerCase() === 'it' ? 'it' : 'en';
export const lang = (param || stored || guess) === 'en' ? 'en' : 'it';
if (param) try { localStorage.setItem('na_lang', lang); } catch { /* */ }
document.documentElement.lang = lang;

const dicts = [];
const missing = new Set();
/** aggiunge un dizionario { 'testo italiano': 'english text' } */
export function addDict(d) { dicts.push(d); compile(d); cache.clear(); }

// frasi con parti variabili: "Cartella {a} di {b}" riconosce anche "Cartella 2 di 3"
const patterns = [];
const cache = new Map();
const produced = new Set(); // testi già tradotti: non vanno ritradotti né segnati come mancanti
function compile(d) {
  for (const [k, v] of Object.entries(d)) {
    if (!k.includes('{')) continue;
    const names = [];
    const rx = k.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\\?\{(\w+)\\?\}/g, (m, n) => { names.push(n); return '(.+?)'; });
    if (names.length) patterns.push({ re: new RegExp('^' + rx + '$', 's'), names, v, lit: k.replace(/\{\w+\}/g, '').length });
  }
  // vince il modello più specifico (più testo fisso)
  patterns.sort((x, y) => y.lit - x.lit);
}

function lookup(s) {
  for (const d of dicts) if (Object.prototype.hasOwnProperty.call(d, s)) return d[s];
  if (cache.has(s)) return cache.get(s);
  let r = null;
  for (const p of patterns) {
    const m = s.match(p.re);
    if (!m) continue;
    const vals = {};
    p.names.forEach((n, i) => { vals[n] = lookup(m[i + 1]) ?? m[i + 1]; });
    r = p.v.replace(/\{(\w+)\}/g, (x, n) => (vals[n] != null ? vals[n] : x));
    break;
  }
  if (cache.size > 5000) cache.clear();
  cache.set(s, r);
  return r;
}

/** traduce una stringa italiana; {nome} viene sostituito con vars.nome */
export function t(s, vars) {
  let r = s;
  if (lang === 'en' && s && !produced.has(s) && !/^https?:/.test(s)) {
    const v = lookup(String(s));
    if (v != null) { r = v; if (produced.size > 5000) produced.clear(); produced.add(v); } else missing.add(s);
  }
  if (vars) r = String(r).replace(/\{(\w+)\}/g, (m, k) => (vars[k] != null ? vars[k] : m));
  return r;
}
/** sceglie il campo nella lingua giusta da un oggetto {it, en} (o lo restituisce se è una stringa) */
export const tr = (o) => (o && typeof o === 'object' ? (o[lang] ?? o.it ?? o.en) : o);

export function setLang(l) { try { localStorage.setItem('na_lang', l); } catch { /* */ } }

/** traduce gli elementi con data-i18n (testo), data-i18n-ph (placeholder), data-i18n-label (aria-label/alt) */
export function translateDOM(root = document) {
  root.querySelectorAll('[data-i18n]').forEach((el) => {
    if (!el.dataset.it) el.dataset.it = el.innerHTML.trim();
    el.innerHTML = t(el.dataset.it);
  });
  root.querySelectorAll('[data-i18n-ph]').forEach((el) => { el.placeholder = t(el.dataset.i18nPh); });
  root.querySelectorAll('[data-i18n-label]').forEach((el) => {
    const v = t(el.dataset.i18nLabel);
    if (el.tagName === 'IMG') el.alt = v; else el.setAttribute('aria-label', v);
  });
}

/** traduce da solo tutto il testo della pagina, anche quello aggiunto dopo (per i giochi fatti di HTML) */
export function autoTranslate(root = document.body) {
  if (lang !== 'en') return;
  const ATTR = ['placeholder', 'aria-label', 'alt', 'title'];
  const text = (node) => {
    const raw = node.nodeValue, k = raw.trim();
    if (!k || !/[A-Za-zÀ-ú]{2}/.test(k)) return;
    const v = t(k);
    if (v !== k) node.nodeValue = raw.replace(k, v);
  };
  const attrs = (el) => {
    for (const a of ATTR) {
      const k = el.getAttribute?.(a);
      if (k && /[A-Za-zÀ-ú]{2}/.test(k)) { const v = t(k); if (v !== k) el.setAttribute(a, v); }
    }
  };
  const walk = (n) => {
    if (n.nodeType === 3) text(n);
    else if (n.nodeType === 1 && n.tagName !== 'SCRIPT' && n.tagName !== 'STYLE') { attrs(n); n.childNodes.forEach(walk); }
  };
  walk(root);
  new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === 'characterData') text(m.target);
      else if (m.type === 'childList') m.addedNodes.forEach(walk);
      else if (m.type === 'attributes') attrs(m.target);
    }
  }).observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTR });
}

// per i test: frasi senza traduzione incontrate durante la partita
window.__i18nMissing = missing;
