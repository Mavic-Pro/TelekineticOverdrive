"""Modalità di Telekinetic Ollie col simulatore e due Ollie finti: zen, resistenza e gara, con vincitore e report."""

import asyncio
import json

import pytest

from telekinetic_suite.ollie.app import FakeOllie, Station, loop, save_reports
from telekinetic_suite.ollie.config import Config, PlayerConfig
from telekinetic_suite.ollie.driver import Pilot
from telekinetic_suite.ollie.modes import OllieGame, winner
from telekinetic_suite.ollie.muse import SimulatedMuse
from telekinetic_suite.ollie.report import SessionLog
from telekinetic_suite.ollie.signal import FeatureExtractor


def make(cfg, n=2):
    async def build():
        out = []
        for i in range(n):
            p = PlayerConfig(name=f"P{i + 1}", muse="sim", ollie="fake")
            src = SimulatedMuse()
            src.start()
            o = FakeOllie()
            await o.connect()
            out.append(Station(i, p, src, FeatureExtractor(cfg), Pilot(player=p, cfg=cfg, ollie=o),
                               log=SessionLog(p.name, info={"mode": "focus"})))
        return out
    return build


def test_winner():
    assert winner("zen", [{"zen_percent": 40}, {"zen_percent": 70}]) == 1
    assert winner("race", [{"time": 9.1}, {"time": None}]) == 0
    assert winner("endurance", [{"distance_m": 3}, {"distance_m": 3}]) is None


@pytest.mark.timeout(120)
@pytest.mark.parametrize("mode", ["endurance"])
def test_modes_two_players(tmp_path, mode):
    cfg = Config()
    cfg.sessions_dir = str(tmp_path / "sessioni")
    cfg.levels_file = str(tmp_path / "livelli.json")
    cfg.drive.zen_s = 15
    cfg.drive.endurance_decay = 0.05
    cfg.drive.endurance_max_s = 25
    game = OllieGame(mode, cfg)

    def script(t, stations):
        a, b = stations
        # P1 concentrato e in movimento; P2 resta fermo (nel simulatore la differenza focus/calma è troppo
        # piccola per decidere il vincitore in modo ripetibile)
        a.sim_mode.update(focus=True, calm=False)
        b.sim_mode.update(focus=False, calm=True)
        if not b.pilot.paused:
            b.pilot.pause(True)

    async def scenario():
        stations = await make(cfg)()
        await loop(stations, seconds=60, ui=False, cfg=cfg, script=script, game=game)
        return stations

    stations = asyncio.run(scenario())
    assert game.done
    assert game.winner == 0, game.results
    saved = save_reports(stations, cfg, out=lambda *_: None)
    assert len(saved) == 2
    rep = json.loads((saved[0] / "report.json").read_text(encoding="utf-8"))
    assert rep["kind"] == mode and rep["result"]["position"] == 1
    if mode == "endurance":
        assert game.results[0]["distance_m"] > game.results[1]["distance_m"]
    else:
        assert game.results[0]["zen_percent"] > game.results[1]["zen_percent"]


def test_zen_scoring():
    from types import SimpleNamespace as NS
    cfg = Config()
    cfg.drive.zen_s = 10
    game = OllieGame("zen", cfg)
    mk = lambda i, sp: NS(index=i, calib=None, features=None, log=SessionLog(f"P{i + 1}"), finish=None,
                          player=NS(name=f"P{i + 1}"),
                          pilot=NS(speed=sp, paused=False, max_speed=None, mode="focus", speed_scale=1.0,
                                   pause=lambda on: None, say=lambda t: None))
    a, b = mk(0, 0.21), mk(1, 0.33)          # fascia: 0.21 ± 0.042 con velocità massima 0.35
    game.begin([a, b], 0.0)
    for k in range(100):
        game.tick(a, 0.1, k / 10)
        game.tick(b, 0.1, k / 10)
    assert game.finished([a, b], {}, 10.0)
    game.finish([a, b], 10.0)
    assert game.results[0]["zen_percent"] == 100.0 and game.results[1]["zen_percent"] == 0.0
    assert game.winner == 0 and a.log.info["game"]["position"] == 1 and b.log.info["game"]["position"] == 2


def test_endurance_fuel():
    from types import SimpleNamespace as NS
    cfg = Config()
    cfg.drive.endurance_decay = 0.1
    game = OllieGame("endurance", cfg)
    paused = {}
    mk = lambda i, focus: NS(index=i, calib=None, features=NS(focus=focus, relax=0.5), log=SessionLog(f"P{i + 1}"),
                             finish=None, player=NS(name=f"P{i + 1}"),
                             pilot=NS(speed=0.3, paused=False, max_speed=None, mode="focus", speed_scale=1.0,
                                      pause=lambda on, i=i: paused.__setitem__(i, on), say=lambda t: None))
    a, b = mk(0, 0.9), mk(1, 0.1)
    game.begin([a, b], 0.0)
    for k in range(50):
        game.tick(a, 0.1, k / 10)
        game.tick(b, 0.1, k / 10)
    # chi si distrae consuma di più e rallenta di più
    assert game.scores[0].fuel > game.scores[1].fuel
    assert a.pilot.speed_scale > b.pilot.speed_scale >= 0.3
    for k in range(50, 400):
        game.tick(b, 0.1, k / 10)
    assert game.scores[1].out and paused.get(1) is True and b.pilot.speed_scale == 0.3
