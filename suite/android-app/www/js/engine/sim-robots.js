// Robot simulati: per provare i giochi senza Ollie o senza macchinina (e senza Bluetooth).
// Hanno la stessa interfaccia di Ollie (sphero.js) e AnkiCar (anki.js); i comandi non vanno da nessuna parte.
import { Ollie } from './sphero.js';
import { AnkiCar } from './anki.js';

export class SimOllie extends Ollie {
  constructor() { super(); this.simulated = true; this.name = 'Ollie simulato'; }
  get id() { return ''; }
  async connect() {
    this.connected = true; this.status = 'simulato'; this.battery = { state: 'ok', volts: 4.1 };
    this.onchange();
  }
  disconnect() { this.connected = false; this.status = 'non collegato'; this.onchange(); }
  async readPower() { return this.battery; }
  async readLocator() { return null; }       // il percorso viene stimato da velocità e direzione
}

// pista simulata: 8 pezzi da 56 cm, il primo è quello di partenza (33)
const TRACK = [33, 17, 18, 20, 23, 39, 40, 36];
const PIECE_MM = 560;

export class SimCar extends AnkiCar {
  constructor() { super(); this.simulated = true; this.name = 'Auto simulata'; this.v = 0; this.target = 0; this.acc = 1200; this.pos = 0; this.idx = -1; }
  get id() { return ''; }
  async connect() {
    this.connected = true; this.status = 'simulata'; this.battery = 4000;
    clearInterval(this._tick);
    let last = performance.now();
    this._tick = setInterval(() => { const now = performance.now(); this.tick(Math.min(0.5, (now - last) / 1000)); last = now; }, 100);
    this.onchange();
  }
  async disconnect() { clearInterval(this._tick); this.v = this.target = 0; this.connected = false; this.status = 'non collegata'; this.onchange(); }
  speed(v, accel = 1200) { this.target = Math.max(0, v); this.acc = Math.max(100, accel); }
  tick(dt) {
    const dv = this.target - this.v, step = this.acc * dt;
    this.v = Math.abs(dv) <= step ? this.target : this.v + Math.sign(dv) * step;
    this.pos += this.v * dt;
    while (this.pos >= PIECE_MM) {
      this.pos -= PIECE_MM;
      this.idx = (this.idx + 1) % TRACK.length;
      this.handle({ type: 'position', location: 0, piece: TRACK[this.idx], offset: this.lanes[this.lane], speed: Math.round(this.v), flags: 0 });
    }
  }
}
