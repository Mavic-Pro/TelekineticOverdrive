"""Backup e ripristino di tutti i dati: profili (calibrazioni, record, ghost, livelli) e sessioni."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path


def make_backup(data_path: Path, dest: Path | None = None) -> bytes:
    """Zip della cartella dati. I file grezzi delle sessioni (raw.npz) sono già compressi: si copiano così."""
    data_path = Path(data_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(data_path.rglob("*")):
            if f.is_file() and f.name != ".DS_Store":
                z.write(f, str(f.relative_to(data_path)),
                        compress_type=zipfile.ZIP_STORED if f.suffix == ".npz" else zipfile.ZIP_DEFLATED)
    data = buf.getvalue()
    if dest:
        Path(dest).write_bytes(data)
    return data


def restore_backup(data_path: Path, src: Path) -> dict:
    """Le sessioni si aggiungono senza toccare quelle già presenti; i profili si uniscono
    (calibrazione e livello più recenti, record migliori, elenco delle sessioni senza doppioni)."""
    data_path = Path(data_path)
    out = {"sessions": 0, "profiles": 0}
    sroot = data_path / "sessions"
    present = {d.name for d in sroot.iterdir()} if sroot.exists() else set()
    added: set[str] = set()
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            rel = Path(info.filename)
            if info.is_dir() or ".." in rel.parts:
                continue
            dest = data_path / rel
            if rel.parts[0] == "profiles" and rel.suffix == ".json":
                new = json.loads(z.read(info).decode("utf-8"))
                if dest.exists():
                    cur = json.loads(dest.read_text(encoding="utf-8"))
                    merged = {**new, **cur}
                    merged["sessions"] = list(dict.fromkeys((new.get("sessions") or []) + (cur.get("sessions") or [])))
                    merged["ghosts"] = {**(new.get("ghosts") or {}), **(cur.get("ghosts") or {})}
                    merged["level"] = max(new.get("level", 1), cur.get("level", 1))
                    new = merged
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(json.dumps(new, indent=2, ensure_ascii=False), encoding="utf-8")
                out["profiles"] += 1
            elif rel.parts[0] == "sessions" and len(rel.parts) >= 3:
                if rel.parts[1] in present:          # sessione già presente: non la tocco
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(info))
                added.add(rel.parts[1])
    out["sessions"] = len(added)
    return out
