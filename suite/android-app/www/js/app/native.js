// Ponte tra il codice del browser e Android.
// Nell'app (Capacitor) la WebView di Android non ha il Web Bluetooth: qui lo "ricostruisco" sopra il plugin nativo
// @capacitor-community/bluetooth-le, con le stesse funzioni che usano muse-ble.js, sphero.js e anki.js
// (requestDevice, gatt.connect, getPrimaryService, getCharacteristic, startNotifications, writeValue...).
// Nel browser (Chrome) non tocca niente: si usa il Web Bluetooth vero.

const N = window.NativeBle;
export const isNative = !!N?.Capacitor?.isNativePlatform?.();
const full = (u) => (typeof u === 'number' ? N.numberToUUID(u) : String(u).toLowerCase());
const toDV = (v) => (v instanceof DataView ? v : v instanceof ArrayBuffer ? new DataView(v) : new DataView(v.buffer, v.byteOffset, v.byteLength));

class Char {
  constructor(dev, svc, uuid, props = {}) { this.dev = dev; this.svc = svc; this.uuid = uuid; this.props = props || {}; this.value = null; this.listeners = []; }
  addEventListener(type, fn) { if (type === 'characteristicvaluechanged') this.listeners.push(fn); }
  removeEventListener(type, fn) { this.listeners = this.listeners.filter((f) => f !== fn); }
  async startNotifications() {
    await N.BleClient.startNotifications(this.dev.id, this.svc, this.uuid, (dv) => {
      this.value = dv;
      for (const fn of this.listeners) fn({ target: this });
    });
    return this;
  }
  async stopNotifications() { await N.BleClient.stopNotifications(this.dev.id, this.svc, this.uuid); return this; }
  // come il Web Bluetooth: con risposta se la caratteristica la prevede, altrimenti senza
  // (chiedere una risposta a chi non la dà fa restare appesa la scrittura fino al timeout)
  writeValue(v) {
    const p = this.props;
    if (p.writeWithoutResponse && !p.write) return this.writeValueWithoutResponse(v);
    return N.BleClient.write(this.dev.id, this.svc, this.uuid, toDV(v));
  }
  writeValueWithResponse(v) { return this.writeValue(v); }
  writeValueWithoutResponse(v) { return N.BleClient.writeWithoutResponse(this.dev.id, this.svc, this.uuid, toDV(v)); }
}

class Service {
  constructor(dev, info) { this.dev = dev; this.uuid = info.uuid; this.chars = new Map(info.characteristics.map((c) => [c.uuid.toLowerCase(), c.properties || {}])); }
  async getCharacteristic(uuid) {
    const u = full(uuid);
    // come il Web Bluetooth: se la caratteristica non c'è, errore (così il Muse 2016 senza PPG viene riconosciuto)
    if (!this.chars.has(u)) throw new DOMException(`Caratteristica ${u} assente`, 'NotFoundError');
    return new Char(this.dev, this.uuid, u, this.chars.get(u));
  }
}

class Device {
  constructor(id, name) {
    this.id = id; this.name = name || ''; this.listeners = []; this.services = null;
    const dev = this;
    this.gatt = {
      connected: false,
      async connect() {
        // il primo tentativo spesso scade ("Connection timeout"), soprattutto subito dopo la ricerca:
        // tempo più lungo e fino a tre tentativi
        const lost = () => { dev.gatt.connected = false; dev.listeners.forEach((fn) => fn({ target: dev })); };
        let err = null;
        for (let i = 1; i <= CONNECT_TRIES; i++) {
          try { await N.BleClient.connect(dev.id, lost, { timeout: CONNECT_MS }); err = null; break; } catch (e) {
            err = e;
            try { await N.BleClient.disconnect(dev.id); } catch { /* */ }
            dev.onRetry?.(i, e);
            if (i < CONNECT_TRIES) await sleep(1500);
          }
        }
        if (err) throw new Error(`${dev.name || dev.id}: non risponde dopo ${CONNECT_TRIES} tentativi (${err?.message || err})`);
        dev.gatt.connected = true;
        dev.services = null;
        return dev.gatt;
      },
      disconnect() { N.BleClient.disconnect(dev.id).catch(() => {}); dev.gatt.connected = false; },
      async getPrimaryService(uuid) {
        const u = full(uuid);
        dev.services ||= await N.BleClient.getServices(dev.id);
        const s = dev.services.find((x) => x.uuid.toLowerCase() === u);
        if (!s) throw new DOMException(`Servizio ${u} assente`, 'NotFoundError');
        return new Service(dev, s);
      },
    };
  }
  addEventListener(type, fn) { if (type === 'gattserverdisconnected') this.listeners.push(fn); }
}

const CONNECT_MS = 20000, CONNECT_TRIES = 3;
const sleep = (ms) => new Promise((res) => setTimeout(res, ms));

let ready = null;
const init = () => (ready ||= N.BleClient.initialize({ androidNeverForLocation: true }));
if (isNative) {
  const bluetooth = {
    async getAvailability() { return true; },
    async requestDevice(opts = {}) {
      await init();
      const filters = opts.filters || [];
      const q = { optionalServices: [...new Set([...(opts.optionalServices || []), ...filters.flatMap((f) => f.services || [])])].map(full) };
      const services = filters.flatMap((f) => f.services || []).map(full);
      if (services.length && !opts.acceptAllDevices) q.services = services;
      const prefixes = filters.map((f) => f.namePrefix).filter(Boolean);
      if (prefixes.length === 1 && !opts.acceptAllDevices) q.namePrefix = prefixes[0];
      const d = await N.BleClient.requestDevice(q);
      return new Device(d.deviceId, d.name);
    },
  };
  Object.defineProperty(navigator, 'bluetooth', { value: bluetooth, configurable: true });
}

// ---------------------------------------------------------------- ricerca automatica
/** si può cercare da soli i dispositivi vicini (senza l'elenco da cui scegliere)? Solo nell'app Android */
export const canScan = () => isNative;
/** un dispositivo trovato dalla ricerca, con la stessa interfaccia del Web Bluetooth */
export const deviceFromId = (id, name) => new Device(id, name);
/**
 * cerca per ms millisecondi i dispositivi Bluetooth LE vicini; onFound({ id, name, uuids, rssi }) per ognuno.
 * Restituisce l'elenco (vuoto se il Bluetooth è spento o il permesso è negato: l'errore va in .error)
 */
export async function scanDevices(ms = 7000, onFound = () => {}) {
  const seen = new Map();
  if (!isNative) return [];
  await init();
  // allowDuplicates: true perché molti robot (l'Ollie per primo) mettono il nome solo nella "scan response":
  // il primo annuncio arriva senza nome e senza servizi, e con i duplicati spenti non ne arriverebbero altri
  await N.BleClient.requestLEScan({ allowDuplicates: true }, (r) => {
    const d = r?.device;
    if (!d?.deviceId) return;
    const name = d.name || r.localName || '', uuids = (r.uuids || []).map((u) => String(u).toLowerCase());
    const old = seen.get(d.deviceId);
    if (old) {
      let changed = false;
      if (!old.name && name) { old.name = name; changed = true; }
      for (const u of uuids) if (!old.uuids.includes(u)) { old.uuids.push(u); changed = true; }
      if (r.rssi != null) old.rssi = Math.max(old.rssi, r.rssi);
      if (changed) onFound(old);
      return;
    }
    const x = { id: d.deviceId, name, uuids, rssi: r.rssi ?? -100 };
    seen.set(d.deviceId, x); onFound(x);
  });
  await sleep(ms);
  try { await N.BleClient.stopLEScan(); } catch { /* */ }
  await sleep(600);    // alcuni telefoni non riescono a collegarsi nell'istante in cui la ricerca si ferma
  return [...seen.values()].sort((a, b) => b.rssi - a.rssi);
}

// ---------------------------------------------------------------- tasto Indietro di Android
/** fn() viene chiamata quando si preme Indietro (nell'app); nel browser si usa la cronologia (vedi ui.js) */
export function onBackButton(fn) {
  if (isNative && N.App) { N.App.addListener('backButton', () => fn()); return true; }
  return false;
}

/** schermo sempre acceso mentre si guida */
let lock = null;
export async function keepAwake(on) {
  try {
    if (isNative) { await (on ? N.KeepAwake.keepAwake() : N.KeepAwake.allowSleep()); return; }
    if (on && 'wakeLock' in navigator) lock = await navigator.wakeLock.request('screen');
    else if (!on && lock) { await lock.release(); lock = null; }
  } catch { /* non indispensabile */ }
}

/**
 * Salva un file e apre il menu "Condividi" di Android (WhatsApp, Drive, email...).
 * data: stringa (testo) oppure Blob (immagine, PDF). Nel browser lo scarica.
 */
export async function shareFile(name, data, type = 'application/octet-stream', title = name) {
  if (isNative) {
    const isText = typeof data === 'string';
    const payload = isText ? data : await blobToBase64(data);
    const res = await N.Filesystem.writeFile({ path: name, data: payload, directory: N.Directory.Cache, ...(isText ? { encoding: N.Encoding.UTF8 } : {}) });
    await N.Share.share({ title, files: [res.uri] });
    return true;
  }
  const blob = typeof data === 'string' ? new Blob([data], { type }) : data;
  const file = typeof File === 'function' ? new File([blob], name, { type }) : null;
  try { if (file && navigator.canShare?.({ files: [file] })) { await navigator.share({ files: [file], title }); return true; } } catch { /* annullata */ }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  return true;
}
function blobToBase64(blob) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result).split(',')[1]); r.onerror = rej; r.readAsDataURL(blob); });
}

/** sceglie un file dal telefono (per il ripristino del backup) e ne restituisce il testo */
export function pickTextFile(accept = '.json,application/json') {
  return new Promise((resolve) => {
    const inp = document.createElement('input');
    inp.type = 'file'; inp.accept = accept; inp.style.display = 'none';
    inp.onchange = async () => { const f = inp.files?.[0]; resolve(f ? await f.text() : null); inp.remove(); };
    document.body.appendChild(inp); inp.click();
  });
}

// ---------------------------------------------------------------- telecronaca vocale
let lastSaid = '', lastSaidT = 0;
export const voice = {
  on: false, lang: 'it-IT',
  say(text, { force = false } = {}) {
    if (!this.on || !text) return;
    const now = performance.now();
    if (!force && text === lastSaid && now - lastSaidT < 4000) return;   // niente ripetizioni a raffica
    lastSaid = text; lastSaidT = now;
    try {
      if (isNative && N.TextToSpeech) { N.TextToSpeech.speak({ text, lang: this.lang, rate: 1.05, category: 'ambient' }).catch(() => {}); return; }
      if ('speechSynthesis' in window) {
        const u = new SpeechSynthesisUtterance(text); u.lang = this.lang; u.rate = 1.05;
        speechSynthesis.cancel(); speechSynthesis.speak(u);
      }
    } catch { /* la voce non è indispensabile */ }
  },
};
