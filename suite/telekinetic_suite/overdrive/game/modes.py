"""Modalità di gioco."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ModeInfo:
    key: str
    title: str
    description: str
    needs_ai: bool = False


class GameMode:
    info = ModeInfo("free", "Libera", "Guida quanto vuoi: fermi tu la partita.")

    def __init__(self, cfg, laps: int):
        self.cfg = cfg
        self.laps = laps
        self.started_at = 0.0
        self.finished = False
        self.result: dict = {}

    def on_start(self, now: float) -> None:
        self.started_at = now

    def on_tick(self, now: float, dt: float, game) -> None:
        pass

    def speed_scale(self, now: float, game) -> float:
        return 1.0

    def check_finished(self, now: float, game) -> bool:
        return now - self.started_at >= self.cfg.game.max_duration_s

    def score(self, now: float, game) -> dict:
        p = game.player.state
        return {"laps": p.laps, "best_lap": p.best_lap, "elapsed": round(now - self.started_at, 1)}

    def live(self, now: float, game) -> dict:
        return self.score(now, game)


class TimeTrial(GameMode):
    info = ModeInfo("time_trial", "Gara", "Fai N giri nel minor tempo possibile.")

    def check_finished(self, now, game) -> bool:
        return game.player.state.laps >= self.laps or super().check_finished(now, game)

    def score(self, now, game) -> dict:
        laps = game.player.tracker.laps[: self.laps]
        total = sum(l.time_s for l in laps)
        return {"laps": len(laps), "target_laps": self.laps, "total_time": round(total, 3),
                "best_lap": round(min((l.time_s for l in laps), default=0), 3) or None,
                "avg_lap": round(total / len(laps), 3) if laps else None,
                "elapsed": round(now - self.started_at, 1)}


class Zen(GameMode):
    info = ModeInfo("zen", "Zen", "Tieni la velocità dentro la fascia verde: vince la costanza.")

    def __init__(self, cfg, laps):
        super().__init__(cfg, laps)
        self.in_band = 0.0
        self.moving = 0.0

    def on_tick(self, now, dt, game) -> None:
        g = self.cfg.game
        s = game.player.state.speed_reported
        if s > 50:
            self.moving += dt
            if abs(s - g.zen_target_speed) <= g.zen_tolerance:
                self.in_band += dt

    def check_finished(self, now, game) -> bool:
        return game.player.state.laps >= self.laps or super().check_finished(now, game)

    def score(self, now, game) -> dict:
        g = self.cfg.game
        pct = 100 * self.in_band / self.moving if self.moving else 0.0
        return {"laps": game.player.state.laps, "target_laps": self.laps,
                "zen_percent": round(pct, 1), "in_band_s": round(self.in_band, 1),
                "target_speed": g.zen_target_speed, "tolerance": g.zen_tolerance,
                "elapsed": round(now - self.started_at, 1)}


class Duel(GameMode):
    info = ModeInfo("duel", "Duello contro l'IA", "Sfida una macchinina guidata dall'IA: chi finisce prima i giri vince.",
                    needs_ai=True)

    def check_finished(self, now, game) -> bool:
        ai = game.ai.state.laps if game.ai else 0
        return game.player.state.laps >= self.laps or ai >= self.laps or super().check_finished(now, game)

    def score(self, now, game) -> dict:
        p, a = game.player.state, (game.ai.state if game.ai else None)
        # la partita si chiude appena uno dei due arriva: chi c'è arrivato ha vinto
        winner = "tu" if p.laps >= self.laps else ("IA" if a and a.laps >= self.laps else None)
        return {"laps": p.laps, "ai_laps": a.laps if a else 0, "target_laps": self.laps,
                "best_lap": p.best_lap, "ai_best_lap": a.best_lap if a else None,
                "winner": winner, "elapsed": round(now - self.started_at, 1)}


@dataclass
class _Fuel:
    value: float = 1.0
    history: list = field(default_factory=list)


class Endurance(GameMode):
    info = ModeInfo("endurance", "Resistenza del focus",
                    "Il serbatoio si svuota col tempo e si svuota più in fretta se ti distrai. "
                    "Quanto lontano arrivi?")

    def __init__(self, cfg, laps):
        super().__init__(cfg, laps)
        self.fuel = _Fuel()
        self.empty_since: float | None = None

    def on_tick(self, now, dt, game) -> None:
        f = game.last_features
        focus = f.focus if f else 0.0
        decay = self.cfg.game.endurance_decay
        # anche al massimo del focus il serbatoio cala un po': prima o poi finisce
        self.fuel.value = max(0.0, self.fuel.value - dt * decay * (0.25 + 1.5 * (1 - focus)))
        if self.fuel.value <= 0 and self.empty_since is None:
            self.empty_since = now

    def speed_scale(self, now, game) -> float:
        return 0.3 + 0.7 * self.fuel.value

    def check_finished(self, now, game) -> bool:
        return (self.empty_since is not None and now - self.empty_since > 2.0) or super().check_finished(now, game)

    def score(self, now, game) -> dict:
        p = game.player
        segs = sum(len(l.splits) for l in p.tracker.laps) + p.tracker.segment_index
        return {"laps": p.state.laps, "segments": segs, "fuel": round(self.fuel.value, 3),
                "elapsed": round(now - self.started_at, 1)}


MODES = {m.info.key: m for m in (GameMode, TimeTrial, Zen, Duel, Endurance)}


def mode_list() -> list[dict]:
    return [{"key": m.info.key, "title": m.info.title, "description": m.info.description,
             "needs_ai": m.info.needs_ai} for m in MODES.values()]


def create_mode(key: str, cfg, laps: int) -> GameMode:
    if key not in MODES:
        raise ValueError(f"Modalità sconosciuta: {key}")
    return MODES[key](cfg, laps)
