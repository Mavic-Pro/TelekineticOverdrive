"""Pilota automatico per la macchinina avversaria nel duello."""

from __future__ import annotations

import random

from ..car import Car


class AIDriver:
    """Va a ritmo costante con piccole variazioni e resta lontano dalla tua corsia."""

    def __init__(self, car: Car, cfg, difficulty: float = 0.6, seed: int | None = None):
        self.car = car
        self.cfg = cfg
        self.difficulty = max(0.0, min(1.0, difficulty))
        self.rng = random.Random(seed)
        self._next_change = 0.0
        self._wobble = 1.0
        self._last_speed = -1
        self._lane_ready_at = 0.0

    @property
    def base_speed(self) -> int:
        c = self.cfg.control
        return int(c.min_speed + (0.25 + 0.6 * self.difficulty) * (c.max_speed - c.min_speed))

    async def update(self, now: float, player_lane: int | None) -> None:
        c = self.cfg.control
        if now >= self._next_change:
            self._next_change = now + self.rng.uniform(3.0, 6.0)
            self._wobble = self.rng.uniform(0.92, 1.08)
        speed = int(min(c.max_speed, self.base_speed * self._wobble))
        if abs(speed - self._last_speed) >= c.speed_send_threshold:
            self._last_speed = speed
            await self.car.set_speed(speed, c.accel)
        # sicurezza: mai nella stessa corsia del giocatore
        if player_lane is not None and now >= self._lane_ready_at:
            lanes = len(c.lanes_mm)
            far = 0 if player_lane >= lanes / 2 else lanes - 1
            if abs(self.car.state.lane_index - player_lane) < 2 and self.car.state.lane_index != far:
                self._lane_ready_at = now + 1.5
                await self.car.change_lane(far, c.lane_change_speed, c.lane_change_accel)
