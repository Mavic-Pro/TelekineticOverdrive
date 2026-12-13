"""Partita completa in simulazione: calibrazione, cronometro, report, export ML e API."""

import asyncio
import io
import json
import time
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from telekinetic_suite.overdrive.config import Config
from telekinetic_suite.overdrive.game.engine import Engine
from telekinetic_suite.overdrive.storage import build_ml_export
from telekinetic_suite.overdrive.web.server import create_app


def quick_cfg(tmp_path):
    cfg = Config()
    cfg.data_dir = str(tmp_path)
    cfg.calibration.relax_s = cfg.calibration.focus_s = 12
    cfg.calibration.eyes_closed_s = 8
    cfg.calibration.gesture_s = 6
    cfg.calibration.sim_scale = 0.5
    return cfg


async def wait_for(cond, timeout):
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            raise TimeoutError
        await asyncio.sleep(0.25)


@pytest.mark.timeout(120)
def test_full_simulated_session(tmp_path):
    async def scenario():
        e = Engine(quick_cfg(tmp_path))
        await e.start()
        await asyncio.sleep(1.5)
        await e.start_calibration("Tester")
        await wait_for(lambda: e.state == "ready", 60)
        assert e.profile.calibration and e.extractor.calibration is not None
        e.muse.set_state(focus=0.8, relax=0.2)
        await e.start_game("time_trial", 2, "Tester")
        await wait_for(lambda: e.state == "finished", 60)
        snap = e.snapshot()
        await e.shutdown()
        return e, snap

    e, snap = asyncio.run(scenario())
    assert snap["player"]["laps"] == 2
    sessions = e.sessions()
    kinds = {s["kind"] for s in sessions}
    assert kinds == {"calibration", "game"}
    game = next(s for s in sessions if s["kind"] == "game")
    rep = json.loads((e.session_dir(game["id"]) / "report.json").read_text())
    assert rep["spectrogram"] and len(rep["spectrogram"]["db"]) == 4
    assert len(rep["laps"]) == 2 and rep["track"]["segments"]
    assert rep["insights"]
    assert e.profiles.get("Tester").ghosts  # il giro migliore è diventato un ghost
    z = zipfile.ZipFile(io.BytesIO(build_ml_export(e.session_dir(game["id"]))))
    assert {"features_labeled.csv", "epochs.npz", "raw.npz", "README.md"} <= set(z.namelist())
    ep = np.load(io.BytesIO(z.read("epochs.npz")))
    assert ep["X"].shape[1:] == (512, 4) and len(ep["X"]) == len(ep["y"]) > 0


def test_api_endpoints(tmp_path):
    e = Engine(quick_cfg(tmp_path))
    with TestClient(create_app(e)) as client:
        assert {m["key"] for m in client.get("/api/modes").json()} >= {"free", "time_trial", "zen", "duel", "endurance"}
        assert len(client.get("/api/calibration/phases").json()) == 6
        assert client.post("/api/sim", json={"focus": 0.9}).json()["focus"] == pytest.approx(0.9)
        time.sleep(1.0)
        st = client.get("/api/status").json()
        assert st["muse"]["connected"] and st["player"]["connected"]
        assert client.post("/api/game/start", json={"mode": "nope"}).status_code == 400
        assert client.get("/api/sessions/../../etc/report").status_code == 404
        assert client.get("/").status_code == 200


@pytest.mark.timeout(180)
def test_history_per_person(tmp_path):
    async def scenario():
        e = Engine(quick_cfg(tmp_path))
        await e.start()
        await asyncio.sleep(1.5)
        e.muse.set_state(focus=0.8, relax=0.2)
        for _ in range(2):
            await e.start_game("time_trial", 1, "Anna")
            await wait_for(lambda: e.state == "finished", 60)
        await e.start_game("free", 1, "Bruno")
        await asyncio.sleep(4)
        await e.stop_game()
        await e.shutdown()
        return e

    e = asyncio.run(scenario())
    h = e.history("Anna")
    assert h["stats"]["games"] == 2 and len(h["sessions"]) == 2
    assert h["stats"]["best_lap"] and h["stats"]["focus_mean"] is not None
    assert e.history("Bruno")["stats"]["games"] == 1
    last = h["sessions"][-1]["id"]
    rep = json.loads((e.session_dir(last) / "report.json").read_text())
    assert rep["compare"]["games_before"] == 1 and "focus_mean" in rep["compare"]["delta"]
    assert rep["summary"]["focus_streak_s"] is not None
    with TestClient(create_app(e, manage_lifecycle=False)) as client:
        assert client.get("/api/history/Anna").json()["stats"]["games"] == 2
        assert client.delete(f"/api/sessions/{last}").json()["deleted"]
        assert client.get("/api/history/Anna").json()["stats"]["games"] == 1


@pytest.mark.timeout(240)
def test_quick_calibration_levels_leaderboard_backup(tmp_path):
    from telekinetic_suite.overdrive.storage.backup import make_backup, restore_backup

    async def scenario():
        cfg = quick_cfg(tmp_path)
        cfg.game.progressive = True
        e = Engine(cfg)
        await e.start()
        await asyncio.sleep(1.5)
        await e.start_calibration("Anna")
        await wait_for(lambda: e.state == "ready", 60)
        full = dict(e.profile.calibration)
        r = await e.start_calibration("Anna", quick=True)
        assert r["quick"] and [p["key"] for p in r["phases"]] == ["relax", "focus"]
        await wait_for(lambda: e.state == "ready", 30)
        assert e.profile.calibration["quick_at"] and e.profile.calibration["blink_amp"] == full["blink_amp"]
        e.muse.set_state(focus=0.8, relax=0.2)
        await e.start_game("time_trial", 1, "Anna")
        assert e.controller.cfg.control.max_speed <= 490 + 1
        await wait_for(lambda: e.state == "finished", 60)
        await e.shutdown()
        return e

    e = asyncio.run(scenario())
    h = e.history("Anna")
    rep = json.loads((e.session_dir(h["sessions"][-1]["id"]) / "report.json").read_text())
    assert rep["level"]["before"] == 1 and h["level"] >= 1
    board = e.leaderboard()
    assert any(c["label"] == "Giro migliore" and c["rows"][0]["name"] == "Anna" for c in board)
    z = tmp_path / "b.zip"
    make_backup(e.cfg.data_path, z)
    other = tmp_path / "altro"
    res = restore_backup(other, z)
    assert res["sessions"] >= 2 and res["profiles"] == 1
    assert restore_backup(other, z)["sessions"] == 0          # niente doppioni


@pytest.mark.timeout(120)
def test_hard_difficulty_needs_focus_to_start(tmp_path):
    """Difficile, Muse simulato appena indossato (focus nella media): la macchinina resta ferma finché non ti concentri."""
    async def scenario():
        e = Engine(quick_cfg(tmp_path))
        await e.start()
        await asyncio.sleep(1.5)
        e.muse.set_state(focus=0.5, relax=0.5)
        await e.start_game("free", None, "Tester", difficulty="difficile")
        await wait_for(lambda: e.state == "running", 10)
        await asyncio.sleep(4)
        idle = e.snapshot()
        e.muse.set_state(focus=0.95, relax=0.1)
        await wait_for(lambda: e.controller.status.moving, 30)
        await asyncio.sleep(2)
        going = e.snapshot()
        await e.stop_game()
        await e.shutdown()
        return idle, going

    idle, going = asyncio.run(scenario())
    assert idle["control"]["difficulty"] == "difficile"
    assert idle["control"]["moving"] is False and idle["control"]["speed"] == 0
    assert going["control"]["moving"] is True and going["control"]["speed"] > 0
