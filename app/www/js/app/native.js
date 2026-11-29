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
  constructor(dev, svc, uuid) { this.dev = dev; this.svc = svc; this.uuid = uuid; this.value = null; this.listeners = []; }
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
  writeValue(v) { return N.BleClient.write(this.dev.id, this.svc, this.uuid, toDV(v)); }
  writeValueWithResponse(v) { return this.writeValue(v); }
  writeValueWithoutResponse(v) { return N.BleClient.writeWithoutResponse(this.dev.id, this.svc, this.uuid, toDV(v)); }
}

class Service {
  constructor(dev, info) { this.dev = dev; this.uuid = info.uuid; this.chars = new Set(info.characteristics.map((c) => c.uuid.toLowerCase())); }
  async getCharacteristic(uuid) {
    const u = full(uuid);
    // come il Web Bluetooth: se la caratteristica non c'è, errore (così il Muse 2016 senza PPG viene riconosciuto)
    if (!this.chars.has(u)) throw new DOMException(`Caratteristica ${u} assente`, 'NotFoundError');
    return new Char(this.dev, this.uuid, u);
  }
}

class Device {
  constructor(id, name) {
    this.id = id; this.name = name || ''; this.listeners = []; this.services = null;
    const dev = this;
    this.gatt = {
      connected: false,
      async connect() {
        await N.BleClient.connect(dev.id, () => { dev.gatt.connected = false; dev.listeners.forEach((fn) => fn({ target: dev })); });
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

if (isNative) {
  let ready = null;
  const init = () => (ready ||= N.BleClient.initialize({ androidNeverForLocation: true }));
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

/** schermo sempre acceso mentre si guida */
let lock = null;
export async function keepAwake(on) {
  try {
    if (isNative) { await (on ? N.KeepAwake.keepAwake() : N.KeepAwake.allowSleep()); return; }
    if (on && 'wakeLock' in navigator) lock = await navigator.wakeLock.request('screen');
    else if (!on && lock) { await lock.release(); lock = null; }
  } catch { /* non indispensabile */ }
}
