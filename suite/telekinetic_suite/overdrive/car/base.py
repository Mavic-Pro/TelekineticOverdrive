"""Interfaccia comune per le macchinine (vera o simulata) e tracciamento della pista."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Callable

from . import protocol as P


@dataclass
class LapRecord:
    number: int
    time_s: float
    # per ogni pezzo attraversato: (indice nel giro, id pezzo, secondi dall'inizio del giro)
    splits: list = field(default_factory=list)


@dataclass
class CarState:
    name: str = ""
    role: str = "player"          # "player" | "ai"
    connected: bool = False
    status: str = "non connessa"
    speed_cmd: int = 0
    speed_reported: int = 0
    lane_index: int = 1
    offset_mm: float = 0.0
    piece_id: int | None = None
    piece_kind: str = ""
    location_id: int | None = None
    segment_index: int = 0        # pezzi attraversati dall'inizio del giro
    laps: int = 0
    lap_elapsed: float = 0.0
    last_lap: float | None = None
    best_lap: float | None = None
    delocalized: bool = False
    battery_mv: int | None = None
    clockwise: bool | None = None
    lights: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class TrackTracker:
    """Riconosce i giri dal passaggio sul pezzo di partenza e impara la sequenza dei pezzi."""

    def __init__(self, start_piece: int = P.PIECE_START):
        self.start_piece = start_piece
        self.lap_started_at: float | None = None
        self.laps: list[LapRecord] = []
        self.current: list[tuple[int, int, float]] = []
        self.layout: list[int] = []       # sequenza di pezzi del primo giro completo
        self._last_piece: int | None = None
        self.segment_index = 0

    def reset_lap(self) -> None:
        """Annulla il giro in corso (per esempio dopo un'inversione a U)."""
        self.lap_started_at = None
        self.current = []
        self.segment_index = 0
        self._last_piece = None

    def on_position(self, piece_id: int, t: float) -> LapRecord | None:
        if piece_id == self._last_piece:
            return None
        self._last_piece = piece_id
        lap_done = None
        # anche se la macchinina parte già sul traguardo, il primo giro inizia subito
        if piece_id == self.start_piece:
            if self.lap_started_at is not None and len(self.current) >= 2:
                lap_done = LapRecord(len(self.laps) + 1, t - self.lap_started_at, list(self.current))
                self.laps.append(lap_done)
                if not self.layout:
                    self.layout = [pid for _, pid, _ in self.current]
            self.lap_started_at = t
            self.current = []
            self.segment_index = 0
        if self.lap_started_at is not None:
            self.current.append((self.segment_index, piece_id, t - self.lap_started_at))
            self.segment_index += 1
        return lap_done

    @property
    def best(self) -> LapRecord | None:
        return min(self.laps, key=lambda l: l.time_s) if self.laps else None


LapListener = Callable[["Car", LapRecord], None]


class Car(ABC):
    """Macchinina controllabile. Tutti i comandi sono asincroni e non bloccanti."""

    def __init__(self, name: str, role: str = "player", lanes_mm: list[float] | None = None,
                 start_lane: int = 1):
        self.state = CarState(name=name, role=role, lane_index=start_lane)
        self.lanes_mm = lanes_mm or [-67.5, -22.5, 22.5, 67.5]
        self.tracker = TrackTracker()
        self._lap_listeners: list[LapListener] = []
        self._piece_listeners: list[Callable[["Car", int, float], None]] = []

    def on_lap(self, fn: LapListener) -> None:
        self._lap_listeners.append(fn)

    def on_piece(self, fn) -> None:
        self._piece_listeners.append(fn)

    # chiamato dalle sottoclassi quando arriva una posizione
    def _handle_position(self, upd: P.PositionUpdate) -> None:
        t = time.monotonic()
        s = self.state
        s.speed_reported = upd.speed_mm_s
        s.offset_mm = round(upd.offset_mm, 1)
        s.location_id = upd.location_id
        s.clockwise = upd.clockwise
        s.delocalized = False
        changed = upd.road_piece_id != s.piece_id
        s.piece_id = upd.road_piece_id
        s.piece_kind = P.piece_kind(upd.road_piece_id)
        lap = self.tracker.on_position(upd.road_piece_id, t)
        s.segment_index = self.tracker.segment_index
        if lap:
            s.laps = len(self.tracker.laps)
            s.last_lap = round(lap.time_s, 3)
            best = self.tracker.best
            s.best_lap = round(best.time_s, 3) if best else None
            for fn in self._lap_listeners:
                fn(self, lap)
        if changed:
            for fn in self._piece_listeners:
                fn(self, upd.road_piece_id, t)

    def update_elapsed(self) -> None:
        tr = self.tracker
        self.state.lap_elapsed = round(time.monotonic() - tr.lap_started_at, 2) if tr.lap_started_at else 0.0

    def lane_offset(self, index: int) -> float:
        index = max(0, min(len(self.lanes_mm) - 1, index))
        return self.lanes_mm[index]

    # ------------------------------------------------------------------ comandi
    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def disconnect(self) -> None: ...

    @abstractmethod
    async def set_speed(self, speed: int, accel: int) -> None: ...

    @abstractmethod
    async def change_lane(self, index: int, h_speed: int, h_accel: int) -> None: ...

    @abstractmethod
    async def uturn(self) -> None: ...

    @abstractmethod
    async def set_color(self, r: int, g: int, b: int, effect: int = P.EFFECT_STEADY,
                        cycles: int = 0) -> None: ...

    async def stop(self) -> None:
        await self.set_speed(0, 3000)

    def tick(self, dt: float) -> None:
        """Avanzamento della fisica (solo simulatore)."""
