"""Profili dei giocatori: calibrazione, record e ghost lap salvati su disco."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from ..signal.calibration import CalibrationProfile


def slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name.strip().lower()).strip("-")
    return s or "giocatore"


@dataclass
class Ghost:
    """Il tuo giro migliore, pezzo per pezzo, con lo stato mentale di quel giro."""
    lap_time: float
    layout: list            # sequenza degli id dei pezzi
    splits: list            # secondi dall'inizio del giro, per pezzo
    focus: list
    relax: list
    speed: list
    session: str = ""
    date: str = ""


@dataclass
class Profile:
    name: str
    slug: str = ""
    created: str = ""
    calibration: dict | None = None
    records: dict = field(default_factory=dict)   # modalità -> miglior punteggio
    ghosts: dict = field(default_factory=dict)    # firma pista -> Ghost (dict)
    sessions: list = field(default_factory=list)
    level: int = 1                                # allenamento progressivo (1-10)

    @property
    def calibration_profile(self) -> CalibrationProfile | None:
        return CalibrationProfile.from_dict(self.calibration)

    def ghost_for(self, layout: list) -> Ghost | None:
        g = self.ghosts.get(layout_key(layout))
        return Ghost(**g) if g else None


def layout_key(layout: list) -> str:
    return "-".join(str(p) for p in layout) or "sconosciuta"


class ProfileStore:
    def __init__(self, root: Path):
        self.root = Path(root) / "profiles"
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, slug: str) -> Path:
        return self.root / f"{slug}.json"

    def list(self) -> list[dict]:
        out = []
        for p in sorted(self.root.glob("*.json")):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            out.append({"name": d.get("name"), "slug": d.get("slug"),
                        "calibrated": bool(d.get("calibration")),
                        "calibration_date": (d.get("calibration") or {}).get("created"),
                        "records": d.get("records", {}), "sessions": len(d.get("sessions", []))})
        return out

    def get(self, name_or_slug: str) -> Profile | None:
        p = self._path(slugify(name_or_slug))
        if not p.exists():
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        return Profile(**{k: v for k, v in d.items() if k in Profile.__dataclass_fields__})

    def get_or_create(self, name: str) -> Profile:
        prof = self.get(name)
        if prof:
            return prof
        prof = Profile(name=name.strip() or "Giocatore", slug=slugify(name),
                       created=datetime.now().isoformat(timespec="seconds"))
        self.save(prof)
        return prof

    def save(self, prof: Profile) -> None:
        prof.slug = prof.slug or slugify(prof.name)
        self._path(prof.slug).write_text(json.dumps(asdict(prof), indent=2, ensure_ascii=False),
                                         encoding="utf-8")

    def delete(self, slug: str) -> bool:
        p = self._path(slugify(slug))
        if p.exists():
            p.unlink()
            return True
        return False
