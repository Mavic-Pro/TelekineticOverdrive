"""Dai segnali grezzi agli "intenti" del giocatore.

Ogni ``step`` (4 volte al secondo) produce un oggetto :class:`Features` con:

* potenze di banda per canale (delta, theta, alpha, beta, gamma);
* **focus** 0..1: rapporto beta/(alpha+theta) sui canali frontali;
* **relax** 0..1: mix di alpha, battito che scende e HRV che sale;
* eventi discreti: blink, doppio blink, mascella serrata, occhi chiusi;
* battito, HRV, inclinazione della testa, qualità degli elettrodi.

Tutto viene normalizzato sulla calibrazione del giocatore quando disponibile,
altrimenti su statistiche mobili della sessione.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import asdict, dataclass, field

import numpy as np
from scipy.signal import find_peaks

from ..muse.base import EEG_FS, IMU_FS, PPG_FS, SignalBuffers
from . import dsp

_AF = [1, 2]   # AF7, AF8
_TP = [0, 3]   # TP9, TP10


def _clip01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def _logistic(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


@dataclass
class Features:
    t: float = 0.0
    band_abs: list = field(default_factory=list)      # 5 x 4, µV²
    band_rel: list = field(default_factory=list)      # 5 x 4, frazioni
    focus_raw: float = 0.0
    alpha_raw: float = 0.0
    alpha_temporal: float = 0.0
    emg_rms: float = 0.0
    quality: list = field(default_factory=lambda: [0.0] * 4)
    bad_channels: int = 4
    hr: float | None = None
    rmssd: float | None = None
    roll_deg: float = 0.0
    pitch_deg: float = 0.0
    alpha_asym: float = 0.0   # ln(alpha AF8) - ln(alpha AF7): >0 = più alpha a destra
    # normalizzati
    focus: float = 0.0
    relax: float = 0.0
    relax_parts: dict = field(default_factory=dict)
    eyes_closed: bool = False
    eyes_closed_for: float = 0.0
    jaw_clench: bool = False
    jaw_for: float = 0.0
    hr_delta: float | None = None
    stress_for: float = 0.0
    events: list = field(default_factory=list)
    frontal_peaks: list = field(default_factory=list)  # (t, ampiezza) per la calibrazione

    def to_dict(self) -> dict:
        return asdict(self)


class _RunningStat:
    """Media e deviazione mobili (esponenziali), per quando manca la calibrazione."""

    def __init__(self, tau_steps: float = 120.0):
        self.a = 1.0 / tau_steps
        self.mean: float | None = None
        self.var = 0.0

    def update(self, x: float) -> None:
        if self.mean is None:
            self.mean, self.var = x, 0.05
            return
        d = x - self.mean
        self.mean += self.a * d
        self.var = (1 - self.a) * (self.var + self.a * d * d)

    @property
    def std(self) -> float:
        return math.sqrt(max(self.var, 1e-6))


class FeatureExtractor:
    def __init__(self, cfg, calibration=None):
        self.cfg = cfg
        self.fc = cfg.features
        self.calibration = calibration
        self._ema_focus: float | None = None
        self._ema_relax: float | None = None
        self._last_blink_ts = -1e9
        self._last_peak_ts = -1e9
        self._blinks: deque[float] = deque(maxlen=8)
        self._last_double_ts = -1e9
        self._jaw_on_since: float | None = None
        self._eyes_since: float | None = None
        self._stress_since: float | None = None
        self._focus_stat = _RunningStat()
        self._alpha_stat = _RunningStat()
        self._alpha_t_stat = _RunningStat(400.0)
        self._emg_baseline: float | None = None
        self._hr_baseline: float | None = None
        self._hr_hist: deque[float] = deque(maxlen=240)
        self._last: Features | None = None
        self._pitch_hist: deque[tuple[float, float]] = deque(maxlen=60)
        self._pitch_base: float | None = None
        self._last_nod = -1e9
        self._last_shake = -1e9

    # ---------------------------------------------------------------- soglie
    @property
    def blink_threshold(self) -> float:
        c = self.calibration
        if c and c.blink_amp:
            return float(np.clip(0.5 * c.blink_amp, 60.0, 250.0))
        return self.fc.blink_threshold_uv

    @property
    def jaw_ratio(self) -> float:
        c = self.calibration
        if c and c.emg_clench and c.emg_baseline:
            return float(np.clip(0.5 * c.emg_clench / c.emg_baseline, 2.5, 10.0))
        return self.fc.jaw_threshold

    @property
    def tilt_threshold(self) -> float:
        c = self.calibration
        if c and c.tilt_left is not None and c.tilt_right is not None:
            return float(np.clip(0.55 * min(abs(c.tilt_left), abs(c.tilt_right)), 8.0, 25.0))
        return self.cfg.control.tilt_threshold_deg

    # ---------------------------------------------------------------- passo
    def step(self, buf: SignalBuffers, now: float) -> Features | None:
        n_win = int(self.fc.window_s * EEG_FS)
        raw, ts = buf.eeg.last(n_win)
        if len(raw) < n_win // 2:
            return None
        f = Features(t=now)
        q = dsp.channel_quality(raw)
        f.quality = q.round(3).tolist()
        f.bad_channels = int((q < 0.4).sum())
        eeg = dsp.clean_eeg(raw, EEG_FS, self.cfg.muse.notch_hz)
        abs_p, rel_p = dsp.band_powers(eeg, EEG_FS)
        f.band_abs = abs_p.round(4).tolist()
        f.band_rel = rel_p.round(5).tolist()
        theta, alpha, beta = abs_p[1], abs_p[2], abs_p[3]
        f.focus_raw = float(np.mean(beta[_AF] / np.maximum(alpha[_AF] + theta[_AF], 1e-6)))
        f.alpha_raw = float(np.mean(rel_p[2]))
        f.alpha_temporal = float(np.mean(rel_p[2][_TP]))
        f.alpha_asym = round(float(np.log(max(abs_p[2][2], 1e-6)) - np.log(max(abs_p[2][1], 1e-6))), 3)

        self._detect_blinks(raw, ts, f)
        self._detect_jaw(raw, f, now)
        self._heart(buf, f)
        self._head(buf, f, now)
        self._normalise(f, now)
        self._eyes(f, now)
        self._stress(f, now)
        self._last = f
        return f

    # ---------------------------------------------------------------- rilevatori
    def _detect_blinks(self, raw: np.ndarray, ts: np.ndarray, f: Features) -> None:
        n = int(1.25 * EEG_FS)
        seg, seg_ts = raw[-n:, _AF], ts[-n:]
        if len(seg) < EEG_FS // 2:
            return
        x = dsp.bandpass(seg - np.median(seg, axis=0), 0.5, 10.0, EEG_FS).mean(axis=1)
        peaks, props = find_peaks(x, height=40.0, distance=int(0.15 * EEG_FS))
        newest = seg_ts[-1]
        thr = self.blink_threshold
        for p, h in zip(peaks, props["peak_heights"]):
            t_p = float(seg_ts[p])
            # ogni picco viene visto in più passi successivi: lo contiamo una volta sola
            if t_p <= self._last_peak_ts + 0.1 or t_p > newest - 0.08:
                continue
            self._last_peak_ts = t_p
            f.frontal_peaks.append((round(t_p, 3), round(float(h), 1)))
            if h < thr:
                continue  # picco piccolo: utile alla calibrazione, ma non è un blink
            self._last_blink_ts = t_p
            self._blinks.append(t_p)
            f.events.append("blink")
            if len(self._blinks) >= 2:
                gap = self._blinks[-1] - self._blinks[-2]
                if (self.fc.double_blink_min_s <= gap <= self.fc.double_blink_max_s
                        and self._blinks[-2] > self._last_double_ts):
                    self._last_double_ts = t_p
                    f.events.append("double_blink")

    def _detect_jaw(self, raw: np.ndarray, f: Features, now: float) -> None:
        n = int(0.5 * EEG_FS)
        seg = raw[-n:, _TP]
        x = dsp.notch(seg - seg.mean(axis=0), self.cfg.muse.notch_hz, EEG_FS)
        x = dsp.highpass(x, 35.0, EEG_FS)
        rms = float(np.mean(np.sqrt(np.mean(x ** 2, axis=0))))
        f.emg_rms = round(rms, 3)
        base = self.calibration.emg_baseline if (self.calibration and self.calibration.emg_baseline) \
            else self._emg_baseline
        if base is None:
            self._emg_baseline = rms
            base = rms
        ratio = rms / max(base, 1e-6)
        on_thr, off_thr = self.jaw_ratio, self.jaw_ratio * 0.6
        clench = ratio > on_thr or (self._jaw_on_since is not None and ratio > off_thr)
        if clench and f.bad_channels < 3:
            if self._jaw_on_since is None:
                self._jaw_on_since = now
                f.events.append("jaw_start")
            f.jaw_clench = True
            f.jaw_for = now - self._jaw_on_since
        else:
            if self._jaw_on_since is not None:
                f.events.append("jaw_end")
            self._jaw_on_since = None
            # baseline mobile solo quando la mascella è rilassata
            self._emg_baseline = rms if self._emg_baseline is None else 0.98 * self._emg_baseline + 0.02 * rms

    def _heart(self, buf: SignalBuffers, f: Features) -> None:
        ppg, _ = buf.ppg.last(int(self.fc.hrv_window_s * PPG_FS))
        if len(ppg) < PPG_FS * 6:
            return
        ir = ppg[:, 1]
        if np.ptp(ir) < 1e-6:
            return
        bpm_long, _, ibi = dsp.heart_from_ppg(ir, PPG_FS)
        bpm_short, _, _ = dsp.heart_from_ppg(ir[-int(10 * PPG_FS):], PPG_FS)
        bpm = bpm_short or bpm_long
        if bpm and 35 < bpm < 200:
            f.hr = round(bpm, 1)
            self._hr_hist.append(bpm)
        hrv = dsp.rmssd(ibi)
        if hrv is not None:
            f.rmssd = round(hrv, 1)

    def _head(self, buf: SignalBuffers, f: Features, now: float) -> None:
        acc, _ = buf.acc.last(int(0.25 * IMU_FS))
        f.roll_deg = round(dsp.head_roll_deg(acc, self.cfg.muse.tilt_invert), 2)
        f.pitch_deg = round(dsp.head_pitch_deg(acc, self.cfg.muse.pitch_invert), 2)
        self._detect_nod(f, now)
        self._detect_shake(buf, f, now)

    def _detect_nod(self, f: Features, now: float) -> None:
        """Cenno "sì": la testa scende (mento al petto) e torna su entro ~1,2 s."""
        p = f.pitch_deg
        if self._pitch_base is None:
            self._pitch_base = p
        self._pitch_hist.append((now, p))
        hist = [(t, x) for t, x in self._pitch_hist if now - t <= 1.2]
        thr = self.cfg.control.nod_threshold_deg
        if now - self._last_nod > 0.9 and len(hist) >= 4:
            peak = max(x - self._pitch_base for _, x in hist)
            back = abs(p - self._pitch_base) < thr * 0.5
            if peak > thr and back:
                self._last_nod = now
                f.events.append("nod")
                self._pitch_hist.clear()
        # la posizione di riposo segue lentamente la postura del giocatore
        if abs(p - self._pitch_base) < thr * 0.5:
            self._pitch_base += 0.05 * (p - self._pitch_base)

    def _detect_shake(self, buf: SignalBuffers, f: Features, now: float) -> None:
        """Scuotere la testa ("no"): almeno due rotazioni veloci di segno opposto in 1 s."""
        gyro, _ = buf.gyro.last(int(1.0 * IMU_FS))
        if len(gyro) == 0:
            self._detect_shake_from_roll(f, now)
            return
        if len(gyro) < IMU_FS // 2 or now - self._last_shake < 1.0:
            return
        g = gyro[:, self.cfg.muse.shake_axis]
        thr = self.cfg.control.shake_threshold_dps
        signs = [1 if v > 0 else -1 for v in g if abs(v) > thr]
        flips = sum(1 for a, b in zip(signs, signs[1:]) if a != b)
        if flips >= 2:
            self._last_shake = now
            f.events.append("shake")

    def _detect_shake_from_roll(self, f: Features, now: float) -> None:
        """Senza giroscopio (Muse 2016): il "no" è un'oscillazione rapida destra-sinistra-destra della testa."""
        hist = getattr(self, "_roll_hist", None)
        if hist is None:
            hist = self._roll_hist = deque(maxlen=60)
        hist.append((now, f.roll_deg))
        if now - self._last_shake < 1.0:
            return
        lim = self.cfg.control.tilt_threshold_deg * 0.7
        signs: list[int] = []
        for t, r in hist:
            if now - t <= 1.2 and abs(r) > lim:
                s = 1 if r > 0 else -1
                if not signs or signs[-1] != s:
                    signs.append(s)
        if len(signs) >= 3:
            self._last_shake = now
            f.events.append("shake")
            hist.clear()

    # ---------------------------------------------------------------- normalizzazione
    def _normalise(self, f: Features, now: float) -> None:
        c = self.calibration
        lf = math.log(max(f.focus_raw, 1e-6))
        la = math.log(max(f.alpha_raw, 1e-6))
        self._focus_stat.update(lf)
        self._alpha_stat.update(la)
        # --- focus
        if c and c.focus_log.get("focus") and c.focus_log.get("relax") and \
                c.focus_log["focus"][0] - c.focus_log["relax"][0] > 0.05:
            lo, hi = c.focus_log["relax"][0], c.focus_log["focus"][0]
            focus = _clip01((lf - lo) / (hi - lo))
        else:
            focus = _logistic((lf - self._focus_stat.mean) / self._focus_stat.std)
        # --- relax: alpha + cuore + HRV
        parts: dict[str, float] = {}
        if c and c.alpha_log.get("relax") and c.alpha_log.get("focus") and \
                c.alpha_log["relax"][0] - c.alpha_log["focus"][0] > 0.03:
            lo, hi = c.alpha_log["focus"][0], c.alpha_log["relax"][0]
            parts["alpha"] = _clip01((la - lo) / (hi - lo))
        else:
            parts["alpha"] = _logistic((la - self._alpha_stat.mean) / self._alpha_stat.std)
        if f.hr is not None:
            hr_relax = c.hr.get("relax") if c else None
            hr_focus = c.hr.get("focus") if c else None
            if hr_relax and hr_focus and hr_focus - hr_relax > 2:
                parts["heart"] = _clip01((hr_focus - f.hr) / (hr_focus - hr_relax))
            else:
                base = self._hr_reference()
                if base:
                    parts["heart"] = _clip01(0.5 + (base - f.hr) / 12.0)
        if f.rmssd is not None:
            r_relax = c.rmssd.get("relax") if c else None
            r_focus = c.rmssd.get("focus") if c else None
            if r_relax and r_focus and r_relax - r_focus > 3:
                parts["hrv"] = _clip01((f.rmssd - r_focus) / (r_relax - r_focus))
            else:
                parts["hrv"] = _clip01((f.rmssd - 20.0) / 60.0)
        weights = {"alpha": 0.5, "heart": 0.25, "hrv": 0.25}
        tot = sum(weights[k] for k in parts)
        relax = sum(parts[k] * weights[k] for k in parts) / tot if tot else 0.0
        # --- smorzamento (costante di tempo ~1 s)
        a = 1 - math.exp(-self.fc.step_s / 1.0)
        if f.bad_channels >= self.cfg.control.bad_channels_limit:
            a *= 0.2  # con segnale scadente quasi non ci fidiamo dei nuovi valori
        self._ema_focus = focus if self._ema_focus is None else self._ema_focus + a * (focus - self._ema_focus)
        self._ema_relax = relax if self._ema_relax is None else self._ema_relax + a * (relax - self._ema_relax)
        f.focus = round(self._ema_focus, 4)
        f.relax = round(self._ema_relax, 4)
        f.relax_parts = {k: round(v, 3) for k, v in parts.items()}

    def _hr_reference(self) -> float | None:
        c = self.calibration
        if c and c.hr.get("relax"):
            return c.hr["relax"]
        if self._hr_baseline is None and len(self._hr_hist) >= 40:
            self._hr_baseline = float(np.median(self._hr_hist))
        return self._hr_baseline

    def _eyes(self, f: Features, now: float) -> None:
        c = self.calibration
        at = f.alpha_temporal
        if c and c.alpha_temporal.get("open") and c.alpha_temporal.get("closed") and \
                c.alpha_temporal["closed"] > c.alpha_temporal["open"] * 1.15:
            thr = c.alpha_temporal["open"] + 0.5 * (c.alpha_temporal["closed"] - c.alpha_temporal["open"])
        else:
            if not self._eyes_since:
                self._alpha_t_stat.update(at)
            ref = self._alpha_t_stat.mean or at
            thr = ref * self.fc.eyes_closed_alpha_ratio
        recent_blink = (now - self._last_blink_ts) < 0.8 if self._blinks else False
        closed = at > thr and not recent_blink and f.bad_channels < 3
        if closed:
            self._eyes_since = self._eyes_since or now
            f.eyes_closed = True
            f.eyes_closed_for = round(now - self._eyes_since, 2)
        else:
            self._eyes_since = None

    def _stress(self, f: Features, now: float) -> None:
        base = self._hr_reference()
        if f.hr is None or base is None:
            self._stress_since = None
            return
        f.hr_delta = round(f.hr - base, 1)
        if f.hr_delta > self.cfg.control.stress_hr_rise_bpm:
            self._stress_since = self._stress_since or now
            f.stress_for = round(now - self._stress_since, 2)
        else:
            self._stress_since = None
