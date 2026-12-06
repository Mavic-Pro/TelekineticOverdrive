"""Gara a due in simulazione: due fasce, due macchinine, partenza insieme, vincitore e report di entrambi."""

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from telekinetic_suite.overdrive.config import Config
from telekinetic_suite.overdrive.game.duo import Duo, check_devices, winner
from telekinetic_suite.overdrive.web.server import create_duo_app


async def wait_for(cond, timeout):
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            raise TimeoutError
        await asyncio.sleep(0.25)


def sim_cfg(tmp_path):
    cfg = Config()
    cfg.data_dir = str(tmp_path)
    cfg.players = 2
    return cfg


def test_winner_rules():
    assert winner("time_trial", {"laps": 3, "total_time": 40}, {"laps": 2, "total_time": 20}) == 0
    assert winner("time_trial", {"laps": 3, "total_time": 40}, {"laps": 3, "total_time": 38}) == 1
    assert winner("zen", {"zen_percent": 50}, {"zen_percent": 71}) == 1
    assert winner("endurance", {"segments": 30}, {"segments": 12}) == 0
    assert winner("free", {"laps": 2, "best_lap": 9.0}, {"laps": 2, "best_lap": 9.0}) is None


def test_check_devices():
    cfg = Config()
    cfg.muse.source = "brainflow"
    cfg.player2 = {"muse": {"source": "brainflow"}}
    assert any("MAC" in p for p in check_devices(cfg, cfg.for_player2()))
    cfg.muse.mac_address = "AA"
    cfg.player2 = {"muse": {"mac_address": "BB"}, "car": {"source": "sim"}}
    assert check_devices(cfg, cfg.for_player2()) == []
    cfg.car.source = "ble"
    cfg.car.address = "11"
    cfg.player2["car"] = {"source": "ble", "address": "11"}
    assert any("stessa macchinina" in p for p in check_devices(cfg, cfg.for_player2()))
    cfg.player2["car"] = {"source": "sim"}
    assert any("tutte e due" in p for p in check_devices(cfg, cfg.for_player2()))


@pytest.mark.timeout(150)
def test_simulated_race_for_two(tmp_path):
    async def scenario():
        duo = Duo(sim_cfg(tmp_path))
        e1, e2 = duo.engines
        assert e1.track is e2.track                      # stessa pista simulata
        assert e1.player.state.lane_index != e2.player.state.lane_index
        await duo.start()
        await asyncio.sleep(1.5)
        with pytest.raises(ValueError):
            await duo.start_race("duel", 2, ["Anna", "Bruno"])
        with pytest.raises(ValueError):
            await duo.start_race("time_trial", 2, ["Anna", "anna"])
        await duo.start_race("time_trial", 2, ["Anna", "Bruno"])
        assert e1.countdown_until == e2.countdown_until
        e1.muse.set_state(focus=0.95, relax=0.1)        # Anna concentratissima
        e2.muse.set_state(focus=0.15, relax=0.8)        # Bruno distratto
        await wait_for(lambda: duo.race["done"], 120)
        snap = duo.snapshot()
        await duo.shutdown()
        return duo, snap

    duo, snap = asyncio.run(scenario())
    race = snap["race"]
    assert race["winner"] == 0 and race["names"] == ["Anna", "Bruno"]
    assert race["scores"][0]["laps"] == 2
    assert race["scores"][1]["reason"] == "avversario arrivato"
    games = [s for s in duo.engines[0].sessions() if s["kind"] == "game"]
    assert {g["profile"] for g in games} == {"Anna", "Bruno"}
    for g in games:
        assert (duo.engines[0].session_dir(g["id"]) / "report.json").exists()
    assert "Vince Anna" in snap["players"][1]["message"]


def test_duo_api(tmp_path):
    duo = Duo(sim_cfg(tmp_path))
    with TestClient(create_duo_app(duo)) as client:
        assert "Gara a due" in client.get("/").text
        assert client.get("/static/duo.js").status_code == 200
        r = client.get("/g1", follow_redirects=False)
        assert r.status_code in (302, 307) and r.headers["location"].endswith("/g1/")
        assert "TelekineticOverdrive" in client.get("/g2/").text
        assert client.get("/g2/api/status").json()["label"] == "Giocatore 2"
        keys = [m["key"] for m in client.get("/api/modes").json()]
        assert "duel" not in keys and "time_trial" in keys
        st = client.get("/api/duo/status").json()
        assert [p["label"] for p in st["players"]] == ["Giocatore 1", "Giocatore 2"]
        bad = client.post("/api/duo/start", json={"mode": "free", "names": ["Uno", "uno"]})
        assert bad.status_code == 400
        ok = client.post("/api/duo/start", json={"mode": "free", "laps": 1, "names": ["Uno", "Due"]})
        assert ok.status_code == 200, ok.text
        assert {p["state"] for p in client.get("/api/duo/status").json()["players"]} == {"countdown"}
        with client.websocket_connect("/g1/ws") as ws:
            assert json.loads(ws.receive_text())["label"] == "Giocatore 1"
        assert client.post("/api/estop").json()["ok"]
        assert {p["state"] for p in client.get("/api/duo/status").json()["players"]} == {"finished"}
