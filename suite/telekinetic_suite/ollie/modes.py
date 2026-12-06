"""Modalità di gioco di Telekinetic Ollie, le stesse di Telekinetic Overdrive.

* **Libera**: guidi finché non esci.
* **Gara**: conto alla rovescia e cronometro; ognuno ferma il suo tempo all'arrivo (tasto Z / X o pulsante).
* **Zen**: tieni la velocità dentro la fascia, attorno al 60% della massima; vince chi ci resta più a lungo.
* **Resistenza del focus**: il serbatoio si svuota col tempo, più in fretta se ti distrai, e la velocità
  scende col serbatoio; a secco l'Ollie si ferma. Vince chi percorre più strada.

Con due giocatori ogni modalità è una sfida: a fine partita si sa chi ha vinto.
"""

from __future__ import annotations

from dataclasses import dataclass, field

MODES = {
    "free": ("Libera", "Guida quanto vuoi: fermi tu la partita."),
    "race": ("Gara", "Conto alla rovescia, poi vai al traguardo: ognuno ferma il suo tempo all'arrivo."),
    "zen": ("Zen", "Tieni la velocità dentro la fascia: vince la costanza."),
    "endurance": ("Resistenza del focus", "Il serbatoio si svuota col tempo e più in fretta se ti distrai: "
                                          "quanta strada fai?"),
}


def mode_list() -> list[dict]:
    return [{"key": k, "title": t, "description": d} for k, (t, d) in MODES.items()]


@dataclass
class PlayerScore:
    moving: float = 0.0          # zen: secondi in movimento
    in_band: float = 0.0         # zen: secondi dentro la fascia
    fuel: float = 1.0            # resistenza: serbatoio 0-1
    out: bool = False            # resistenza: rimasto a secco
    start_m: float = 0.0         # strada già fatta prima dell'inizio (calibrazione esclusa)
    extra: dict = field(default_factory=dict)


class OllieGame:
    """Una partita di una certa modalità per tutte le postazioni."""

    def __init__(self, key: str, cfg) -> None:
        if key not in MODES:
            raise ValueError(f"Modalità sconosciuta: {key}")
        self.key, self.cfg = key, cfg
        self.title = MODES[key][0]
        self.started: float | None = None
        self.done = False
        self.results: list[dict] = []
        self.winner: int | None = None
        self.scores: dict[int, PlayerScore] = {}

    # ---------------------------------------------------------------- ciclo
    def ready(self, stations) -> bool:
        return self.started is None and not any(s.calib for s in stations)

    def begin(self, stations, now: float) -> None:
        self.started = now
        for s in stations:
            self.scores[s.index] = PlayerScore(start_m=s.log.distance if s.log else 0.0)
            s.pilot.speed_scale = 1.0

    def elapsed(self, now: float) -> float:
        return 0.0 if self.started is None else now - self.started

    def zen_band(self, s) -> tuple[float, float]:
        top = s.pilot.max_speed if s.pilot.max_speed is not None else self.cfg.drive.max_speed
        return top * self.cfg.drive.zen_target, top * self.cfg.drive.zen_tolerance

    def tick(self, s, dt: float, now: float) -> None:
        if self.started is None or self.done or s.calib:
            return
        sc = self.scores.setdefault(s.index, PlayerScore())
        p = s.pilot
        if self.key == "zen":
            target, tol = self.zen_band(s)
            if p.speed > 0.02 and not p.paused:
                sc.moving += dt
                if abs(p.speed - target) <= tol:
                    sc.in_band += dt
        elif self.key == "endurance" and not sc.out:
            f = s.features
            val = (f.focus if p.mode == "focus" else f.relax) if f else 0.0
            sc.fuel = max(0.0, sc.fuel - dt * self.cfg.drive.endurance_decay * (0.25 + 1.5 * (1 - val)))
            p.speed_scale = 0.3 + 0.7 * sc.fuel
            if sc.fuel <= 0:
                sc.out = True
                p.pause(True)
                p.say("serbatoio vuoto: ti fermi qui")

    def finished(self, stations, race: dict, now: float) -> bool:
        if self.started is None or self.done:
            return self.done
        if self.key == "zen":
            return self.elapsed(now) >= self.cfg.drive.zen_s
        if self.key == "endurance":
            return all(self.scores.get(s.index, PlayerScore()).out for s in stations) or \
                self.elapsed(now) >= self.cfg.drive.endurance_max_s
        if self.key == "race":
            return bool(race.get("t0")) and all(s.finish is not None for s in stations)
        return False

    # ---------------------------------------------------------------- punteggi
    def score(self, s, now: float) -> dict:
        sc = self.scores.get(s.index, PlayerScore())
        out: dict = {"mode": self.key, "title": self.title, "elapsed": round(self.elapsed(now), 1)}
        if self.key == "zen":
            out["zen_percent"] = round(100 * sc.in_band / sc.moving, 1) if sc.moving else 0.0
            out["in_band_s"] = round(sc.in_band, 1)
        elif self.key == "endurance":
            out["fuel"] = round(sc.fuel, 3)
            out["distance_m"] = round((s.log.distance if s.log else 0.0) - sc.start_m, 1)
        elif self.key == "race":
            out["time"] = round(s.finish, 2) if s.finish is not None else None
        else:
            out["distance_m"] = round((s.log.distance if s.log else 0.0) - sc.start_m, 1)
        return out

    def live(self, s, now: float) -> dict:
        d = self.score(s, now)
        if self.key == "zen":
            target, tol = self.zen_band(s)
            d.update(target=round(target, 3), tolerance=round(tol, 3),
                     left=max(0, round(self.cfg.drive.zen_s - self.elapsed(now))))
        return d

    def finish(self, stations, now: float) -> None:
        if self.done:
            return
        self.done = True
        self.results = [self.score(s, now) for s in stations]
        self.winner = winner(self.key, self.results) if len(stations) > 1 else None
        for s, r in zip(stations, self.results):
            if s.log:
                res = dict(r)
                if len(stations) > 1:
                    res["position"] = 1 if self.winner == s.index else (None if self.winner is None else 2)
                    res["of"] = len(stations)
                s.log.info["game"] = res
            s.pilot.speed_scale = 1.0

    def summary_text(self, stations) -> str:
        if not self.results:
            return ""
        parts = []
        for s, r in zip(stations, self.results):
            if self.key == "zen":
                parts.append(f"{s.player.name}: {r['zen_percent']:.0f}% nella fascia")
            elif self.key == "race":
                parts.append(f"{s.player.name}: " + (f"{r['time']:.2f} s" if r.get("time") is not None else "non arrivato"))
            else:
                parts.append(f"{s.player.name}: {r['distance_m']:.1f} m")
        head = ""
        if len(stations) > 1:
            head = "Pareggio! " if self.winner is None else f"Vince {stations[self.winner].player.name}! "
        return head + " · ".join(parts)


def winner(key: str, results: list[dict]) -> int | None:
    if key == "zen":
        vals = [r.get("zen_percent") or 0.0 for r in results]
        best = max(vals)
    elif key == "race":
        vals = [r.get("time") if r.get("time") is not None else 1e9 for r in results]
        best = min(vals)
    else:
        vals = [r.get("distance_m") or 0.0 for r in results]
        best = max(vals)
    if vals.count(best) > 1 or best == 1e9:
        return None
    return vals.index(best)
