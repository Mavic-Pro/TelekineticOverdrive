// Sphero Ollie (e Darkside, BB-8, SPRK+) via Web Bluetooth.
// Protocollo Sphero "v1" su Bluetooth LE, come in sphero.js (Orbotix, MIT) e nel driver Ollie di Gobot:
// prima si scrive la stringa anti-DOS, la potenza di trasmissione e il risveglio; poi i comandi viaggiano
// in pacchetti FF FF/FE, DID, CID, SEQ, DLEN, dati, checksum.

const U = (n) => `22bb746f-${n}-7554-2d6f-726568705327`;
const BLE_SERVICE = U('2bb0'), ROBOT_SERVICE = U('2ba0');
const ANTI_DOS = U('2bbd'), TX_POWER = U('2bb2'), WAKE = U('2bbf');
const COMMANDS = U('2ba1'), RESPONSES = U('2ba6');
const DID_CORE = 0x00, DID_SPHERO = 0x02;

export const OLLIE_FILTERS = [{ namePrefix: '2B-' }, { namePrefix: 'Ollie' }, { namePrefix: 'BB-' }, { namePrefix: 'SK-' }];

export function packet(did, cid, data = [], seq = 0, answer = true) {
  const body = [did, cid, seq & 0xff, data.length + 1, ...data];
  const sum = body.reduce((a, b) => a + b, 0);
  return new Uint8Array([0xff, answer ? 0xff : 0xfe, ...body, (~sum) & 0xff]);
}

/** il nome pubblicizzato è quello di un Ollie (o di un robot Sphero compatibile)? */
export const isOllieName = (n) => !!n && /^(2B-|Ollie|BB-|SK-)/i.test(n);
/** annuncio di un robot Sphero: dal nome oppure dai servizi Sphero (22bb746f-...), se il nome non arriva */
export const isOllieAdvert = (d) => isOllieName(d.name) || (d.uuids || []).some((u) => String(u).toLowerCase().startsWith('22bb746f'));

export class Ollie {
  constructor() {
    this.device = null; this.connected = false; this.status = 'non collegato'; this.name = 'Ollie';
    this.seq = 0; this.queue = Promise.resolve(); this.pendingRoll = null; this.rolling = false;
    this.rx = []; this.waiting = new Map();      // risposte del robot (posizione, batteria)
    this.battery = null;                          // { state: 'ok'|'low'|'critical'|'charging', volts }
    this.onchange = () => {};
  }
  get id() { return this.device?.id || ''; }

  /** all = true mostra tutti i dispositivi Bluetooth (se il nome dell'Ollie non è tra quelli previsti);
   *  device: un dispositivo già trovato dalla ricerca automatica (allora non si apre l'elenco) */
  async connect(all = false, device = null) {
    this.status = device ? 'collegamento...' : 'scelta del robot...'; this.onchange();
    const opts = { optionalServices: [BLE_SERVICE, ROBOT_SERVICE] };
    if (this.device && this.connected && (!device || device.id !== this.device.id)) this.disconnect();
    this.device = device || await navigator.bluetooth.requestDevice(all ? { acceptAllDevices: true, ...opts } : { filters: OLLIE_FILTERS, ...opts });
    this.name = this.device.name || 'Ollie';
    this.device.addEventListener('gattserverdisconnected', () => { this.connected = false; this.status = 'disconnesso'; this.onchange(); });
    await this.open();
  }

  async open() {
    this.status = 'collegamento...'; this.onchange();
    const gatt = await this.device.gatt.connect();
    const ble = await gatt.getPrimaryService(BLE_SERVICE);
    await (await ble.getCharacteristic(ANTI_DOS)).writeValue(new TextEncoder().encode('011i3'));
    await (await ble.getCharacteristic(TX_POWER)).writeValue(new Uint8Array([7]));
    await (await ble.getCharacteristic(WAKE)).writeValue(new Uint8Array([1]));
    const robot = await gatt.getPrimaryService(ROBOT_SERVICE);
    this.cmdChar = await robot.getCharacteristic(COMMANDS);
    try {
      const r = await robot.getCharacteristic(RESPONSES);
      r.addEventListener('characteristicvaluechanged', (e) => this.onData(e.target.value));
      await r.startNotifications();          // risposte: posizione (localizzatore) e batteria
    } catch { /* facoltative */ }
    this.connected = true; this.status = 'collegato'; this.onchange();
    await this.stabilization(true);
    await this.stopOnDisconnect();
    await this.resetLocator();
    await this.color(255, 255, 255);
    this.readPower();
  }

  disconnect() { try { this.stop(); } catch { /* */ } setTimeout(() => { try { this.device?.gatt.disconnect(); } catch { /* */ } }, 300); this.connected = false; }

  // ---------------------------------------------------------------- risposte del robot
  /** i pacchetti di risposta (FF FF MRSP SEQ DLEN dati CHK) possono arrivare spezzati in più notifiche */
  onData(dv) {
    for (let i = 0; i < dv.byteLength; i++) this.rx.push(dv.getUint8(i));
    while (this.rx.length >= 6) {
      if (this.rx[0] !== 0xff || (this.rx[1] !== 0xff && this.rx[1] !== 0xfe)) { this.rx.shift(); continue; }
      if (this.rx[1] === 0xfe) {                      // messaggio asincrono: FF FE ID LEN_H LEN_L dati CHK
        const n = (this.rx[3] << 8) | this.rx[4];
        if (this.rx.length < 5 + n) return;
        this.rx.splice(0, 5 + n); continue;
      }
      const n = this.rx[4];
      if (this.rx.length < 5 + n) return;
      const pkt = this.rx.splice(0, 5 + n), seq = pkt[3], data = pkt.slice(5, 5 + n - 1);
      const w = this.waiting.get(seq);
      if (w) { this.waiting.delete(seq); w(pkt[2] === 0 ? data : null); }
    }
  }
  /** comando con risposta: restituisce i dati o null (errore o nessuna risposta entro ms) */
  ask(did, cid, data = [], ms = 800) {
    if (!this.cmdChar || !this.connected) return Promise.resolve(null);
    const seq = this.seq & 0xff;
    return new Promise((resolve) => {
      const timer = setTimeout(() => { this.waiting.delete(seq); resolve(null); }, ms);
      this.waiting.set(seq, (d) => { clearTimeout(timer); resolve(d); });
      this.send(did, cid, data, true);
    });
  }
  /** posizione dal localizzatore interno: { x, y } in cm, velocità in cm/s (o null se il firmware non risponde) */
  async readLocator() {
    const d = await this.ask(DID_SPHERO, 0x15, [], 500);
    if (!d || d.length < 10) return null;
    const i16 = (k) => { const v = (d[k] << 8) | d[k + 1]; return v > 32767 ? v - 65536 : v; };
    return { x: i16(0), y: i16(2), vx: i16(4), vy: i16(6), sog: (d[8] << 8) | d[9] };
  }
  /** il punto in cui si trova adesso diventa l'origine del percorso */
  resetLocator() { return this.send(DID_SPHERO, 0x13, [0, 0, 0, 0, 0, 0, 0]); }
  /** batteria: stato e tensione */
  async readPower() {
    const d = await this.ask(DID_CORE, 0x20, [], 1000);
    if (!d || d.length < 4) return null;
    this.battery = { state: { 1: 'charging', 2: 'ok', 3: 'low', 4: 'critical' }[d[1]] || 'ok', volts: ((d[2] << 8) | d[3]) / 100 };
    this.onchange();
    return this.battery;
  }
  /** sicurezza: se il Bluetooth cade, il robot si ferma da solo (opzione temporanea, si azzera al riavvio) */
  stopOnDisconnect() { return this.send(DID_SPHERO, 0x37, [0, 0, 0, 1]); }

  // le scritture Bluetooth vanno una alla volta: le metto in coda
  send(did, cid, data = [], answer = false) {
    if (!this.cmdChar) return Promise.resolve();
    const pkt = packet(did, cid, data, this.seq++, answer);
    this.queue = this.queue.then(() => (this.cmdChar.writeValueWithoutResponse ? this.cmdChar.writeValueWithoutResponse(pkt) : this.cmdChar.writeValue(pkt))).catch(() => {});
    return this.queue;
  }

  /** velocità 0-255, direzione 0-359 gradi. Se arrivano più comandi mentre il precedente è in volo, tengo solo l'ultimo. */
  roll(speed, heading, go = true) {
    this.pendingRoll = [Math.max(0, Math.min(255, Math.round(speed))), ((Math.round(heading) % 360) + 360) % 360, go ? 1 : 0];
    if (this.rolling) return;
    this.rolling = true;
    const flush = () => {
      const r = this.pendingRoll; this.pendingRoll = null;
      if (!r) { this.rolling = false; return; }
      this.send(DID_SPHERO, 0x30, [r[0], r[1] >> 8, r[1] & 0xff, r[2]]).then(flush);
    };
    flush();
  }
  stop(heading = 0) { this.roll(0, heading, false); }
  color(r, g, b) { return this.send(DID_SPHERO, 0x20, [r & 255, g & 255, b & 255, 0]); }
  backLed(v) { return this.send(DID_SPHERO, 0x21, [v & 255]); }
  /** la direzione attuale diventa lo zero */
  setHeading() { return this.send(DID_SPHERO, 0x01, [0, 0]); }
  stabilization(on) { return this.send(DID_SPHERO, 0x02, [on ? 1 : 0]); }
  /** motori diretti: modo 0 spento, 1 avanti, 2 indietro, 3 freno; potenza 0-255 */
  rawMotors(lm, lp, rm, rp) { return this.send(DID_SPHERO, 0x33, [lm, lp & 255, rm, rp & 255]); }
  sleep() { return this.send(DID_CORE, 0x22, [0, 0, 0, 0, 0]); }

  /** giravolta sul posto, poi torna alla guida normale */
  async spin(ms = 900, power = 200) {
    await this.rawMotors(1, power, 2, power);
    await new Promise((r) => setTimeout(r, ms));
    await this.rawMotors(0, 0, 0, 0);
    await this.stabilization(true);
  }
}
