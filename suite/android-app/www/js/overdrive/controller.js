// Dalla mente alla macchinina, come MindController di TelekineticOverdrive (Python):
// concentrazione ↑ accelera, calma ↑ rallenta (con accelWith: 'calm' è il contrario: la calma accelera); testa → cambio corsia; doppio blink → turbo (con energia
// che si accumula restando calmi); mascella → frenata, tenuta a lungo → inversione a U; occhi chiusi → cruise;
// battito sopra la tua base → penalità; segnale perso o elettrodi staccati → rallenta e poi si ferma.
import { EFFECT } from '../engine/anki.js';

export const DEFAULTS = {
  minSpeed: 250, maxSpeed: 900, hardCap: 1200, accel: 1200,
  focusWeight: 1.0, relaxWeight: 0.8, smoothing: 0.35,
  laneInvert: false, laneSpeed: 400, laneAccel: 2000, tiltThreshold: 15, tiltRelease: 7, laneCooldown: 0.8,
  turboBoost: 250, turboS: 2, turboCooldown: 5, energy: true, turboCost: 35, calmRate: 8, calmThreshold: 0.65,
  brakeHold: 1.5, uturn: true, uturnClench: 1.2, uturnCooldown: 6,
  cruiseMinClosed: 1, cruiseMax: 8,
  stressRise: 12, stressSustain: 3, stressPenalty: 0.4, stressS: 2, stressCooldown: 8,
  badLimit: 3, lossGrace: 1, lossStop: 3, leds: true,
  accelWith: 'focus',      // 'focus': accelera la concentrazione; 'calm': accelera la calma
};

/** Difficoltà, come in TelekineticOverdrive (Python): con Media e Difficile per partire serve una spinta sopra
 *  soglia tenuta per un po', e se cala troppo la macchinina si ferma. */
export const DIFFICULTIES = {
  facile: { startDrive: 0, startHold: 0, stopDrive: 0, stopGrace: 0, gamma: 1, minSpeed: null, smoothing: 0.35, tiltMin: 0, laneCooldown: 0.8 },
  media: { startDrive: 0.58, startHold: 2, stopDrive: 0.40, stopGrace: 1.5, gamma: 1.5, minSpeed: 200, smoothing: 0.5, tiltMin: 20, laneCooldown: 1.2 },
  difficile: { startDrive: 0.70, startHold: 4, stopDrive: 0.52, stopGrace: 1, gamma: 2.2, minSpeed: 150, smoothing: 0.6, tiltMin: 25, laneCooldown: 1.6 },
};
export const DIFFICULTY_HINT = {
  facile: 'Parte subito e la velocità segue la concentrazione.',
  media: 'Per partire tieni alta la concentrazione per 2 secondi; se cali troppo si ferma.',
  difficile: 'Per partire serve molta concentrazione per 4 secondi; appena cali si ferma.',
};

export class MindController {
  constructor(c) { this.c = c; this.d = DIFFICULTIES[c.difficulty] || DIFFICULTIES.facile; this.reset(); }
  reset() {
    this.drive = null; this.turboUntil = 0; this.turboReadyAt = 0; this.brakeUntil = 0; this.uturnReadyAt = 0; this.uturnDone = false;
    this.cruiseSince = null; this.cruiseSpeed = 0; this.cruiseLocked = false; this.stressUntil = 0; this.stressReadyAt = 0; this.stressFor = 0;
    this.lostSince = null; this.tiltArmed = true; this.laneReadyAt = 0; this.lastColor = null; this.lastColorT = 0; this.last = null;
    const gated = this.d.startDrive > 0;
    this.moving = !gated; this.gateT = 0; this.belowT = 0;
    this.st = { drive: 0, speed: 0, energy: 50, turbo: false, turboReady: true, braking: false, cruise: false, stress: false, lost: false, moving: !gated, startProgress: gated ? 0 : 1 };
  }
  /** m = pacchetto di segnali (o null), ev = eventi; restituisce { speed, lane, uturn, color, events } */
  update(m, ev, now) {
    const c = this.c, st = this.st, out = { speed: 0, lane: 0, uturn: false, color: null, events: [] };
    const dt = this.last == null ? 0 : Math.min(1, now - this.last); this.last = now;
    // sicurezza
    const bad = !m || m.stale || (m.bad ?? 0) >= c.badLimit;
    if (bad) {
      if (this.lostSince == null) this.lostSince = now;
      const lost = now - this.lostSince;
      if (lost >= c.lossGrace && !st.lost) { st.lost = true; out.events.push('signal_lost'); }
      if (st.lost) {
        out.speed = lost >= c.lossGrace + c.lossStop ? 0 : c.minSpeed;
        st.speed = out.speed;
        out.color = this.color([10, 0, 14, EFFECT.FLASH, 20], now);
        return out;
      }
      if (!m) { out.speed = st.speed; return out; }
    } else { if (st.lost) out.events.push('signal_ok'); st.lost = false; this.lostSince = null; }

    // guida continua: concentrazione contro calma
    const span = c.focusWeight + c.relaxWeight;
    // con "Accelera con: calma" i due segnali si scambiano: la calma spinge, la concentrazione frena
    const up = c.accelWith === 'calm' ? m.relax : m.focus, down = c.accelWith === 'calm' ? m.focus : m.relax;
    const d = Math.max(0, Math.min(1, (c.focusWeight * up - c.relaxWeight * down + c.relaxWeight) / span));
    const D = this.d, smoothing = D.startDrive > 0 ? Math.max(c.smoothing, D.smoothing) : c.smoothing;
    this.drive = this.drive == null ? d : this.drive + (1 - smoothing) * (d - this.drive);
    st.drive = this.drive;
    this.gate(dt, out);
    const minSpeed = D.minSpeed == null ? c.minSpeed : Math.min(D.minSpeed, c.maxSpeed);
    let speed = 0;
    if (this.moving) {
      const x = Math.max(0, Math.min(1, (this.drive - D.stopDrive) / (1 - D.stopDrive))) ** D.gamma;
      speed = minSpeed + x * (c.maxSpeed - minSpeed);
    }

    // energia: si accumula restando molto calmi (o molto concentrati, se si accelera con la calma)
    if (c.energy && down >= c.calmThreshold) st.energy = Math.min(100, st.energy + c.calmRate * dt);

    // occhi chiusi → cruise control
    const closedFor = m.eyes_closed ? (m.eyes_for ?? 0) : 0;
    if (m.eyes_closed && closedFor >= c.cruiseMinClosed && !this.cruiseLocked) {
      if (this.cruiseSince == null) { this.cruiseSince = now; this.cruiseSpeed = st.speed || speed; out.events.push('cruise_on'); }
      if (now - this.cruiseSince > c.cruiseMax) { this.cruiseLocked = true; this.cruiseSince = null; out.events.push('cruise_timeout'); }
    } else if (this.cruiseSince != null) { this.cruiseSince = null; out.events.push('cruise_off'); }
    if (!m.eyes_closed) this.cruiseLocked = false;
    st.cruise = this.cruiseSince != null;
    if (st.cruise) speed = this.cruiseSpeed;

    // doppio blink → turbo
    if (ev.includes('double_blink')) {
      const enough = !c.energy || st.energy >= c.turboCost;
      if (now >= this.turboReadyAt && enough) {
        this.turboUntil = now + c.turboS; this.turboReadyAt = now + c.turboCooldown;
        if (c.energy) st.energy -= c.turboCost;
        out.events.push('turbo');
      } else out.events.push('turbo_denied');
    }
    st.turbo = now < this.turboUntil;
    st.turboReady = now >= this.turboReadyAt && (!c.energy || st.energy >= c.turboCost);
    if (st.turbo) speed += c.turboBoost;

    // battito sopra la base per qualche secondo → penalità
    this.stressFor = m.hr_delta != null && m.hr_delta >= c.stressRise ? this.stressFor + dt : 0;
    if (this.stressFor >= c.stressSustain && now >= this.stressReadyAt) {
      this.stressUntil = now + c.stressS; this.stressReadyAt = now + c.stressCooldown; out.events.push('stress');
    }
    st.stress = now < this.stressUntil;
    if (st.stress) speed *= 1 - c.stressPenalty;

    // mascella → frenata; tenuta a lungo → inversione a U
    if (ev.includes('jaw_start')) { this.brakeUntil = now + c.brakeHold; this.uturnDone = false; this.turboUntil = 0; out.events.push('brake'); }
    if (m.jaw) {
      this.brakeUntil = Math.max(this.brakeUntil, now + 0.3);
      if (c.uturn && (m.jaw_for ?? 0) >= c.uturnClench && !this.uturnDone && now >= this.uturnReadyAt) {
        this.uturnDone = true; this.uturnReadyAt = now + c.uturnCooldown; out.uturn = true; out.events.push('uturn');
      }
    }
    st.braking = now < this.brakeUntil;
    if (st.braking || !this.moving) speed = 0;

    // testa → corsia, con isteresi e pausa tra un cambio e l'altro
    const thr = Math.max(m.tilt_thr || c.tiltThreshold, D.tiltMin), release = Math.min(c.tiltRelease, thr * 0.6), roll = m.roll || 0;
    if (this.tiltArmed && this.moving && now >= this.laneReadyAt && Math.abs(roll) >= thr) {
      const dir = roll > 0 ? 1 : -1;
      out.lane = c.laneInvert ? -dir : dir;
      out.events.push(dir > 0 ? 'lane_right' : 'lane_left');
      this.tiltArmed = false; this.laneReadyAt = now + Math.max(c.laneCooldown, D.laneCooldown);
    } else if (!this.tiltArmed && Math.abs(roll) < release) this.tiltArmed = true;

    out.speed = Math.round(Math.max(0, Math.min(c.hardCap, speed)));
    st.speed = out.speed;
    out.color = this.stateColor(m, now);
    return out;
  }
  /** Media e Difficile: la macchinina si "accende" con una spinta sopra soglia tenuta, si spegne se cala troppo */
  gate(dt, out) {
    const D = this.d, st = this.st;
    if (D.startDrive <= 0) { this.moving = true; st.moving = true; st.startProgress = 1; return; }
    const drv = this.drive ?? 0;
    if (!this.moving) {
      this.gateT = drv >= D.startDrive ? this.gateT + dt : Math.max(0, this.gateT - 2 * dt);
      if (this.gateT >= D.startHold) { this.moving = true; this.belowT = 0; out.events.push('go'); }
    } else if (drv < D.stopDrive) {
      this.belowT += dt;
      if (this.belowT >= D.stopGrace) { this.moving = false; this.gateT = 0; this.turboUntil = 0; out.events.push('stall'); }
    } else this.belowT = 0;
    st.moving = this.moving;
    st.startProgress = this.moving ? 1 : Math.min(1, this.gateT / D.startHold);
  }
  stateColor(m, now) {
    const st = this.st;
    if (!this.c.leds) return null;
    if (st.braking) return this.color([14, 0, 0, EFFECT.STEADY, 0], now);
    if (st.turbo) return this.color([14, 10, 0, EFFECT.FLASH, 40], now);
    if (st.stress) return this.color([14, 3, 0, EFFECT.FLASH, 25], now);
    if (st.cruise) return this.color([0, 8, 14, EFFECT.THROB, 8], now);
    if (!st.moving) { const l = 2 + Math.round(12 * st.startProgress); return this.color([l, l, l, EFFECT.STEADY, 0], now); }
    const r = Math.round(14 * m.focus), b = Math.round(14 * m.relax), g = Math.round(8 * Math.max(0, 1 - Math.abs(m.focus - m.relax) * 2));
    return this.color([r, g, b, EFFECT.STEADY, 0], now);
  }
  color(col, now) {
    // quantizzo per non intasare il Bluetooth con micro-variazioni
    const q = col.map((v, i) => (i < 3 ? Math.floor(v / 2) * 2 : v));
    const same = this.lastColor && q.every((v, i) => v === this.lastColor[i]);
    if (same || (now - this.lastColorT < 0.5 && q[3] === EFFECT.STEADY && this.lastColor && this.lastColor[3] === EFFECT.STEADY)) return null;
    this.lastColor = q; this.lastColorT = now;
    return q;
  }
}
