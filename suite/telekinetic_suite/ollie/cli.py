"""Riga di comando.

    telekinetic ollie scan
    telekinetic ollie play                                   # un giocatore, primo Muse e primo Ollie trovati
    telekinetic ollie play -p "Mattia,auto,auto" -p "Giulia,auto,auto"
    telekinetic ollie play -p "Mattia,AA:BB:CC:DD:EE:FF,11:22:33:44:55:66"
    telekinetic ollie play -p "Prova,sim,fake"              # senza niente: simulatore e Ollie finto
    telekinetic ollie storico                                # chi ha giocato e quante partite
    telekinetic ollie storico Mattia --apri                  # storico di una persona (anche in HTML)
    telekinetic ollie report ultimo --apri                   # l'ultimo report
    telekinetic ollie classifica --apri                      # classifiche di tutti i giocatori
    telekinetic ollie play --web --voce --allenamento --rapida --distanza-max 4
    telekinetic ollie backup                                 # zip con calibrazioni, livelli e sessioni
    telekinetic ollie ripristina backup.zip
"""

from __future__ import annotations

import argparse
import asyncio

from .config import Config, PlayerConfig


def parse_player(text: str) -> PlayerConfig:
    parts = [p.strip() for p in text.split(",")]
    if len(parts) == 1:
        return PlayerConfig(name=parts[0])
    if len(parts) not in (3, 4):
        raise argparse.ArgumentTypeError('formato: "nome,muse,ollie" oppure "nome,muse,ollie,modo"')
    return PlayerConfig(name=parts[0], muse=parts[1] or "auto", ollie=parts[2] or "auto", mode=parts[3] if len(parts) == 4 else "")


def cmd_history(args) -> None:
    import json
    import webbrowser
    from pathlib import Path

    from . import report
    root = Path(args.cartella or Config().sessions_dir)
    if args.cmd == "classifica":
        cfg = Config()
        cats = report.leaderboard(root, cfg.levels_file)
        if not cats:
            print(f"Ancora nessuna partita in {root}.")
            return
        for c in cats:
            print(c["label"])
            for i, (n, v) in enumerate(c["rows"]):
                print(f"  {i + 1}. {n:20} {v}")
        out = root / "classifica.html"
        out.write_text(report.leaderboard_html(root, cfg.levels_file), encoding="utf-8")
        print(f"\n  {out}")
        if args.apri:
            webbrowser.open(out.resolve().as_uri())
        return
    if args.cmd == "report":
        dirs = sorted(d for d in root.glob("*") if (d / "report.json").exists()) if root.exists() else []
        d = (dirs[-1] if dirs else None) if args.quale == "ultimo" else Path(args.quale)
        if d is None or not (d / "report.json").exists():
            print(f"Nessun report trovato in {root}." if args.quale == "ultimo" else f"{args.quale}: non contiene un report.json")
            return
        print(report.terminal_summary(json.loads((d / "report.json").read_text(encoding="utf-8"))))
        print(f"   {d / 'report.html'}")
        if args.apri:
            webbrowser.open((d / "report.html").resolve().as_uri())
        return
    if not args.nome:
        ppl = report.people(root)
        if not ppl:
            print(f"Ancora nessuna partita in {root}. A fine partita ogni giocatore riceve il suo report.")
        for n, k in sorted(ppl.items()):
            print(f"  {n}: {k} partite")
        return
    reps = report.person_reports(root, args.nome)
    if not reps:
        print(f"Nessuna partita di {args.nome} in {root}.")
        return
    st = report.stats(reps)
    f = lambda v, d=2: "–" if v is None else f"{v:.{d}f}"
    print(f"Storico di {args.nome}: {st['games']} partite, {report.dur(st['time'])} di guida")
    print(f"  concentrazione media {f(st['focus_mean'])} · record {f(st['best_focus'])} · serie più lunga {report.dur(st['best_streak'])}")
    print(f"  gara migliore {f(st['best_race'])} s · vittorie {st['wins']} · controllo medio {f(st['control'])}")
    print()
    print(f"  {'quando':16}  {'tipo':6} {'durata':>7} {'conc.':>6} {'calma':>6} {'alta':>5} {'ctrl':>5} {'gara':>7}")
    for r in reps[-25:]:
        s, res = r["summary"], r.get("result") or {}
        print(f"  {r['date'][:16].replace('T', ' '):16}  {'gara' if r['kind'] == 'race' else 'guida':6} {report.dur(s['duration']):>7} "
              f"{f(s['focus_mean']):>6} {f(s['relax_mean']):>6} {f(s['focus_high_pct'], 0):>4}% {f(s['control']):>5} {f(res.get('time')):>7}")
    out = root / f"storico_{report.slugify(args.nome)}.html"
    out.write_text(report.history_html(args.nome, reps), encoding="utf-8")
    print(f"\n  {out}")
    if args.apri:
        webbrowser.open(out.resolve().as_uri())


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="telekinetic ollie", description="Guida uno Sphero Ollie con la mente (Muse 2 o Muse 2016).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan", help="cerca fasce Muse e robot Sphero vicini")
    sc.add_argument("--timeout", type=float, default=6.0)
    pl = sub.add_parser("play", help="gioca")
    pl.add_argument("-p", "--player", action="append", type=parse_player, default=[],
                    help='"nome,muse,ollie[,modo]": muse = indirizzo|auto|sim, ollie = indirizzo|auto|fake|none, modo = focus|calm')
    pl.add_argument("--config", help="file JSON di configurazione")
    pl.add_argument("--max", type=float, help="velocità massima, da 0.1 a 1 (predefinita 0.35)")
    pl.add_argument("--mode", choices=["focus", "calm"], help="cosa fa accelerare: la concentrazione o la calma")
    pl.add_argument("--modalita", choices=["free", "race", "zen", "endurance"],
                    help="free = libera, race = gara, zen = velocità costante, endurance = resistenza del focus")
    pl.add_argument("--sim", action="store_true", help="usa il simulatore al posto delle fasce")
    pl.add_argument("--notch", type=float, help="frequenza della rete elettrica: 50 in Europa, 60 negli USA")
    pl.add_argument("--calibra", action="store_true", help="rifai la calibrazione anche se ce n'è una salvata")
    pl.add_argument("--rapida", action="store_true", help="20 secondi di calibrazione rapida a inizio partita (se ce n'è una salvata)")
    pl.add_argument("--web", nargs="?", const=8077, type=int, metavar="PORTA", help="cruscotto nel browser (predefinita 8077)")
    pl.add_argument("--voce", action="store_true", help="telecronaca vocale")
    pl.add_argument("--allenamento", action="store_true", help="allenamento progressivo: la velocità massima cresce col livello")
    pl.add_argument("--distanza-max", type=float, metavar="METRI", help="ferma l'Ollie oltre questa distanza dal punto di partenza")
    hs = sub.add_parser("storico", help="storico delle partite di una persona (o l'elenco dei giocatori)")
    hs.add_argument("nome", nargs="?")
    hs.add_argument("--cartella", default=None, help="cartella delle sessioni (predefinita: sessioni)")
    hs.add_argument("--apri", action="store_true", help="crea storico.html e lo apre nel browser")
    cl = sub.add_parser("classifica", help="classifiche di tutti i giocatori")
    cl.add_argument("--cartella", default=None)
    cl.add_argument("--apri", action="store_true", help="crea classifica.html e la apre nel browser")
    bk = sub.add_parser("backup", help="zip con calibrazioni, livelli e tutte le sessioni")
    bk.add_argument("file", nargs="?", default=None)
    rs = sub.add_parser("ripristina", help="ripristina un backup (le sessioni si aggiungono, senza doppioni)")
    rs.add_argument("file")
    rp = sub.add_parser("report", help="mostra un report: una cartella di sessioni/ oppure 'ultimo'")
    rp.add_argument("quale", nargs="?", default="ultimo")
    rp.add_argument("--cartella", default=None)
    rp.add_argument("--apri", action="store_true", help="apre report.html nel browser")
    args = ap.parse_args(argv)

    if args.cmd in ("storico", "report", "classifica"):
        cmd_history(args)
        return
    if args.cmd in ("backup", "ripristina"):
        from datetime import date
        from pathlib import Path

        from . import report
        cfg = Config()
        if args.cmd == "backup":
            dest = report.backup(cfg, Path(args.file or f"telekinetic-ollie-backup-{date.today()}.zip"))
            print(f"Backup salvato in {dest}")
        else:
            n = report.restore(cfg, Path(args.file))
            print(f"Ripristinati {n} file (le sessioni già presenti non sono state toccate).")
        return

    if args.cmd == "scan":
        from .app import scan
        from .sphero import WAKE_HINT
        muses, ollies = asyncio.run(scan(args.timeout))
        print("Muse:" if muses else "Nessun Muse trovato (è acceso? non deve essere collegato all'app del telefono).")
        for a, n in muses:
            print(f"  {a}  {n}")
        print("Ollie:" if ollies else "Nessun Ollie trovato. " + WAKE_HINT + " Non deve essere collegato all'app del telefono.")
        for a, n in ollies:
            print(f"  {a}  {n}")
        return

    cfg = Config.load(args.config)
    if args.player:
        cfg.players = args.player
    if args.max is not None:
        cfg.drive.max_speed = max(0.05, min(1.0, args.max))
    if args.mode:
        cfg.drive.mode = args.mode
    if args.modalita:
        cfg.drive.game_mode = args.modalita
    if args.notch:
        cfg.muse.notch_hz = args.notch
    if args.rapida:
        cfg.drive.quick_calibration = True
    if args.voce:
        cfg.drive.voice = True
    if args.allenamento:
        cfg.drive.progressive = True
    if args.distanza_max is not None:
        cfg.drive.max_distance_m = max(0.0, args.distanza_max)
    if args.sim:
        for p in cfg.players or []:
            p.muse = "sim"
        if not cfg.players:
            cfg.players = [PlayerConfig(name="Giocatore 1", muse="sim", ollie="auto")]
    from .app import run
    try:
        asyncio.run(run(cfg, recalibrate=args.calibra, web_port=args.web))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
