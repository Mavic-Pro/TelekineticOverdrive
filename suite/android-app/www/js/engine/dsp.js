// Elaborazione del segnale in JavaScript: stessa matematica della versione Python
// (scipy sosfiltfilt, welch, find_peaks), verificata numericamente nei test.
import { SOS } from './coeffs.js';

export const EEG_FS = 256, PPG_FS = 64, IMU_FS = 52;
export const BANDS = [[1, 4], [4, 8], [8, 13], [13, 30], [30, 44]];
export const BAND_NAMES = ['delta', 'theta', 'alpha', 'beta', 'gamma'];

// ------------------------------------------------------------------ statistica di base
export const mean = (a) => { let s = 0; for (const v of a) s += v; return a.length ? s / a.length : 0; };
export function median(a) {
  if (!a.length) return 0;
  const s = Float64Array.from(a).sort();
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
export function std(a) { const m = mean(a); let s = 0; for (const v of a) s += (v - m) ** 2; return Math.sqrt(s / Math.max(1, a.length)); }
export function percentile(a, p) {
  const s = Float64Array.from(a).sort();
  if (!s.length) return 0;
  const idx = (p / 100) * (s.length - 1), lo = Math.floor(idx), hi = Math.ceil(idx);
  return s[lo] + (s[hi] - s[lo]) * (idx - lo);
}
export const ptp = (a) => { let lo = Infinity, hi = -Infinity; for (const v of a) { if (v < lo) lo = v; if (v > hi) hi = v; } return a.length ? hi - lo : 0; };

// ------------------------------------------------------------------ filtri (sezioni del secondo ordine)
function lfilterZi(s) {
  const [b0, b1, b2, a0, a1, a2] = s.map((v) => v / s[3]);
  // (I - companion(a).T) zi = b[1:] - a[1:] * b0
  const m00 = 1 + a1, m01 = -1, m10 = a2, m11 = 1;
  const r0 = b1 - a1 * b0, r1 = b2 - a2 * b0;
  const det = m00 * m11 - m01 * m10;
  return [(r0 * m11 - m01 * r1) / det, (m00 * r1 - m10 * r0) / det];
}

function sosZi(sos) {
  let scale = 1;
  return sos.map((s) => {
    const zi = lfilterZi(s).map((v) => v * scale);
    scale *= (s[0] + s[1] + s[2]) / (s[3] + s[4] + s[5]);
    return zi;
  });
}
const ziCache = new Map();

/** filtraggio a fase zero, come scipy.signal.sosfiltfilt con estensione dispari */
export function sosfiltfilt(name, x, padlen) {
  const sos = SOS[name];
  if (!ziCache.has(name)) ziCache.set(name, sosZi(sos));
  const zi = ziCache.get(name);
  const n = x.length;
  const p = Math.min(padlen, n - 1);
  const ext = new Float64Array(n + 2 * p);
  for (let i = 0; i < p; i++) ext[i] = 2 * x[0] - x[p - i];
  for (let i = 0; i < n; i++) ext[p + i] = x[i];
  for (let i = 0; i < p; i++) ext[p + n + i] = 2 * x[n - 1] - x[n - 2 - i];
  // passata in avanti: ogni sezione parte dallo stato stazionario scalato sul primo campione
  let y = filtWithZi(sos, zi, ext);
  y.reverse();
  y = filtWithZi(sos, zi, y);
  y.reverse();
  return y.subarray(p, p + n);
}

function filtWithZi(sos, zi, x) {
  const x0 = x[0];
  // scipy: zi * x[0] applicato a tutte le sezioni (zi già include la scala tra sezioni)
  const y = Float64Array.from(x);
  sos.forEach((s, k) => {
    const [b0, b1, b2, , a1, a2] = s;
    let z0 = zi[k][0] * x0, z1 = zi[k][1] * x0;
    for (let i = 0; i < y.length; i++) {
      const xi = y[i], yi = b0 * xi + z0;
      z0 = b1 * xi - a1 * yi + z1;
      z1 = b2 * xi - a2 * yi;
      y[i] = yi;
    }
  });
  return y;
}

const demean = (x) => { const m = mean(x); return x.map((v) => v - m); };

export function bandpassEEG(x) { return x.length < 30 ? demean(x) : sosfiltfilt('bp_1_45_256', x, 39); }
export function bandpassBlink(x) { return x.length < 30 ? demean(x) : sosfiltfilt('bp_05_10_256', x, 39); }
export function highpassEMG(x) { return x.length < 30 ? demean(x) : sosfiltfilt('hp_35_256', x, 39); }
export function bandpassPPG(x) { return x.length < 30 ? demean(x) : sosfiltfilt('bp_07_35_64', x, 39); }
export function notch(x, f0) {
  if (!f0 || x.length < 30) return x;
  return sosfiltfilt(`notch_${Math.round(f0)}_256`, x, 9);
}

export function cleanEEG(ch, notchHz) {
  const m = median(ch);
  return bandpassEEG(notch(ch.map((v) => v - m), notchHz));
}

// ------------------------------------------------------------------ spettro
function fft(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { [re[i], re[j]] = [re[j], re[i]]; [im[i], im[j]] = [im[j], im[i]]; }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = -2 * Math.PI / len, wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) {
        const ar = re[i + k], ai = im[i + k];
        const br = re[i + k + len / 2] * cr - im[i + k + len / 2] * ci;
        const bi = re[i + k + len / 2] * ci + im[i + k + len / 2] * cr;
        re[i + k] = ar + br; im[i + k] = ai + bi;
        re[i + k + len / 2] = ar - br; im[i + k + len / 2] = ai - bi;
        const t = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = t;
      }
    }
  }
}

/** densità spettrale di Welch (finestra di Hann, metà sovrapposizione), come scipy.signal.welch */
export function welch(x, fs) {
  const nper = Math.min(x.length, fs);
  const N = 1 << Math.round(Math.log2(nper)); // 256
  const step = nper >> 1;
  const w = new Float64Array(N);
  for (let i = 0; i < N; i++) w[i] = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / N);
  let wss = 0; for (const v of w) wss += v * v;
  const nf = N / 2 + 1;
  const p = new Float64Array(nf);
  let segs = 0;
  for (let s = 0; s + N <= x.length; s += step) {
    const seg = x.subarray ? x.subarray(s, s + N) : x.slice(s, s + N);
    const m = mean(seg);
    const re = new Float64Array(N), im = new Float64Array(N);
    for (let i = 0; i < N; i++) re[i] = (seg[i] - m) * w[i];
    fft(re, im);
    for (let k = 0; k < nf; k++) p[k] += re[k] * re[k] + im[k] * im[k];
    segs++;
  }
  const scale = 1 / (fs * wss * Math.max(1, segs));
  for (let k = 0; k < nf; k++) p[k] *= scale * (k === 0 || k === nf - 1 ? 1 : 2);
  const f = Float64Array.from({ length: nf }, (_, k) => (k * fs) / N);
  return [f, p];
}

/** potenze assolute e relative per banda: array [banda][canale] */
export function bandPowers(chans, fs) {
  const abs = BANDS.map(() => new Array(chans.length).fill(0));
  chans.forEach((x, c) => {
    const [f, p] = welch(x, fs);
    BANDS.forEach(([lo, hi], b) => {
      const idx = [];
      for (let k = 0; k < f.length; k++) if (f[k] >= lo && f[k] < hi) idx.push(k);
      if (idx.length > 1) {
        let s = 0;
        for (let j = 1; j < idx.length; j++) s += 0.5 * (p[idx[j]] + p[idx[j - 1]]) * (f[idx[j]] - f[idx[j - 1]]);
        abs[b][c] = s;
      } else abs[b][c] = idx.reduce((a, k) => a + p[k], 0);
    });
  });
  const rel = abs.map((row) => row.slice());
  for (let c = 0; c < chans.length; c++) {
    const tot = Math.max(abs.reduce((a, row) => a + row[c], 0), 1e-9);
    for (let b = 0; b < BANDS.length; b++) rel[b][c] = abs[b][c] / tot;
  }
  return [abs, rel];
}

// ------------------------------------------------------------------ picchi (scipy.signal.find_peaks)
export function findPeaks(x, { height = null, distance = null, prominence = null } = {}) {
  // massimi locali, con i plateau ridotti al punto centrale
  let peaks = [];
  let i = 1;
  const n = x.length;
  while (i < n - 1) {
    if (x[i - 1] < x[i]) {
      let ahead = i + 1;
      while (ahead < n - 1 && x[ahead] === x[i]) ahead++;
      if (x[ahead] < x[i]) { peaks.push((i + ahead - 1) >> 1); i = ahead; }
    }
    i++;
  }
  let heights = peaks.map((p) => x[p]);
  if (height != null) {
    const keep = heights.map((h) => h >= height);
    peaks = peaks.filter((_, k) => keep[k]); heights = heights.filter((_, k) => keep[k]);
  }
  if (distance != null && peaks.length > 1) {
    const keep = new Array(peaks.length).fill(true);
    const order = peaks.map((_, k) => k).sort((a, b) => heights[a] - heights[b]);
    for (let oi = order.length - 1; oi >= 0; oi--) {
      const j = order[oi];
      if (!keep[j]) continue;
      for (let k = j - 1; k >= 0 && peaks[j] - peaks[k] < distance; k--) keep[k] = false;
      for (let k = j + 1; k < peaks.length && peaks[k] - peaks[j] < distance; k++) keep[k] = false;
    }
    peaks = peaks.filter((_, k) => keep[k]); heights = heights.filter((_, k) => keep[k]);
  }
  let proms = null;
  if (prominence != null) {
    proms = peaks.map((p) => {
      let lmin = x[p], rmin = x[p];
      for (let k = p - 1; k >= 0 && x[k] <= x[p]; k--) lmin = Math.min(lmin, x[k]);
      for (let k = p + 1; k < n && x[k] <= x[p]; k++) rmin = Math.min(rmin, x[k]);
      return x[p] - Math.max(lmin, rmin);
    });
    const keep = proms.map((pr) => pr >= prominence);
    peaks = peaks.filter((_, k) => keep[k]); heights = heights.filter((_, k) => keep[k]); proms = proms.filter((_, k) => keep[k]);
  }
  return { peaks, heights, prominences: proms };
}

// ------------------------------------------------------------------ qualità, cuore, testa
export function channelQuality(ch) {
  const m = median(ch);
  const mad = 1.4826 * median(ch.map((v) => Math.abs(v - m)));
  let q = 1;
  if (mad > 60) q = Math.max(0, Math.min(1, 1 - (mad - 60) / 120));
  if (mad < 0.8) q = 0;
  if (ptp(ch) > 1500) q = 0;
  return q;
}

export function heartFromPPG(ppg, fs) {
  if (ppg.length < fs * 4) return [null, []];
  const m = mean(ppg);
  let x = bandpassPPG(Float64Array.from(ppg, (v) => v - m));
  const sd = std(x) + 1e-9;
  x = x.map((v) => v / sd);
  const { peaks } = findPeaks(x, { distance: Math.floor(fs * 0.33), prominence: 0.6 });
  if (peaks.length < 3) return [null, []];
  const t = peaks.map((p) => p / fs);
  let ibi = [];
  for (let i = 1; i < t.length; i++) ibi.push(t[i] - t[i - 1]);
  ibi = ibi.filter((v) => v > 0.33 && v < 1.6);
  if (ibi.length < 2) return [null, ibi];
  const med = median(ibi);
  ibi = ibi.filter((v) => Math.abs(v - med) < 0.3 * med);
  if (ibi.length < 2) return [null, ibi];
  return [60 / median(ibi), ibi];
}

export function rmssd(ibi) {
  if (ibi.length < 4) return null;
  let d = [];
  for (let i = 1; i < ibi.length; i++) d.push(ibi[i] - ibi[i - 1]);
  d = d.filter((v) => Math.abs(v) < 0.25);
  if (d.length < 3) return null;
  return Math.sqrt(mean(d.map((v) => v * v))) * 1000;
}

export function headRoll(acc, invert) {
  if (!acc.length) return 0;
  const m = [0, 1, 2].map((k) => mean(acc.map((s) => s[k])));
  const r = (Math.atan2(m[1], m[2]) * 180) / Math.PI;
  return invert ? -r : r;
}
export function headPitch(acc, invert) {
  if (!acc.length) return 0;
  const m = [0, 1, 2].map((k) => mean(acc.map((s) => s[k])));
  const p = (Math.atan2(m[0], Math.hypot(m[1], m[2])) * 180) / Math.PI;
  return invert ? -p : p;
}
