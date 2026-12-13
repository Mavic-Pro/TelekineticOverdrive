"""Il motore: collega Muse, elaborazione, controller, macchinine, registrazione e dashboard."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path

import numpy as np

from ..car import Car, SimTrack, TrackTracker, create_car
from ..car import protocol as P
from ..muse import EEG_CHANNELS, SimulatedMuse, create_source
from ..report import build_report
from ..report.report import compare_insights
from ..storage.history import compare, make_summary, person_history, person_sessions, write_summary
from ..signal import CalibrationSession, FeatureExtractor, Features
from ..signal.calibration import CalibrationProfile
from ..signal.dsp import BAND_NAMES
from ..storage import Ghost, ProfileStore, SessionRecorder, layout_key, load_session
from .ai_driver import AIDriver
from .controller import MindController, get_difficulty
from .modes import create_mode, mode_list

log = logging.getLogger(__name__)

EVENT_LABELS = {
    "blink": "blink", "double_blink": "doppio blink", "turbo": "TURBO!", "turbo_denied": "turbo non pronto",
    "brake": "frenata", "uturn": "inversione a U", "cruise_on": "cruise attivo", "cruise_off": "cruise off",
    "cruise_timeout": "cruise scaduto", "stress": "stress: slittamento!", "lane_left": "corsia ←",
    "lane_right": "corsia →", "signal_lost": "segnale perso", "signal_ok": "segnale ok", "lap": "giro",
    "jaw_start": "mascella", "jaw_end": "mascella rilasciata", "phase": "fase", "start": "via",
    "finish": "fine", "ghost": "record", "battery_low": "batteria scarica",
}
LEVEL_MAX = 10


def level_max_speed(base: int, level: int) -> int:
    """Velocità massima (mm/s) per livello: 490 al livello 1, poi +70 a livello, fino al massimo impostato."""
    return min(base, 420 + level * 70)


class Engine:
    def __init__(self, cfg, muse=None, player: Car | None = None, track: SimTrack | None = None, label: str = ""):
        self.cfg = cfg
        self.label = label                # "Giocatore 1" / "Giocatore 2" nella gara a due, altrimenti vuoto
        self.last_score: dict | None = None
        self.muse = muse or create_source(cfg)
        self.simulated = isinstance(self.muse, SimulatedMuse)
        self.profiles = ProfileStore(cfg.data_path)
        self.profile = None
        self.extractor = FeatureExtractor(cfg)
        self.controller = MindController(cfg, self.extractor)
        self.track = track or SimTrack()
        self.player: Car = player or create_car(cfg.car.source, cfg, "player", track=self.track)
        self.ai: Car | None = None
        self.ai_driver: AIDriver | None = None
        self.state = "idle"
        self.message = "Pronto. Calibra un giocatore o avvia una partita."
        self.mode = None
        self.calibration: CalibrationSession | None = None
        self.recorder: SessionRecorder | None = None
        self.last_features: Features | None = None
        self.events: deque = deque(maxlen=40)
        self.last_report_id: str | None = None
        self.countdown_until = 0.0
        self.sim_auto_calibration = True
        self.ghost: Ghost | None = None
        self.ghost_delta: float | None = None
        self._ghost_before: dict | None = None
        self._last_speed_sent = -1
        self._last_speed_t = 0.0
        self._tasks: list[asyncio.Task] = []
        self._sockets: set = set()
        self._script_t = 0.0
        self._running = False
        self.player.on_lap(self._on_lap)
        self.player.on_piece(self._on_piece)

    # ================================================================ avvio
    async def start(self) -> None:
        self._running = True
        await self.connect_devices()
        loop = asyncio.get_running_loop()
        self._tasks = [loop.create_task(c) for c in (
            self._muse_loop(), self._physics_loop(), self._feature_loop(), self._broadcast_loop())]

    async def connect_devices(self) -> dict:
        res = {}
        if not self.muse.connected:
            try:
                await asyncio.to_thread(self.muse.start)
                res["muse"] = "ok"
            except Exception as exc:
                self.muse.status = f"Muse non connesso: {exc}"
                res["muse"] = str(exc)
        if not self.player.state.connected:
            try:
                await self.player.connect()
                await self.player.set_color(0, 10, 4)
                res["car"] = "ok"
            except Exception as exc:
                self.player.state.status = f"macchinina non connessa: {exc}"
                res["car"] = str(exc)
        return res

    async def shutdown(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        if self.state in ("running", "countdown"):
            await self.finish("chiusura")
        for car in self.cars:
            try:
                await car.stop()
                await car.disconnect()
            except Exception:
                pass
        try:
            self.muse.stop()
        except Exception:
            pass

    @property
    def cars(self) -> list[Car]:
        return [c for c in (self.player, self.ai) if c is not None]

    # ================================================================ cicli
    async def _muse_loop(self) -> None:
        while self._running:
            try:
                self.muse.poll()
            except Exception as exc:  # pragma: no cover
                log.exception("poll Muse: %s", exc)
            await asyncio.sleep(0.05)

    async def _physics_loop(self) -> None:
        last = time.monotonic()
        while self._running:
            await asyncio.sleep(0.02)
            now = time.monotonic()
            dt, last = now - last, now
            for car in self.cars:
                car.tick(dt)
                car.update_elapsed()

    async def _feature_loop(self) -> None:
        step = self.cfg.features.step_s
        nxt = time.monotonic()
        while self._running:
            nxt += step
            await asyncio.sleep(max(0.0, nxt - time.monotonic()))
            now = time.monotonic()
            try:
                await self._tick(now)
            except Exception as exc:  # pragma: no cover - non deve mai fermare il gioco
                log.exception("tick: %s", exc)
                self.message = f"errore interno: {exc}"

    async def _tick(self, now: float) -> None:
        if self.state == "calibrating" and self.simulated and self.sim_auto_calibration:
            self._sim_calibration_script(now)
        f = self.extractor.step(self.muse.buffers, now) if self.muse.connected else None
        self.last_features = f
        if f:
            for e in f.events:
                if e in ("double_blink", "jaw_start"):
                    self._push_event(now, e)
        if self.state == "calibrating":
            await self._tick_calibration(f, now)
        elif self.state == "countdown":
            if now >= self.countdown_until:
                self.state = "running"
                self.mode.on_start(now)
                calm = self.cfg.control.drive_with == "calm"
                if self.controller.diff.start_drive > 0:
                    self.message = (f"Via! ({self.controller.diff.label}) "
                                    + ("Rilassati" if calm else "Concentrati")
                                    + " per accendere la macchinina, poi tieni duro.")
                else:
                    self.message = "Via! Rilassati per accelerare." if calm else "Via! Concentrati per accelerare."
                self._push_event(now, "start")
            if f and self.recorder:
                self.recorder.add_row(self._row(f, "countdown", now))
        elif self.state == "running":
            await self._tick_game(f, now)

    # ================================================================ calibrazione
    async def start_calibration(self, profile_name: str, quick: bool = False) -> dict:
        if self.state in ("running", "countdown"):
            raise RuntimeError("Prima ferma la partita in corso")
        if not self.muse.connected:
            raise RuntimeError("Il Muse non è connesso")
        self.profile = self.profiles.get_or_create(profile_name)
        quick = quick and bool(self.profile.calibration)    # la rapida serve solo se c'è già una completa
        self.calibration = CalibrationSession(self.cfg, self.simulated, quick=quick)
        self.recorder = SessionRecorder(self.cfg.data_path, "calibration", "", self.profile.slug)
        self.muse.add_listener(self.recorder.on_chunk)
        self.extractor = FeatureExtractor(self.cfg)   # niente vecchia calibrazione durante la misura
        self.controller.extractor = self.extractor
        for car in self.cars:
            await car.stop()
        self.state = "calibrating"
        self._script_t = 0.0
        self.message = (f"Calibrazione rapida di {self.profile.name}: rilassati, poi conta all'indietro." if quick
                        else f"Calibrazione di {self.profile.name}: segui le istruzioni.")
        return {"phases": self.calibration.progress(time.monotonic())["phases"],
                "total_s": round(sum(p[3] for p in self.calibration.phases), 1), "quick": quick}

    async def _tick_calibration(self, f: Features | None, now: float) -> None:
        cal = self.calibration
        if cal is None or f is None:
            return
        phase = cal.current[0] if cal.current else "done"
        self.recorder.add_row(self._row(f, phase, now))
        changed = cal.feed(f, now)
        if changed and changed != "done":
            self._push_event(now, "phase", detail=changed)
        if cal.done:
            prof = cal.compute()
            if cal.quick and self.profile.calibration:
                # rapida: aggiorna concentrazione, relax e battito; blink, mascella e testa restano
                new = prof.to_dict()
                merged = {**self.profile.calibration,
                          **{k: new[k] for k in ("focus_log", "alpha_log", "hr", "rmssd", "emg_baseline") if new.get(k)},
                          "quick_at": new["created"], "notes": new["notes"]}
                prof = CalibrationProfile.from_dict(merged)
            self.profile.calibration = prof.to_dict()
            self.profiles.save(self.profile)
            self.extractor = FeatureExtractor(self.cfg, prof)
            self.controller.extractor = self.extractor
            self.muse.remove_listener(self.recorder.on_chunk)
            sdir = self.recorder.save({"calibration": prof.to_dict()})
            self._save_report(sdir)
            self.profile.sessions.append(self.recorder.id)
            self.profiles.save(self.profile)
            self.recorder = None
            self.state = "ready"
            notes = (" Note: " + " ".join(prof.notes)) if prof.notes else ""
            self.message = f"Calibrazione completata (contatto buono {prof.quality * 100:.0f}%).{notes}"
            if self.simulated:
                self.muse.set_state(focus=0.5, relax=0.4, eyes_closed=False, jaw_clench=False,
                                    head_roll_deg=0.0, stress=0.0)

    def cancel_calibration(self) -> None:
        if self.state == "calibrating":
            if self.recorder:
                self.muse.remove_listener(self.recorder.on_chunk)
            self.recorder = None
            self.calibration = None
            self.state = "idle"
            self.message = "Calibrazione annullata."

    def _sim_calibration_script(self, now: float) -> None:
        """Nel simulatore, durante la calibrazione il "giocatore virtuale" esegue le istruzioni."""
        cal = self.calibration
        if not cal or not cal.current or cal.phase_started is None:
            return
        key = cal.current[0]
        tp = now - cal.phase_started
        m: SimulatedMuse = self.muse
        if key == "relax":
            m.set_state(focus=0.12, relax=0.88, eyes_closed=False, stress=0.0, jaw_clench=False, head_roll_deg=0)
        elif key == "eyes_closed":
            m.set_state(focus=0.15, relax=0.9, eyes_closed=True)
        elif key == "focus":
            m.set_state(focus=0.92, relax=0.1, eyes_closed=False, stress=0.15)
        elif key == "blink":
            m.set_state(focus=0.5, relax=0.4, stress=0.0)
            if now - self._script_t > 1.6:
                self._script_t = now
                m.blink(double=True)
        elif key == "jaw":
            m.set_state(jaw_clench=(tp % 2.0) < 1.0)
        elif key == "tilt":
            ph = tp % 4.0
            m.set_state(jaw_clench=False,
                        head_roll_deg=-28.0 if ph < 1.2 else 0.0 if ph < 2.0 else 28.0 if ph < 3.2 else 0.0)

    # ================================================================ partita
    async def start_game(self, mode: str, laps: int | None = None, profile_name: str | None = None,
                         drive_with: str | None = None, difficulty: str | None = None) -> dict:
        if self.state in ("running", "countdown", "calibrating"):
            raise RuntimeError("C'è già qualcosa in corso")
        if not self.muse.connected:
            raise RuntimeError("Il Muse non è connesso")
        if not self.player.state.connected:
            raise RuntimeError("La macchinina non è connessa")
        laps = int(laps or self.cfg.game.laps)
        self.mode = create_mode(mode, self.cfg, laps)
        self.last_score = None
        if profile_name:
            self.profile = self.profiles.get_or_create(profile_name)
        cal = self.profile.calibration_profile if self.profile else None
        self.extractor = FeatureExtractor(self.cfg, cal)
        if drive_with in ("focus", "calm"):
            self.cfg.control.drive_with = drive_with
        if difficulty:
            self.cfg.control.difficulty = get_difficulty(difficulty).key
        gcfg = self.cfg
        self._level_before = None
        if self.cfg.game.progressive and self.profile:
            gcfg = copy.deepcopy(self.cfg)
            gcfg.control.max_speed = max(level_max_speed(self.cfg.control.max_speed, self.profile.level), gcfg.control.min_speed + 50)
            self._level_before = self.profile.level
        self.controller = MindController(gcfg, self.extractor)
        self._battery_warned = False
        warn = "" if cal else " (giocatore non calibrato: uso una scala automatica)"
        # pista e giri ripartono da zero
        for car in self.cars:
            car.tracker = TrackTracker()
            car.state.laps, car.state.last_lap, car.state.best_lap = 0, None, None
        # avversaria per il duello
        if self.mode.info.needs_ai:
            await self._ensure_ai()
        elif self.ai:
            await self.ai.stop()
        # ghost del profilo
        self.ghost = None
        self._ghost_before = None
        if self.profile and self.profile.ghosts:
            # usa il ghost della pista (se il layout non è ancora noto, il più recente)
            self.ghost = Ghost(**list(self.profile.ghosts.values())[-1])
            self._ghost_before = asdict(self.ghost)
        self.ghost_delta = None
        self.recorder = SessionRecorder(self.cfg.data_path, "game", mode,
                                        self.profile.slug if self.profile else "")
        self.muse.add_listener(self.recorder.on_chunk)
        self._last_speed_sent = -1
        await self.player.change_lane(self.cfg.control.start_lane, self.cfg.control.lane_change_speed,
                                      self.cfg.control.lane_change_accel)
        self.state = "countdown"
        self.countdown_until = time.monotonic() + 3.0
        self.message = f"{self.mode.info.title}: si parte tra 3 secondi{warn}."
        return {"mode": mode, "laps": laps, "calibrated": bool(cal)}

    async def _ensure_ai(self) -> None:
        spec = self.cfg.car.ai_car or "sim"
        if self.ai is None:
            # con una macchinina vera e nessuna avversaria configurata, l'IA corre su una pista virtuale
            track = self.track if self.cfg.car.source == "sim" else SimTrack()
            self.ai = create_car(spec, self.cfg, "ai", track=track,
                                 start_mm=track.length * 0.5 if spec == "sim" else 0.0,
                                 start_lane=len(self.cfg.control.lanes_mm) - 1)
            self.ai.on_lap(self._on_lap)
        if not self.ai.state.connected:
            await self.ai.connect()
            await self.ai.set_color(14, 0, 10, P.EFFECT_THROB, 10)
        self.ai_driver = AIDriver(self.ai, self.cfg, self.cfg.game.ai_difficulty)

    async def _tick_game(self, f: Features | None, now: float) -> None:
        dt = self.cfg.features.step_s
        self.mode.on_tick(now, dt, self)
        self.controller.mode_scale = self.mode.speed_scale(now, self)
        out = self.controller.update(f, now, self.muse.stale)
        await self._apply(out, now)
        if self.ai and self.ai_driver and self.mode.info.needs_ai:
            await self.ai_driver.update(now, self.player.state.lane_index)
        for e in out.events:
            self._push_event(now, e)
        mv = self.player.state.battery_mv
        if mv and mv < self.cfg.game.low_battery_mv and not getattr(self, "_battery_warned", False):
            self._battery_warned = True
            self._push_event(now, "battery_low", detail=f"{mv / 1000:.2f} V")
            self.message = f"Batteria della macchinina scarica ({mv / 1000:.2f} V): mettila in carica dopo la partita."
        if f:
            self.recorder.add_row(self._row(f, "game", now, out))
        if self.mode.check_finished(now, self):
            await self.finish("completata")

    async def _apply(self, out, now: float) -> None:
        c = self.cfg.control
        car = self.player
        if out.uturn:
            await car.uturn()
        if out.lane_delta:
            new = max(0, min(len(c.lanes_mm) - 1, car.state.lane_index + out.lane_delta))
            if new != car.state.lane_index:
                await car.change_lane(new, c.lane_change_speed, c.lane_change_accel)
        sp = out.speed
        if (abs(sp - self._last_speed_sent) >= c.speed_send_threshold or (sp == 0 and self._last_speed_sent != 0)
                or now - self._last_speed_t > c.speed_resend_s):
            accel = 3000 if sp == 0 else c.accel
            await car.set_speed(sp, accel)
            self._last_speed_sent, self._last_speed_t = sp, now
        if out.color:
            await car.set_color(*out.color)

    async def stop_game(self) -> None:
        if self.state in ("running", "countdown"):
            await self.finish("fermata")

    async def emergency_stop(self) -> None:
        for car in self.cars:
            try:
                await car.stop()
            except Exception:
                pass
        if self.state in ("running", "countdown"):
            await self.finish("stop di emergenza")
        elif self.state == "calibrating":
            self.cancel_calibration()
        self.message = "STOP DI EMERGENZA: macchinine ferme."

    async def finish(self, reason: str) -> str | None:
        now = time.monotonic()
        for car in self.cars:
            try:
                await car.stop()
                await car.set_color(0, 10, 4)
            except Exception:
                pass
        mode, rec = self.mode, self.recorder
        self.state = "finished"
        if rec is None or mode is None:
            return None
        self.muse.remove_listener(rec.on_chunk)
        score = mode.score(now, self)
        self.last_score = {**score, "reason": reason}
        layout = self.player.tracker.layout
        meta = {
            "reason": reason, "score": score, "mode_title": mode.info.title, "target_laps": mode.laps,
            "layout": layout, "laps": [asdict(l) for l in self.player.tracker.laps],
            "ai_laps": [asdict(l) for l in self.ai.tracker.laps] if (self.ai and mode.info.needs_ai) else [],
            "profile_name": self.profile.name if self.profile else "",
            "calibration": self.profile.calibration if self.profile else None,
            "ghost_before": self._ghost_before,
            "simulated": {"muse": self.simulated, "car": self.cfg.car.source == "sim"},
            "control_config": asdict(self.cfg.control),
        }
        sdir = rec.save(meta)
        self._save_report(sdir)
        if self.profile:
            self._update_profile_records(mode.info.key, score)
            self.profile.sessions.append(rec.id)
            self.profiles.save(self.profile)
        self.recorder = None
        self.message = f"Partita {reason}. Il report è pronto."
        self._push_event(now, "finish", detail=reason)
        return rec.id

    def _update_profile_records(self, key: str, score: dict) -> None:
        recs = self.profile.records
        cur = recs.get(key)
        better = False
        if key == "time_trial" and score.get("laps") == score.get("target_laps") and score.get("total_time"):
            better = not cur or score["total_time"] < cur.get("total_time", 1e9)
        elif key == "zen" and score.get("zen_percent") is not None:
            better = not cur or score["zen_percent"] > cur.get("zen_percent", -1)
        elif key == "endurance":
            better = not cur or score.get("segments", 0) > cur.get("segments", -1)
        elif key == "duel":
            wins = (cur or {}).get("wins", 0) + (1 if score.get("winner") == "tu" else 0)
            recs[key] = {**score, "wins": wins}
            return
        elif score.get("best_lap"):
            better = not cur or score["best_lap"] < (cur.get("best_lap") or 1e9)
        if better:
            recs[key] = score

    def _save_report(self, sdir: Path) -> None:
        try:
            rep = build_report(load_session(sdir), self.cfg.muse.notch_hz)
            summ = make_summary(rep)
            who = summ.get("profile")
            if rep.get("kind") == "game" and who and getattr(self, "_level_before", None) is not None and self.profile:
                lv = self._update_level(summ)
                rep["level"] = lv
                if lv["after"] != lv["before"]:
                    rep["insights"].append(f"Sali al livello {lv['after']}: la velocità massima aumenta." if lv["after"] > lv["before"]
                                           else f"Torni al livello {lv['after']}: velocità più bassa per riprendere il controllo.")
                self._level_before = None
            if (summ.get("events") or {}).get("battery_low"):
                rep["insights"].append("La batteria della macchinina si è scaricata durante la partita: le ultime velocità possono essere più basse.")
            if rep.get("kind") == "game" and who:
                # confronto con le partite precedenti della stessa persona
                prev = [x for x in person_sessions(self.cfg.data_path, who)
                        if x["id"] != Path(sdir).name and (x.get("started") or "") <= (summ.get("started") or "")]
                cmp = compare(prev, summ)
                if cmp:
                    rep["compare"] = cmp
                    rep["insights"] += compare_insights(cmp)
            (Path(sdir) / "report.json").write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
            write_summary(sdir, rep)
            self.last_report_id = Path(sdir).name
        except Exception as exc:  # pragma: no cover
            log.exception("report: %s", exc)
            self.message = f"Report non generato: {exc}"

    # ================================================================ giri e ghost
    def _on_lap(self, car: Car, lap) -> None:
        now = time.monotonic()
        who = "IA" if car.state.role == "ai" else ((self.profile.name if self.profile else self.label) if self.label else "Tu")
        self._push_event(now, "lap", detail=f"{who}: giro {lap.number} in {lap.time_s:.2f} s")
        if car is not self.player or self.state != "running" or not self.recorder:
            return
        # costruisci il ghost di questo giro dalle righe registrate
        rows = [r for r in self.recorder.rows if r.get("lap_no") == lap.number and r.get("segment") is not None]
        n = len(lap.splits)
        foc, rel, spd = [[] for _ in range(n)], [[] for _ in range(n)], [[] for _ in range(n)]
        for r in rows:
            s = int(r["segment"])
            if 0 <= s < n:
                foc[s].append(r["focus"])
                rel[s].append(r["relax"])
                spd[s].append(r["speed"])
        avg = lambda xs: round(float(np.mean(xs)), 3) if xs else None  # noqa: E731
        layout = [pid for _, pid, _ in lap.splits]
        if self.profile and (self.ghost is None or lap.time_s < self.ghost.lap_time):
            g = Ghost(lap_time=round(lap.time_s, 3), layout=layout,
                      splits=[round(t, 3) for _, _, t in lap.splits],
                      focus=[avg(x) for x in foc], relax=[avg(x) for x in rel], speed=[avg(x) for x in spd],
                      session=self.recorder.id, date=self.recorder.started)
            self.profile.ghosts[layout_key(layout)] = asdict(g)
            if self.ghost is not None:
                self._push_event(now, "ghost", detail=f"nuovo record: {lap.time_s:.2f} s")
            self.ghost = g

    def _on_piece(self, car: Car, piece_id: int, t: float) -> None:
        g = self.ghost
        tr = car.tracker
        if not g or tr.lap_started_at is None or not tr.current:
            return
        seg = tr.current[-1][0]
        if seg < len(g.splits) and (seg >= len(g.layout) or g.layout[seg] == piece_id):
            self.ghost_delta = round((t - tr.lap_started_at) - g.splits[seg], 2)

    # ================================================================ righe ed eventi
    def _row(self, f: Features, phase: str, now: float, out=None) -> dict:
        p = self.player.state
        st = self.controller.status
        r = {
            "t": self.recorder.rel(now) if self.recorder else 0.0, "phase": phase,
            "focus": f.focus, "relax": f.relax,
            "relax_alpha": f.relax_parts.get("alpha"), "relax_heart": f.relax_parts.get("heart"),
            "relax_hrv": f.relax_parts.get("hrv"),
            "focus_raw": round(f.focus_raw, 5), "alpha_raw": round(f.alpha_raw, 5),
            "alpha_temporal": round(f.alpha_temporal, 5), "emg_rms": f.emg_rms,
            "hr": f.hr, "rmssd": f.rmssd, "hr_delta": f.hr_delta, "roll": f.roll_deg,
            "eyes_closed": f.eyes_closed, "eyes_closed_for": f.eyes_closed_for,
            "jaw": f.jaw_clench, "jaw_for": round(f.jaw_for, 2), "bad_channels": f.bad_channels,
        }
        for i, ch in enumerate(EEG_CHANNELS):
            r[f"q_{ch}"] = f.quality[i]
        for bi, b in enumerate(BAND_NAMES):
            for ci, ch in enumerate(EEG_CHANNELS):
                r[f"band_{b}_{ch}"] = f.band_rel[bi][ci]
                r[f"abs_{b}_{ch}"] = f.band_abs[bi][ci]
        evs = list(f.events) + (list(out.events) if out else [])
        r["events"] = ",".join(evs)
        if phase in ("game", "countdown"):
            tr = self.player.tracker
            r.update({
                "speed_cmd": p.speed_cmd, "speed": p.speed_reported, "lane": p.lane_index,
                "piece": p.piece_id, "piece_kind": p.piece_kind,
                "lap_no": (p.laps + 1) if tr.lap_started_at is not None else 0,
                "segment": tr.current[-1][0] if tr.current else None,
                "energy": round(st.energy, 1), "drive": st.drive,
                "turbo": st.turbo, "brake": st.braking, "cruise": st.cruise,
                "stress": st.stress_penalty, "signal_lost": st.signal_lost,
            })
            if self.ai and self.mode and self.mode.info.needs_ai:
                r["ai_speed"] = self.ai.state.speed_reported
                r["ai_laps"] = self.ai.state.laps
        return r

    def _push_event(self, now: float, kind: str, detail: str = "") -> None:
        label = EVENT_LABELS.get(kind, kind)
        self.events.append({"t": round(now, 2), "type": kind, "label": label, "detail": detail})
        if self.recorder:
            self.recorder.event(now, kind, detail=detail)

    # ================================================================ dashboard
    def snapshot(self) -> dict:
        now = time.monotonic()
        f = self.last_features
        feats = None
        if f:
            feats = {k: getattr(f, k) for k in (
                "focus", "relax", "relax_parts", "hr", "rmssd", "hr_delta", "roll_deg", "eyes_closed",
                "eyes_closed_for", "jaw_clench", "jaw_for", "emg_rms", "quality", "bad_channels",
                "band_rel", "focus_raw", "alpha_temporal")}
        eeg_prev, ppg_prev = None, None
        if self.muse.connected:
            eeg, _ = self.muse.buffers.eeg.last(512)
            if len(eeg) >= 64:
                e = eeg - np.median(eeg, axis=0)
                eeg_prev = np.clip(e[::4], -400, 400).round(1).T.tolist()
            ppg, _ = self.muse.buffers.ppg.last(64 * 6)
            if len(ppg) >= 32:
                ir = ppg[:, 1]
                ppg_prev = ((ir - ir.mean()) / (ir.std() + 1e-9))[::3].round(3).tolist()
        snap = {
            "t": round(now, 2), "state": self.state, "message": self.message, "label": self.label,
            "countdown": round(max(0.0, self.countdown_until - now), 1) if self.state == "countdown" else None,
            "muse": {"source": self.muse.name, "connected": self.muse.connected, "status": self.muse.status,
                     "stale": self.muse.stale, "simulated": self.simulated},
            "features": feats, "control": self.controller.status.to_dict(),
            "player": self.player.state.to_dict(),
            "ai": self.ai.state.to_dict() if (self.ai and self.mode and self.mode.info.needs_ai) else None,
            "mode": ({"key": self.mode.info.key, "title": self.mode.info.title, "laps": self.mode.laps,
                      "live": self.mode.live(now, self)} if self.mode else None),
            "ghost": ({"lap_time": self.ghost.lap_time, "delta": self.ghost_delta,
                       "focus": self.ghost.focus} if self.ghost else None),
            "events": list(self.events)[-15:],
            "calibration": self.calibration.progress(now) if (self.calibration and self.state == "calibrating") else None,
            "profile": ({"name": self.profile.name, "slug": self.profile.slug,
                         "calibrated": bool(self.profile.calibration)} if self.profile else None),
            "eeg_preview": eeg_prev, "ppg_preview": ppg_prev,
            "sim": asdict(self.muse.state) if self.simulated else None,
            "last_report": self.last_report_id,
            "layout": self.player.tracker.layout or self._sim_layout(),
            "limits": {"max_speed": self.cfg.control.max_speed + self.cfg.control.turbo_boost,
                       "lanes": len(self.cfg.control.lanes_mm)},
            "thresholds": {"blink": round(self.extractor.blink_threshold, 1),
                           "jaw": round(self.extractor.jaw_ratio, 2),
                           "tilt": round(self.extractor.tilt_threshold, 1)},
        }
        return snap

    def _sim_layout(self) -> list[int]:
        """Prima del primo giro completo la pista vera non è nota; quella simulata sì."""
        if self.cfg.car.source != "sim":
            return []
        ids = [p.piece_id for p in self.track.pieces]
        k = ids.index(P.PIECE_START) if P.PIECE_START in ids else 0
        return ids[k:] + ids[:k]

    def modes(self) -> list[dict]:
        return mode_list()

    def sessions(self) -> list[dict]:
        root = self.cfg.data_path / "sessions"
        out = []
        if root.exists():
            for d in sorted(root.iterdir(), reverse=True):
                mp = d / "meta.json"
                if not mp.exists():
                    continue
                m = json.loads(mp.read_text(encoding="utf-8"))
                out.append({"id": d.name, "kind": m.get("kind"), "mode": m.get("mode"),
                            "mode_title": m.get("mode_title"), "profile": m.get("profile_name") or m.get("profile"),
                            "started": m.get("started"), "duration_s": m.get("duration_s"),
                            "score": m.get("score"), "has_report": (d / "report.json").exists()})
        return out

    def _update_level(self, summ: dict) -> dict:
        """Dopo una partita di almeno 30 s: sali se la macchinina ti seguiva e sei stato concentrato, scendi se era fuori controllo."""
        before = self.profile.level or 1
        after = before
        if (summ.get("duration_s") or 0) >= 30:
            corr, high, sig = summ.get("focus_speed_corr"), summ.get("focus_high_pct") or 0, summ.get("signal_good_pct") or 0
            if (corr or 0) >= 0.5 and high >= 25 and sig >= 80:
                after = min(LEVEL_MAX, before + 1)
            elif corr is not None and corr < 0.15 and before > 1:
                after = before - 1
        self.profile.level = after
        self.profiles.save(self.profile)
        return {"before": before, "after": after}

    def leaderboard(self) -> list[dict]:
        """Classifiche di tutti i giocatori."""
        rows = []
        for p in self.profiles.list():
            h = person_history(self.cfg.data_path, p["name"])
            if h["stats"]["games"]:
                rows.append({"name": p["name"], "level": (self.profiles.get(p["slug"]).level if self.profiles.get(p["slug"]) else 1), **h["stats"]})
        cats = [("Giro migliore", "best_lap", True, "s"), ("Miglior cronometro", "best_time_trial", True, "s"),
                ("Miglior concentrazione media", "best_focus_mean", False, ""), ("Focus continuo più lungo", "best_focus_streak_s", False, "s"),
                ("Controllo medio", "control", False, ""), ("Duelli vinti", "duel_wins", False, ""), ("Livello", "level", False, ""),
                ("Partite", "games", False, ""), ("Tempo in pista", "time_s", False, "s")]
        out = []
        for label, key, lower, unit in cats:
            r = [x for x in rows if x.get(key)]
            r.sort(key=lambda x: x[key], reverse=not lower)
            if r:
                out.append({"label": label, "unit": unit, "rows": [{"name": x["name"], "value": x[key]} for x in r[:5]]})
        return out

    def history(self, name: str) -> dict:
        h = person_history(self.cfg.data_path, name)
        prof = self.profiles.get(name)
        h["level"] = prof.level if prof else 1
        return h

    def delete_session(self, sid: str) -> bool:
        import shutil
        d = self.session_dir(sid)
        if self.recorder and self.recorder.id == sid:
            return False
        shutil.rmtree(d)
        for prof in self.profiles.list():
            p = self.profiles.get(prof["slug"])
            if p and sid in p.sessions:
                p.sessions.remove(sid)
                self.profiles.save(p)
        return True

    def session_dir(self, sid: str) -> Path:
        d = (self.cfg.data_path / "sessions" / sid).resolve()
        root = (self.cfg.data_path / "sessions").resolve()
        if root not in d.parents or not d.exists():
            raise FileNotFoundError(sid)
        return d

    # ---------------------------------------------------------------- websocket
    def add_socket(self, ws) -> None:
        self._sockets.add(ws)

    def remove_socket(self, ws) -> None:
        self._sockets.discard(ws)

    async def _broadcast_loop(self) -> None:
        period = 1.0 / self.cfg.web.broadcast_hz
        while self._running:
            await asyncio.sleep(period)
            if not self._sockets:
                continue
            try:
                msg = json.dumps(self.snapshot(), default=_json_default)
            except Exception as exc:  # pragma: no cover
                log.exception("snapshot: %s", exc)
                continue
            dead = []
            for ws in list(self._sockets):
                try:
                    await ws.send_text(msg)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self._sockets.discard(ws)


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)
