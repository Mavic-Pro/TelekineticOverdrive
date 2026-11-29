"""Esportazione dei dati in un formato pronto per il machine learning."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import numpy as np

from ..muse.base import EEG_FS
from .recorder import load_session

README = """# Dataset TelekineticOverdrive

Esportato da una sessione registrata. Tempi in secondi dall'inizio della sessione.

## File

- `features_labeled.csv`: una riga ogni 0,25 s con le feature calcolate e le etichette.
  - `label`: per le sessioni di calibrazione è la fase (`relax`, `eyes_closed`, `focus`,
    `blink`, `jaw`, `tilt`); per le partite è lo stato del controllo
    (`turbo`, `brake`, `cruise`, `stress`, `signal_lost`, `drive`).
  - `band_<banda>_<canale>`: potenza relativa (0..1) per banda e canale.
  - `focus`, `relax`: indici 0..1 già normalizzati sulla calibrazione del giocatore.
- `epochs.npz`: per ogni riga, la finestra di EEG grezzo (µV) che l'ha generata.
  - `X`: forma (n, 512, 4) = n finestre da 2 s a 256 Hz, canali TP9, AF7, AF8, TP10
  - `y`: etichette (stringhe), `t`: istante di fine finestra
- `raw.npz`: segnali grezzi completi (`eeg`, `ppg`, `acc`, `gyro` + tempi `*_t`).
- `meta.json`: informazioni sulla sessione.

Esempio rapido:

```python
import numpy as np
d = np.load("epochs.npz", allow_pickle=False)
X, y = d["X"], d["y"]
```
"""


def _label(row: dict, kind: str) -> str:
    if kind == "calibration":
        return str(row.get("phase") or "unknown")
    for key in ("signal_lost", "brake", "turbo", "cruise", "stress"):
        if row.get(key) in (1, True, "1"):
            return key
    return "drive"


def build_ml_export(session_dir: Path) -> bytes:
    s = load_session(session_dir)
    kind = s["meta"].get("kind", "game")
    rows = s["rows"]
    eeg, eeg_t = s["raw"].get("eeg"), s["raw"].get("eeg_t")
    win = 2 * EEG_FS
    X, y, tt = [], [], []
    labeled = []
    for r in rows:
        lab = _label(r, kind)
        labeled.append({**r, "label": lab})
        if eeg is None or len(eeg) < win or r.get("t") is None:
            continue
        end = int(np.searchsorted(eeg_t, r["t"]))
        if end >= win:
            X.append(eeg[end - win:end])
            y.append(lab)
            tt.append(r["t"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.md", README)
        z.writestr("meta.json", json.dumps(s["meta"], indent=2, ensure_ascii=False))
        if labeled:
            out = io.StringIO()
            keys = list(dict.fromkeys(k for r in labeled for k in r))
            w = csv.DictWriter(out, fieldnames=keys)
            w.writeheader()
            for r in labeled:
                w.writerow({k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in r.items()})
            z.writestr("features_labeled.csv", out.getvalue())
        ep = io.BytesIO()
        np.savez_compressed(ep, X=np.asarray(X, dtype=np.float32).reshape(-1, win, 4),
                            y=np.asarray(y, dtype="U16"), t=np.asarray(tt, dtype=np.float64))
        z.writestr("epochs.npz", ep.getvalue())
        z.write(Path(session_dir) / "raw.npz", "raw.npz")
    return buf.getvalue()
