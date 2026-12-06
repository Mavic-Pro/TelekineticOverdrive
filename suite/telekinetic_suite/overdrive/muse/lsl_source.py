"""Muse via Lab Streaming Layer (muse-lsl, BlueMuse, Petal Metrics...).

Avvia prima il tuo streamer, per esempio ``muselsl stream --ppg --acc --gyro``,
poi TelekineticOverdrive con ``--muse lsl``.
"""

from __future__ import annotations

import time

import numpy as np

from .base import MuseSource

_TYPES = {"eeg": "EEG", "ppg": "PPG", "acc": "Accelerometer", "gyro": "Gyroscope"}


class LSLMuse(MuseSource):
    name = "lsl"

    def __init__(self, resolve_timeout: float = 8.0):
        super().__init__()
        try:
            import pylsl
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("pylsl non è installato: pip install 'telekinetic-overdrive[lsl]'") from exc
        self._pylsl = pylsl
        self._timeout = resolve_timeout
        self._inlets: dict[str, object] = {}

    def start(self) -> None:
        pylsl = self._pylsl
        self.status = "cerco gli stream LSL..."
        for stream, kind in _TYPES.items():
            found = pylsl.resolve_byprop("type", kind, timeout=self._timeout)
            if found:
                self._inlets[stream] = pylsl.StreamInlet(found[0], max_chunklen=64)
        if "eeg" not in self._inlets:
            raise RuntimeError("Nessuno stream EEG su LSL: hai avviato muselsl/BlueMuse?")
        self.connected = True
        self.status = "LSL connesso (" + ", ".join(self._inlets) + ")"

    def poll(self) -> None:
        if not self.connected:
            return
        # LSL usa il suo orologio locale: lo allineiamo al monotono dell'engine
        offset = time.monotonic() - self._pylsl.local_clock()
        for stream, inlet in self._inlets.items():
            chunk, ts = inlet.pull_chunk(timeout=0.0)
            if not chunk:
                continue
            data = np.asarray(chunk, dtype=np.float64)
            if stream == "eeg":
                data = data[:, :4]  # TP9, AF7, AF8, TP10 (scarta Right AUX)
            elif stream == "ppg" and data.shape[1] < 3:
                data = np.pad(data, ((0, 0), (0, 3 - data.shape[1])))
            self._emit(stream, data[:, :3] if stream != "eeg" else data,
                       np.asarray(ts) + offset)

    def stop(self) -> None:
        self._inlets.clear()
        self.connected = False
        self.status = "LSL fermo"
