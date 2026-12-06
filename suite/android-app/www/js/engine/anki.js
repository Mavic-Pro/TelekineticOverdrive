// Macchinine Anki Drive / Overdrive via Web Bluetooth (o via lo strato nativo dell'app).
// Protocollo dall'SDK pubblicato da Anki (drive-sdk, protocol.h), come in TelekineticOverdrive (Python):
// ogni messaggio è [lunghezza, id, payload...], la lunghezza conta i byte dopo il primo, tutto little-endian.

export const SERVICE = 'be15beef-6186-407e-8381-0bd89c4d8df4';
const READ = 'be15bee0-6186-407e-8381-0bd89c4d8df4';
const WRITE = 'be15bee1-6186-407e-8381-0bd89c4d8df4';
export const PIECE_START = 33;
export const EFFECT = { STEADY: 0, FADE: 1, THROB: 2, FLASH: 3, RANDOM: 4 };
const LIGHT = { RED: 0, TAIL: 1, BLUE: 2, GREEN: 3 };

function msg(id, payload = []) { return new Uint8Array([payload.length + 1, id, ...payload]); }
function bytes(fn) { const dv = new DataView(new ArrayBuffer(16)); const n = fn(dv); return [...new Uint8Array(dv.buffer, 0, n)]; }

export const P = {
  sdkMode: (on = true) => msg(0x90, [on ? 1 : 0, 0x01]),
  setSpeed: (speed, accel = 1000, respectLimit = false) => msg(0x24, bytes((dv) => {
    dv.setInt16(0, Math.max(-32768, Math.min(32767, Math.round(speed))), true);
    dv.setInt16(2, Math.max(0, Math.min(32767, Math.round(accel))), true);
    dv.setUint8(4, respectLimit ? 1 : 0); return 5;
  })),
  setOffset: (mm) => msg(0x2c, bytes((dv) => { dv.setFloat32(0, mm, true); return 4; })),
  changeLane: (mm, hSpeed = 400, hAccel = 2000, hop = 0, tag = 0) => msg(0x25, bytes((dv) => {
    dv.setUint16(0, hSpeed, true); dv.setUint16(2, hAccel, true); dv.setFloat32(4, mm, true); dv.setUint8(8, hop); dv.setUint8(9, tag & 255); return 10;
  })),
  uturn: () => msg(0x32, [3, 0]),
  battery: () => msg(0x1a),
  lights: (configs) => {
    const c = configs.slice(0, 3), out = [c.length];
    for (const [ch, eff, start, end, cycles] of c) out.push(ch, eff, Math.min(start, 14), Math.min(end, 14), cycles);
    while (out.length < 16) out.push(0);
    return msg(0x33, out);
  },
  color: (r, g, b, effect = EFFECT.STEADY, cycles = 0) => P.lights(effect === EFFECT.STEADY
    ? [[LIGHT.RED, 0, r, r, 0], [LIGHT.GREEN, 0, g, g, 0], [LIGHT.BLUE, 0, b, b, 0]]
    : [[LIGHT.RED, effect, 0, r, cycles], [LIGHT.GREEN, effect, 0, g, cycles], [LIGHT.BLUE, effect, 0, b, cycles]]),
};

/** notifiche: posizione (0x27), batteria (0x1b), fuori pista (0x2b), offset (0x2d) */
export function decode(dv) {
  if (dv.byteLength < 2) return null;
  const id = dv.getUint8(1), n = dv.byteLength - 2, o = 2;
  if (id === 0x27 && n >= 10) return { type: 'position', location: dv.getUint8(o), piece: dv.getUint8(o + 1), offset: dv.getFloat32(o + 2, true), speed: dv.getUint16(o + 6, true), flags: dv.getUint8(o + 8) };
  if (id === 0x1b && n >= 2) return { type: 'battery', mv: dv.getUint16(o, true) };
  if (id === 0x2b) return { type: 'delocalized' };
  if (id === 0x2d && n >= 5) return { type: 'offset', offset: dv.getFloat32(o, true) };
  return { type: 'other', id };
}

/** UUID del servizio Anki tra quelli pubblicizzati (ricerca automatica) */
export const isAnkiAdvert = (d) => (d.uuids || []).some((u) => u.toLowerCase() === SERVICE) || /^(Drive|Overdrive|Anki)/i.test(d.name || '');

export class AnkiCar {
  constructor() {
    this.device = null; this.connected = false; this.status = 'non collegata'; this.name = 'Overdrive';
    this.lanes = [-67.5, -22.5, 22.5, 67.5]; this.lane = 1; this.tag = 0;
    this.queue = Promise.resolve(); this.pendingSpeed = null; this.sending = false;
    this.piece = null; this.lastPiece = null; this.lapStart = null; this.segments = 0; this.laps = []; this.battery = null; this.reported = 0; this.delocalized = false; this.pieceCount = 0;
    this.onchange = () => {}; this.onlap = () => {}; this.onpiece = () => {};
    this.splits = []; this.lastSplits = [];   // tempi di passaggio su ogni pezzo del giro (per il ghost)
  }
  get id() { return this.device?.id || ''; }
  /** all = true mostra tutti i dispositivi; device = già trovato dalla ricerca automatica (niente elenco) */
  async connect(all = false, device = null) {
    this.status = device ? 'collegamento...' : 'scelta della macchinina...'; this.onchange();
    if (this.device && this.connected && (!device || device.id !== this.device.id)) await this.disconnect();
    this.device = device || await navigator.bluetooth.requestDevice(all ? { acceptAllDevices: true, optionalServices: [SERVICE] } : { filters: [{ services: [SERVICE] }], optionalServices: [SERVICE] });
    this.name = this.device.name || 'Overdrive';
    this.device.addEventListener('gattserverdisconnected', () => { this.connected = false; this.status = 'disconnessa'; this.onchange(); });
    this.status = 'collegamento...'; this.onchange();
    const gatt = await this.device.gatt.connect();
    const svc = await gatt.getPrimaryService(SERVICE);
    this.w = await svc.getCharacteristic(WRITE);
    const r = await svc.getCharacteristic(READ);
    r.addEventListener('characteristicvaluechanged', (e) => this.notify(e.target.value));
    await r.startNotifications();
    await this.send(P.sdkMode(true));
    await this.send(P.setOffset(this.lanes[this.lane]));
    await this.send(P.battery());
    this.connected = true; this.status = 'collegata'; this.onchange();
    clearInterval(this._bat);
    this._bat = setInterval(() => { if (this.connected) this.send(P.battery()); }, 30000);
  }
  async disconnect() {
    clearInterval(this._bat);
    try { await this.send(P.setSpeed(0, 3000)); await this.send(P.sdkMode(false)); this.device?.gatt.disconnect(); } catch { /* */ }
    this.connected = false;
  }
  send(m) {
    if (!this.w) return Promise.resolve();
    this.queue = this.queue.then(() => this.w.writeValue(m)).catch(() => {});
    return this.queue;
  }
  /** la velocità si manda spesso: se una è in volo tengo solo l'ultima */
  speed(v, accel = 1200) {
    this.pendingSpeed = [v, accel];
    if (this.sending) return;
    this.sending = true;
    const flush = () => { const p = this.pendingSpeed; this.pendingSpeed = null; if (!p) { this.sending = false; return; } this.send(P.setSpeed(p[0], p[1])).then(flush); };
    flush();
  }
  changeLane(index, hSpeed = 400, hAccel = 2000) {
    this.lane = Math.max(0, Math.min(this.lanes.length - 1, index));
    this.tag = (this.tag + 1) & 255;
    return this.send(P.changeLane(this.lanes[this.lane], hSpeed, hAccel, 0, this.tag));
  }
  uturn() { this.lapStart = null; this.segments = 0; this.lastPiece = null; return this.send(P.uturn()); }
  color(r, g, b, effect = EFFECT.STEADY, cycles = 0) { return this.send(P.color(r, g, b, effect, cycles)); }
  resetLaps() { this.pieceCount = 0; this.laps = []; this.lapStart = null; this.segments = 0; this.lastPiece = null; this.splits = []; this.lastSplits = []; }
  notify(dv) { const m = decode(dv); if (m) this.handle(m); }
  /** messaggio già decodificato (dall'auto vera o da quella simulata) */
  handle(m) {
    if (m.type === 'battery') this.battery = m.mv;
    if (m.type === 'delocalized') this.delocalized = true;
    if (m.type === 'position') {
      this.delocalized = false; this.reported = m.speed; this.piece = m.piece;
      if (m.piece !== this.lastPiece) {
        this.lastPiece = m.piece; this.pieceCount++;
        const t = performance.now() / 1000;
        // un giro = ripasso sul pezzo di partenza dopo almeno due pezzi
        if (m.piece === PIECE_START) {
          if (this.lapStart != null && this.segments >= 2) { const lap = t - this.lapStart; this.lastSplits = this.splits; this.laps.push(lap); this.onlap(lap, this.lastSplits); }
          this.lapStart = t; this.segments = 0; this.splits = [];
        }
        if (this.lapStart != null) {
          this.segments++;
          if (m.piece !== PIECE_START) { this.splits.push(+(t - this.lapStart).toFixed(3)); this.onpiece(this.splits.length - 1, t - this.lapStart); }
        }
      }
    }
    this.onchange();
  }
  get best() { return this.laps.length ? Math.min(...this.laps) : null; }
}
