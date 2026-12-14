"""Gara a due: due giocatori, ognuno con la sua fascia Muse e la sua macchinina, sulla stessa pista.

Ogni giocatore ha un motore completo (``Engine``): calibrazione, controller, registrazione, report e storico
restano quelli di sempre, e ognuno ha la sua dashboard. ``Duo`` li fa partire insieme con lo stesso conto
alla rovescia, chiude la gara quando serve e decide chi ha vinto.
"""

from __future__ import annotations

import asyncio
import logging
import time

from ..car import SimTrack, create_car
from .engine import Engine
from .modes import MODES, mode_list

log = logging.getLogger(__name__)

ACTIVE = ("running", "countdown")


def car_spec(cfg) -> str:
    if cfg.car.source == "sim":
        return "sim"
    return f"ble:{cfg.car.address}" if cfg.car.address else "ble"


def check_devices(cfg1, cfg2) -> list[str]:
    """Problemi di configurazione che impedirebbero ai due giocatori di avere ognuno i suoi dispositivi."""
    errors = []
    m1, m2 = cfg1.muse, cfg2.muse
    if m1.source == m2.source == "brainflow":
        if not m1.mac_address or not m2.mac_address:
            errors.append("Con due Muse veri scrivi l'indirizzo MAC di entrambe le fasce, "
                          "altrimenti tutti e due i giocatori prenderebbero la prima trovata.")
        elif m1.mac_address.lower() == m2.mac_address.lower():
            errors.append("I due giocatori hanno lo stesso indirizzo MAC del Muse.")
    if m1.source == m2.source == "lsl":
        errors.append("Con LSL si legge un solo stream: per due giocatori usa BrainFlow (o il simulatore).")
    c1, c2 = cfg1.car, cfg2.car
    if c1.source == c2.source == "ble":
        if not c1.address or not c2.address:
            errors.append("Con due macchinine vere scrivi l'indirizzo di entrambe (cercale con «Cerca macchinine»).")
        elif c1.address.lower() == c2.address.lower():
            errors.append("I due giocatori hanno la stessa macchinina.")
    if (c1.source == "sim") != (c2.source == "sim"):
        errors.append("Le macchinine devono essere o tutte e due vere o tutte e due simulate.")
    return errors


def winner(mode: str, s1: dict | None, s2: dict | None) -> int | None:
    """Indice del vincitore (0 o 1), ``None`` per il pareggio."""
    s1, s2 = s1 or {}, s2 or {}
    if mode == "time_trial":
        # chi completa più giri; a parità di giri, il tempo totale più basso
        key = lambda s: (-(s.get("laps") or 0), s.get("total_time") or 1e9)  # noqa: E731
    elif mode == "zen":
        key = lambda s: (-(s.get("zen_percent") or 0.0),)  # noqa: E731
    elif mode == "endurance":
        key = lambda s: (-(s.get("segments") or 0),)  # noqa: E731
    else:
        key = lambda s: (-(s.get("laps") or 0), s.get("best_lap") or 1e9)  # noqa: E731
    k1, k2 = key(s1), key(s2)
    if k1 == k2:
        return None
    return 0 if k1 < k2 else 1


class Duo:
    def __init__(self, cfg, cfg2=None, muses=(None, None), cars=(None, None)):
        cfg2 = cfg2 or cfg.for_player2()
        lanes = len(cfg.control.lanes_mm)
        if cfg2.control.start_lane == cfg.control.start_lane:
            cfg2.control.start_lane = min(lanes - 1, cfg.control.start_lane + 1)
        self.cfgs = [cfg, cfg2]
        # nel simulatore le due macchinine corrono sulla stessa pista, una per corsia
        shared = SimTrack() if all(c.car.source == "sim" for c in self.cfgs) else None
        self.engines: list[Engine] = []
        for i, c in enumerate(self.cfgs):
            label = f"Giocatore {i + 1}"
            car = cars[i] or create_car(car_spec(c), c, "player", name=label, track=shared or SimTrack(),
                                        start_lane=c.control.start_lane)
            self.engines.append(Engine(c, muse=muses[i], player=car, track=shared, label=label))
        self.race: dict | None = None
        self._watch: asyncio.Task | None = None

    # ---------------------------------------------------------------- ciclo di vita
    async def start(self) -> None:
        for e in self.engines:
            await e.start()

    async def shutdown(self) -> None:
        if self._watch:
            self._watch.cancel()
        for e in self.engines:
            await e.shutdown()

    # ---------------------------------------------------------------- gara
    @staticmethod
    def modes() -> list[dict]:
        return [m for m in mode_list() if not m["needs_ai"]]

    async def start_race(self, mode: str, laps: int | None, names: list[str], drive_with: str | None = None,
                         difficulty: str | None = None) -> dict:
        if mode not in MODES or MODES[mode].info.needs_ai:
            raise ValueError(f"Modalità non disponibile nella gara a due: {mode}")
        names = [(n or "").strip() for n in names]
        if len(names) != 2 or not all(names):
            raise ValueError("Scrivi il nome di tutti e due i giocatori")
        if names[0].lower() == names[1].lower():
            raise ValueError("I due giocatori devono avere nomi diversi (calibrazioni e storico sono per nome)")
        for e in self.engines:
            if e.state in ACTIVE or e.state == "calibrating":
                raise RuntimeError(f"{e.label}: c'è già una partita o una calibrazione in corso")
        started = []
        try:
            for e, n in zip(self.engines, names):
                await e.start_game(mode, laps, n, drive_with, difficulty)
                started.append(e)
        except Exception:
            for e in started:
                await e.stop_game()
            raise
        go = time.monotonic() + 3.0
        for e in self.engines:
            e.countdown_until = go
        laps_n = self.engines[0].mode.laps
        self.race = {"mode": mode, "title": self.engines[0].mode.info.title, "laps": laps_n, "names": names,
                     "done": False, "winner": None, "scores": [None, None]}
        if self._watch and not self._watch.done():
            self._watch.cancel()
        self._watch = asyncio.get_running_loop().create_task(self._watch_race())
        return {"mode": mode, "laps": laps_n, "names": names}

    async def _watch_race(self) -> None:
        race = self.race
        try:
            while True:
                await asyncio.sleep(0.1)
                active = [e for e in self.engines if e.state in ACTIVE]
                if race["mode"] == "time_trial" and len(active) == 1:
                    # nel cronometro vince chi arriva prima: appena uno finisce, la gara è chiusa
                    other = next(e for e in self.engines if e not in active)
                    if (other.last_score or {}).get("reason") == "completata":
                        await active[0].finish("avversario arrivato")
                        continue
                if not active:
                    break
            race["scores"] = [e.last_score for e in self.engines]
            race["winner"] = winner(race["mode"], *race["scores"])
            race["done"] = True
            w = race["winner"]
            msg = "Pareggio!" if w is None else f"Vince {race['names'][w]}!"
            for e in self.engines:
                e.message = f"{msg} {e.message}"
            log.info("gara a due finita: %s", msg)
        except asyncio.CancelledError:
            pass

    async def stop(self) -> None:
        for e in self.engines:
            await e.stop_game()

    async def emergency_stop(self) -> None:
        for e in self.engines:
            await e.emergency_stop()

    # ---------------------------------------------------------------- stato
    def snapshot(self) -> dict:
        now = time.monotonic()
        players = []
        for i, e in enumerate(self.engines):
            f, p, st = e.last_features, e.player.state, e.controller.status
            live = None
            if e.mode is not None and e.state in ACTIVE + ("finished",):
                try:
                    live = e.mode.live(now, e)
                except Exception:  # noqa: BLE001
                    live = None
            players.append({
                "i": i, "label": e.label, "path": f"g{i + 1}/", "state": e.state, "message": e.message,
                "countdown": round(max(0.0, e.countdown_until - now), 1) if e.state == "countdown" else None,
                "muse": {"connected": e.muse.connected, "status": e.muse.status, "stale": e.muse.stale,
                         "simulated": e.simulated},
                "car": {"connected": p.connected, "status": p.status, "name": p.name, "battery_mv": p.battery_mv},
                "profile": e.profile.name if e.profile else None,
                "calibrated": bool(e.profile and e.profile.calibration),
                "focus": f.focus if f else None, "relax": f.relax if f else None, "hr": f.hr if f else None,
                "bad_channels": f.bad_channels if f else None,
                "segment": p.segment_index, "pieces": len(e.player.tracker.layout or e._sim_layout()),
                "speed": p.speed_reported, "lane": p.lane_index, "laps": p.laps, "lap_elapsed": round(p.lap_elapsed, 2),
                "last_lap": p.last_lap, "best_lap": p.best_lap,
                "turbo": st.turbo, "braking": st.braking, "cruise": st.cruise, "energy": round(st.energy, 1),
                "signal_lost": st.signal_lost, "moving": st.moving, "start_progress": st.start_progress,
                "difficulty": st.difficulty, "live": live, "score": e.last_score, "last_report": e.last_report_id,
                "events": list(e.events)[-5:],
            })
        c = self.cfgs[0].control
        return {"t": round(now, 2), "race": self.race, "players": players,
                "limits": {"max_speed": c.max_speed + c.turbo_boost, "lanes": len(c.lanes_mm)}}
