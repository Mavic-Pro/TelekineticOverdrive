"""Muse via Bluetooth LE con ``bleak``: Muse 2, Muse S (firmware classico) e Muse 2016 (MU-02).

Protocollo come in muse-js (MIT): EEG a 12 bit su quattro caratteristiche, accelerometro e giroscopio a 16 bit,
PPG a 24 bit. Il Muse 2016 non ha il PPG e di solito nemmeno il giroscopio: si prosegue senza.
"""

from __future__ import annotations

import asyncio
import time

import numpy as np

from .base import EEG_FS, IMU_FS, PPG_FS, MuseSource

SERVICE = "0000fe8d-0000-1000-8000-00805f9b34fb"


def _u(n: str) -> str:
    return f"273e00{n}-4c4d-454d-96be-f03bac821358"


CONTROL = _u("01")
EEG = [_u("03"), _u("04"), _u("05"), _u("06")]     # TP9, AF7, AF8, TP10
ACC, GYRO = _u("0a"), _u("09")
PPG = [_u("0f"), _u("10"), _u("11")]               # ambiente, infrarosso, rosso
ACC_SCALE, GYRO_SCALE = 0.0000610352, 0.0074768


def decode_eeg(data: bytes) -> list[float]:
    """Dopo 2 byte di numero di pacchetto: 12 campioni da 12 bit, in microvolt."""
    b = data[2:20]
    out = []
    i = 0
    while i < len(b):
        if i % 3 == 0:
            out.append((b[i] << 4) | (b[i + 1] >> 4))
            i += 1
        else:
            out.append(((b[i] & 0xF) << 8) | b[i + 1])
            i += 2
    return [0.48828125 * (n - 0x800) for n in out]


def decode_imu(data: bytes, scale: float) -> list[list[float]]:
    """Tre campioni x, y, z da 16 bit con segno, big endian."""
    a = np.frombuffer(bytes(data[2:20]), dtype=">i2").reshape(3, 3)
    return (a * scale).tolist()


def decode_ppg(data: bytes) -> list[int]:
    b = data[2:20]
    return [(b[i] << 16) | (b[i + 1] << 8) | b[i + 2] for i in range(0, 18, 3)]


def command(c: str) -> bytes:
    enc = bytearray(f"X{c}\n".encode())
    enc[0] = len(enc) - 1
    return bytes(enc)


class BleMuse(MuseSource):
    name = "ble"

    def __init__(self, address: str) -> None:
        super().__init__()
        self.address = address
        self.client = None
        self.model = "Muse"
        self.has_gyro = True
        self.has_ppg = True
        self._pend: list[list] = [[] for _ in EEG]
        self._ppg_pend: list[list] = [[] for _ in PPG]
        self._t = {"eeg": None, "acc": None, "gyro": None, "ppg": None}
        self._ka: asyncio.Task | None = None

    # MuseSource vuole start/poll/stop sincroni: qui tutto arriva per notifica, quindi non servono
    def start(self) -> None: ...
    def poll(self) -> None: ...
    def stop(self) -> None: ...

    async def connect(self) -> None:
        from bleak import BleakClient
        self.status = "collegamento..."
        self.client = BleakClient(self.address, disconnected_callback=self._lost)
        await self.client.connect()
        sub = self.client.start_notify
        for c, uuid in enumerate(EEG):
            await sub(uuid, lambda _h, d, c=c: self._eeg(c, d))
        await sub(ACC, lambda _h, d: self._imu("acc", d, ACC_SCALE))
        try:
            await sub(GYRO, lambda _h, d: self._imu("gyro", d, GYRO_SCALE))
        except Exception:
            self.has_gyro = False
        for c, uuid in enumerate(PPG):
            try:
                await sub(uuid, lambda _h, d, c=c: self._ppg(c, d))
            except Exception:
                self.has_ppg = False
        self.model = "Muse 2" if self.has_ppg else "Muse 2016"
        for c in ("h", "p50" if self.has_ppg else "p21", "s", "d"):
            await self.cmd(c)
        self.connected = True
        self.status = "collegato"
        self._ka = asyncio.create_task(self._keepalive())

    async def cmd(self, c: str) -> None:
        await self.client.write_gatt_char(CONTROL, command(c), response=False)

    async def _keepalive(self) -> None:
        while self.connected:
            await asyncio.sleep(10)
            try:
                await self.cmd("k")
            except Exception:
                pass

    async def disconnect(self) -> None:
        self.connected = False
        if self._ka:
            self._ka.cancel()
        try:
            await self.cmd("h")
            await self.client.disconnect()
        except Exception:
            pass

    def _lost(self, _client) -> None:
        self.connected = False
        self.status = "disconnesso"

    # ---------------------------------------------------------------- notifiche
    def _clock(self, key: str, n: int, fs: float) -> np.ndarray:
        """Tempi dei campioni: proseguono dall'ultimo blocco, riallineati se il ritardo supera mezzo secondo."""
        now = time.monotonic()
        t = self._t[key]
        if t is None or abs(t - now) > 0.5:
            t = now - n / fs
        ts = t + (np.arange(1, n + 1) / fs)
        self._t[key] = float(ts[-1])
        return ts

    def _eeg(self, c: int, data: bytearray) -> None:
        # i quattro canali arrivano in notifiche separate: li allineo per numero di pacchetto
        seq = int.from_bytes(data[:2], "big")
        self._pend[c].append((seq, decode_eeg(data)))
        while all(self._pend):
            heads = [q[0][0] for q in self._pend]
            s = max(heads)
            if any(h != s and ((s - h) & 0xFFFF) < 0x8000 for h in heads):
                for q in self._pend:
                    if q[0][0] != s:
                        q.pop(0)
                continue
            packs = [q.pop(0)[1] for q in self._pend]
            samples = np.array(packs).T          # 12 x 4
            self._emit("eeg", samples, self._clock("eeg", 12, EEG_FS))

    def _imu(self, kind: str, data: bytearray, scale: float) -> None:
        self._emit(kind, np.array(decode_imu(data, scale)), self._clock(kind, 3, IMU_FS))

    def _ppg(self, c: int, data: bytearray) -> None:
        self._ppg_pend[c].append(decode_ppg(data))
        while all(self._ppg_pend):
            packs = [q.pop(0) for q in self._ppg_pend]
            self._emit("ppg", np.array(packs).T, self._clock("ppg", 6, PPG_FS))
