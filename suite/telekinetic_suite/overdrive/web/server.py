"""Server web: API REST + WebSocket per la dashboard."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..car.ble_car import scan as ble_scan
from ..game.engine import Engine, _json_default
from ..storage import build_ml_export

STATIC = Path(__file__).parent / "static"


class CalibrationReq(BaseModel):
    profile: str
    quick: bool = False


class GameReq(BaseModel):
    mode: str = "free"
    laps: int | None = None
    profile: str | None = None
    drive_with: str | None = None
    difficulty: str | None = None


class SimReq(BaseModel):
    focus: float | None = None
    relax: float | None = None
    eyes_closed: bool | None = None
    jaw_clench: bool | None = None
    head_roll_deg: float | None = None
    heart_rate: float | None = None
    stress: float | None = None
    contact: float | None = None
    autopilot: bool | None = None
    blink: str | None = None          # "single" | "double"
    auto_calibration: bool | None = None


def create_app(engine: Engine, manage_lifecycle: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if manage_lifecycle:
            await engine.start()
        yield
        if manage_lifecycle:
            await engine.shutdown()

    app = FastAPI(title="TelekineticOverdrive", lifespan=lifespan)
    app.state.engine = engine

    def err(exc: Exception, code: int = 400):
        raise HTTPException(status_code=code, detail=str(exc))

    # ------------------------------------------------------------- pagine
    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # ------------------------------------------------------------- stato
    @app.get("/api/status")
    async def status():
        return JSONResponse(json.loads(json.dumps(engine.snapshot(), default=_json_default)))

    @app.get("/api/modes")
    async def modes():
        return engine.modes()

    @app.get("/api/config")
    async def config():
        return engine.cfg.to_dict()

    @app.post("/api/connect")
    async def connect():
        return await engine.connect_devices()

    @app.get("/api/scan")
    async def scan():
        try:
            return await ble_scan()
        except Exception as exc:
            err(exc)

    # ------------------------------------------------------------- profili
    @app.get("/api/profiles")
    async def profiles():
        return engine.profiles.list()

    @app.delete("/api/profiles/{slug}")
    async def delete_profile(slug: str):
        return {"deleted": engine.profiles.delete(slug)}

    # ------------------------------------------------------------- calibrazione
    @app.get("/api/calibration/phases")
    async def cal_phases():
        from ..signal import CalibrationSession
        return CalibrationSession(engine.cfg, engine.simulated)._phase_list()

    @app.post("/api/calibration/start")
    async def cal_start(req: CalibrationReq):
        try:
            return await engine.start_calibration(req.profile, req.quick)
        except Exception as exc:
            err(exc)

    @app.post("/api/calibration/cancel")
    async def cal_cancel():
        engine.cancel_calibration()
        return {"ok": True}

    # ------------------------------------------------------------- partita
    @app.post("/api/game/start")
    async def game_start(req: GameReq):
        try:
            return await engine.start_game(req.mode, req.laps, req.profile, req.drive_with, req.difficulty)
        except Exception as exc:
            err(exc)

    @app.post("/api/game/stop")
    async def game_stop():
        await engine.stop_game()
        return {"ok": True, "report": engine.last_report_id}

    @app.post("/api/estop")
    async def estop():
        await engine.emergency_stop()
        return {"ok": True}

    # ------------------------------------------------------------- sessioni e report
    @app.get("/api/sessions")
    async def sessions():
        return engine.sessions()

    @app.get("/api/leaderboard")
    async def leaderboard():
        return engine.leaderboard()

    @app.get("/api/backup")
    async def backup():
        from ..storage.backup import make_backup
        data = make_backup(engine.cfg.data_path)
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="telekinetic-backup.zip"'})

    @app.get("/api/history/{name}")
    async def history(name: str):
        return engine.history(name)

    @app.delete("/api/sessions/{sid}")
    async def delete_session(sid: str):
        try:
            return {"deleted": engine.delete_session(sid)}
        except FileNotFoundError as exc:
            err(exc, 404)

    @app.get("/api/sessions/{sid}/report")
    async def report(sid: str):
        try:
            d = engine.session_dir(sid)
        except FileNotFoundError as exc:
            err(exc, 404)
        p = d / "report.json"
        if not p.exists():
            engine._save_report(d)
        if not p.exists():
            err(FileNotFoundError("report non disponibile"), 404)
        return Response(p.read_text(encoding="utf-8"), media_type="application/json")

    @app.get("/api/sessions/{sid}/export")
    async def export(sid: str):
        try:
            d = engine.session_dir(sid)
        except FileNotFoundError as exc:
            err(exc, 404)
        data = build_ml_export(d)
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{sid}_ml.zip"'})

    # ------------------------------------------------------------- simulatore
    @app.post("/api/sim")
    async def sim(req: SimReq):
        if not engine.simulated:
            err(RuntimeError("Il Muse non è simulato"))
        d = req.model_dump(exclude_none=True)
        blink = d.pop("blink", None)
        auto = d.pop("auto_calibration", None)
        if auto is not None:
            engine.sim_auto_calibration = auto
        if blink:
            engine.muse.blink(double=(blink == "double"))
        return engine.muse.set_state(**d)

    # ------------------------------------------------------------- live
    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        engine.add_socket(socket)
        try:
            while True:
                await socket.receive_text()   # i comandi passano dalle API; qui solo keepalive
        except WebSocketDisconnect:
            pass
        finally:
            engine.remove_socket(socket)

    return app


# ============================================================================ gara a due
class DuoReq(BaseModel):
    mode: str = "time_trial"
    laps: int | None = None
    names: list[str]
    drive_with: str | None = None
    difficulty: str | None = None


def _redirect(target: str):
    from fastapi.responses import RedirectResponse

    async def go():
        return RedirectResponse(target)
    return go


def create_duo_app(duo) -> FastAPI:
    """Pagina comune della gara a due su ``/``; la dashboard completa di ogni giocatore su ``/g1/`` e ``/g2/``."""
    from fastapi.responses import RedirectResponse

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await duo.start()
        yield
        await duo.shutdown()

    app = FastAPI(title="TelekineticOverdrive · gara a due", lifespan=lifespan)
    app.state.duo = duo

    def err(exc: Exception, code: int = 400):
        raise HTTPException(status_code=code, detail=str(exc))

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "duo.html")

    @app.get("/api/duo/status")
    async def status():
        return JSONResponse(json.loads(json.dumps(duo.snapshot(), default=_json_default)))

    @app.get("/api/modes")
    async def modes():
        return duo.modes()

    @app.get("/api/profiles")
    async def profiles():
        return duo.engines[0].profiles.list()

    @app.post("/api/duo/start")
    async def start(req: DuoReq):
        try:
            return await duo.start_race(req.mode, req.laps, req.names, req.drive_with, req.difficulty)
        except Exception as exc:
            err(exc)

    @app.post("/api/duo/stop")
    async def stop():
        await duo.stop()
        return {"ok": True}

    @app.post("/api/estop")
    async def estop():
        await duo.emergency_stop()
        return {"ok": True}

    for i, engine in enumerate(duo.engines):
        prefix = f"/g{i + 1}"
        app.add_api_route(prefix, _redirect(prefix + "/"), include_in_schema=False)
        app.mount(prefix, create_app(engine, manage_lifecycle=False))
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
