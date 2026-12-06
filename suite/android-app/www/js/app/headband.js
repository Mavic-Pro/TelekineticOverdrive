// Una fascia per giocatore: Muse 2 / Muse 2016 via Bluetooth, oppure il simulatore.
// Tiene l'ultimo pacchetto di segnali, gli eventi in coda e la calibrazione salvata per nome.
import { MindEngine } from '../engine/engine.js';
import { t } from '../i18n.js';

export class Headband {
  constructor(key) {
    this.key = key;                    // prefisso per il salvataggio
    this.engine = new MindEngine();
    this.mind = {};
    this.events = [];
    this.calibrating = false;
    this.progress = null;
    this.note = '';
    this.wantSim = false;
    this.onchange = () => {};
    this.engine.on((m) => {
      if (m.type === 'mind') { this.mind = m.mind; this.events.push(...(m.mind.events || [])); }
      else if (m.type === 'calibration') { this.progress = m.progress; this.onchange(); }
      else if (m.type === '_calibrated') {
        this.calibrating = false; this.progress = null;
        let prof = m.profile;
        if (m.quick && this.saved) {
          // rapida: aggiorna solo concentrazione, relax e battito; blink, mascella e testa restano quelli salvati
          const keep = ['focus_log', 'alpha_log', 'hr', 'rmssd', 'emg_baseline'];
          prof = { ...this.saved, ...Object.fromEntries(keep.filter((k) => prof[k] != null && (typeof prof[k] !== 'object' || Object.keys(prof[k]).length)).map((k) => [k, prof[k]])),
            quick_at: prof.created, notes: prof.notes };
        }
        this.engine.setCalibration(prof);
        this.saveProfile(prof);
        this.note = [t(m.quick ? 'Calibrazione rapida fatta.' : 'Calibrazione fatta e salvata.'), ...(prof.notes || []).map((x) => t(x))].join(' ');
        this.quick = false;
        this.onchange();
        this.oncalibrated?.(m.quick);
      } else if (m.type === '_muse') this.onchange();
    });
  }
  get simulated() { return this.engine.simulated; }
  /** collegata a qualcosa che manda dati: un Muse vero o il simulatore scelto apposta */
  get active() { return this.wantSim ? this.simulated : !this.simulated && this.engine.museInfo().connected; }
  get info() { return this.engine.museInfo(); }
  status() {
    if (this.wantSim) return t('simulatore');
    const i = this.info;
    if (this.simulated) return i.error ? t('non collegata: {e}', { e: i.error }) : t('non collegata');
    return `${i.name} · ${i.model || 'Muse'} · ${t(i.status)}${i.heart ? '' : ' · ' + t('senza battito')}`;
  }
  /** device: fascia trovata dalla ricerca automatica (facoltativo; senza, si sceglie dall'elenco) */
  async connect(device = null) {
    this.wantSim = false;
    try { await this.engine.connectMuse(device); } catch { /* l'errore è in info.error */ }
    this.onchange();
    return this.active;
  }
  /** indirizzo Bluetooth della fascia collegata ('' se nessuna) */
  get id() { return this.active && !this.simulated ? this.info.id : ''; }
  useSim(on) {
    this.wantSim = on;
    if (on) this.engine.useSimulator();
    this.onchange();
  }
  /** segnali solo se la fascia è "attiva": niente dati del simulatore quando si aspetta un Muse vero */
  read() {
    const ev = this.events.splice(0);
    if (!this.active) return { m: null, ev: [] };
    return { m: this.mind, ev };
  }
  // ---------------------------------------------------------------- calibrazione per nome
  // La calibrazione è della persona, non del gioco: la stessa vale per Ollie e Overdrive (chiave na_cal_<nome>).
  // Se manca, provo le chiavi delle app separate di prima (to0_cal_Nome, tod1_cal_Nome...), che arrivano da un backup.
  static calKey(name) { return `na_cal_${String(name).trim().toLowerCase()}`; }
  loadProfile(name) {
    let prof = null;
    const keys = [Headband.calKey(name), ...['to0', 'to1', 'tod0', 'tod1'].map((k) => `${k}_cal_${name}`)];
    for (const k of keys) {
      try { prof = JSON.parse(localStorage.getItem(k) || 'null'); } catch { prof = null; }
      if (prof) break;
    }
    this.engine.setCalibration(prof);
    this.saved = prof;
    this.profileName = name;
    this.note = prof ? t('Calibrazione salvata di {n}.', { n: name }) : t('Consigliato: calibra prima di guidare.');
    return prof;
  }
  saveProfile(prof) { this.saved = prof; try { localStorage.setItem(Headband.calKey(this.profileName), JSON.stringify(prof)); } catch { /* */ } }
  calibrate() {
    if (this.calibrating) return;
    this.calibrating = true;
    this.engine.startCalibration(this.key);
    this.onchange();
  }
  /** calibrazione rapida prima della partita: solo se ce n'è già una completa salvata */
  quickCalibrate() {
    if (this.calibrating || !this.saved || !this.active) return false;
    this.calibrating = true; this.quick = true;
    this.engine.startCalibration(this.key, { quick: true });
    this.onchange();
    return true;
  }
  cancelCalibration() { this.engine.cancelCalibration(); this.calibrating = false; this.quick = false; this.progress = null; this.engine.setCalibration(this.saved || null); this.onchange(); }
  // ---------------------------------------------------------------- simulatore
  sim(state) { this.engine.simMessage({ action: 'set', state }); }
  simAction(a) { this.engine.simMessage({ action: a }); }
}
