"""Il programma: collega fasce e Ollie, guida 10 volte al secondo, mostra un cruscotto nel terminale."""

from __future__ import annotations

import asyncio
import math
import sys
import time
from dataclasses import dataclass, field

from .config import Config, PlayerConfig
from .driver import Pilot
from .keys import Keys
from .muse import SimulatedMuse
import json
from pathlib import Path

from .signal import CalibrationProfile, CalibrationSession, FeatureExtractor
from .sphero import WAKE_HINT, Ollie, is_sphero
from . import report
from .voice import Voice

# tasti del simulatore: due postazioni, lettere diverse
SIM_KEYS = [
    {"focus": "t", "calm": "g", "left": "f", "right": "h", "jaw": "y", "double": "r", "nod": "v"},
    {"focus": "i", "calm": "k", "left": "u", "right": "o", "jaw": "l", "double": "p", "nod": "m"},
]
AIM_KEYS = ["a", "b"]
CALIB_KEYS = ["1", "2"]
FINISH_KEYS = ["z", "x"]
HOLD_S = 0.7      # nel terminale non esiste "tasto rilasciato": testa e mascella restano attive per 0,7 s per pressione


class FakeOllie(Ollie):
    """Un Ollie finto per provare senza robot: conta i comandi invece di mandarli."""

    def __init__(self, name: str = "Ollie finto") -> None:
        super().__init__("00:00:00:00:00:00", name)
        self.sent: list[bytes] = []

    async def connect(self) -> None:
        self.connected = True
        self.status = "finto (nessun robot)"

    async def send(self, did, cid, data=(), answer: bool = False) -> None:
        from .sphero import packet
        self.sent.append(packet(did, cid, list(data), self.seq, answer=answer))
        self.seq = (self.seq + 1) & 0xFF

    async def disconnect(self) -> None:
        self.connected = False


@dataclass
class Station:
    index: int
    player: PlayerConfig
    source: object
    extractor: FeatureExtractor
    pilot: Pilot
    features: object | None = None
    sim_mode: dict = field(default_factory=lambda: {"focus": False, "calm": False})
    sim_until: dict = field(default_factory=dict)
    finish: float | None = None
    calib: CalibrationSession | None = None
    calib_note: str = ""
    log: report.SessionLog | None = None
    level: int | None = None
    far: bool = False
    bat_warned: bool = False
    loc_task: object | None = None
    last_loc: float = 0.0
    pos: list = field(default_factory=lambda: [0.0, 0.0])

    @property
    def is_sim(self) -> bool:
        return isinstance(self.source, SimulatedMuse)


def load_profiles(cfg: Config) -> dict:
    try:
        return json.loads(Path(cfg.profiles_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_profile(cfg: Config, name: str, prof: CalibrationProfile) -> None:
    data = load_profiles(cfg)
    data[name] = prof.to_dict()
    Path(cfg.profiles_file).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def start_calibration(s: "Station", cfg: Config, quick: bool = False) -> None:
    s.calib = CalibrationSession(cfg, simulated=s.is_sim, quick=quick)
    s.extractor = FeatureExtractor(cfg)          # durante la calibrazione niente profilo vecchio
    s.pilot.pause(True)


def calibration_step(s: "Station", cfg: Config, now: float) -> None:
    if s.is_sim:
        _sim_calibration(s, s.calib.current[0] if s.calib.current else None, now)
    if s.features is None:
        return
    if s.calib.feed(s.features, now) == "done":
        prof = s.calib.compute()
        if s.calib.quick:
            # rapida: aggiorna concentrazione, relax, battito; blink, mascella e testa restano quelli salvati
            old = load_profiles(cfg).get(s.player.name) or {}
            new = prof.to_dict()
            merged = {**old, **{k: new[k] for k in ("focus_log", "alpha_log", "hr", "rmssd", "emg_baseline") if new.get(k)},
                      "quick_at": new["created"], "notes": new["notes"]}
            prof = CalibrationProfile.from_dict(merged)
        s.calib = None
        s.extractor = FeatureExtractor(cfg, prof)
        save_profile(cfg, s.player.name, prof)
        s.calib_note = " ".join(prof.notes) or f"contatto buono nel {round(prof.quality * 100)}% del tempo"
        s.pilot.say("calibrazione fatta: si parte")
        s.pilot.pause(False)


def _sim_calibration(s: "Station", phase: str | None, now: float) -> None:
    """Nel simulatore la calibrazione si "recita" da sola."""
    src = s.source
    if phase == "relax":
        src.set_state(focus=0.15, relax=0.85, jaw_clench=False, head_roll_deg=0.0)
    elif phase == "focus":
        src.set_state(focus=0.9, relax=0.15)
    elif phase == "blink":
        src.set_state(focus=0.4, relax=0.4)
        if int(now * 10) % 15 == 0:
            src.blink(double=True)
    elif phase == "jaw":
        src.set_state(jaw_clench=(int(now) % 2 == 0))
    elif phase == "tilt":
        src.set_state(jaw_clench=False, head_roll_deg=[-25.0, 0.0, 25.0, 0.0][int(now) % 4])


async def scan(timeout: float = 8.0) -> tuple[list, list]:
    """Cerca fasce Muse e robot Sphero vicini. Restituisce (muse, ollie) come liste di (indirizzo, nome)."""
    from bleak import BleakScanner
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    muses, ollies = [], []
    for address, (d, adv) in found.items():
        name = d.name or adv.local_name or ""
        if name.lower().startswith("muse"):
            muses.append((address, name))
        elif is_sphero(name, adv.service_uuids):
            ollies.append((address, name or "Ollie"))
    return muses, ollies


async def build(cfg: Config, log=print, recalibrate: bool = False) -> list[Station]:
    players = cfg.players or [PlayerConfig(name="Giocatore 1")]
    need_scan = any(p.muse == "auto" or p.ollie == "auto" for p in players)
    muses, ollies = (await scan()) if need_scan else ([], [])
    if need_scan:
        log(f"Trovati: {len(muses)} Muse {[n for _, n in muses]}, {len(ollies)} Ollie {[n for _, n in ollies]}")
    stations = []
    for i, p in enumerate(players[:2]):
        # fascia
        if p.muse == "sim":
            src = SimulatedMuse()
            src.start()
        else:
            from .muse.ble_source import BleMuse
            addr = p.muse
            if addr == "auto":
                if not muses:
                    raise SystemExit(f"{p.name}: nessun Muse trovato. È acceso e non collegato all'app del telefono?")
                addr = muses.pop(0)[0]
            src = BleMuse(addr)
            log(f"{p.name}: collego il Muse {addr}...")
            await src.connect()
            log(f"{p.name}: {src.model} collegato" + ("" if src.has_ppg else " (senza battito)") + ("" if src.has_gyro else " (senza giroscopio)"))
        # robot
        ollie = None
        if p.ollie == "fake":
            ollie = FakeOllie()
            await ollie.connect()
        elif p.ollie != "none":
            addr, name = p.ollie, "Ollie"
            if addr == "auto":
                if not ollies:
                    raise SystemExit(f"{p.name}: nessun Ollie trovato. " + WAKE_HINT + " Non deve essere collegato all'app del telefono.")
                addr, name = ollies.pop(0)
            ollie = Ollie(addr, name)
            log(f"{p.name}: collego {name} {addr}...")
            await ollie.connect()
        pilot = Pilot(player=p, cfg=cfg, ollie=ollie)
        prof = CalibrationProfile.from_dict(load_profiles(cfg).get(p.name))
        st = Station(i, p, src, FeatureExtractor(cfg, prof), pilot)
        if cfg.drive.progressive:
            st.level = report.get_level(cfg.levels_file, p.name)
            pilot.max_speed = report.level_max_speed(cfg.drive.max_speed, st.level)
            log(f"{p.name}: livello {st.level}, velocità massima {round(pilot.max_speed * 100)}%")
        st.log = report.SessionLog(p.name, info={
            "mode": pilot.mode, "settings": {"max_speed": cfg.drive.max_speed, "steer_dps": cfg.drive.steer_dps},
            "device": {"muse": "sim" if p.muse == "sim" else getattr(src, "model", "Muse"), "ollie": ollie.name if ollie else ""}})
        if prof is None or recalibrate:
            start_calibration(st, cfg)
            log(f"{p.name}: calibrazione di circa un minuto prima di partire")
        elif cfg.drive.quick_calibration:
            start_calibration(st, cfg, quick=True)
            log(f"{p.name}: calibrazione rapida di 20 secondi prima di partire")
        else:
            log(f"{p.name}: uso la calibrazione salvata (tasto {CALIB_KEYS[i]} per rifarla)")
        stations.append(st)
    return stations


def _bar(v: float | None, n: int = 20) -> str:
    v = 0.0 if v is None else max(0.0, min(1.0, v))
    k = round(v * n)
    return "█" * k + "·" * (n - k)


def render(stations: list[Station], race: dict, out=sys.stdout) -> None:
    lines = ["\x1b[H\x1b[2J", "TELEKINETIC OLLIE    SPAZIO ferma/riparti tutti · A/B mira · 1/2 ricalibra · C gara · Z/X arrivato · Q esci", ""]
    for s in stations:
        f, p, o = s.features, s.pilot, s.pilot.ollie
        src = s.source
        muse = "simulatore" if s.is_sim else f"{getattr(src, 'model', 'Muse')} · {src.status}"
        lines.append(f"[{s.index + 1}] {s.player.name}    fascia: {muse}    Ollie: {o.status if o else 'nessuno'}")
        lines.append(f"    concentrazione {_bar(f.focus if f else None)}   calma {_bar(f.relax if f else None)}")
        hr = f"♥ {round(f.hr)}" if f and f.hr else "♥ —"
        state = "MIRA" if p.aiming else ("PAUSA" if p.paused else "")
        lines.append(f"    velocità {_bar(p.speed)}   direzione {round(p.heading):3d}°   agitazione {round(p.agitation.value * 100):3d}%   {hr}   {state}")
        extra = []
        if s.log:
            extra.append(f"strada {s.log.distance:.1f} m" + (" (stimata)" if s.log.path_source == "stima" else ""))
        if o and getattr(o, "battery", None):
            extra.append(f"batteria {o.battery['volts']:.2f} V ({o.battery['state']})")
        if s.level:
            extra.append(f"livello {s.level}")
        if extra:
            lines.append("    " + " · ".join(extra))
        if s.calib and s.calib.current:
            key, title, instr, dur = s.calib.current
            left = max(0.0, dur - (time.monotonic() - (s.calib.phase_started or time.monotonic())))
            lines.append(f"    CALIBRAZIONE {s.calib.index + 1}/{len(s.calib.phases)} · {title}: {instr} ({left:.0f} s)")
        else:
            lines.append(f"    {p.message if p.message_t > 0 else s.calib_note}")
        if s.is_sim:
            k = SIM_KEYS[s.index]
            on = [n for n in ("focus", "calm") if s.sim_mode[n]]
            lines.append(f"    simulatore: {k['focus'].upper()} concentrato · {k['calm'].upper()} calmo · {k['left'].upper()}/{k['right'].upper()} testa · "
                         f"{k['jaw'].upper()} denti · {k['nod'].upper()} sì · {k['double'].upper()} doppio blink   {' '.join(on)}")
        lines.append("")
    game = race.get("game")
    if game is not None and game.started is not None and game.key in ("zen", "endurance"):
        now = time.monotonic()
        bits = []
        for s in stations:
            lv = game.live(s, now)
            bits.append(f"{s.player.name}: " + (f"{lv['zen_percent']:.0f}% nella fascia" if game.key == "zen"
                                                 else f"serbatoio {round(lv['fuel'] * 100)}% · {lv['distance_m']:.1f} m"))
        extra = f" · {lv['left']} s" if game.key == "zen" else ""
        lines.append(f"{game.title.upper()}{extra}   " + "   ".join(bits))
    if game is not None and game.done:
        lines.append(game.summary_text(stations))
    if race.get("t0"):
        t = time.monotonic() - race["t0"]
        if t < 0:
            lines.append(f"GARA: {int(-t) + 1}...")
        else:
            res = "   ".join(f"{s.player.name}: {s.finish:.2f} s" if s.finish else f"{s.player.name}: {t:.1f} s" for s in stations)
            lines.append(f"GARA   {res}")
    out.write("\n".join(lines) + "\n")
    out.flush()


def handle_key(ch: str, stations: list[Station], race: dict, cfg: Config | None = None) -> bool:
    """Restituisce False per uscire."""
    ch = ch.lower()
    if ch == "q":
        return False
    if ch == " ":
        pause = not all(s.pilot.paused for s in stations)
        for s in stations:
            s.pilot.pause(pause)
    for i, s in enumerate(stations):
        if ch == AIM_KEYS[i]:
            s.pilot.toggle_aim()
            if s.pilot.aiming and s.log:
                s.log.ev("aim")
        if ch == CALIB_KEYS[i] and cfg is not None and not s.calib:
            start_calibration(s, cfg)
        if ch == FINISH_KEYS[i] and race.get("t0") and s.finish is None and time.monotonic() > race["t0"]:
            s.finish = time.monotonic() - race["t0"]
            s.pilot.pause(True)
            pos = 1 + sum(1 for o in stations if o is not s and o.finish is not None)
            if s.log:
                s.log.race_finish(s.finish, pos, len(stations))
            if race.get("voice"):
                race["voice"].say(f"{s.player.name} arriva {pos}° in {str(round(s.finish, 1)).replace('.', ',')} secondi.", force=True)
        if s.is_sim:
            k = SIM_KEYS[i]
            now = time.monotonic()
            if ch == k["focus"]:
                s.sim_mode["focus"] = not s.sim_mode["focus"]; s.sim_mode["calm"] = False
            elif ch == k["calm"]:
                s.sim_mode["calm"] = not s.sim_mode["calm"]; s.sim_mode["focus"] = False
            elif ch in (k["left"], k["right"], k["jaw"]):
                s.sim_until[ch] = now + HOLD_S
            elif ch == k["double"]:
                s.source.blink(double=True)
            elif ch == k["nod"]:
                s.source.nod()
    if ch == "c":
        race["t0"] = time.monotonic() + 3
        for s in stations:
            s.finish = None
            s.pilot.pause(False)
            if s.log:
                s.log.race_start()
    return True


def apply_sim(s: Station) -> None:
    k, now = SIM_KEYS[s.index], time.monotonic()
    st = {"focus": 0.4, "relax": 0.45, "jaw_clench": False, "head_roll_deg": 0.0}
    if s.sim_mode["focus"]:
        st.update(focus=0.85, relax=0.3)
    if s.sim_mode["calm"]:
        st.update(focus=0.15, relax=0.92)
    if s.sim_until.get(k["left"], 0) > now:
        st["head_roll_deg"] = -25.0
    if s.sim_until.get(k["right"], 0) > now:
        st["head_roll_deg"] = 25.0
    if s.sim_until.get(k["jaw"], 0) > now:
        st["jaw_clench"] = True
    s.source.set_state(**st)


def track(s: Station, cfg: Config, dt: float, now: float, voice: Voice | None = None) -> None:
    """Percorso (dal localizzatore dell'Ollie se risponde, altrimenti stimato) e sicurezza sulla distanza."""
    o, p = s.pilot.ollie, s.pilot
    if o is not None and o.connected and not isinstance(o, FakeOllie) and (s.loc_task is None or s.loc_task.done()):
        async def poll():
            loc = await o.read_locator()
            if loc:
                s.pos, s.last_loc = [loc["x"], loc["y"]], time.monotonic()
                if s.log:
                    s.log.move_to(loc["x"], loc["y"], "locator")
        s.loc_task = asyncio.ensure_future(poll())
    if now - s.last_loc > 1.5 and not p.paused and not p.aiming and p.busy <= 0 and p.speed > 0:
        v = p.speed * cfg.drive.ollie_cm_s * dt
        h = math.radians(p.heading)
        s.pos = [s.pos[0] + math.sin(h) * v, s.pos[1] + math.cos(h) * v]
        if s.log and not s.calib:
            s.log.move_to(s.pos[0], s.pos[1], "stima")
    lim = cfg.drive.max_distance_m
    if lim > 0 and not s.far and math.hypot(*s.pos) / 100 > lim:
        s.far = True
        p.pause(True)
        p.say(f"troppo lontano (oltre {lim:g} m): fermo. SPAZIO per ripartire dopo averlo riavvicinato")
        if s.log:
            s.log.ev("far")
            s.log.alert("Fermato perché troppo lontano dal punto di partenza.")
        if voice:
            voice.say(f"{s.player.name}: troppo lontano, mi fermo.")


async def battery_watch(stations: list[Station], voice: Voice | None = None, every: float = 30.0) -> None:
    """Controlla la batteria degli Ollie ogni 30 secondi e avvisa una volta quando è scarica."""
    while True:
        for s in stations:
            o = s.pilot.ollie
            if o is None or not o.connected or isinstance(o, FakeOllie):
                continue
            b = await o.read_power()
            if b and b["state"] in ("low", "critical") and not s.bat_warned:
                s.bat_warned = True
                s.pilot.say("batteria dell'Ollie scarica: mettilo in carica")
                if s.log:
                    s.log.alert("Batteria dell'Ollie scarica durante la partita.")
                if voice:
                    voice.say(f"{s.player.name}: batteria dell'Ollie scarica.")
        await asyncio.sleep(every)


async def loop(stations: list[Station], seconds: float | None = None, keys: Keys | None = None, ui: bool = True,
               script=None, cfg: Config | None = None, web=None, voice: Voice | None = None, game=None) -> None:
    """Ciclo principale. ``seconds`` e ``script`` servono ai test (script(t, stations) viene chiamato a ogni passo).

    ``game`` (modes.OllieGame) è la modalità: parte quando tutte le calibrazioni sono finite e, se ha una fine,
    chiude la partita da sola."""
    race: dict = {"voice": voice, "game": game}
    bat = asyncio.ensure_future(battery_watch(stations, voice)) if cfg is not None else None
    said_count = None
    t_start = last = time.monotonic()
    last_ui = 0.0
    running = True
    while running:
        now = time.monotonic()
        dt, last = now - last, now
        for ch in (keys.read() if keys else []) + (web.read_keys() if web else []):
            if ch == " ":
                for s in stations:
                    s.far = False
            running = handle_key(ch, stations, race, cfg) and running
        if voice and race.get("t0"):
            left = race["t0"] - now
            n = math.ceil(left) if left > 0 else 0
            if n != said_count and -1 < left <= 3:
                said_count = n
                voice.say(str(n) if n > 0 else "Via!", force=True)
        if script:
            script(now - t_start, stations)
        if game is not None and game.ready(stations):
            game.begin(stations, now)
            if voice:
                voice.say(f"{game.title}: si parte!", force=True)
            if game.key == "race" and not race.get("t0"):
                handle_key("c", stations, race, cfg)
        for s in stations:
            if s.is_sim:
                if not s.calib:
                    apply_sim(s)
                s.source.poll()
            s.features = None if s.source.stale else s.extractor.step(s.source.buffers, now)
            if s.calib and cfg is not None:
                calibration_step(s, cfg, now)
            was_cal = s.calib is not None
            s.pilot.step(s.features, dt)
            if cfg is not None:
                track(s, cfg, dt, now, voice)
            if game is not None:
                game.tick(s, dt, now)
            if was_cal and s.calib is None and voice:
                voice.say(f"{s.player.name}: calibrazione fatta.")
            if s.log and not s.calib and not (race.get("t0") and now < race["t0"]):
                s.log.add(s.features, s.pilot)
        if game is not None and not game.done and game.finished(stations, race, now):
            game.finish(stations, now)
            for s in stations:
                s.pilot.pause(True)
                s.pilot.say(game.summary_text(stations) or "partita finita")
            if voice:
                voice.say(game.summary_text(stations).split("·")[0], force=True)
            race["end_at"] = now + 4.0       # qualche secondo per leggere il risultato, poi i report
        if race.get("end_at") and now >= race["end_at"]:
            running = False
        if ui and now - last_ui > 0.25:
            render(stations, race)
            last_ui = now
        if web:
            web.update(stations, race)
        if seconds is not None and now - t_start >= seconds:
            break
        await asyncio.sleep(max(0.0, 0.1 - (time.monotonic() - now)))
    if bat:
        bat.cancel()


async def shutdown(stations: list[Station]) -> None:
    for s in stations:
        o = s.pilot.ollie
        if o and o.connected:
            await o.disconnect()
        if hasattr(s.source, "disconnect"):
            await s.source.disconnect()
        else:
            s.source.stop()


def save_reports(stations: list[Station], cfg: Config, out=print) -> list[Path]:
    """Fine partita: un report per giocatore in cfg.sessions_dir, con riepilogo nel terminale."""
    saved = []
    for s in stations:
        if not s.log:
            continue
        if cfg.drive.progressive:
            built = report.build_report(s.log)
            if built:
                s.log.level = report.update_level(cfg.levels_file, built)
        d = report.save(s.log, Path(cfg.sessions_dir))
        if d is None:
            out(f"{s.player.name}: partita troppo breve per un report (servono almeno {report.MIN_SECONDS} s).")
            continue
        rep = json.loads((d / "report.json").read_text(encoding="utf-8"))
        out(report.terminal_summary(rep))
        out(f"   report: {d / 'report.html'}")
        saved.append(d)
    if saved:
        out("Storico di ogni giocatore: telekinetic ollie storico NOME")
    return saved


async def run(cfg: Config, recalibrate: bool = False, web_port: int | None = None) -> None:
    stations = await build(cfg, recalibrate=recalibrate)
    voice = Voice(cfg.drive.voice) if cfg.drive.voice else None
    web = None
    if web_port:
        from .web import WebDashboard
        web = WebDashboard(cfg, port=web_port)
        await web.start()
        print(f"Cruscotto web: http://localhost:{web_port} (anche dal telefono, con l'indirizzo del PC)")
        await asyncio.sleep(1.5)
    try:
        with Keys() as keys:
            from .modes import OllieGame
            game = OllieGame(cfg.drive.game_mode, cfg) if cfg.drive.game_mode != "free" else None
            await loop(stations, keys=keys, cfg=cfg, web=web, voice=voice, game=game)
    finally:
        if web:
            await web.stop()
        await shutdown(stations)
        print("\nFermati e scollegati.\n")
        save_reports(stations, cfg)
        print("Ciao!")
