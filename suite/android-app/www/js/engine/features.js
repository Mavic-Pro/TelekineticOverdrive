// Dai segnali grezzi agli "intenti" del giocatore: porting di features.py.
import * as dsp from './dsp.js';
import { EEG_FS, IMU_FS, PPG_FS } from './dsp.js';

const AF = [1, 2], TP = [0, 3];
const clip01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
const logistic = (z) => 1 / (1 + Math.exp(-Math.max(-30, Math.min(30, z))));

export const DEFAULTS = {
  notch_hz: 50, tilt_invert: false, pitch_invert: false, shake_axis: 2,
  tilt_threshold_deg: 14, nod_threshold_deg: 9, shake_threshold_dps: 55, stress_hr_rise_bpm: 10, bad_channels_limit: 3,
  window_s: 2, step_s: 0.1, hrv_window_s: 30, blink_threshold_uv: 110, jaw_threshold: 4,
  double_blink_min_s: 0.12, double_blink_max_s: 0.75, eyes_closed_alpha_ratio: 1.6,
};

// ------------------------------------------------------------------ buffer circolari
export class Ring {
  constructor(nch, cap) { this.nch = nch; this.cap = cap; this.data = Array.from({ length: nch }, () => new Float64Array(cap)); this.ts = new Float64Array(cap); this.n = 0; }
  push(sample, t) {
    const i = this.n % this.cap;
    for (let c = 0; c < this.nch; c++) this.data[c][i] = sample[c];
    this.ts[i] = t; this.n++;
  }
  /** ultimi n campioni: [canali, timestamp] */
  last(n) {
    n = Math.min(n, this.n, this.cap);
    const out = this.data.map(() => new Float64Array(n)), ts = new Float64Array(n);
    for (let k = 0; k < n; k++) {
      const i = (this.n - n + k) % this.cap;
      for (let c = 0; c < this.nch; c++) out[c][k] = this.data[c][i];
      ts[k] = this.ts[i];
    }
    return [out, ts];
  }
  get lastTime() { return this.n ? this.ts[(this.n - 1) % this.cap] : 0; }
}

export function createBuffers(seconds = 90) {
  return { eeg: new Ring(4, EEG_FS * seconds), ppg: new Ring(3, PPG_FS * seconds), acc: new Ring(3, IMU_FS * seconds), gyro: new Ring(3, IMU_FS * seconds) };
}

class RunningStat {
  constructor(tau = 120) { this.a = 1 / tau; this.mean = null; this.var = 0; }
  update(x) {
    if (this.mean == null) { this.mean = x; this.var = 0.05; return; }
    const d = x - this.mean; this.mean += this.a * d; this.var = (1 - this.a) * (this.var + this.a * d * d);
  }
  get std() { return Math.sqrt(Math.max(this.var, 1e-6)); }
}

// ------------------------------------------------------------------ estrattore
export class FeatureExtractor {
  constructor(cfg = {}, calibration = null) {
    this.c = { ...DEFAULTS, ...cfg };
    this.cal = calibration;
    this.emaFocus = null; this.emaRelax = null;
    this.lastBlinkTs = -1e9; this.lastPeakTs = -1e9; this.blinks = []; this.lastDoubleTs = -1e9;
    this.jawSince = null; this.eyesSince = null; this.stressSince = null;
    this.focusStat = new RunningStat(); this.alphaStat = new RunningStat(); this.alphaTStat = new RunningStat(400);
    this.emgBase = null; this.hrBase = null; this.hrHist = [];
    this.pitchHist = []; this.pitchBase = null; this.lastNod = -1e9; this.lastShake = -1e9;
  }

  get blinkThreshold() { const c = this.cal; return c?.blink_amp ? Math.max(60, Math.min(250, 0.5 * c.blink_amp)) : this.c.blink_threshold_uv; }
  get jawRatio() { const c = this.cal; return c?.emg_clench && c?.emg_baseline ? Math.max(2.5, Math.min(10, 0.5 * c.emg_clench / c.emg_baseline)) : this.c.jaw_threshold; }
  get tiltThreshold() {
    const c = this.cal;
    return c && c.tilt_left != null && c.tilt_right != null ? Math.max(8, Math.min(25, 0.55 * Math.min(Math.abs(c.tilt_left), Math.abs(c.tilt_right)))) : this.c.tilt_threshold_deg;
  }

  step(buf, now) {
    const nWin = Math.round(this.c.window_s * EEG_FS);
    const [raw, ts] = buf.eeg.last(nWin);
    if (raw[0].length < nWin / 2) return null;
    const f = { t: now, events: [], frontal_peaks: [], quality: [], hr: null, rmssd: null, hr_delta: null, eyes_closed: false, eyes_closed_for: 0, jaw_clench: false, jaw_for: 0, stress_for: 0 };
    f.quality = raw.map((ch) => +dsp.channelQuality(ch).toFixed(3));
    f.bad_channels = f.quality.filter((q) => q < 0.4).length;
    const eeg = raw.map((ch) => dsp.cleanEEG(ch, this.c.notch_hz));
    const [abs, rel] = dsp.bandPowers(eeg, EEG_FS);
    f.band_abs = abs; f.band_rel = rel;
    const [theta, alpha, beta] = [abs[1], abs[2], abs[3]];
    f.focus_raw = dsp.mean(AF.map((i) => beta[i] / Math.max(alpha[i] + theta[i], 1e-6)));
    f.alpha_raw = dsp.mean(rel[2]);
    f.alpha_temporal = dsp.mean(TP.map((i) => rel[2][i]));
    f.alpha_asym = +(Math.log(Math.max(abs[2][2], 1e-6)) - Math.log(Math.max(abs[2][1], 1e-6))).toFixed(3);
    this.detectBlinks(raw, ts, f);
    this.detectJaw(raw, f, now);
    this.heart(buf, f);
    this.head(buf, f, now);
    this.normalise(f);
    this.eyes(f, now);
    this.stress(f, now);
    return f;
  }

  detectBlinks(raw, ts, f) {
    const n = Math.round(1.25 * EEG_FS);
    const len = raw[0].length, start = Math.max(0, len - n);
    const seg = AF.map((c) => raw[c].subarray(start));
    const segTs = ts.subarray(start);
    if (seg[0].length < EEG_FS / 2) return;
    const filt = seg.map((x) => { const m = dsp.median(x); return dsp.bandpassBlink(x.map((v) => v - m)); });
    const x = filt[0].map((v, i) => (v + filt[1][i]) / 2);
    const { peaks, heights } = dsp.findPeaks(x, { height: 40, distance: Math.floor(0.15 * EEG_FS) });
    const newest = segTs[segTs.length - 1];
    const thr = this.blinkThreshold;
    peaks.forEach((p, k) => {
      const tp = segTs[p], h = heights[k];
      if (tp <= this.lastPeakTs + 0.1 || tp > newest - 0.08) return;
      this.lastPeakTs = tp;
      f.frontal_peaks.push([+tp.toFixed(3), +h.toFixed(1)]);
      if (h < thr) return;
      this.lastBlinkTs = tp;
      this.blinks.push(tp); if (this.blinks.length > 8) this.blinks.shift();
      f.events.push('blink');
      if (this.blinks.length >= 2) {
        const gap = this.blinks[this.blinks.length - 1] - this.blinks[this.blinks.length - 2];
        if (gap >= this.c.double_blink_min_s && gap <= this.c.double_blink_max_s && this.blinks[this.blinks.length - 2] > this.lastDoubleTs) {
          this.lastDoubleTs = tp; f.events.push('double_blink');
        }
      }
    });
  }

  detectJaw(raw, f, now) {
    const n = Math.round(0.5 * EEG_FS), len = raw[0].length;
    const rmsList = TP.map((c) => {
      const seg = raw[c].subarray(Math.max(0, len - n));
      const m = dsp.mean(seg);
      const x = dsp.highpassEMG(dsp.notch(seg.map((v) => v - m), this.c.notch_hz));
      return Math.sqrt(dsp.mean(x.map((v) => v * v)));
    });
    const rms = dsp.mean(rmsList);
    f.emg_rms = +rms.toFixed(3);
    let base = this.cal?.emg_baseline || this.emgBase;
    if (base == null) { this.emgBase = rms; base = rms; }
    const ratio = rms / Math.max(base, 1e-6);
    const on = this.jawRatio, off = on * 0.6;
    const clench = ratio > on || (this.jawSince != null && ratio > off);
    if (clench && f.bad_channels < 3) {
      if (this.jawSince == null) { this.jawSince = now; f.events.push('jaw_start'); }
      f.jaw_clench = true; f.jaw_for = now - this.jawSince;
    } else {
      if (this.jawSince != null) f.events.push('jaw_end');
      this.jawSince = null;
      this.emgBase = this.emgBase == null ? rms : 0.98 * this.emgBase + 0.02 * rms;
    }
  }

  heart(buf, f) {
    const [ppg] = buf.ppg.last(Math.round(this.c.hrv_window_s * PPG_FS));
    if (ppg[0].length < PPG_FS * 6) return;
    const ir = ppg[1];
    if (dsp.ptp(ir) < 1e-6) return;
    const [bpmLong, ibi] = dsp.heartFromPPG(ir, PPG_FS);
    const [bpmShort] = dsp.heartFromPPG(ir.subarray(Math.max(0, ir.length - 10 * PPG_FS)), PPG_FS);
    const bpm = bpmShort || bpmLong;
    if (bpm && bpm > 35 && bpm < 200) { f.hr = +bpm.toFixed(1); this.hrHist.push(bpm); if (this.hrHist.length > 240) this.hrHist.shift(); }
    const h = dsp.rmssd(ibi);
    if (h != null) f.rmssd = +h.toFixed(1);
  }

  head(buf, f, now) {
    const [acc] = buf.acc.last(Math.round(0.25 * IMU_FS));
    const samples = acc[0] ? Array.from(acc[0], (_, i) => [acc[0][i], acc[1][i], acc[2][i]]) : [];
    f.roll_deg = +dsp.headRoll(samples, this.c.tilt_invert).toFixed(2);
    f.pitch_deg = +dsp.headPitch(samples, this.c.pitch_invert).toFixed(2);
    // cenno "sì"
    const p = f.pitch_deg, thr = this.c.nod_threshold_deg;
    if (this.pitchBase == null) this.pitchBase = p;
    this.pitchHist.push([now, p]); if (this.pitchHist.length > 60) this.pitchHist.shift();
    const hist = this.pitchHist.filter(([t]) => now - t <= 1.2);
    if (now - this.lastNod > 0.9 && hist.length >= 4) {
      const peak = Math.max(...hist.map(([, x]) => x - this.pitchBase));
      if (peak > thr && Math.abs(p - this.pitchBase) < thr * 0.5) { this.lastNod = now; f.events.push('nod'); this.pitchHist = []; }
    }
    if (Math.abs(p - this.pitchBase) < thr * 0.5) this.pitchBase += 0.05 * (p - this.pitchBase);
    // "no" col capo
    const [gyro] = buf.gyro.last(IMU_FS);
    if (!gyro[0].length) {
      // senza giroscopio (Muse 2016) il "no" si riconosce da un'oscillazione rapida a destra e sinistra
      (this.rollHist ||= []).push([now, f.roll_deg]);
      this.rollHist = this.rollHist.filter(([t]) => now - t <= 1.2);
      if (now - this.lastShake >= 1) {
        const lim = this.c.tilt_threshold_deg * 0.7, signs = [];
        for (const [, r] of this.rollHist) if (Math.abs(r) > lim) { const s = r > 0 ? 1 : -1; if (signs.at(-1) !== s) signs.push(s); }
        if (signs.length >= 3) { this.lastShake = now; f.events.push('shake'); this.rollHist = []; }
      }
    } else if (gyro[0].length >= IMU_FS / 2 && now - this.lastShake >= 1) {
      const g = gyro[this.c.shake_axis], th = this.c.shake_threshold_dps;
      const signs = []; for (const v of g) if (Math.abs(v) > th) signs.push(v > 0 ? 1 : -1);
      let flips = 0; for (let i = 1; i < signs.length; i++) if (signs[i] !== signs[i - 1]) flips++;
      if (flips >= 2) { this.lastShake = now; f.events.push('shake'); }
    }
  }

  normalise(f) {
    const c = this.cal;
    const lf = Math.log(Math.max(f.focus_raw, 1e-6)), la = Math.log(Math.max(f.alpha_raw, 1e-6));
    this.focusStat.update(lf); this.alphaStat.update(la);
    let focus;
    if (c?.focus_log?.focus && c?.focus_log?.relax && c.focus_log.focus[0] - c.focus_log.relax[0] > 0.05) {
      const lo = c.focus_log.relax[0], hi = c.focus_log.focus[0]; focus = clip01((lf - lo) / (hi - lo));
    } else focus = logistic((lf - this.focusStat.mean) / this.focusStat.std);
    const parts = {};
    if (c?.alpha_log?.relax && c?.alpha_log?.focus && c.alpha_log.relax[0] - c.alpha_log.focus[0] > 0.03) {
      const lo = c.alpha_log.focus[0], hi = c.alpha_log.relax[0]; parts.alpha = clip01((la - lo) / (hi - lo));
    } else parts.alpha = logistic((la - this.alphaStat.mean) / this.alphaStat.std);
    if (f.hr != null) {
      const hrR = c?.hr?.relax, hrF = c?.hr?.focus;
      if (hrR && hrF && hrF - hrR > 2) parts.heart = clip01((hrF - f.hr) / (hrF - hrR));
      else { const base = this.hrReference(); if (base) parts.heart = clip01(0.5 + (base - f.hr) / 12); }
    }
    if (f.rmssd != null) {
      const rR = c?.rmssd?.relax, rF = c?.rmssd?.focus;
      parts.hrv = rR && rF && rR - rF > 3 ? clip01((f.rmssd - rF) / (rR - rF)) : clip01((f.rmssd - 20) / 60);
    }
    const W = { alpha: 0.5, heart: 0.25, hrv: 0.25 };
    const tot = Object.keys(parts).reduce((a, k) => a + W[k], 0);
    const relax = tot ? Object.keys(parts).reduce((a, k) => a + parts[k] * W[k], 0) / tot : 0;
    let a = 1 - Math.exp(-this.c.step_s / 1.0);
    if (f.bad_channels >= this.c.bad_channels_limit) a *= 0.2;
    this.emaFocus = this.emaFocus == null ? focus : this.emaFocus + a * (focus - this.emaFocus);
    this.emaRelax = this.emaRelax == null ? relax : this.emaRelax + a * (relax - this.emaRelax);
    f.focus = +this.emaFocus.toFixed(4); f.relax = +this.emaRelax.toFixed(4);
  }

  hrReference() {
    if (this.cal?.hr?.relax) return this.cal.hr.relax;
    if (this.hrBase == null && this.hrHist.length >= 40) this.hrBase = dsp.median(this.hrHist);
    return this.hrBase;
  }

  eyes(f, now) {
    const c = this.cal, at = f.alpha_temporal;
    let thr;
    if (c?.alpha_temporal?.open && c?.alpha_temporal?.closed && c.alpha_temporal.closed > c.alpha_temporal.open * 1.15) {
      thr = c.alpha_temporal.open + 0.5 * (c.alpha_temporal.closed - c.alpha_temporal.open);
    } else {
      if (!this.eyesSince) this.alphaTStat.update(at);
      thr = (this.alphaTStat.mean || at) * this.c.eyes_closed_alpha_ratio;
    }
    const recentBlink = this.blinks.length ? now - this.lastBlinkTs < 0.8 : false;
    if (at > thr && !recentBlink && f.bad_channels < 3) {
      this.eyesSince = this.eyesSince || now; f.eyes_closed = true; f.eyes_closed_for = +(now - this.eyesSince).toFixed(2);
    } else this.eyesSince = null;
  }

  stress(f, now) {
    const base = this.hrReference();
    if (f.hr == null || base == null) { this.stressSince = null; return; }
    f.hr_delta = +(f.hr - base).toFixed(1);
    if (f.hr_delta > this.c.stress_hr_rise_bpm) { this.stressSince = this.stressSince || now; f.stress_for = +(now - this.stressSince).toFixed(2); }
    else this.stressSince = null;
  }
}
