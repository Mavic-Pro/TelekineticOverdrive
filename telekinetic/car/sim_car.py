"""Macchinina e pista simulate, con la stessa telemetria di quelle vere."""

from __future__ import annotations

from dataclasses import dataclass

from . import protocol as P
from .base import Car


@dataclass
class SimPiece:
    piece_id: int
    length_mm: float
    kind: str


# Ovale tipo starter kit: partenza, rettilineo, 2 curve, 2 rettilinei, 2 curve.
# Il pezzo di partenza riporta 34 prima della linea e 33 dopo, come quello vero.
DEFAULT_LAYOUT = [
    SimPiece(34, 220, "start"), SimPiece(33, 340, "start"),
    SimPiece(36, 560, "straight"),
    SimPiece(17, 380, "curve"), SimPiece(18, 380, "curve"),
    SimPiece(39, 560, "straight"), SimPiece(40, 560, "straight"),
    SimPiece(20, 380, "curve"), SimPiece(23, 380, "curve"),
]

LOCATION_STEP_MM = 70.0


class SimTrack:
    def __init__(self, layout: list[SimPiece] | None = None):
        self.pieces = layout or DEFAULT_LAYOUT
        self.length = sum(p.length_mm for p in self.pieces)

    def piece_at(self, pos_mm: float) -> tuple[int, SimPiece, float]:
        pos = pos_mm % self.length
        acc = 0.0
        for i, p in enumerate(self.pieces):
            if pos < acc + p.length_mm:
                return i, p, pos - acc
            acc += p.length_mm
        return len(self.pieces) - 1, self.pieces[-1], self.pieces[-1].length_mm


class SimCar(Car):
    """Fisica semplice: accelerazione limitata, rallenta un po' in curva, cambi corsia graduali."""

    def __init__(self, name: str = "Sim", role: str = "player", track: SimTrack | None = None,
                 lanes_mm: list[float] | None = None, start_lane: int = 1, start_mm: float = 0.0):
        super().__init__(name, role, lanes_mm, start_lane)
        self.track = track or SimTrack()
        self.pos_mm = start_mm
        self.speed = 0.0
        self.target_speed = 0.0
        self.accel = 1000.0
        self.offset = self.lane_offset(start_lane)
        self.target_offset = self.offset
        self.h_speed = 400.0
        self.direction = 1
        self._last_loc_mm = start_mm
        self.battery_mv = 3900
        self.color = (0, 0, 0)
        self.commands: list[tuple[str, tuple]] = []   # registro dei comandi (per i test)

    async def connect(self) -> None:
        self.state.connected = True
        self.state.status = "simulata"
        self.state.battery_mv = self.battery_mv
        self.state.offset_mm = self.offset

    async def disconnect(self) -> None:
        self.target_speed = 0
        self.state.connected = False
        self.state.status = "disconnessa"

    async def set_speed(self, speed: int, accel: int) -> None:
        self.target_speed = max(0.0, float(speed))
        self.accel = max(100.0, float(accel))
        self.state.speed_cmd = int(speed)
        self.commands.append(("speed", (speed, accel)))

    async def change_lane(self, index: int, h_speed: int, h_accel: int) -> None:
        index = max(0, min(len(self.lanes_mm) - 1, index))
        self.state.lane_index = index
        self.target_offset = self.lane_offset(index)
        self.h_speed = float(h_speed)
        self.commands.append(("lane", (index,)))

    async def uturn(self) -> None:
        self.direction *= -1
        self.tracker.reset_lap()
        self.commands.append(("uturn", ()))

    async def set_color(self, r: int, g: int, b: int, effect: int = P.EFFECT_STEADY,
                        cycles: int = 0) -> None:
        self.color = (r, g, b)
        self.state.lights = f"rgb({r * 18},{g * 18},{b * 18})"
        self.commands.append(("color", (r, g, b, effect)))

    def tick(self, dt: float) -> None:
        if not self.state.connected or dt <= 0:
            return
        _, piece, _ = self.track.piece_at(self.pos_mm)
        target = self.target_speed * (0.85 if piece.kind == "curve" else 1.0)
        dv = self.accel * dt
        if self.speed < target:
            self.speed = min(target, self.speed + dv)
        else:
            self.speed = max(target, self.speed - dv * 1.5)
        self.pos_mm += self.direction * self.speed * dt
        # cambio corsia graduale
        do = self.target_offset - self.offset
        step = self.h_speed * dt
        self.offset += max(-step, min(step, do))
        # una notifica di posizione ogni "codice" letto sul tappeto
        if abs(self.pos_mm - self._last_loc_mm) >= LOCATION_STEP_MM:
            self._last_loc_mm = self.pos_mm
            idx, p, into = self.track.piece_at(self.pos_mm)
            loc = int(into // LOCATION_STEP_MM)
            flags = 0x40 if self.direction < 0 else 0x00
            self._handle_position(P.PositionUpdate(loc, p.piece_id, self.offset,
                                                   int(self.speed), flags, self.direction < 0))
        self.state.speed_reported = int(self.speed)
        self.state.offset_mm = round(self.offset, 1)
        self.battery_mv = max(3300, self.battery_mv - dt * 0.02)
        self.state.battery_mv = int(self.battery_mv)
        self.update_elapsed()
