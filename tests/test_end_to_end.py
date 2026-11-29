"""Partita completa in simulazione: calibrazione, cronometro, report, export ML e API."""

import asyncio
import io
import json
import time
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from telekinetic.config import Config
from telekinetic.game.engine import Engine
from telekinetic.storage import build_ml_export
from telekinetic.web.server import create_app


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
