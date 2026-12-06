"""Lettura della tastiera senza bloccare e senza INVIO, su Windows, macOS e Linux."""

from __future__ import annotations

import os
import sys


class Keys:
    def __init__(self) -> None:
        self.ok = sys.stdin.isatty()
        self._old = None

    def __enter__(self) -> "Keys":
        if self.ok and os.name != "nt":
            import termios
            import tty
            fd = sys.stdin.fileno()
            self._old = termios.tcgetattr(fd)
            tty.setcbreak(fd)
        if os.name == "nt":
            os.system("")      # attiva i colori e il cursore ANSI nel terminale di Windows
        return self

    def __exit__(self, *exc) -> None:
        if self._old is not None:
            import termios
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._old)

    def read(self) -> list[str]:
        """Tutti i tasti premuti dall'ultima chiamata."""
        if not self.ok:
            return []
        out: list[str] = []
        if os.name == "nt":
            import msvcrt
            while msvcrt.kbhit():
                out.append(msvcrt.getwch())
        else:
            import select
            while select.select([sys.stdin], [], [], 0)[0]:
                ch = os.read(sys.stdin.fileno(), 1).decode(errors="ignore")
                if not ch:
                    break
                out.append(ch)
        return out
