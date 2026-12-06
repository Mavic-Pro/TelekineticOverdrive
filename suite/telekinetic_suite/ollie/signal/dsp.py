"""Elaborazione di base dei segnali: filtri, potenze di banda, qualità, battito."""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy.signal import butter, filtfilt, find_peaks, iirnotch, sosfiltfilt, welch

BANDS: dict[str, tuple[float, float]] = {
    "delta": (1.0, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 13.0),
    "beta": (13.0, 30.0),
    "gamma": (30.0, 44.0),
}
BAND_NAMES = list(BANDS)

_trapz = getattr(np, "trapezoid", None) or np.trapz  # numpy 1.x e 2.x


@lru_cache(maxsize=16)
def _bandpass_sos(lo: float, hi: float, fs: float, order: int = 4):
    return butter(order, [lo, hi], btype="bandpass", fs=fs, output="sos")


@lru_cache(maxsize=16)
def _highpass_sos(lo: float, fs: float, order: int = 4):
    return butter(order, lo, btype="highpass", fs=fs, output="sos")


@lru_cache(maxsize=8)
def _notch(f0: float, fs: float, q: float = 30.0):
    return iirnotch(f0, q, fs=fs)


def bandpass(x: np.ndarray, lo: float, hi: float, fs: float) -> np.ndarray:
    if len(x) < 30:
        return x - np.mean(x, axis=0)
    return sosfiltfilt(_bandpass_sos(lo, hi, fs), x, axis=0, padlen=min(len(x) - 1, 3 * 13))


def highpass(x: np.ndarray, lo: float, fs: float) -> np.ndarray:
    if len(x) < 30:
        return x - np.mean(x, axis=0)
    return sosfiltfilt(_highpass_sos(lo, fs), x, axis=0, padlen=min(len(x) - 1, 3 * 13))


def notch(x: np.ndarray, f0: float, fs: float) -> np.ndarray:
    if not f0 or len(x) < 30:
        return x
    b, a = _notch(f0, fs)
    return filtfilt(b, a, x, axis=0, padlen=min(len(x) - 1, 3 * max(len(a), len(b))))


def clean_eeg(eeg: np.ndarray, fs: float, notch_hz: float = 50.0) -> np.ndarray:
    """Rimuove la componente continua, la rete elettrica e tiene 1-45 Hz."""
    x = eeg - np.median(eeg, axis=0)
    x = notch(x, notch_hz, fs)
    return bandpass(x, 1.0, 45.0, fs)


def psd(eeg: np.ndarray, fs: float) -> tuple[np.ndarray, np.ndarray]:
    nper = int(min(len(eeg), fs))
    f, p = welch(eeg, fs=fs, nperseg=nper, noverlap=nper // 2, axis=0)
    return f, p


def band_powers(eeg: np.ndarray, fs: float) -> tuple[np.ndarray, np.ndarray]:
    """Potenze assolute e relative per banda.

    Ritorna due array (5 bande x canali): assolute in µV² e relative (somma ≈ 1).
    """
    f, p = psd(eeg, fs)
    abs_p = np.zeros((len(BANDS), eeg.shape[1]))
    for i, (lo, hi) in enumerate(BANDS.values()):
        m = (f >= lo) & (f < hi)
        abs_p[i] = _trapz(p[m], f[m], axis=0) if m.sum() > 1 else p[m].sum(axis=0)
    total = abs_p.sum(axis=0, keepdims=True)
    rel = abs_p / np.maximum(total, 1e-9)
    return abs_p, rel


def channel_quality(raw: np.ndarray) -> np.ndarray:
    """Qualità 0..1 per canale da un tratto di EEG grezzo (µV).

    Robusta ai blink: usa la deviazione mediana assoluta invece della deviazione standard.
    """
    x = raw - np.median(raw, axis=0)
    mad = 1.4826 * np.median(np.abs(x), axis=0)
    ptp = np.ptp(raw, axis=0)
    q = np.ones(raw.shape[1])
    q = np.where(mad > 60, np.clip(1 - (mad - 60) / 120, 0, 1), q)   # troppo rumore
    q = np.where(mad < 0.8, 0.0, q)                                   # piatto / staccato
    q = np.where(ptp > 1500, 0.0, q)                                  # saturazione
    return q


def heart_from_ppg(ppg: np.ndarray, fs: float) -> tuple[float | None, np.ndarray, np.ndarray]:
    """Battito (bpm) e intervalli tra battiti (s) da un tratto di PPG (canale IR).

    Ritorna (bpm, istanti_dei_picchi_in_secondi, ibi_validi).
    """
    if len(ppg) < fs * 4:
        return None, np.zeros(0), np.zeros(0)
    x = bandpass(ppg - np.mean(ppg), 0.7, 3.5, fs)
    # nel PPG il picco del polso è verso l'alto; normalizziamo l'ampiezza
    x = x / (np.std(x) + 1e-9)
    peaks, _ = find_peaks(x, distance=int(fs * 0.33), prominence=0.6)
    if len(peaks) < 3:
        return None, np.zeros(0), np.zeros(0)
    t = peaks / fs
    ibi = np.diff(t)
    ok = (ibi > 0.33) & (ibi < 1.6)
    ibi = ibi[ok]
    if len(ibi) < 2:
        return None, t, ibi
    med = np.median(ibi)
    ibi = ibi[np.abs(ibi - med) < 0.3 * med]
    if len(ibi) < 2:
        return None, t, ibi
    return 60.0 / float(np.median(ibi)), t, ibi


def rmssd(ibi: np.ndarray) -> float | None:
    """HRV come RMSSD in millisecondi."""
    if len(ibi) < 4:
        return None
    d = np.diff(ibi)
    d = d[np.abs(d) < 0.25]
    if len(d) < 3:
        return None
    return float(np.sqrt(np.mean(d ** 2)) * 1000.0)


def head_roll_deg(acc: np.ndarray, invert: bool = False) -> float:
    """Inclinazione laterale della testa (gradi) dal vettore gravità dell'accelerometro."""
    if len(acc) == 0:
        return 0.0
    m = acc.mean(axis=0)
    roll = float(np.degrees(np.arctan2(m[1], m[2])))
    return -roll if invert else roll


def head_pitch_deg(acc: np.ndarray, invert: bool = False) -> float:
    """Inclinazione avanti/indietro della testa (gradi): positiva = mento verso il petto."""
    if len(acc) == 0:
        return 0.0
    m = acc.mean(axis=0)
    pitch = float(np.degrees(np.arctan2(m[0], np.hypot(m[1], m[2]))))
    return -pitch if invert else pitch
