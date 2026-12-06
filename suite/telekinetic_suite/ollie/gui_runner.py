"""Partita di Telekinetic Ollie pilotata dall'interfaccia grafica invece che dal terminale.

Il ciclo di guida è lo stesso di ``app.loop``: qui cambiano solo da dove arrivano i tasti (la finestra)
e dove va lo stato in diretta (``GuiBridge.state``, letto dalla finestra 10 volte al secondo).
"""

from __future__ import annotations

import asyncio
import threading

from .app import build, loop, save_reports, shutdown
from .config import Config
from .voice import Voice
from .web import WebDashboard


class GuiBridge(WebDashboard):
    """Fa da "cruscotto web" per ``app.loop`` senza aprire nessun server: tiene lo stato e la coda dei tasti."""

    def __init__(self, cfg: Config) -> None:
        super().__init__(cfg)
        self._lock = threading.Lock()
        self.web: WebDashboard | None = None
        self.phase = "connessione"          # connessione → gioco → fine
        self.error: str | None = None

    def update(self, stations, race: dict) -> None:
        super().update(stations, race)
        for p, s in zip(self.state["players"], stations):
            p["sim"] = s.is_sim
            p["sim_mode"] = dict(s.sim_mode)
            p["mode"] = s.pilot.mode
        if self.web:
            self.web.update(stations, race)

    def push(self, ch: str) -> None:
        with self._lock:
            self.keys.append(ch)

    def read_keys(self) -> list[str]:
        with self._lock:
            k, self.keys = self.keys, []
        if self.web:
            k += self.web.read_keys()
        return k


async def run_gui(cfg: Config, bridge: GuiBridge, log, recalibrate: bool = False, web_port: int | None = None) -> None:
    stations = []
    web = None
    try:
        stations = await build(cfg, log=log, recalibrate=recalibrate)
        voice = Voice(cfg.drive.voice) if cfg.drive.voice else None
        if web_port:
            web = WebDashboard(cfg, port=web_port)
            await web.start()
            bridge.web = web
            log(f"Cruscotto web: http://localhost:{web_port} (anche dal telefono, con l'indirizzo del PC)")
        bridge.phase = "gioco"
        from .modes import OllieGame
        game = OllieGame(cfg.drive.game_mode, cfg) if cfg.drive.game_mode != "free" else None
        bridge.game = game
        await loop(stations, keys=None, ui=False, cfg=cfg, web=bridge, voice=voice, game=game)
    finally:
        bridge.phase = "fine"
        if web:
            await web.stop()
        if stations:
            await shutdown(stations)
            log("Ollie fermati e scollegati.")
            save_reports(stations, cfg, out=log)


def start_game_thread(cfg: Config, bridge: GuiBridge, log, recalibrate: bool = False, web_port: int | None = None,
                      on_end=None) -> threading.Thread:
    def work() -> None:
        try:
            asyncio.run(run_gui(cfg, bridge, log, recalibrate, web_port))
        except SystemExit as exc:          # build() usa SystemExit per "nessun Muse/Ollie trovato"
            bridge.error = str(exc)
            log(str(exc))
        except Exception as exc:  # noqa: BLE001
            import traceback
            bridge.error = f"{type(exc).__name__}: {exc}"
            log(traceback.format_exc())
        finally:
            bridge.phase = "fine"
            if on_end:
                on_end()

    t = threading.Thread(target=work, name="ollie-game", daemon=True)
    t.start()
    return t
