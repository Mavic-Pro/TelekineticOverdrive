"""Telecronaca vocale facoltativa: usa pyttsx3 se installato, altrimenti spd-say / espeak (Linux) o say (macOS).

Non blocca mai il ciclo di guida: ogni frase parte in un thread o in un processo a parte. Se non c'è nessun
motore di sintesi vocale, tace e basta.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time


class Voice:
    def __init__(self, on: bool = False, lang: str = "it") -> None:
        self.on = on
        self.lang = lang
        self._last = ("", 0.0)
        self._engine = None
        self._cmd = None
        self._lock = threading.Lock()
        if not on:
            return
        try:
            import pyttsx3  # noqa: F401
            self._engine = "pyttsx3"
        except ImportError:
            for exe, args in (("spd-say", ["-l", lang]), ("espeak-ng", ["-v", lang]), ("espeak", ["-v", lang]), ("say", [])):
                if shutil.which(exe):
                    self._cmd = [exe, *args]
                    break
        self.available = bool(self._engine or self._cmd)

    def say(self, text: str, force: bool = False) -> None:
        if not self.on or not text:
            return
        now = time.monotonic()
        if not force and text == self._last[0] and now - self._last[1] < 4:
            return                      # niente ripetizioni a raffica
        self._last = (text, now)
        if self._cmd:
            try:
                subprocess.Popen([*self._cmd, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        elif self._engine:
            threading.Thread(target=self._pyttsx3, args=(text,), daemon=True).start()

    def _pyttsx3(self, text: str) -> None:
        with self._lock:
            try:
                import pyttsx3
                eng = pyttsx3.init()
                for v in eng.getProperty("voices"):
                    if self.lang in (getattr(v, "languages", None) or [b""])[0].decode(errors="ignore") or self.lang in v.id.lower():
                        eng.setProperty("voice", v.id)
                        break
                eng.say(text)
                eng.runAndWait()
            except Exception as exc:  # pragma: no cover - dipende dal sistema
                print(f"voce non disponibile: {exc}", file=sys.stderr)
