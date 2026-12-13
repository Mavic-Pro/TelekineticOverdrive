"""Riga di comando.

Esempi::

    telekinetic overdrive run --sim                       # tutto simulato, per provare subito
    telekinetic overdrive run --muse brainflow --car ble  # Muse 2 vero e macchinina vera
    telekinetic overdrive run --muse brainflow --car sim  # Muse vero, pista simulata
    telekinetic overdrive run --sim --giocatori 2         # gara a due, tutto simulato
    telekinetic overdrive run --giocatori 2 --muse brainflow --mac AA:.. --mac2 BB:.. --car ble:11:.. --car2 ble:22:..
    telekinetic overdrive scan                            # cerca le macchinine Anki
    telekinetic overdrive report data/sessions/<id>       # rigenera il report di una sessione
    telekinetic overdrive storico Mattia                  # storico e record di una persona
    telekinetic overdrive backup / telekinetic overdrive ripristina file.zip
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import socket
import sys
from pathlib import Path

from .config import Config


def _local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def cmd_run(args) -> None:
    import uvicorn

    from .game.engine import Engine
    from .web.server import create_app

    cfg = Config.load(args.config)
    if args.sim:
        cfg.muse.source, cfg.car.source = "sim", "sim"
    if args.muse:
        cfg.muse.source = args.muse
    if args.car:
        if args.car.startswith("ble:"):
            cfg.car.source, cfg.car.address = "ble", args.car.split(":", 1)[1]
        else:
            cfg.car.source = args.car
    if args.ai_car:
        cfg.car.ai_car = args.ai_car
    if args.mac:
        cfg.muse.mac_address = args.mac
    if args.port:
        cfg.web.port = args.port
    if args.host:
        cfg.web.host = args.host
    if args.data:
        cfg.data_dir = args.data
    p2 = cfg.player2
    if args.muse2:
        p2.setdefault("muse", {})["source"] = args.muse2
    if args.mac2:
        p2.setdefault("muse", {})["mac_address"] = args.mac2
    if args.car2:
        car2 = p2.setdefault("car", {})
        if args.car2.startswith("ble:"):
            car2["source"], car2["address"] = "ble", args.car2.split(":", 1)[1]
        else:
            car2["source"] = args.car2
    if getattr(args, "difficolta", None):
        cfg.control.difficulty = args.difficolta
    if args.giocatori:
        cfg.players = args.giocatori
    if cfg.players >= 2:
        from .game.duo import Duo, check_devices
        from .web.server import create_duo_app
        cfg2 = cfg.for_player2()
        problems = check_devices(cfg, cfg2)
        if problems:
            raise SystemExit("\n".join(problems))
        app = create_duo_app(Duo(cfg, cfg2))
        print("\n  TelekineticOverdrive · gara a due")
        for i, c in enumerate((cfg, cfg2)):
            car = c.car.source + (f" {c.car.address}" if c.car.address else "")
            mac = f" {c.muse.mac_address}" if c.muse.mac_address else ""
            print(f"  Giocatore {i + 1}: Muse {c.muse.source}{mac}   macchinina {car}")
    else:
        engine = Engine(cfg)
        app = create_app(engine)
        print("\n  TelekineticOverdrive")
        print(f"  Muse: {cfg.muse.source}   macchinina: {cfg.car.source}")
    print(f"  Dashboard:  http://localhost:{cfg.web.port}")
    if cfg.web.host == "0.0.0.0":
        print(f"  Dal telefono (stessa Wi-Fi):  http://{_local_ip()}:{cfg.web.port}")
    print()
    uvicorn.run(app, host=cfg.web.host, port=cfg.web.port, log_level="warning")


def cmd_scan(args) -> None:
    from .car.ble_car import scan
    cars = asyncio.run(scan(args.timeout))
    if not cars:
        print("Nessuna macchinina trovata. Accendile e toglile dal caricatore.")
    for c in cars:
        print(f"{c['address']}  {c['name']}  (RSSI {c['rssi']})")


def cmd_report(args) -> None:
    from .report import build_report
    from .storage import load_session
    d = Path(args.session)
    rep = build_report(load_session(d))
    (d / "report.json").write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    print(f"Report salvato in {d / 'report.json'}")
    for line in rep.get("insights", []):
        print(" -", line)


def cmd_history(args) -> None:
    from .storage.history import person_history
    data = Path(args.data or "data")
    h = person_history(data, args.name)
    st = h["stats"]
    if not st["games"]:
        print(f"Nessuna partita di {args.name} in {data / 'sessions'}.")
        return
    f = lambda v, d=2: "–" if v is None else f"{v:.{d}f}"
    print(f"Storico di {args.name}: {st['games']} partite, {st['time_s'] / 60:.1f} minuti in pista, {st['laps']} giri")
    print(f"  focus medio {f(st['focus_mean'])} · record {f(st['best_focus_mean'])} · focus continuo record {f(st['best_focus_streak_s'], 0)} s")
    print(f"  giro migliore {f(st['best_lap'])} s · miglior cronometro {f(st['best_time_trial'])} s · controllo medio {f(st['control'])}")
    trends = {k: v for k, v in h["trends"].items() if v}
    if trends:
        print("  ultime 5 partite: " + ", ".join(f"{k} {v}" for k, v in trends.items()))
    print()
    print(f"  {'quando':16}  {'modalità':12} {'durata':>7} {'giri':>4} {'giro':>7} {'focus':>6} {'relax':>6} {'ctrl':>5}")
    for x in h["sessions"][-args.last:]:
        print(f"  {(x.get('started') or '')[:16].replace('T', ' '):16}  {(x.get('mode_title') or '')[:12]:12} "
              f"{f(x.get('duration_s'), 0):>6}s {x.get('laps') or 0:>4} {f(x.get('best_lap')):>7} {f(x.get('focus_mean')):>6} "
              f"{f(x.get('relax_mean')):>6} {f(x.get('focus_speed_corr')):>5}")


def cmd_backup(args) -> None:
    from datetime import date
    from .storage.backup import make_backup, restore_backup
    data = Path(args.data or "data")
    if args.cmd == "backup":
        dest = Path(args.file or f"telekinetic-backup-{date.today()}.zip")
        make_backup(data, dest)
        print(f"Backup di {data} salvato in {dest}")
    else:
        r = restore_backup(data, Path(args.file))
        print(f"Ripristinate {r['sessions']} sessioni e {r['profiles']} profili in {data}.")


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="telekinetic overdrive", description="Guida una Anki Overdrive con la mente.")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="avvia motore e dashboard")
    r.add_argument("--config", help="file JSON con le impostazioni da cambiare")
    r.add_argument("--sim", action="store_true", help="Muse e macchinina simulati")
    r.add_argument("--muse", choices=["sim", "brainflow", "lsl"])
    r.add_argument("--car", help="sim | ble | ble:<indirizzo>")
    r.add_argument("--ai-car", help="avversaria per il duello: sim | ble:<indirizzo>")
    r.add_argument("--mac", help="indirizzo MAC del Muse (facoltativo)")
    r.add_argument("--difficolta", choices=["facile", "media", "difficile"],
                   help="facile = parte subito; media e difficile = devi concentrarti per farla partire e guidarla")
    r.add_argument("--giocatori", type=int, choices=[1, 2], help="2 = gara a due, ognuno con la sua fascia e la sua macchinina")
    r.add_argument("--muse2", choices=["sim", "brainflow"], help="fascia del giocatore 2 (predefinita: come il giocatore 1)")
    r.add_argument("--mac2", help="indirizzo MAC del Muse del giocatore 2 (obbligatorio con due Muse veri)")
    r.add_argument("--car2", help="macchinina del giocatore 2: sim | ble:<indirizzo>")
    r.add_argument("--host")
    r.add_argument("--port", type=int)
    r.add_argument("--data", help="cartella dove salvare profili e sessioni")
    r.set_defaults(func=cmd_run)
    s = sub.add_parser("scan", help="cerca le macchinine Anki via Bluetooth")
    s.add_argument("--timeout", type=float, default=6.0)
    s.set_defaults(func=cmd_scan)
    rp = sub.add_parser("report", help="rigenera il report di una sessione")
    rp.add_argument("session")
    rp.set_defaults(func=cmd_report)
    hp = sub.add_parser("storico", help="mostra lo storico delle partite di una persona")
    hp.add_argument("name")
    hp.add_argument("--data", help="cartella dei dati (predefinita: data)")
    hp.add_argument("--last", type=int, default=20, help="quante partite elencare")
    hp.set_defaults(func=cmd_history)
    bp = sub.add_parser("backup", help="zip con profili, calibrazioni, record e sessioni")
    bp.add_argument("file", nargs="?")
    bp.add_argument("--data", help="cartella dei dati (predefinita: data)")
    bp.set_defaults(func=cmd_backup)
    rp2 = sub.add_parser("ripristina", help="ripristina un backup (le sessioni si aggiungono, senza doppioni)")
    rp2.add_argument("file")
    rp2.add_argument("--data", help="cartella dei dati (predefinita: data)")
    rp2.set_defaults(func=cmd_backup)
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        args = p.parse_args(["run", "--sim"] + (argv or sys.argv[1:]))
    args.func(args)


if __name__ == "__main__":
    main()
