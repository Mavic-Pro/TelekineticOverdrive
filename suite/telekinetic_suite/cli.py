"""Punto d'ingresso unico.

    telekinetic                       # interfaccia grafica
    telekinetic gui
    telekinetic ollie <comando> ...   # i comandi di Telekinetic Ollie   (scan, play, storico, report, classifica, backup, ripristina)
    telekinetic overdrive <comando>   # i comandi di Telekinetic Overdrive (run, scan, report, storico, backup, ripristina)
"""

from __future__ import annotations

import sys

USAGE = __doc__


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0].lower() if argv else "gui"
    if cmd == "gui":
        from .gui import main as gui_main
        gui_main()
    elif cmd == "ollie":
        from .ollie.cli import main as ollie_main
        ollie_main(argv[1:] or ["--help"])
    elif cmd == "overdrive":
        from .overdrive.cli import main as overdrive_main
        overdrive_main(argv[1:])
    elif cmd in ("-h", "--help", "help"):
        print(USAGE)
    elif cmd in ("-v", "--version", "version"):
        from . import __version__
        print(f"telekinetic {__version__}")
    else:
        print(f"Comando sconosciuto: {argv[0]}\n{USAGE}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
