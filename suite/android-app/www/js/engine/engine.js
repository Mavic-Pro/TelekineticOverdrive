// Motore del sito: sorgente (Muse via Bluetooth o simulatore), feature, calibrazione, profili.
import { FeatureExtractor } from './features.js';
import { CalibrationSession } from './calibration.js';
import { MuseBLE, supported } from './muse-ble.js';
import { SimMind } from './sim.js';
import { t } from '../i18n.js';

const PALETTE = ['#ff5d8f', '#4cc9f0', '#ffd23f', '#7ae582', '#c77dff', '#ff8c42', '#f8f9fa', '#2ec4b6'];

// ------------------------------------------------------------------ profili (salvati nel browser)
export class Profiles {
  constructor() { this.load(); }
  load() { try { this.map = JSON.parse(localStorage.getItem('na_profiles') || '{}'); } catch { this.map = {}; } }
  save() { try { localStorage.setItem('na_profiles', JSON.stringify(this.map)); } catch { /* spazio pieno */ } }
  all() { return Object.values(this.map).sort((a, b) => a.name.localeCompare(b.name)); }
  get(id) { return id ? this.map[id] || null : null; }
  byName(name) { const k = name.trim().toLowerCase(); return this.all().find((p) => p.name.trim().toLowerCase() === k) || null; }
  create(name, color) {
    name = String(name || '').trim().slice(0, 16) || 'Giocatore';
    const ex = this.byName(name);
    if (ex) { if (color) { ex.color = color; this.save(); } return ex; }
    const slug = name.toLowerCase().normalize('NFD').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 24) || 'giocatore';
    const used = new Set(this.all().map((p) => p.color));
    const p = { id: `${slug}-${Math.random().toString(16).slice(2, 6)}`, name, color: color || PALETTE.find((c) => !used.has(c)) || PALETTE[used.size % 8],
      calibration: null, best: {}, played: 0, stars_total: 0, wins: 0, created: new Date().toISOString().slice(0, 19) };
    this.map[p.id] = p; this.save();
    return p;
  }
  update(p) { this.map[p.id] = p; this.save(); }
  remove(id) { delete this.map[id]; this.save(); }
  pub(p) { const { calibration, ...rest } = p; return { ...rest, calibrated: !!calibration }; }
}

// ------------------------------------------------------------------ archivio (sessioni e partite)
export const archive = {
  list(kind) { try { return JSON.parse(localStorage.getItem('na_' + kind) || '[]'); } catch { return []; } },
  add(kind, item, max = 30) {
    const l = this.list(kind); l.unshift(item);
    while (l.length > max) l.pop();
    for (;;) {
      try { localStorage.setItem('na_' + kind, JSON.stringify(l)); break; } catch { if (l.length <= 1) break; l.pop(); }
    }
  },
  get(kind, id) { return this.list(kind).find((x) => x.id === id) || null; },
};

export const stamp = () => {
  const d = new Date(), p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
};

// ------------------------------------------------------------------ motore del segnale
export class MindEngine {
  constructor() {
    this.sim = new SimMind();
    this.muse = null;
    this.source = this.sim;
    this.cfg = {};
    this.calibrationProfile = null;
    this.extractor = new FeatureExtractor(this.cfg);
    this.calib = null; this.calibPid = null;
    this.listeners = new Set();
    this.last = null;
    this._t = performance.now();
    setInterval(() => this.tick(), 100);
  }
  get simulated() { return this.source === this.sim; }
  /** chiamato da un orologio che non rallenta in background (vedi hub.keepAwake) */
  pump() { if (performance.now() - this._t > 95) this.tick(); }
  get bluetooth() { return supported(); }
  museInfo() {
    const s = this.source;
    return { id: this.simulated ? '' : (s.device?.id || ''), name: s.name, status: s.status, connected: !!s.connected && !this.simulated, error: this.error || '', model: this.simulated ? 'sim' : (s.model || ''), heart: this.simulated || s.hasPPG !== false };
  }

  /** device: dispositivo trovato dalla ricerca automatica (facoltativo) */
  async connectMuse(device = null) {
    this.error = '';
    try {
      if (device && this.muse?.device && this.muse.device.id !== device.id) { this.muse.disconnect(); this.muse = null; }
      this.muse = this.muse || new MuseBLE();
      this.muse.onchange = () => { this.emit({ type: '_muse' }); if (!this.muse.connected && this.source === this.muse) this.emit({ type: '_muse' }); };
      if (device && !this.muse.device) await this.muse.connect(device);
      else if (this.muse.device) await this.muse.reconnect(); else await this.muse.connect();
      this.source = this.muse;
      this.setCalibration(this.calibrationProfile);
    } catch (e) {
      this.error = e?.message || String(e);
      throw e;
    } finally { this.emit({ type: '_muse' }); }
  }
  useSimulator() { if (this.muse) this.muse.disconnect(); this.source = this.sim; this.emit({ type: '_muse' }); }

  setCalibration(prof) {
    this.calibrationProfile = prof || null;
    this.extractor = new FeatureExtractor(this.cfg, this.calibrationProfile);
  }

  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  emit(m) { for (const fn of this.listeners) fn(m); }

  tick() {
    const now = performance.now(), dt = (now - this._t) / 1000; this._t = now;
    let packet, feat = null;
    if (this.simulated) {
      packet = this.sim.step(dt, { tilt_threshold: this.extractor.tiltThreshold });
      feat = packet._fake; delete packet._fake;
      if (this.calib) this.simScript(now / 1000);
    } else {
      const f = this.extractor.step(this.source.buffers, now / 1000);
      if (!f) { this.emit({ type: 'mind', mind: { ...(this.last || {}), stale: true, events: [] } }); return; }
      feat = f;
      packet = {
        focus: f.focus, relax: f.relax, hr: f.hr, hr_delta: f.hr_delta, rmssd: f.rmssd, roll: f.roll_deg, pitch: f.pitch_deg,
        jaw: f.jaw_clench, jaw_for: +f.jaw_for.toFixed(2), eyes_closed: f.eyes_closed, eyes_for: f.eyes_closed_for,
        events: f.events, quality: f.quality, bad: f.bad_channels, stale: this.source.stale,
        bands: f.band_rel.map((row) => +(row.reduce((a, b) => a + b, 0) / row.length).toFixed(4)),
        asym: f.alpha_asym, tilt_thr: this.extractor.tiltThreshold,
      };
    }
    packet.t = +(now / 1000).toFixed(3);
    this.last = packet;
    if (this.calib) this.calibStep(feat, now / 1000);
    this.emit({ type: 'mind', mind: packet });
  }

  // ---------------------------------------------------------------- calibrazione
  /** opts.quick: calibrazione rapida (10 s di relax e 10 di concentrazione) prima di una partita */
  startCalibration(pid, opts = {}) {
    this.calibPid = pid;
    this.calibQuick = !!opts.quick;
    this.setCalibration(null);
    this.calib = new CalibrationSession((this.simulated ? 0.2 : 1) * (opts.quick ? 0.5 : 1), opts.quick ? ['relax', 'focus'] : null);
  }
  cancelCalibration() { this.calib = null; this.calibPid = null; }
  calibStep(f, now) {
    const changed = this.calib.feed(f, now);
    const pr = this.calib.progress(now);
    if (pr.title) { pr.title = t(pr.title); pr.instructions = t(pr.instructions); }
    pr.phases = pr.phases.map((ph) => ({ ...ph, title: t(ph.title) }));
    this.emit({ type: 'calibration', pid: this.calibPid, progress: pr });
    if (changed === 'done') {
      const prof = this.calib.compute();
      prof.notes = prof.notes.map((n) => t(n));
      const pid = this.calibPid;
      this.calib = null; this.calibPid = null;
      if (this.simulated) this.sim.set({ focus: 0.4, relax: 0.5, jaw_clench: false, head_roll_deg: 0 });
      this.emit({ type: '_calibrated', pid, profile: prof, quick: this.calibQuick });
    }
  }
  simScript(now) {
    const ph = this.calib?.current?.[0];
    const s = this.sim;
    if (ph === 'relax') s.set({ focus: 0.15, relax: 0.85, jaw_clench: false, head_roll_deg: 0 });
    else if (ph === 'focus') s.set({ focus: 0.9, relax: 0.15 });
    else if (ph === 'blink') { s.set({ focus: 0.4, relax: 0.4 }); if (Math.floor(now * 10) % 15 === 0) s.action('double_blink'); }
    else if (ph === 'jaw') s.set({ jaw_clench: Math.floor(now) % 2 === 0 });
    else if (ph === 'tilt') s.set({ jaw_clench: false, head_roll_deg: [-25, 0, 25, 0][Math.floor(now) % 4] });
  }

  simMessage(m) {
    if (!this.simulated) return;
    if (m.action === 'set') {
      const ok = ['focus', 'relax', 'eyes_closed', 'jaw_clench', 'head_roll_deg', 'head_pitch_deg', 'stress'];
      this.sim.set(Object.fromEntries(Object.entries(m.state || {}).filter(([k]) => ok.includes(k))));
    } else this.sim.action(m.action);
  }
}
