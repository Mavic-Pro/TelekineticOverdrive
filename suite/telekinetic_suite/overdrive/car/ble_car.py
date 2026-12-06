"""Macchinina Anki Overdrive vera via Bluetooth Low Energy (libreria bleak)."""

from __future__ import annotations

import asyncio
import logging

from . import protocol as P
from .base import Car

log = logging.getLogger(__name__)


async def scan(timeout: float = 6.0) -> list[dict]:
    """Cerca le macchinine Anki accese nei dintorni."""
    try:
        from bleak import BleakScanner
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("bleak non è installato: pip install 'telekinetic-overdrive[ble]'") from exc
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    cars = []
    for address, (device, adv) in found.items():
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        if P.SERVICE_UUID in uuids:
            cars.append({"address": address, "name": device.name or adv.local_name or "Anki",
                         "rssi": adv.rssi})
    return sorted(cars, key=lambda c: -(c["rssi"] or -999))


class BleCar(Car):
    def __init__(self, address: str = "", name: str = "Overdrive", role: str = "player",
                 lanes_mm: list[float] | None = None, start_lane: int = 1,
                 connect_timeout: float = 15.0, write_with_response: bool = True):
        super().__init__(name, role, lanes_mm, start_lane)
        self.address = address
        self.connect_timeout = connect_timeout
        self.response = write_with_response
        self._client = None
        self._lock = asyncio.Lock()
        self._battery_task: asyncio.Task | None = None
        self._lane_tag = 0

    async def connect(self) -> None:
        from bleak import BleakClient
        if not self.address:
            self.state.status = "cerco la macchinina..."
            cars = await scan()
            if not cars:
                raise RuntimeError("Nessuna macchinina Anki trovata: è accesa e fuori dal caricatore?")
            self.address = cars[0]["address"]
            self.state.name = cars[0]["name"]
        self.state.status = f"connessione a {self.address}..."
        self._client = BleakClient(self.address, timeout=self.connect_timeout,
                                   disconnected_callback=self._on_disconnect)
        await self._client.connect()
        await self._client.start_notify(P.READ_CHAR_UUID, self._on_notify)
        await self._send(P.sdk_mode(True))
        await self._send(P.set_offset_from_road_center(self.lane_offset(self.state.lane_index)))
        await self._send(P.battery_request())
        self.state.connected = True
        self.state.status = "connessa"
        self._battery_task = asyncio.create_task(self._battery_loop())

    def _on_disconnect(self, _client) -> None:
        self.state.connected = False
        self.state.status = "disconnessa"

    async def disconnect(self) -> None:
        if self._battery_task:
            self._battery_task.cancel()
        if self._client and self._client.is_connected:
            try:
                await self._send(P.set_speed(0, 3000))
                await self._send(P.sdk_mode(False))
                await self._client.disconnect()
            except Exception as exc:  # pragma: no cover
                log.warning("disconnessione: %s", exc)
        self.state.connected = False
        self.state.status = "disconnessa"

    async def _send(self, msg: bytes) -> None:
        if not self._client or not self._client.is_connected:
            return
        async with self._lock:
            await self._client.write_gatt_char(P.WRITE_CHAR_UUID, msg, response=self.response)

    async def _battery_loop(self) -> None:
        while True:
            await asyncio.sleep(30)
            try:
                await self._send(P.battery_request())
            except Exception:
                pass

    def _on_notify(self, _sender, data: bytearray) -> None:
        msg = P.decode(bytes(data))
        if isinstance(msg, P.PositionUpdate):
            self._handle_position(msg)
        elif isinstance(msg, P.Battery):
            self.state.battery_mv = msg.level_mv
        elif isinstance(msg, P.Delocalized):
            self.state.delocalized = True
        elif isinstance(msg, P.OffsetUpdate):
            self.state.offset_mm = round(msg.offset_mm, 1)
        self.update_elapsed()

    # ------------------------------------------------------------------ comandi
    async def set_speed(self, speed: int, accel: int) -> None:
        self.state.speed_cmd = int(speed)
        await self._send(P.set_speed(int(speed), int(accel)))

    async def change_lane(self, index: int, h_speed: int, h_accel: int) -> None:
        index = max(0, min(len(self.lanes_mm) - 1, index))
        self.state.lane_index = index
        self._lane_tag = (self._lane_tag + 1) & 0xFF
        await self._send(P.change_lane(self.lane_offset(index), h_speed, h_accel, tag=self._lane_tag))

    async def uturn(self) -> None:
        self.tracker.reset_lap()
        await self._send(P.turn(P.TURN_UTURN, P.TRIGGER_IMMEDIATE))

    async def set_color(self, r: int, g: int, b: int, effect: int = P.EFFECT_STEADY,
                        cycles: int = 0) -> None:
        self.state.lights = f"rgb({r * 18},{g * 18},{b * 18})"
        await self._send(P.engine_color(r, g, b, effect, cycles))
