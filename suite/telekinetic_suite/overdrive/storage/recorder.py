"""Registrazione completa di una sessione (calibrazione o partita) su disco."""

from __future__ import annotations

import csv
import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from ..muse.base import EEG_CHANNELS
from ..signal.dsp import BAND_NAMES


class SessionRecorder:
    def __init__(self, root: Path, kind: str, mode: str = "", profile: str = ""):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        parts = [stamp, kind] + [p for p in (mode, profile) if p]
        self.id = "_".join(parts)
        self.dir = Path(root) / "sessions" / self.id
        self.kind, self.mode, self.profile = kind, mode, profile
        self.t0 = time.monotonic()
        self.started = datetime.now().isoformat(timespec="seconds")
        self._raw: dict[str, list] = {s: [] for s in ("eeg", "ppg", "acc", "gyro")}
        self._raw_ts: dict[str, list] = {s: [] for s in ("eeg", "ppg", "acc", "gyro")}
        self.rows: list[dict] = []
        self.events: list[dict] = []
        self.meta: dict = {}
        self.active = True

    def rel(self, t: float) -> float:
        return round(t - self.t0, 4)

    # listener del Muse
    def on_chunk(self, stream: str, samples: np.ndarray, ts: np.ndarray) -> None:
        if self.active and stream in self._raw:
            self._raw[stream].append(np.asarray(samples, dtype=np.float32))
            self._raw_ts[stream].append(np.asarray(ts, dtype=np.float64) - self.t0)

    def add_row(self, row: dict) -> None:
        if self.active:
            self.rows.append(row)

    def event(self, t: float, kind: str, **detail) -> None:
        if self.active:
            self.events.append({"t": self.rel(t), "type": kind, **detail})

    def raw(self, stream: str) -> tuple[np.ndarray, np.ndarray]:
        if not self._raw[stream]:
            width = 4 if stream == "eeg" else 3
            return np.zeros((0, width), dtype=np.float32), np.zeros(0)
        return np.concatenate(self._raw[stream]), np.concatenate(self._raw_ts[stream])

    def save(self, extra_meta: dict | None = None) -> Path:
        self.active = False
        self.dir.mkdir(parents=True, exist_ok=True)
        arrays = {}
        for s in self._raw:
            data, ts = self.raw(s)
            arrays[s], arrays[f"{s}_t"] = data, ts
        np.savez_compressed(self.dir / "raw.npz", **arrays)
        if self.rows:
            keys = list(dict.fromkeys(k for r in self.rows for k in r))
            with open(self.dir / "features.csv", "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=keys)
                w.writeheader()
                for r in self.rows:
                    w.writerow({k: _csv(v) for k, v in r.items()})
        (self.dir / "events.json").write_text(json.dumps(self.events, ensure_ascii=False), encoding="utf-8")
        meta = {"id": self.id, "kind": self.kind, "mode": self.mode, "profile": self.profile,
                "started": self.started, "duration_s": round(time.monotonic() - self.t0, 2),
                "eeg_channels": EEG_CHANNELS, "bands": BAND_NAMES, **self.meta, **(extra_meta or {})}
        (self.dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        return self.dir


def _csv(v):
    if isinstance(v, (list, tuple, dict)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, bool):
        return int(v)
    return v


def load_session(path: Path) -> dict:
    """Ricarica una sessione salvata (per rigenerare il report o esportare)."""
    path = Path(path)
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    events = json.loads((path / "events.json").read_text(encoding="utf-8"))
    rows: list[dict] = []
    fp = path / "features.csv"
    if fp.exists():
        with open(fp, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                rows.append({k: _parse(v) for k, v in r.items()})
    raw = dict(np.load(path / "raw.npz"))
    return {"meta": meta, "events": events, "rows": rows, "raw": raw, "dir": str(path)}


def _parse(v: str):
    if v == "" or v is None:
        return None
    if v[:1] in "[{":
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    try:
        f = float(v)
        return int(f) if f.is_integer() and "." not in v and "e" not in v.lower() else f
    except ValueError:
        return v
