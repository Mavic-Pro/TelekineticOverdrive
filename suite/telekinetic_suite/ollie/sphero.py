"""Sphero Ollie (e Darkside, BB-8, SPRK+) via Bluetooth LE con ``bleak``.

Protocollo Sphero "v1", come in sphero.js (Orbotix, MIT) e nel driver Ollie di Gobot: prima la stringa
anti-DOS, la potenza di trasmissione e il risveglio; poi pacchetti FF FF/FE, DID, CID, SEQ, DLEN, dati, checksum.
"""

from __future__ import annotations

import asyncio


def _u(n: str) -> str:
    return f"22bb746f-{n}-7554-2d6f-726568705327"


ANTI_DOS, TX_POWER, WAKE = _u("2bbd"), _u("2bb2"), _u("2bbf")
COMMANDS, RESPONSES = _u("2ba1"), _u("2ba6")
DID_CORE, DID_SPHERO = 0x00, 0x02
NAME_PREFIXES = ("2B-", "Ollie", "BB-", "SK-")
UUID_PREFIX = "22bb746f"          # servizi Sphero: il robot si riconosce anche se il nome non arriva
WAKE_HINT = ("Se l'Ollie dorme (luce spenta) non si fa trovare: mettilo in carica qualche secondo e staccalo, "
             "finché si accende la luce.")


def is_sphero(name: str | None, uuids=()) -> bool:
    """Nome di un robot Sphero compatibile (maiuscole o minuscole) oppure un suo servizio pubblicizzato."""
    n = (name or "").lower()
    return n.startswith(tuple(p.lower() for p in NAME_PREFIXES)) or any(
        str(u).lower().startswith(UUID_PREFIX) for u in (uuids or ()))


def packet(did: int, cid: int, data: list[int] | bytes = (), seq: int = 0, answer: bool = True) -> bytes:
    body = [did, cid, seq & 0xFF, len(data) + 1, *data]
    return bytes([0xFF, 0xFF if answer else 0xFE, *body, (~sum(body)) & 0xFF])


class Ollie:
    """Un robot. I comandi di movimento si possono mandare spesso: se uno è in volo, tengo solo l'ultimo."""

    def __init__(self, address: str, name: str = "Ollie", client=None) -> None:
        self.address = address
        self.name = name
        self.client = client          # nei test si passa un client finto
        self.connected = False
        self.status = "non collegato"
        self.seq = 0
        self._lock = asyncio.Lock()
        self._pending_roll: tuple[int, int, int] | None = None
        self._roll_task: asyncio.Task | None = None
        self._rx = bytearray()
        self._waiting: dict[int, asyncio.Future] = {}
        self.battery: dict | None = None      # {"state": "ok"|"low"|"critical"|"charging", "volts": 3.9}

    async def connect(self) -> None:
        from ..ble import connect_client, write
        self.status = "collegamento..."
        if self.client is None:
            self.client = await connect_client(self.address, self._lost, what=self.name)
        elif not getattr(self.client, "is_connected", False):
            await self.client.connect()
        # sblocco e risveglio: senza questi tre passi l'Ollie resta addormentato e non obbedisce
        await write(self.client, ANTI_DOS, b"011i3")
        await write(self.client, TX_POWER, bytes([7]))
        await write(self.client, WAKE, bytes([1]))
        await asyncio.sleep(0.3)
        try:
            await self.client.start_notify(RESPONSES, lambda _h, d: self.on_data(bytes(d)))   # posizione e batteria
        except Exception:
            pass
        self.connected = True
        self.status = "collegato"
        await self.stabilization(True)
        await self.stop_on_disconnect()
        await self.reset_locator()
        await self.color(255, 255, 255)

    def _lost(self, _client) -> None:
        self.connected = False
        self.status = "disconnesso"

    async def disconnect(self) -> None:
        try:
            await self.stop()
            await asyncio.sleep(0.2)
            await self.client.disconnect()
        except Exception:
            pass
        self.connected = False

    # ---------------------------------------------------------------- risposte
    def on_data(self, data: bytes) -> None:
        """Le risposte (FF FF MRSP SEQ DLEN dati CHK) possono arrivare spezzate in più notifiche."""
        self._rx += data
        while len(self._rx) >= 6:
            if self._rx[0] != 0xFF or self._rx[1] not in (0xFF, 0xFE):
                del self._rx[0]
                continue
            if self._rx[1] == 0xFE:                       # messaggio asincrono
                n = (self._rx[3] << 8) | self._rx[4]
                if len(self._rx) < 5 + n:
                    return
                del self._rx[:5 + n]
                continue
            n = self._rx[4]
            if len(self._rx) < 5 + n:
                return
            pkt = bytes(self._rx[:5 + n])
            del self._rx[:5 + n]
            fut = self._waiting.pop(pkt[3], None)
            if fut and not fut.done():
                fut.set_result(pkt[5:5 + n - 1] if pkt[2] == 0 else None)

    async def ask(self, did: int, cid: int, data=(), timeout: float = 0.8) -> bytes | None:
        """Comando con risposta: i dati, oppure None se il robot non risponde."""
        if not self.client or not self.connected:
            return None
        seq = self.seq
        fut = asyncio.get_running_loop().create_future()
        self._waiting[seq] = fut
        await self.send(did, cid, data, answer=True)
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            self._waiting.pop(seq, None)
            return None

    async def read_locator(self) -> dict | None:
        """Posizione dal localizzatore interno, in cm (None se il firmware non risponde)."""
        d = await self.ask(DID_SPHERO, 0x15, timeout=0.5)
        if not d or len(d) < 10:
            return None
        i16 = lambda k: int.from_bytes(d[k:k + 2], "big", signed=True)
        return {"x": i16(0), "y": i16(2), "vx": i16(4), "vy": i16(6), "sog": int.from_bytes(d[8:10], "big")}

    async def reset_locator(self) -> None:
        """Il punto in cui si trova adesso diventa l'origine del percorso."""
        await self.send(DID_SPHERO, 0x13, [0, 0, 0, 0, 0, 0, 0])

    async def read_power(self) -> dict | None:
        d = await self.ask(DID_CORE, 0x20, timeout=1.0)
        if not d or len(d) < 4:
            return None
        self.battery = {"state": {1: "charging", 2: "ok", 3: "low", 4: "critical"}.get(d[1], "ok"),
                        "volts": int.from_bytes(d[2:4], "big") / 100}
        return self.battery

    async def stop_on_disconnect(self) -> None:
        """Sicurezza: se il Bluetooth cade il robot si ferma da solo (opzione temporanea)."""
        await self.send(DID_SPHERO, 0x37, [0, 0, 0, 1])

    async def send(self, did: int, cid: int, data=(), answer: bool = False) -> None:
        if not self.client:
            return
        pkt = packet(did, cid, list(data), self.seq, answer=answer)
        self.seq = (self.seq + 1) & 0xFF
        async with self._lock:
            try:
                await self.client.write_gatt_char(COMMANDS, pkt, response=False)
            except Exception as exc:
                self.status = f"errore: {exc}"

    # ---------------------------------------------------------------- comandi
    def roll(self, speed: float, heading: float, go: bool = True) -> None:
        """Velocità 0-255, direzione 0-359 gradi. Non blocca: il comando parte appena il canale è libero."""
        self._pending_roll = (max(0, min(255, round(speed))), int(round(heading)) % 360, 1 if go else 0)
        if self._roll_task is None or self._roll_task.done():
            self._roll_task = asyncio.ensure_future(self._flush_roll())

    async def _flush_roll(self) -> None:
        while self._pending_roll is not None:
            s, h, g = self._pending_roll
            self._pending_roll = None
            await self.send(DID_SPHERO, 0x30, [s, h >> 8, h & 0xFF, g])

    async def stop(self, heading: float = 0) -> None:
        self._pending_roll = None
        await self.send(DID_SPHERO, 0x30, [0, int(heading) % 360 >> 8, int(heading) % 360 & 0xFF, 0])

    async def color(self, r: int, g: int, b: int) -> None:
        await self.send(DID_SPHERO, 0x20, [r & 255, g & 255, b & 255, 0])

    async def back_led(self, v: int) -> None:
        await self.send(DID_SPHERO, 0x21, [v & 255])

    async def set_heading(self) -> None:
        """La direzione attuale diventa lo zero."""
        await self.send(DID_SPHERO, 0x01, [0, 0])

    async def stabilization(self, on: bool) -> None:
        await self.send(DID_SPHERO, 0x02, [1 if on else 0])

    async def raw_motors(self, lm: int, lp: int, rm: int, rp: int) -> None:
        """Modo 0 spento, 1 avanti, 2 indietro, 3 freno; potenza 0-255."""
        await self.send(DID_SPHERO, 0x33, [lm, lp & 255, rm, rp & 255])

    async def spin(self, ms: int = 900, power: int = 200) -> None:
        await self.raw_motors(1, power, 2, power)
        await asyncio.sleep(ms / 1000)
        await self.raw_motors(0, 0, 0, 0)
        await self.stabilization(True)

    async def sleep(self) -> None:
        await self.send(DID_CORE, 0x22, [0, 0, 0, 0, 0])
