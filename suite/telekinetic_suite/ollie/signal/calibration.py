"""Calibrazione personale: impara i tuoi livelli di relax, focus, blink, mascella e testa."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime

import numpy as np

from .features import Features

# (chiave, titolo, istruzioni) — la durata arriva dalla configurazione
PHASES = [
    ("relax", "Relax a occhi aperti",
     "Siediti comodo, guarda un punto fisso davanti a te e respira lentamente."),
    ("eyes_closed", "Occhi chiusi",
     "Chiudi gli occhi e resta rilassato finché non senti il segnale."),
    ("focus", "Concentrazione",
     "Conta all'indietro da 1000 togliendo 7 ogni volta, a mente, il più veloce possibile."),
    ("blink", "Doppio blink",
     "Fai un doppio battito di ciglia deciso ogni 2 secondi."),
    ("jaw", "Mascella",
     "Stringi forte i denti per un secondo, poi rilassa. Ripeti."),
    ("tilt", "Testa",
     "Inclina la testa verso la spalla sinistra, torna al centro, poi verso la destra. Ripeti."),
]


@dataclass
class CalibrationProfile:
    focus_log: dict = field(default_factory=dict)       # fase -> [media, dev]
    alpha_log: dict = field(default_factory=dict)
    alpha_temporal: dict = field(default_factory=dict)  # open / closed
    hr: dict = field(default_factory=dict)              # fase -> bpm
    rmssd: dict = field(default_factory=dict)           # fase -> ms
    emg_baseline: float | None = None
    emg_clench: float | None = None
    blink_amp: float | None = None
    tilt_left: float | None = None
    tilt_right: float | None = None
    quality: float = 0.0          # frazione di campioni con buon contatto
    created: str = ""
    notes: list = field(default_factory=list)
    quick_at: str = ""            # ultima calibrazione rapida (solo concentrazione e relax)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "CalibrationProfile | None":
        if not d:
            return None
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def _durations(cfg, simulated: bool) -> dict[str, float]:
    """Durata di ogni fase; le fasi con durata 0 vengono saltate."""
    c = cfg.calibration
    scale = c.sim_scale if simulated else 1.0
    return {
        "relax": c.relax_s * scale,
        "eyes_closed": c.eyes_closed_s * scale if c.eyes_closed_s > 0 else 0.0,
        "focus": c.focus_s * scale,
        "blink": max(c.gesture_s * scale, 3.0),
        "jaw": max(c.gesture_s * scale, 3.0),
        "tilt": max(c.gesture_s * scale, 3.0),
    }


class CalibrationSession:
    """Raccoglie le feature fase per fase e alla fine calcola il profilo."""

    def __init__(self, cfg, simulated: bool = False, quick: bool = False):
        """quick: calibrazione rapida (10 s di relax e 10 di concentrazione) prima di una partita."""
        self.durations = _durations(cfg, simulated)
        self.quick = quick
        if quick:
            self.durations = {k: (v * 0.5 if k in ("relax", "focus") else 0.0) for k, v in self.durations.items()}
        self.phases = [(k, t, i, self.durations[k]) for k, t, i in PHASES if self.durations[k] > 0]
        self.samples: dict[str, list[Features]] = {k: [] for k, *_ in PHASES}
        self.index = 0
        self.phase_started: float | None = None
        self.done = False

    @property
    def total_s(self) -> float:
        return sum(self.durations.values())

    @property
    def current(self):
        return self.phases[self.index] if not self.done else None

    def progress(self, now: float) -> dict:
        if self.done or self.phase_started is None:
            return {"done": self.done, "index": self.index, "phases": self._phase_list()}
        key, title, instr, dur = self.phases[self.index]
        elapsed = now - self.phase_started
        return {
            "done": False, "index": self.index, "key": key, "title": title,
            "instructions": instr, "duration": dur, "elapsed": round(elapsed, 2),
            "remaining": round(max(0.0, dur - elapsed), 1),
            "phases": self._phase_list(),
        }

    def _phase_list(self):
        return [{"key": k, "title": t, "duration": round(d, 1)} for k, t, _, d in self.phases]

    def feed(self, f: Features, now: float) -> str | None:
        """Aggiunge un campione; ritorna la chiave della nuova fase quando cambia."""
        if self.done:
            return None
        if self.phase_started is None:
            self.phase_started = now
        key, _, _, dur = self.phases[self.index]
        self.samples[key].append(f)
        if now - self.phase_started >= dur:
            self.index += 1
            self.phase_started = now
            if self.index >= len(self.phases):
                self.done = True
                return "done"
            return self.phases[self.index][0]
        return None

    # ---------------------------------------------------------------- calcolo
    def compute(self) -> CalibrationProfile:
        prof = CalibrationProfile(created=datetime.now().isoformat(timespec="seconds"))
        good_total, n_total = 0, 0

        def settled(key: str) -> list[Features]:
            s = self.samples[key]
            return s[int(len(s) * 0.15):]

        for key in ("relax", "eyes_closed", "focus"):
            ss = [f for f in settled(key) if f.bad_channels < 3]
            n_total += len(settled(key))
            good_total += len(ss)
            if len(ss) < 3:
                if key == "eyes_closed" and not self.samples[key]:
                    continue  # fase saltata nella calibrazione rapida
                prof.notes.append(f"Fase '{key}': troppo pochi campioni con buon contatto")
                continue
            lf = np.log([max(f.focus_raw, 1e-6) for f in ss])
            la = np.log([max(f.alpha_raw, 1e-6) for f in ss])
            prof.focus_log[key] = [float(lf.mean()), float(lf.std() + 1e-6)]
            prof.alpha_log[key] = [float(la.mean()), float(la.std() + 1e-6)]
            hr = [f.hr for f in ss if f.hr]
            if hr:
                prof.hr[key] = float(np.median(hr))
            rm = [f.rmssd for f in ss if f.rmssd]
            if rm:
                prof.rmssd[key] = float(np.median(rm))
        # alpha temporale a occhi aperti (relax + focus) vs chiusi
        open_ = [f.alpha_temporal for k in ("relax", "focus") for f in settled(k) if f.bad_channels < 3]
        closed = [f.alpha_temporal for f in settled("eyes_closed") if f.bad_channels < 3]
        if open_ and closed:
            prof.alpha_temporal = {"open": float(np.median(open_)), "closed": float(np.median(closed))}
            if prof.alpha_temporal["closed"] < prof.alpha_temporal["open"] * 1.15:
                prof.notes.append("Differenza occhi aperti/chiusi debole: il cruise control "
                                  "userà una soglia generica")
        if self.quick:   # rapida: blink, mascella e testa restano quelli della calibrazione completa
            prof.quality = round(good_total / n_total, 3) if n_total else 0.0
            return prof
        # mascella: baseline EMG da fermo e livello quando stringi
        relax_emg = [f.emg_rms for f in settled("relax") if f.bad_channels < 3]
        if relax_emg:
            prof.emg_baseline = float(np.median(relax_emg))
        jaw = [f.emg_rms for f in self.samples["jaw"]]
        if jaw:
            prof.emg_clench = float(np.percentile(jaw, 90))
            if prof.emg_baseline and prof.emg_clench < 2.5 * prof.emg_baseline:
                prof.notes.append("Mascella poco visibile nel segnale: stringi più forte")
        # blink: ampiezza tipica dei picchi frontali nella fase dedicata
        peaks = [a for f in self.samples["blink"] for _, a in f.frontal_peaks]
        if len(peaks) >= 2:
            top = np.sort(peaks)[-max(2, len(peaks) // 2):]
            prof.blink_amp = float(np.median(top))
        else:
            prof.notes.append("Pochi blink rilevati: verrà usata la soglia generica")
        # testa
        rolls = [f.roll_deg for f in self.samples["tilt"]]
        if rolls:
            left, right = float(np.min(rolls)), float(np.max(rolls))
            if left < -6:
                prof.tilt_left = left
            if right > 6:
                prof.tilt_right = right
            if prof.tilt_left is None or prof.tilt_right is None:
                prof.notes.append("Inclinazione della testa poco ampia: verrà usata la soglia generica")
        prof.quality = round(good_total / n_total, 3) if n_total else 0.0
        if prof.focus_log.get("focus") and prof.focus_log.get("relax"):
            gap = prof.focus_log["focus"][0] - prof.focus_log["relax"][0]
            if gap < 0.05:
                prof.notes.append("Focus e relax quasi uguali: il focus userà una scala automatica")
        if not math.isfinite(prof.quality):
            prof.quality = 0.0
        return prof
