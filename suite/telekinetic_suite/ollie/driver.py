"""La guida: dai segnali del Muse ai comandi dell'Ollie, per un giocatore.

* testa inclinata a destra o sinistra: sterza;
* concentrazione (o calma, a scelta): velocità;
* mascella stretta: freno;
* sì col capo: scatto;
* doppio blink: giravolta;
* colore dell'Ollie: dal verde (calmo) al rosso (agitato).
"""

from __future__ import annotations

import asyncio
import colorsys
import time
from dataclasses import dataclass, field

from .config import Config, PlayerConfig


def clamp(v: float, a: float = 0.0, b: float = 1.0) -> float:
    return max(a, min(b, v))


class Agitation:
    """Indice di agitazione 0-1 rispetto ai primi 8 secondi: battito che sale, mascella, calo del relax."""

    def __init__(self) -> None:
        self.t = 0.0
        self.base_hr: float | None = None
        self.base_relax: float | None = None
        self.value = 0.2

    def update(self, f, dt: float) -> float:
        self.t += dt
        relax = f.relax if f else 0.5
        hr = f.hr if f else None
        if self.t < 8:
            self.base_relax = relax if self.base_relax is None else self.base_relax * 0.9 + relax * 0.1
            if self.base_hr is None:
                self.base_hr = hr
        a = 0.15
        if hr is not None and self.base_hr is not None:
            a += clamp((hr - self.base_hr) / 12, -0.3, 1) * 0.45
        if f and f.jaw_clench:
            a += 0.2
        a += clamp(((self.base_relax or 0.5) - relax) * 1.2, -0.2, 0.6) * 0.3
        self.value += (clamp(a) - self.value) * min(1.0, dt * 2.5)
        return self.value


@dataclass
class Pilot:
    player: PlayerConfig
    cfg: Config
    ollie: object | None = None
    heading: float = 0.0
    speed: float = 0.0
    aiming: bool = False
    paused: bool = False
    boost_left: float = 0.0
    busy: float = 0.0
    agitation: Agitation = field(default_factory=Agitation)
    last_sent: tuple | None = None
    last_color: tuple | None = None
    color_t: float = 0.0
    message: str = ""
    message_t: float = 0.0
    max_speed: float | None = None     # se impostata (allenamento progressivo) sostituisce drive.max_speed
    speed_scale: float = 1.0           # modalità Resistenza: la velocità scende col serbatoio
    tasks: set = field(default_factory=set)

    @property
    def mode(self) -> str:
        return self.player.mode or self.cfg.drive.mode

    def say(self, text: str) -> None:
        self.message, self.message_t = text, 2.5

    def _bg(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def toggle_aim(self) -> None:
        o = self.ollie
        self.aiming = not self.aiming
        if not o or not o.connected:
            return
        if self.aiming:
            self._bg(o.stop(self.heading))
            self._bg(o.back_led(255))
            self.say("mira: inclina la testa finché la luce di coda guarda verso di te")
        else:
            self._bg(o.set_heading())
            self._bg(o.back_led(0))
            self.heading = 0.0
            self.say("mira fatta: avanti è lontano da te")

    def pause(self, on: bool) -> None:
        self.paused = on
        if on and self.ollie and self.ollie.connected:
            self._bg(self.ollie.stop(self.heading))

    def step(self, f, dt: float) -> None:
        """Chiamato circa 10 volte al secondo con le ultime Features (o None se il Muse non manda dati)."""
        d = self.cfg.drive
        ar = self.agitation.update(f, dt)
        events = f.events if f else []
        self.message_t = max(0.0, self.message_t - dt)
        thr = self.cfg.control.tilt_threshold_deg
        roll = f.roll_deg if f else 0.0
        steer = 0.0
        if abs(roll) > thr * 0.6:
            steer = (1 if roll > 0 else -1) * min(1.0, (abs(roll) - thr * 0.6) / thr)
        o = self.ollie
        ready = o is not None and o.connected
        if "nod" in events:
            self.boost_left = d.boost_s
            self.say("scatto!")
        if "double_blink" in events and self.busy <= 0 and ready and not self.aiming and not self.paused:
            self.busy = d.spin_ms / 1000 + 0.4
            self._bg(o.spin(d.spin_ms))
            self.say("giravolta!")
        self.boost_left = max(0.0, self.boost_left - dt)
        self.busy = max(0.0, self.busy - dt)

        self.heading = (self.heading + steer * d.steer_dps * dt) % 360
        if self.aiming:
            self.speed = 0.0
            if ready:
                o.roll(0, self.heading, True)
        else:
            val = None if f is None else (f.focus if self.mode == "focus" else f.relax)
            drive = 0.0 if val is None else clamp((val - 0.5) / 0.4)   # a riposo (circa 0,5) fermo
            jaw = bool(f and f.jaw_clench)
            top = self.max_speed if self.max_speed is not None else d.max_speed
            self.speed = 0.0 if jaw else clamp(drive * top * self.speed_scale * (d.boost if self.boost_left > 0 else 1.0))
            if jaw and self.speed == 0 and drive > 0.1 and self.message_t <= 0:
                self.say("freno")
            if ready and not self.paused and self.busy <= 0:
                cmd = (round(self.speed * 255), round(self.heading))
                now = time.monotonic()
                prev = self.last_sent
                if prev is None or abs(prev[0] - cmd[0]) > 3 or abs(prev[1] - cmd[1]) > 2 or now - prev[2] > 1.0:
                    o.roll(cmd[0], cmd[1], cmd[0] > 2)
                    self.last_sent = (*cmd, now)
        # colore dallo stato
        if d.color and ready:
            hue = (120 * (1 - clamp((ar - 0.15) / 0.6))) / 360
            rgb = tuple(round(c * 255) for c in colorsys.hls_to_rgb(hue, 0.5, 1.0))
            now = time.monotonic()
            if rgb != self.last_color and now - self.color_t > 0.4:
                self._bg(o.color(*rgb))
                self.last_color, self.color_t = rgb, now
