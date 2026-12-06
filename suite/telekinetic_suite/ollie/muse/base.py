"""Interfaccia comune per le sorgenti del Muse e buffer circolari dei segnali."""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

import numpy as np

EEG_CHANNELS = ["TP9", "AF7", "AF8", "TP10"]
EEG_FS = 256
PPG_FS = 64
IMU_FS = 52

# stream names usati dal registratore e dalla dashboard
STREAMS = ("eeg", "ppg", "acc", "gyro")


class RingBuffer:
    """Buffer circolare 2D (campioni x canali) con timestamp, thread-safe."""

    def __init__(self, n_channels: int, capacity: int):
        self.n_channels = n_channels
        self.capacity = capacity
        self._data = np.zeros((capacity, n_channels), dtype=np.float64)
        self._ts = np.zeros(capacity, dtype=np.float64)
        self._count = 0  # campioni totali ricevuti
        self._lock = threading.Lock()

    @property
    def total(self) -> int:
        return self._count

    def append(self, samples: np.ndarray, timestamps: np.ndarray) -> None:
        samples = np.asarray(samples, dtype=np.float64)
        if samples.ndim == 1:
            samples = samples[:, None]
        n = len(samples)
        if n == 0:
            return
        if n > self.capacity:
            samples, timestamps = samples[-self.capacity:], timestamps[-self.capacity:]
            n = self.capacity
        with self._lock:
            start = self._count % self.capacity
            end = start + n
            if end <= self.capacity:
                self._data[start:end] = samples
                self._ts[start:end] = timestamps
            else:
                k = self.capacity - start
                self._data[start:] = samples[:k]
                self._ts[start:] = timestamps[:k]
                self._data[: n - k] = samples[k:]
                self._ts[: n - k] = timestamps[k:]
            self._count += n

    def last(self, n: int) -> tuple[np.ndarray, np.ndarray]:
        """Ultimi ``n`` campioni (o meno se non ancora arrivati), in ordine temporale."""
        with self._lock:
            n = min(n, self._count, self.capacity)
            if n == 0:
                return np.zeros((0, self.n_channels)), np.zeros(0)
            end = self._count % self.capacity
            idx = (np.arange(end - n, end)) % self.capacity
            return self._data[idx].copy(), self._ts[idx].copy()


@dataclass
class SignalBuffers:
    eeg: RingBuffer
    ppg: RingBuffer
    acc: RingBuffer
    gyro: RingBuffer

    @classmethod
    def create(cls, seconds: float = 90.0) -> "SignalBuffers":
        return cls(
            eeg=RingBuffer(len(EEG_CHANNELS), int(EEG_FS * seconds)),
            ppg=RingBuffer(3, int(PPG_FS * seconds)),
            acc=RingBuffer(3, int(IMU_FS * seconds)),
            gyro=RingBuffer(3, int(IMU_FS * seconds)),
        )


ChunkListener = Callable[[str, np.ndarray, np.ndarray], None]


class MuseSource(ABC):
    """Una sorgente produce blocchi di campioni e li consegna ai buffer e ai listener."""

    name = "base"

    def __init__(self) -> None:
        self.buffers = SignalBuffers.create()
        self._listeners: list[ChunkListener] = []
        self.connected = False
        self.status = "non connesso"
        self.last_data_time = 0.0

    def add_listener(self, fn: ChunkListener) -> None:
        self._listeners.append(fn)

    def remove_listener(self, fn: ChunkListener) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def _emit(self, stream: str, samples: np.ndarray, timestamps: np.ndarray) -> None:
        if len(samples) == 0:
            return
        getattr(self.buffers, stream).append(samples, timestamps)
        self.last_data_time = time.monotonic()
        for fn in list(self._listeners):
            fn(stream, samples, timestamps)

    @property
    def stale(self) -> bool:
        """Vero se non arrivano dati da più di un secondo (Muse spento o fuori portata)."""
        return not self.connected or (time.monotonic() - self.last_data_time) > 1.0

    @abstractmethod
    def start(self) -> None:
        ...

    @abstractmethod
    def poll(self) -> None:
        """Preleva i nuovi dati disponibili. Chiamata dall'engine ~20 volte al secondo."""

    @abstractmethod
    def stop(self) -> None:
        ...
