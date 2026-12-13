"""Dalla mente alla macchinina: trasforma le feature in comandi, con tutte le sicurezze.

Mappatura:

* focus ↑  → accelera;  relax ↑ (alpha + cuore + HRV) → rallenta
* testa inclinata a sinistra/destra → cambio corsia
* doppio blink → turbo (consuma energia, che accumuli restando calmo)
* mascella serrata → frenata d'emergenza; tenuta a lungo → inversione a U
* occhi chiusi → cruise control (mantiene la velocità, per un tempo massimo)
* battito sopra la tua baseline per qualche secondo → penalità "slittamento"
* segnale perso o elettrodi staccati → rallenta e poi si ferma da sola

Difficoltà (``control.difficulty``):

* ``facile``: la macchinina parte appena inizia la partita e la velocità segue il focus in modo lineare.
* ``media``: per partire devi superare una soglia di focus e tenerla per un po'; se cali troppo a lungo
  si ferma e devi ripartire. La risposta è meno generosa e la testa va inclinata di più.
* ``difficile``: come la media, con soglie più alte, attese più lunghe e una risposta ancora più dura.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..car import protocol as P
from ..signal.features import Features


@dataclass(frozen=True)
class Difficulty:
    key: str
    label: str
    start_drive: float      # spinta (0-1) da superare per partire; 0 = parte subito
    start_hold_s: float     # per quanto va tenuta sopra la soglia
    stop_drive: float       # sotto questa spinta, per stop_grace_s secondi, la macchinina si ferma
    stop_grace_s: float
    gamma: float            # curva della risposta: 1 = lineare, > 1 = serve più focus per andare forte
    min_speed: int | None   # velocità minima mentre corre (None = quella della configurazione)
    smoothing: float        # quanto è "pesante" il comando (0-1)
    tilt_min_deg: float     # inclinazione minima della testa per cambiare corsia
    lane_cooldown_s: float  # pausa minima tra due cambi di corsia
    hint: str


DIFFICULTIES: dict[str, Difficulty] = {
    "facile": Difficulty("facile", "Facile", 0.0, 0.0, 0.0, 0.0, 1.0, None, 0.35, 0.0, 0.8,
                         "Parte subito e la velocità segue la concentrazione."),
    "media": Difficulty("media", "Media", 0.58, 2.0, 0.40, 1.5, 1.5, 200, 0.5, 20.0, 1.2,
                        "Per partire tieni alta la concentrazione per 2 secondi; se cali troppo si ferma."),
    "difficile": Difficulty("difficile", "Difficile", 0.70, 4.0, 0.52, 1.0, 2.2, 150, 0.6, 25.0, 1.6,
                            "Per partire serve molta concentrazione per 4 secondi; appena cali si ferma."),
}
DIFFICULTY_ALIASES = {"easy": "facile", "medium": "media", "normal": "media", "normale": "media", "hard": "difficile"}


def get_difficulty(key: str | None) -> Difficulty:
    k = (key or "facile").strip().lower()
    return DIFFICULTIES.get(DIFFICULTY_ALIASES.get(k, k), DIFFICULTIES["facile"])


@dataclass
class ControlOutput:
    speed: int = 0
    lane_delta: int = 0                 # -1 sinistra, +1 destra, 0 niente
    uturn: bool = False
    color: tuple | None = None          # (r, g, b, effetto, cicli) o None se invariato
    events: list = field(default_factory=list)


@dataclass
class ControlStatus:
    drive: float = 0.0
    base_speed: int = 0
    speed: int = 0
    energy: float = 50.0
    turbo: bool = False
    turbo_ready: bool = True
    braking: bool = False
    cruise: bool = False
    stress_penalty: bool = False
    signal_lost: bool = False
    tilt_armed: bool = True
    tilt_threshold: float = 15.0
    mode_scale: float = 1.0
    led: str = ""
    difficulty: str = "facile"
    moving: bool = True              # con Media e Difficile è False finché non "accendi" la macchinina
    start_progress: float = 1.0      # 0-1: quanto manca per partire
    start_drive: float = 0.0
    stop_drive: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class MindController:
    def __init__(self, cfg, extractor=None):
        self.cfg = cfg
        self.c = cfg.control
        self.extractor = extractor
        self.diff = get_difficulty(getattr(self.c, "difficulty", "facile"))
        self.status = ControlStatus(energy=50.0, difficulty=self.diff.key,
                                    start_drive=self.diff.start_drive, stop_drive=self.diff.stop_drive)
        self.reset()

    def reset(self) -> None:
        self._drive: float | None = None
        self._last_t: float | None = None
        self._turbo_until = 0.0
        self._turbo_ready_at = 0.0
        self._brake_until = 0.0
        self._uturn_ready_at = 0.0
        self._uturn_done_this_clench = False
        self._cruise_since: float | None = None
        self._cruise_speed = 0
        self._cruise_locked = False      # superato il tempo massimo: aspetta che riapri gli occhi
        self._stress_until = 0.0
        self._stress_ready_at = 0.0
        self._lost_since: float | None = None
        self._tilt_armed = True
        self._lane_ready_at = 0.0
        self._last_color: tuple | None = None
        self._last_color_t = 0.0
        self.status.energy = 50.0
        self.mode_scale = 1.0
        gated = self.diff.start_drive > 0
        self._moving = not gated
        self._gate_t = 0.0
        self._below_t = 0.0
        self.status.moving = self._moving
        self.status.start_progress = 0.0 if gated else 1.0

    # ------------------------------------------------------------------ principale
    def update(self, f: Features | None, now: float, muse_stale: bool = False) -> ControlOutput:
        c, st = self.c, self.status
        out = ControlOutput()
        dt = 0.0 if self._last_t is None else min(1.0, now - self._last_t)
        self._last_t = now

        # --- sicurezza: niente segnale affidabile → rallenta e poi fermati
        bad = muse_stale or f is None or f.bad_channels >= c.bad_channels_limit
        if bad:
            if self._lost_since is None:
                self._lost_since = now
            lost_for = now - self._lost_since
            if lost_for >= c.signal_loss_grace_s and not st.signal_lost:
                st.signal_lost = True
                out.events.append("signal_lost")
            if st.signal_lost:
                out.speed = 0 if lost_for >= c.signal_loss_grace_s + c.signal_loss_stop_s else c.min_speed
                st.speed = out.speed
                out.color = self._color((10, 0, 14, P.EFFECT_FLASH, 20), now)
                return out
            if f is None:
                out.speed = st.speed
                return out
        else:
            if st.signal_lost:
                out.events.append("signal_ok")
            st.signal_lost = False
            self._lost_since = None

        # --- guida continua: focus contro relax
        span = c.focus_weight + c.relax_weight
        go, hold = (f.relax, f.focus) if c.drive_with == "calm" else (f.focus, f.relax)
        drive = (c.focus_weight * go - c.relax_weight * hold + c.relax_weight) / span
        drive = max(0.0, min(1.0, drive))
        d = self.diff
        smoothing = c.drive_smoothing if d.key == "facile" else max(c.drive_smoothing, d.smoothing)
        a = 1.0 - smoothing
        self._drive = drive if self._drive is None else self._drive + a * (drive - self._drive)
        st.drive = round(self._drive, 3)
        self._update_gate(now, dt, out)
        min_speed = c.min_speed if d.min_speed is None else min(d.min_speed, c.max_speed)
        if self._moving:
            x = (self._drive - d.stop_drive) / (1.0 - d.stop_drive) if d.stop_drive < 1 else self._drive
            x = max(0.0, min(1.0, x)) ** d.gamma
            base = min_speed + x * (c.max_speed - min_speed)
        else:
            base = 0.0
        st.base_speed = int(base)
        speed = base * self.mode_scale
        st.mode_scale = round(self.mode_scale, 3)

        # --- energia: si accumula restando molto calmi
        if c.energy_enabled and f.relax >= c.calm_energy_threshold:
            st.energy = min(100.0, st.energy + c.calm_energy_rate * dt)

        # --- occhi chiusi → cruise control
        if f.eyes_closed and f.eyes_closed_for >= c.cruise_min_closed_s and not self._cruise_locked:
            if self._cruise_since is None:
                self._cruise_since = now
                self._cruise_speed = int(st.speed or speed)
                out.events.append("cruise_on")
            if now - self._cruise_since > c.cruise_max_s:
                self._cruise_locked = True
                self._cruise_since = None
                out.events.append("cruise_timeout")
        elif self._cruise_since is not None:
            self._cruise_since = None
            out.events.append("cruise_off")
        if not f.eyes_closed:
            self._cruise_locked = False
        st.cruise = self._cruise_since is not None
        if st.cruise:
            speed = self._cruise_speed

        # --- doppio blink → turbo
        if "double_blink" in f.events:
            enough = (not c.energy_enabled) or st.energy >= c.turbo_energy_cost
            if now >= self._turbo_ready_at and enough:
                self._turbo_until = now + c.turbo_duration_s
                self._turbo_ready_at = now + c.turbo_cooldown_s
                if c.energy_enabled:
                    st.energy -= c.turbo_energy_cost
                out.events.append("turbo")
            else:
                out.events.append("turbo_denied")
        st.turbo = now < self._turbo_until
        st.turbo_ready = now >= self._turbo_ready_at and (
            not c.energy_enabled or st.energy >= c.turbo_energy_cost)
        if st.turbo:
            speed += c.turbo_boost

        # --- stress → penalità
        if f.stress_for >= c.stress_sustain_s and now >= self._stress_ready_at:
            self._stress_until = now + c.stress_penalty_s
            self._stress_ready_at = now + c.stress_cooldown_s
            out.events.append("stress")
        st.stress_penalty = now < self._stress_until
        if st.stress_penalty:
            speed *= (1.0 - c.stress_penalty)

        # --- mascella → frenata d'emergenza / inversione a U
        if "jaw_start" in f.events:
            self._brake_until = now + c.brake_hold_s
            self._uturn_done_this_clench = False
            self._turbo_until = 0.0
            out.events.append("brake")
        if f.jaw_clench:
            self._brake_until = max(self._brake_until, now + 0.3)
            if (c.uturn_enabled and f.jaw_for >= c.uturn_clench_s and not self._uturn_done_this_clench
                    and now >= self._uturn_ready_at):
                self._uturn_done_this_clench = True
                self._uturn_ready_at = now + c.uturn_cooldown_s
                out.uturn = True
                out.events.append("uturn")
        st.braking = now < self._brake_until
        if st.braking or not self._moving:
            speed = 0

        # --- testa → corsia (isteresi + pausa tra un cambio e l'altro)
        thr = self.extractor.tilt_threshold if self.extractor else c.tilt_threshold_deg
        thr = max(thr, d.tilt_min_deg)
        lane_cooldown = max(c.lane_cooldown_s, d.lane_cooldown_s)
        release = min(c.tilt_release_deg, thr * 0.6)
        st.tilt_threshold = round(thr, 1)
        roll = f.roll_deg
        if self._tilt_armed and self._moving and now >= self._lane_ready_at and abs(roll) >= thr:
            direction = 1 if roll > 0 else -1
            out.lane_delta = -direction if c.lane_invert else direction
            out.events.append("lane_right" if direction > 0 else "lane_left")
            self._tilt_armed = False
            self._lane_ready_at = now + lane_cooldown
        elif not self._tilt_armed and abs(roll) < release:
            self._tilt_armed = True
        st.tilt_armed = self._tilt_armed

        speed = int(max(0, min(c.hard_speed_cap, speed)))
        out.speed = speed
        st.speed = speed
        out.color = self._state_color(f, now)
        return out

    # ------------------------------------------------------------------ difficoltà
    def _update_gate(self, now: float, dt: float, out: ControlOutput) -> None:
        """Media e Difficile: per partire serve una spinta sopra soglia, tenuta; se cala troppo, si ferma."""
        d, st = self.diff, self.status
        if d.start_drive <= 0:
            self._moving = True
            st.moving, st.start_progress = True, 1.0
            return
        drv = self._drive or 0.0
        if not self._moving:
            if drv >= d.start_drive:
                self._gate_t += dt
            else:
                self._gate_t = max(0.0, self._gate_t - 2.0 * dt)   # se cali, la carica si svuota in fretta
            if self._gate_t >= d.start_hold_s:
                self._moving, self._below_t = True, 0.0
                out.events.append("go")
        else:
            if drv < d.stop_drive:
                self._below_t += dt
                if self._below_t >= d.stop_grace_s:
                    self._moving, self._gate_t = False, 0.0
                    self._turbo_until = 0.0
                    out.events.append("stall")
            else:
                self._below_t = 0.0
        st.moving = self._moving
        st.start_progress = 1.0 if self._moving else round(min(1.0, self._gate_t / max(d.start_hold_s, 1e-6)), 3)

    # ------------------------------------------------------------------ LED
    def _state_color(self, f: Features, now: float):
        st = self.status
        if not self.c.leds_enabled:
            return None
        if st.braking:
            return self._color((14, 0, 0, P.EFFECT_STEADY, 0), now)
        if st.turbo:
            return self._color((14, 10, 0, P.EFFECT_FLASH, 40), now)
        if st.stress_penalty:
            return self._color((14, 3, 0, P.EFFECT_FLASH, 25), now)
        if st.cruise:
            return self._color((0, 8, 14, P.EFFECT_THROB, 8), now)
        if not st.moving:
            lvl = 2 + int(round(12 * st.start_progress))
            return self._color((lvl, lvl, lvl, P.EFFECT_STEADY, 0), now)
        r = int(round(14 * f.focus))
        b = int(round(14 * f.relax))
        g = int(round(8 * max(0.0, 1 - abs(f.focus - f.relax) * 2)))
        return self._color((r, g, b, P.EFFECT_STEADY, 0), now)

    def _color(self, col: tuple, now: float):
        # quantizza per non intasare il Bluetooth con micro-variazioni
        q = tuple((v // 2) * 2 if i < 3 else v for i, v in enumerate(col))
        if q == self._last_color or (now - self._last_color_t < 0.5 and q[3] == P.EFFECT_STEADY
                                     and self._last_color and self._last_color[3] == P.EFFECT_STEADY):
            return None
        self._last_color, self._last_color_t = q, now
        self.status.led = f"rgb({q[0] * 18},{q[1] * 18},{q[2] * 18})"
        return q
