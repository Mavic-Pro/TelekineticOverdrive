// Simulatore senza fascia: produce direttamente gli stessi pacchetti "mind" del Muse vero,
// comandati da tastiera dentro i giochi.
export class SimMind {
  constructor() {
    this.state = { focus: 0.4, relax: 0.5, eyes_closed: false, jaw_clench: false, head_roll_deg: 0, head_pitch_deg: 0, stress: 0 };
    this.v = { focus: 0.4, relax: 0.5, roll: 0, pitch: 0, hr: 68 };
    this.pending = [];        // eventi con il ritardo tipico del riconoscimento
    this.jawSince = null; this.eyesSince = null; this.t = 0;
    this.connected = true; this.status = 'simulatore'; this.name = 'Simulatore'; this.stale = false;
  }
  set(st) { Object.assign(this.state, st); }
  action(a) {
    const lag = { blink: 0.25, double_blink: 0.3, nod: 0.6, shake: 0.7 }[a];
    if (lag == null) return;
    if (a === 'double_blink') { this.pending.push([this.t + 0.25, 'blink'], [this.t + lag, 'blink'], [this.t + lag, 'double_blink']); }
    else this.pending.push([this.t + lag, a]);
  }
  step(dt, calibration) {
    this.t += dt;
    const s = this.state, v = this.v, k = 1 - Math.exp(-dt / 1.0);
    const noise = () => (Math.random() - 0.5) * 0.06;
    v.focus += (s.focus - v.focus) * k; v.relax += (s.relax - v.relax) * k;
    v.roll += (s.head_roll_deg - v.roll) * Math.min(1, dt * 8); v.pitch += (s.head_pitch_deg - v.pitch) * Math.min(1, dt * 8);
    const hrTarget = 68 + 25 * s.stress - 6 * s.relax + 4 * s.focus;
    v.hr += (hrTarget - v.hr) * (1 - Math.exp(-dt / 3));
    const events = [];
    this.pending = this.pending.filter(([t, e]) => { if (t <= this.t) { events.push(e); return false; } return true; });
    if (s.jaw_clench && this.jawSince == null) { this.jawSince = this.t; events.push('jaw_start'); }
    if (!s.jaw_clench && this.jawSince != null) { this.jawSince = null; events.push('jaw_end'); }
    if (s.eyes_closed) this.eyesSince ??= this.t; else this.eyesSince = null;
    const relax = Math.max(0, Math.min(1, v.relax + noise())), focus = Math.max(0, Math.min(1, v.focus + noise()));
    const alpha = 0.15 + 0.25 * relax + (s.eyes_closed ? 0.15 : 0), beta = 0.1 + 0.25 * focus;
    const rest = Math.max(0.05, 1 - alpha - beta - 0.2);
    return {
      focus: +focus.toFixed(4), relax: +relax.toFixed(4), hr: +(v.hr + (Math.random() - 0.5)).toFixed(1),
      hr_delta: +(v.hr - 66).toFixed(1), rmssd: +(25 + relax * 45 - s.stress * 15).toFixed(1),
      roll: +v.roll.toFixed(2), pitch: +v.pitch.toFixed(2),
      jaw: s.jaw_clench, jaw_for: this.jawSince != null ? +(this.t - this.jawSince).toFixed(2) : 0,
      eyes_closed: s.eyes_closed, eyes_for: this.eyesSince != null ? +(this.t - this.eyesSince).toFixed(2) : 0,
      events, quality: [1, 1, 1, 1], bad: 0, stale: false,
      bands: [rest * 0.6, 0.2, alpha, beta, rest * 0.4].map((x) => +x.toFixed(4)),
      asym: 0, tilt_thr: calibration?.tilt_threshold || 14,
      // per la calibrazione simulata
      _fake: { focus_raw: Math.exp(-1 + focus), alpha_raw: alpha, emg_rms: s.jaw_clench ? 40 : 6, roll_deg: v.roll, bad_channels: 0, frontal_peaks: events.includes('blink') ? [[this.t, 160]] : [], hr: v.hr, rmssd: 25 + relax * 45 },
    };
  }
}
