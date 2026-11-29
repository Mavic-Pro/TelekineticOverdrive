"""Riga di comando.

Esempi::

    telekinetic run --sim                       # tutto simulato, per provare subito
    telekinetic run --muse brainflow --car ble  # Muse 2 vero e macchinina vera
    telekinetic run --muse brainflow --car sim  # Muse vero, pista simulata
    telekinetic scan                            # cerca le macchinine Anki
    telekinetic report data/sessions/<id>       # rigenera il report di una sessione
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


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="telekinetic", description="Guida una Anki Overdrive con la mente.")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="avvia motore e dashboard")
    r.add_argument("--config", help="file JSON con le impostazioni da cambiare")
    r.add_argument("--sim", action="store_true", help="Muse e macchinina simulati")
    r.add_argument("--muse", choices=["sim", "brainflow", "lsl"])
    r.add_argument("--car", help="sim | ble | ble:<indirizzo>")
    r.add_argument("--ai-car", help="avversaria per il duello: sim | ble:<indirizzo>")
    r.add_argument("--mac", help="indirizzo MAC del Muse (facoltativo)")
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
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        args = p.parse_args(["run", "--sim"] + (argv or sys.argv[1:]))
    args.func(args)


if __name__ == "__main__":
    main()
