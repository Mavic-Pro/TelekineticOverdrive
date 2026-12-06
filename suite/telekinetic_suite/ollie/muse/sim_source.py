"""Muse 2 simulato.

Genera EEG a 4 canali (256 Hz), PPG (64 Hz) e IMU (52 Hz) realistici a partire da uno
"stato mentale" che si può pilotare dalla dashboard (cursori e pulsanti) oppure lasciare
all'autopilota. Serve a sviluppare e provare tutto il gioco senza Muse e senza pista.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import asdict, dataclass

import numpy as np
from scipy.signal import lfilter

from .base import EEG_FS, IMU_FS, PPG_FS, MuseSource

# peso di ogni ritmo per canale: [TP9, AF7, AF8, TP10]
_FRONTAL = np.array([0.6, 1.0, 1.0, 0.6])
_TEMPORAL = np.array([1.0, 0.55, 0.55, 1.0])


@dataclass
class MentalState:
    focus: float = 0.4          # 0..1
    relax: float = 0.4          # 0..1
    eyes_closed: bool = False
    jaw_clench: bool = False
    head_roll_deg: float = 0.0  # + = testa inclinata a destra
    head_pitch_deg: float = 0.0  # + = mento verso il petto
    heart_rate: float = 68.0    # bpm a riposo
    stress: float = 0.0         # 0..1, alza il battito
    contact: float = 1.0        # 1 = elettrodi ben appoggiati, 0 = staccati
    autopilot: bool = False


class SimulatedMuse(MuseSource):
    name = "sim"

    def __init__(self, seed: int | None = None, autopilot: bool = False):
        super().__init__()
        self.rng = np.random.default_rng(seed)
        self._py_rng = random.Random(seed)
        self.state = MentalState(autopilot=autopilot)
        self._t_eeg = 0.0      # tempo simulato (s) per ogni stream
        self._t_ppg = 0.0
        self._t_imu = 0.0
        self._last_wall: float | None = None
        self._phases = self.rng.uniform(0, 2 * math.pi, size=(5, 4))
        self._blinks: list[float] = []       # istanti (tempo simulato) dei blink
        self._next_beat = 0.0
        self._beats: list[float] = []
        self._roll = 0.0
        self._pitch = 0.0
        self._nods: list[float] = []     # inizio dei cenni "sì" (tempo IMU simulato)
        self._shakes: list[float] = []   # inizio dei "no"
        self._pink = np.zeros(4)
        self._auto_next = 0.0
        self._auto_until: dict[str, float] = {}

    # ------------------------------------------------------------------ controllo
    def set_state(self, **kwargs) -> dict:
        for k, v in kwargs.items():
            if hasattr(self.state, k) and v is not None:
                cur = getattr(self.state, k)
                setattr(self.state, k, type(cur)(v))
        return asdict(self.state)

    def blink(self, double: bool = False) -> None:
        t = self._t_eeg + 0.05
        self._blinks.append(t)
        if double:
            self._blinks.append(t + 0.32)

    def nod(self) -> None:
        self._nods.append(self._t_imu + 0.02)

    def shake(self) -> None:
        self._shakes.append(self._t_imu + 0.02)

    # ------------------------------------------------------------------ ciclo
    def start(self) -> None:
        self.connected = True
        self.status = "simulatore attivo"
        self._last_wall = time.monotonic()

    def stop(self) -> None:
        self.connected = False
        self.status = "fermo"

    def poll(self) -> None:
        if not self.connected:
            return
        now = time.monotonic()
        dt = now - (self._last_wall or now)
        self._last_wall = now
        self.advance(min(dt, 0.5), wall_end=now)

    def advance(self, dt: float, wall_end: float | None = None) -> None:
        """Genera ``dt`` secondi di dati (usato anche dai test, più veloce del tempo reale)."""
        if dt <= 0:
            return
        wall_end = time.monotonic() if wall_end is None else wall_end
        if self.state.autopilot:
            self._autopilot_step(self._t_eeg)
        self._emit_eeg(dt, wall_end)
        self._emit_ppg(dt, wall_end)
        self._emit_imu(dt, wall_end)

    # ------------------------------------------------------------------ EEG
    def _emit_eeg(self, dt: float, wall_end: float) -> None:
        n = int(round(dt * EEG_FS))
        if n <= 0:
            return
        s = self.state
        t = self._t_eeg + np.arange(n) / EEG_FS
        self._t_eeg += n / EEG_FS
        # ampiezze (µV) di delta, theta, alpha, beta, gamma in funzione dello stato
        alpha = 5.0 + 7.0 * s.relax + (16.0 if s.eyes_closed else 0.0)
        beta = 2.5 + 7.5 * s.focus - 1.5 * s.relax
        theta = 4.0 + 3.0 * (1 - s.focus) + 1.5 * s.relax
        amps = np.array([7.0, theta, alpha, max(beta, 1.0), 1.2 + 1.2 * s.focus])
        freqs = np.array([2.2, 6.0, 10.0, 20.0, 38.0])
        weights = np.stack([
            np.ones(4), np.ones(4), _TEMPORAL, _FRONTAL, _FRONTAL,
        ])  # (5 bande, 4 canali)
        sig = np.zeros((n, 4))
        for b in range(5):
            # leggera deriva di frequenza per evitare toni troppo puri
            f = freqs[b] * (1 + 0.03 * math.sin(0.1 * self._t_eeg + b))
            ph = self._phases[b][None, :] + 2 * math.pi * f * (t[:, None] - t[0])
            sig += amps[b] * weights[b][None, :] * np.sin(ph)
            self._phases[b] = (self._phases[b] + 2 * math.pi * f * n / EEG_FS) % (2 * math.pi)
        # rumore rosa approssimato + rete a 50 Hz
        white = self.rng.normal(0, 3.0, size=(n, 4))
        pink, self._pink = lfilter([1.0], [1.0, -0.97], white, axis=0, zi=self._pink[None, :])
        self._pink = self._pink[0]
        sig += 0.25 * pink + self.rng.normal(0, 1.5, size=(n, 4))
        sig += 2.0 * np.sin(2 * math.pi * 50.0 * t)[:, None]
        # blink: grosse deflessioni sugli elettrodi frontali
        for tb in [b for b in self._blinks if t[0] - 0.5 < b < t[-1] + 0.5]:
            g = np.exp(-0.5 * ((t - tb) / 0.055) ** 2)
            sig += g[:, None] * np.array([40.0, 260.0, 250.0, 40.0])[None, :]
        self._blinks = [b for b in self._blinks if b > t[0] - 1.0]
        # mascella serrata: burst EMG ad alta frequenza, più forte sui temporali
        if s.jaw_clench:
            emg = self.rng.normal(0, 1.0, size=(n, 4))
            emg = np.diff(emg, axis=0, prepend=emg[:1])  # sbianca verso le alte frequenze
            sig += emg * np.array([75.0, 35.0, 35.0, 75.0])[None, :]
        # contatto scarso: segnale piatto + rumore enorme
        if s.contact < 0.5:
            sig = sig * s.contact + self.rng.normal(0, 400.0 * (1 - s.contact), size=(n, 4))
        ts = wall_end - (n - 1 - np.arange(n)) / EEG_FS
        self._emit("eeg", sig, ts)

    # ------------------------------------------------------------------ PPG
    def _hr_now(self) -> float:
        s = self.state
        return s.heart_rate + 25.0 * s.stress - 6.0 * s.relax + 4.0 * s.focus

    def _emit_ppg(self, dt: float, wall_end: float) -> None:
        n = int(round(dt * PPG_FS))
        if n <= 0:
            return
        t = self._t_ppg + np.arange(n) / PPG_FS
        self._t_ppg += n / PPG_FS
        # genera i battiti con aritmia respiratoria (più ampia quando sei rilassato)
        while self._next_beat < t[-1] + 2.0:
            hr = self._hr_now()
            rsa = 0.02 + 0.06 * self.state.relax - 0.015 * self.state.stress
            ibi = 60.0 / hr * (1 + rsa * math.sin(2 * math.pi * 0.2 * self._next_beat)
                               + self._py_rng.gauss(0, 0.012))
            self._next_beat += max(ibi, 0.3)
            self._beats.append(self._next_beat)
        self._beats = [b for b in self._beats if b > t[0] - 2.0]
        pulse = np.zeros(n)
        for b in self._beats:
            d = t - b
            pulse += np.exp(-0.5 * (d / 0.07) ** 2) + 0.35 * np.exp(-0.5 * ((d - 0.25) / 0.09) ** 2)
        resp = 0.15 * np.sin(2 * math.pi * 0.2 * t)
        ir = 52000 + 900 * (pulse + resp) + self.rng.normal(0, 25, n)
        ambient = 3000 + self.rng.normal(0, 10, n)
        red = 41000 + 650 * (pulse + resp) + self.rng.normal(0, 25, n)
        ts = wall_end - (n - 1 - np.arange(n)) / PPG_FS
        self._emit("ppg", np.stack([ambient, ir, red], axis=1), ts)

    # ------------------------------------------------------------------ IMU
    def _emit_imu(self, dt: float, wall_end: float) -> None:
        n = int(round(dt * IMU_FS))
        if n <= 0:
            return
        t = self._t_imu + np.arange(n) / IMU_FS
        self._t_imu += n / IMU_FS
        rolls, pitches = np.empty(n), np.empty(n)
        for i in range(n):
            # la testa si muove con inerzia verso la posizione voluta
            self._roll += (self.state.head_roll_deg - self._roll) * 0.12
            self._pitch += (self.state.head_pitch_deg - self._pitch) * 0.12
            rolls[i] = self._roll
            pitches[i] = self._pitch
        # cenno "sì": il mento scende di ~22° e risale in 0,6 s
        for t0 in self._nods:
            d = t - t0
            m = (d >= 0) & (d <= 0.6)
            pitches[m] += 22.0 * np.sin(np.pi * d[m] / 0.6)
        self._nods = [x for x in self._nods if x > t[0] - 1.0]
        r, p = np.radians(rolls), np.radians(pitches)
        acc = np.stack([
            np.sin(p) + self.rng.normal(0.0, 0.01, n),
            np.cos(p) * np.sin(r) + self.rng.normal(0, 0.01, n),
            np.cos(p) * np.cos(r) + self.rng.normal(0, 0.01, n),
        ], axis=1)
        droll = np.gradient(rolls) * IMU_FS if n > 1 else np.zeros(n)
        dpitch = np.gradient(pitches) * IMU_FS if n > 1 else np.zeros(n)
        yaw = self.rng.normal(0, 0.5, n)
        # "no": due oscillazioni rapide a sinistra e destra
        for t0 in self._shakes:
            d = t - t0
            m = (d >= 0) & (d <= 0.8)
            yaw[m] += 160.0 * np.sin(2 * np.pi * d[m] / 0.4)
        self._shakes = [x for x in self._shakes if x > t[0] - 1.0]
        gyro = np.stack([droll, dpitch, yaw], axis=1)
        ts = wall_end - (n - 1 - np.arange(n)) / IMU_FS
        self._emit("acc", acc, ts)
        self._emit("gyro", gyro, ts)

    # ------------------------------------------------------------------ autopilota
    def _autopilot_step(self, t: float) -> None:
        """Comportamento plausibile per demo e test: cambia stato, sbatte le palpebre, sterza."""
        s = self.state
        r = self._py_rng
        for key, until in list(self._auto_until.items()):
            if t >= until:
                if key == "eyes":
                    s.eyes_closed = False
                elif key == "jaw":
                    s.jaw_clench = False
                elif key == "tilt":
                    s.head_roll_deg = 0.0
                elif key == "stress":
                    s.stress = 0.0
                del self._auto_until[key]
        if t < self._auto_next:
            return
        self._auto_next = t + r.uniform(1.5, 3.5)
        s.focus = min(1.0, max(0.0, s.focus + r.uniform(-0.3, 0.35)))
        s.relax = min(1.0, max(0.0, 1.0 - s.focus + r.uniform(-0.2, 0.2)))
        roll = r.random()
        if roll < 0.25 and "tilt" not in self._auto_until:
            s.head_roll_deg = r.choice([-25.0, 25.0])
            self._auto_until["tilt"] = t + 1.2
        elif roll < 0.40:
            self.blink(double=True)
        elif roll < 0.48 and "eyes" not in self._auto_until:
            s.eyes_closed = True
            self._auto_until["eyes"] = t + 2.5
        elif roll < 0.53 and "jaw" not in self._auto_until:
            s.jaw_clench = True
            self._auto_until["jaw"] = t + 0.6
        elif roll < 0.58 and "stress" not in self._auto_until:
            s.stress = 0.9
            self._auto_until["stress"] = t + 5.0
        elif roll < 0.75:
            self.blink(double=False)
