// Collegamento diretto al Muse dal browser via Web Bluetooth (Chrome/Edge, HTTPS).
// Funziona con Muse 2 e Muse S (firmware classico) e con il Muse 2016 (MU-02), che non ha battito né, di solito, giroscopio.
// Protocollo come in muse-js (MIT): EEG a 12 bit, IMU a 16 bit, PPG a 24 bit.
import { createBuffers } from './features.js';
import { EEG_FS, PPG_FS, IMU_FS } from './dsp.js';

const SERVICE = 0xfe8d;
const UUID = (n) => `273e00${n}-4c4d-454d-96be-f03bac821358`;
const CONTROL = UUID('01');
const EEG = [UUID('03'), UUID('04'), UUID('05'), UUID('06')];   // TP9, AF7, AF8, TP10
const ACC = UUID('0a'), GYRO = UUID('09');
const PPG = [UUID('0f'), UUID('10'), UUID('11')];               // ambiente, infrarosso, rosso
const ACC_SCALE = 0.0000610352, GYRO_SCALE = 0.0074768;

export const supported = () => !!navigator.bluetooth;

export function decodeEEG(dv) {
  // dopo 2 byte di sequenza: 12 campioni da 12 bit
  const b = new Uint8Array(dv.buffer, dv.byteOffset + 2, 18);
  const out = [];
  for (let i = 0; i < b.length; i++) {
    if (i % 3 === 0) out.push((b[i] << 4) | (b[i + 1] >> 4));
    else { out.push(((b[i] & 0xf) << 8) | b[i + 1]); i++; }
  }
  return out.map((n) => 0.48828125 * (n - 0x800));
}
export function decodeIMU(dv, scale) {
  const out = [];
  for (let i = 0; i < 3; i++) out.push([0, 1, 2].map((k) => dv.getInt16(2 + i * 6 + k * 2) * scale));
  return out;
}
export function decodePPG(dv) {
  const b = new Uint8Array(dv.buffer, dv.byteOffset + 2, 18);
  const out = [];
  for (let i = 0; i < 18; i += 3) out.push((b[i] << 16) | (b[i + 1] << 8) | b[i + 2]);
  return out;
}
const seq = (dv) => dv.getUint16(0);

export class MuseBLE {
  constructor() {
    this.buffers = createBuffers(90);
    this.device = null; this.connected = false; this.status = 'non connesso'; this.name = 'Muse';
    this.lastData = 0; this.battery = null;
    this.onchange = () => {};
    this._pend = EEG.map(() => []);        // EEG per canale in attesa di allineamento
    this._eegT = null; this._ppgPend = PPG.map(() => []); this._ppgT = null; this._accT = null; this._gyroT = null;
  }
  get stale() { return performance.now() / 1000 - this.lastData > 1.5; }

  /** device: un dispositivo già trovato dalla ricerca automatica; se manca, Android/Chrome mostrano l'elenco */
  async connect(device = null) {
    this.status = device ? 'collegamento...' : 'scelta del dispositivo...'; this.onchange();
    this.device = device || await navigator.bluetooth.requestDevice({ filters: [{ services: [SERVICE] }] });
    this.name = this.device.name || 'Muse';
    this.device.addEventListener('gattserverdisconnected', () => { this.connected = false; this.status = 'disconnesso'; this.onchange(); });
    await this._open();
  }

  async reconnect() { if (this.device) await this._open(); }

  async _open() {
    this.status = 'collegamento...'; this.onchange();
    const server = await this.device.gatt.connect();
    const svc = await server.getPrimaryService(SERVICE);
    this.control = await svc.getCharacteristic(CONTROL);
    const sub = async (uuid, fn) => {
      const ch = await svc.getCharacteristic(uuid);
      ch.addEventListener('characteristicvaluechanged', (e) => fn(e.target.value));
      await ch.startNotifications();
    };
    for (let c = 0; c < 4; c++) await sub(EEG[c], (dv) => this._eeg(c, dv));
    await sub(ACC, (dv) => this._imu('acc', dv, ACC_SCALE));
    // giroscopio e PPG mancano sul Muse 2016: proseguo senza
    this.hasGyro = true; this.hasPPG = true;
    try { await sub(GYRO, (dv) => this._imu('gyro', dv, GYRO_SCALE)); } catch { this.hasGyro = false; }
    for (let c = 0; c < 3; c++) { try { await sub(PPG[c], (dv) => this._ppg(c, dv)); } catch { this.hasPPG = false; } }
    this.model = this.hasPPG ? 'Muse 2' : 'Muse 2016';
    await this.cmd('h');
    await this.cmd(this.hasPPG ? 'p50' : 'p21');   // p50: EEG + PPG (Muse 2); p21: solo EEG (Muse 2016)
    await this.cmd('s');
    await this.cmd('d');
    this.connected = true; this.status = 'connesso'; this.onchange();
    clearInterval(this._ka);
    this._ka = setInterval(() => { if (this.connected) this.cmd('k').catch(() => {}); }, 10000);
  }

  async cmd(c) {
    const enc = new TextEncoder().encode(`X${c}\n`);
    enc[0] = enc.length - 1;
    await this.control.writeValue(enc);
  }

  disconnect() { clearInterval(this._ka); try { this.device?.gatt.disconnect(); } catch { /* già chiuso */ } this.connected = false; }

  // i 4 canali EEG arrivano in notifiche separate: li allineo per numero di pacchetto
  _eeg(c, dv) {
    this._pend[c].push([seq(dv), decodeEEG(dv)]);
    while (this._pend.every((q) => q.length)) {
      const heads = this._pend.map((q) => q[0][0]);
      const s = Math.max(...heads);
      if (heads.some((h) => h !== s && ((s - h) & 0xffff) < 0x8000)) { this._pend.forEach((q) => { if (q[0][0] !== s) q.shift(); }); continue; }
      const packs = this._pend.map((q) => q.shift()[1]);
      const now = performance.now() / 1000;
      if (this._eegT == null || Math.abs(this._eegT - now) > 0.5) this._eegT = now - 12 / EEG_FS;
      for (let i = 0; i < 12; i++) { this._eegT += 1 / EEG_FS; this.buffers.eeg.push([packs[0][i], packs[1][i], packs[2][i], packs[3][i]], this._eegT); }
      this.lastData = now;
    }
  }
  _imu(kind, dv, scale) {
    const now = performance.now() / 1000, key = kind === 'acc' ? '_accT' : '_gyroT';
    if (this[key] == null || Math.abs(this[key] - now) > 0.5) this[key] = now - 3 / IMU_FS;
    for (const s of decodeIMU(dv, scale)) { this[key] += 1 / IMU_FS; this.buffers[kind].push(s, this[key]); }
  }
  _ppg(c, dv) {
    this._ppgPend[c].push(decodePPG(dv));
    while (this._ppgPend.every((q) => q.length)) {
      const packs = this._ppgPend.map((q) => q.shift());
      const now = performance.now() / 1000;
      if (this._ppgT == null || Math.abs(this._ppgT - now) > 0.5) this._ppgT = now - 6 / PPG_FS;
      for (let i = 0; i < 6; i++) { this._ppgT += 1 / PPG_FS; this.buffers.ppg.push([packs[0][i], packs[1][i], packs[2][i]], this._ppgT); }
    }
  }
}
