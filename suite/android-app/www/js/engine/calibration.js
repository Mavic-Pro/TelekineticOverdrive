// Calibrazione personale (porting di calibration.py): relax, concentrazione, blink, mascella, testa.
import { median, mean, std, percentile } from './dsp.js';

export const PHASES = [
  ['relax', 'Relax a occhi aperti', 'Siediti comodo, guarda un punto fisso davanti a te e respira lentamente.', 20],
  ['focus', 'Concentrazione', "Conta all'indietro da 1000 togliendo 7 ogni volta, a mente, il più veloce possibile.", 20],
  ['blink', 'Doppio blink', 'Fai un doppio battito di ciglia deciso ogni 2 secondi.', 6],
  ['jaw', 'Mascella', 'Stringi forte i denti per un secondo, poi rilassa. Ripeti.', 6],
  ['tilt', 'Testa', 'Inclina la testa verso la spalla sinistra, torna al centro, poi verso la destra. Ripeti.', 6],
];

export class CalibrationSession {
  /** only: elenco di fasi da fare (calibrazione rapida: ['relax', 'focus']) */
  constructor(scale = 1, only = null) {
    this.only = only;
    this.phases = PHASES.filter(([k]) => !only || only.includes(k)).map(([k, t, i, d]) => [k, t, i, Math.max(k === 'relax' || k === 'focus' ? 2 : 3, d * scale)]);
    this.samples = Object.fromEntries(PHASES.map(([k]) => [k, []]));
    this.index = 0; this.started = null; this.done = false;
  }
  get current() { return this.done ? null : this.phases[this.index]; }
  progress(now) {
    const list = this.phases.map(([key, title, , d]) => ({ key, title, duration: +d.toFixed(1) }));
    if (this.done || this.started == null) return { done: this.done, index: this.index, phases: list };
    const [key, title, instructions, duration] = this.phases[this.index];
    const elapsed = now - this.started;
    return { done: false, index: this.index, key, title, instructions, duration, elapsed: +elapsed.toFixed(2), remaining: +Math.max(0, duration - elapsed).toFixed(1), phases: list };
  }
  feed(f, now) {
    if (this.done) return null;
    if (this.started == null) this.started = now;
    const [key, , , dur] = this.phases[this.index];
    this.samples[key].push(f);
    if (now - this.started >= dur) {
      this.index++; this.started = now;
      if (this.index >= this.phases.length) { this.done = true; return 'done'; }
      return this.phases[this.index][0];
    }
    return null;
  }
  compute() {
    const prof = { focus_log: {}, alpha_log: {}, alpha_temporal: {}, hr: {}, rmssd: {}, emg_baseline: null, emg_clench: null,
      blink_amp: null, tilt_left: null, tilt_right: null, quality: 0, created: new Date().toISOString().slice(0, 19), notes: [] };
    let good = 0, total = 0;
    const settled = (k) => this.samples[k].slice(Math.floor(this.samples[k].length * 0.15));
    for (const key of ['relax', 'focus']) {
      const all = settled(key), ss = all.filter((f) => f.bad_channels < 3);
      total += all.length; good += ss.length;
      if (ss.length < 3) { prof.notes.push(`Fase '${key}': troppo pochi campioni con buon contatto`); continue; }
      const lf = ss.map((f) => Math.log(Math.max(f.focus_raw, 1e-6))), la = ss.map((f) => Math.log(Math.max(f.alpha_raw, 1e-6)));
      prof.focus_log[key] = [mean(lf), std(lf) + 1e-6];
      prof.alpha_log[key] = [mean(la), std(la) + 1e-6];
      const hr = ss.map((f) => f.hr).filter(Boolean); if (hr.length) prof.hr[key] = median(hr);
      const rm = ss.map((f) => f.rmssd).filter(Boolean); if (rm.length) prof.rmssd[key] = median(rm);
    }
    const relaxEmg = settled('relax').filter((f) => f.bad_channels < 3).map((f) => f.emg_rms);
    if (relaxEmg.length) prof.emg_baseline = median(relaxEmg);
    if (this.only) {   // calibrazione rapida: solo concentrazione e relax, il resto resta quello salvato
      prof.quality = total ? +(good / total).toFixed(3) : 0;
      if (prof.focus_log.focus && prof.focus_log.relax && prof.focus_log.focus[0] - prof.focus_log.relax[0] < 0.05) prof.notes.push('Focus e relax quasi uguali: il focus userà una scala automatica');
      return prof;
    }
    const jaw = this.samples.jaw.map((f) => f.emg_rms);
    if (jaw.length) {
      prof.emg_clench = percentile(jaw, 90);
      if (prof.emg_baseline && prof.emg_clench < 2.5 * prof.emg_baseline) prof.notes.push('Mascella poco visibile nel segnale: stringi più forte');
    }
    const peaks = this.samples.blink.flatMap((f) => f.frontal_peaks.map(([, a]) => a));
    if (peaks.length >= 2) {
      const top = peaks.sort((a, b) => a - b).slice(-Math.max(2, peaks.length >> 1));
      prof.blink_amp = median(top);
    } else prof.notes.push('Pochi blink rilevati: verrà usata la soglia generica');
    const rolls = this.samples.tilt.map((f) => f.roll_deg);
    if (rolls.length) {
      const l = Math.min(...rolls), r = Math.max(...rolls);
      if (l < -6) prof.tilt_left = l;
      if (r > 6) prof.tilt_right = r;
      if (prof.tilt_left == null || prof.tilt_right == null) prof.notes.push('Inclinazione della testa poco ampia: verrà usata la soglia generica');
    }
    prof.quality = total ? +(good / total).toFixed(3) : 0;
    if (prof.focus_log.focus && prof.focus_log.relax && prof.focus_log.focus[0] - prof.focus_log.relax[0] < 0.05) {
      prof.notes.push('Focus e relax quasi uguali: il focus userà una scala automatica');
    }
    return prof;
  }
}
