"""Interfaccia grafica di Telekinetic: una finestra per Telekinetic Ollie e Telekinetic Overdrive.

- **Ollie**: giocatori, dispositivi e opzioni; la partita si gioca in una finestra con barre, bussola,
  percorso, pulsanti e gli stessi tasti del terminale.
- **Overdrive**: avvia e ferma il motore con la sua dashboard web (si apre nel browser).
- Storico, classifiche, report e backup di entrambi.

Profili, calibrazioni e sessioni finiscono in ``Documenti/Telekinetic`` (oppure ``%TELEKINETIC_HOME%``).
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import os
import queue
import sys
import threading
import time
import traceback
import webbrowser
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .paths import data_home, open_app_window, open_path, resource
from .ollie.sphero import WAKE_HINT

# ------------------------------------------------------------------------------------------------ colori
BG, PANEL, CARD, LINE = "#14161c", "#1c1f27", "#242833", "#323745"
FG, MUTED, ACCENT, ACCENT2 = "#e8eaf0", "#8b91a3", "#6c8cff", "#ff7a59"
GREEN, BLUE, YELLOW, RED = "#4cd38a", "#58b7ff", "#ffcf5c", "#ff5c6c"
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI Semibold", 10)
FONT_H = ("Segoe UI Semibold", 14)
FONT_BIG = ("Segoe UI Semibold", 20)
MONO = ("Cascadia Mono", 9) if sys.platform.startswith("win") else ("Menlo", 9)

LOGQ: queue.Queue = queue.Queue()      # testo per il registro (da qualunque thread)
CALLQ: queue.Queue = queue.Queue()     # funzioni da eseguire nel thread della finestra


def log(text: str = "") -> None:
    LOGQ.put(str(text).rstrip("\n") + "\n")


def in_ui(fn, *args) -> None:
    CALLQ.put((fn, args))


class _QueueStream(io.TextIOBase):
    """stdout/stderr dentro il registro della finestra (nell'exe senza console non esistono)."""

    def __init__(self, original=None) -> None:
        self.original = original

    def write(self, s: str) -> int:
        if s:
            LOGQ.put(s)
            if self.original is not None:
                try:
                    self.original.write(s)
                except Exception:  # noqa: BLE001
                    pass
        return len(s)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


class _QueueLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            LOGQ.put(self.format(record) + "\n")
        except Exception:  # noqa: BLE001
            pass


def run_bg(fn, *args, done=None, name: str = "lavoro") -> threading.Thread:
    """Esegue ``fn`` in un thread; ``done(risultato)`` viene chiamata nella finestra."""

    def work() -> None:
        result = None
        try:
            result = fn(*args)
        except SystemExit as exc:
            if exc.code not in (None, 0):
                log(str(exc.code))
        except Exception:  # noqa: BLE001
            log(traceback.format_exc())
        if done:
            in_ui(done, result)

    t = threading.Thread(target=work, name=name, daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------------------------------------ impostazioni
SETTINGS_FILE = "impostazioni_gui.json"


def load_settings() -> dict:
    try:
        return json.loads(Path(SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    try:
        Path(SETTINGS_FILE).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


# ------------------------------------------------------------------------------------------------ widget
class Bar(tk.Canvas):
    """Barra orizzontale 0-1 con etichetta e valore."""

    def __init__(self, master, label: str, color: str, width: int = 260) -> None:
        k = ui_scale(master)
        self.k = k
        width = int(width * k)
        super().__init__(master, width=width, height=int(30 * k), bg=CARD, highlightthickness=0)
        self.label, self.color, self.w = label, color, width
        self.set(None)

    def set(self, v: float | None, text: str | None = None) -> None:
        k = self.k
        self.delete("all")
        self.create_text(0, 1 * k, text=self.label, anchor="nw", fill=MUTED, font=("Segoe UI", 8))
        self.create_rectangle(0, 20 * k, self.w, 27 * k, fill=LINE, width=0)
        if v is not None:
            x = max(0.0, min(1.0, v)) * self.w
            self.create_rectangle(0, 20 * k, x, 27 * k, fill=self.color, width=0)
        val = text if text is not None else ("—" if v is None else f"{round(v * 100)}%")
        self.create_text(self.w, 1 * k, text=val, anchor="ne", fill=FG, font=("Segoe UI Semibold", 8))


class Compass(tk.Canvas):
    def __init__(self, master, size: int = 110) -> None:
        size = int(size * ui_scale(master))
        super().__init__(master, width=size, height=size, bg=CARD, highlightthickness=0)
        self.s = size
        self.set(0, 0)

    def set(self, heading: float, speed: float) -> None:
        s, c = self.s, self.s / 2
        r = c - 8
        self.delete("all")
        self.create_oval(c - r, c - r, c + r, c + r, outline=LINE, width=2)
        for a, t in ((0, "N"), (90, "E"), (180, "S"), (270, "O")):
            x, y = c + math.sin(math.radians(a)) * (r - 10), c - math.cos(math.radians(a)) * (r - 10)
            self.create_text(x, y, text=t, fill=MUTED, font=("Segoe UI", 7))
        h = math.radians(heading or 0)
        ln = 12 + (r - 16) * max(0.0, min(1.0, speed or 0) / 0.6 + 0.35)
        ln = min(ln, r - 4)
        self.create_line(c, c, c + math.sin(h) * ln, c - math.cos(h) * ln, fill=ACCENT2, width=4, arrow="last",
                         arrowshape=(10, 12, 5))
        self.create_oval(c - 4, c - 4, c + 4, c + 4, fill=FG, width=0)
        self.create_text(c, c + r * 0.45, text=f"{round(heading or 0)}°", anchor="n", fill=FG, font=("Segoe UI", 8))


class PathView(tk.Canvas):
    def __init__(self, master, w: int = 200, h: int = 110) -> None:
        k = ui_scale(master)
        w, h = int(w * k), int(h * k)
        super().__init__(master, width=w, height=h, bg="#101217", highlightthickness=1, highlightbackground=LINE)
        self.w, self.h = w, h

    def set(self, path: list, distance: float, source: str) -> None:
        self.delete("all")
        w, h = self.w, self.h
        self.create_text(6, 4, text=f"percorso · {distance:.1f} m" + (" (stima)" if source == "stima" else ""),
                         anchor="nw", fill=MUTED, font=("Segoe UI", 8))
        if not path:
            return
        xs, ys = [p[0] for p in path], [p[1] for p in path]
        span = max(100.0, max(xs) - min(xs), max(ys) - min(ys))
        sc = min(w - 20, h - 30) / span
        cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        pts = []
        for x, y in path:
            pts += [w / 2 + (x - cx) * sc, (h + 12) / 2 - (y - cy) * sc]
        if len(pts) >= 4:
            self.create_line(*pts, fill=BLUE, width=2, smooth=True)
        self.create_oval(pts[0] - 3, pts[1] - 3, pts[0] + 3, pts[1] + 3, fill=MUTED, width=0)
        self.create_oval(pts[-2] - 5, pts[-1] - 5, pts[-2] + 5, pts[-1] + 5, fill=ACCENT2, width=0)


def ui_scale(widget) -> float:
    """Fattore di zoom dello schermo (1 = 100%, 1.5 = 150%)."""
    try:
        return max(1.0, float(widget.tk.call("tk", "scaling")) / (96 / 72))
    except tk.TclError:
        return 1.0


def qr_image(master, text: str, size: int = 120):
    """Codice QR come immagine Tk (None se manca la libreria)."""
    try:
        import qrcode
        from PIL import ImageTk
        img = qrcode.make(text, border=2).get_image().convert("RGB")
        k = ui_scale(master)
        img = img.resize((int(size * k), int(size * k)))
        return ImageTk.PhotoImage(img, master=master)
    except Exception:  # noqa: BLE001
        return None


def card(master, **kw) -> tk.Frame:
    return tk.Frame(master, bg=CARD, highlightthickness=1, highlightbackground=LINE, **kw)


def lbl(master, text="", fg=FG, font=FONT, bg=CARD, **kw) -> tk.Label:
    return tk.Label(master, text=text, fg=fg, bg=bg, font=font, **kw)


# ------------------------------------------------------------------------------------------------ partita Ollie
class OlliePlayWindow(tk.Toplevel):
    """Finestra di gioco: lo stesso cruscotto del terminale, in grafica, con pulsanti e tasti."""

    GAME_KEYS = set(" abc12zxq")

    def __init__(self, master, bridge, players: list[str], web_port: int | None, mode: str = "free") -> None:
        super().__init__(master, bg=BG)
        from .ollie.app import AIM_KEYS, CALIB_KEYS, FINISH_KEYS, SIM_KEYS
        self.SIM_KEYS, self.AIM, self.CAL, self.FIN = SIM_KEYS, AIM_KEYS, CALIB_KEYS, FINISH_KEYS
        self.bridge = bridge
        self.mode = mode
        self.title("Telekinetic Ollie · partita")
        self.minsize(560, 420)
        self.protocol("WM_DELETE_WINDOW", self.quit_game)
        self.panels: list[dict] = []
        self.sim_built = [False] * len(players)
        self._holds: dict = {}

        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=12, pady=(8, 4))
        lbl(top, "TELEKINETIC OLLIE", font=FONT_H, bg=BG).pack(side="left")
        self.status = lbl(top, "collegamento in corso...", fg=MUTED, bg=BG)
        self.status.pack(side="left", padx=14)
        if web_port:
            from .paths import lan_ip
            url = f"http://{lan_ip()}:{web_port}"
            qr = qr_image(self, url, 64)
            if qr is not None:
                self._qr = qr
                q = tk.Label(top, image=qr, bg="white", cursor="hand2")
                q.pack(side="right")
                q.bind("<Button-1>", lambda e: open_app_window(f"http://localhost:{web_port}"))
            lbl(top, "Cruscotto sul telefono:" + chr(10) + "inquadra il codice", fg=MUTED, bg=BG, font=("Segoe UI", 8),
                justify="right").pack(side="right", padx=8)

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=12)
        ttk.Button(bar, text="⏯  Ferma / riparti tutti  [SPAZIO]", style="Accent.TButton",
                   command=lambda: self.key(" ")).pack(side="left")
        if mode in ("free", "race"):
            ttk.Button(bar, text="🏁  Nuova gara a tempo  [C]" if mode == "free" else "🏁  Riparti la gara  [C]",
                       command=lambda: self.key("c")).pack(side="left", padx=6)
        ttk.Button(bar, text="Esci e salva i report  [Q]", style="Danger.TButton",
                   command=self.quit_game).pack(side="right")
        self.race = lbl(bar, "", fg=YELLOW, bg=BG, font=FONT_BIG)
        self.race.pack(side="left", padx=16)

        self.gameinfo = lbl(self, "", fg=YELLOW, bg=BG, font=FONT_H, wraplength=1100, justify="left")
        self.gameinfo.pack(fill="x", padx=12, pady=(8, 0))
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=10)
        for i, name in enumerate(players):
            self.panels.append(self._panel(body, i, name))

        keys = "Tasti: SPAZIO ferma/riparti · A/B mira · 1/2 ricalibra"
        if mode in ("free", "race"):
            keys += " · C gara · Z/X arrivato"
        lbl(self, keys + " · Q esci",
            fg=MUTED, bg=BG, font=("Segoe UI", 8)).pack(pady=(0, 8))
        self.bind("<KeyPress>", self._on_key)
        self.focus_force()
        self.after(100, self.refresh)

    # ---------------------------------------------------------------- costruzione
    def _panel(self, master, i: int, name: str) -> dict:
        c = card(master)
        c.pack(side="left", fill="both", expand=True, padx=(0 if i == 0 else 8, 0))
        p: dict = {"frame": c}
        head = tk.Frame(c, bg=CARD)
        head.pack(fill="x", padx=12, pady=(10, 2))
        p["name"] = lbl(head, f"[{i + 1}] {name}", font=FONT_H)
        p["name"].pack(side="left")
        p["state"] = lbl(head, "", fg=YELLOW, font=FONT_B)
        p["state"].pack(side="right")
        p["devices"] = lbl(c, "", fg=MUTED, font=("Segoe UI", 8), justify="left", anchor="w")
        p["devices"].pack(fill="x", padx=12)

        mid = tk.Frame(c, bg=CARD)
        mid.pack(fill="x", padx=12, pady=6)
        bars = tk.Frame(mid, bg=CARD)
        bars.pack(side="left", fill="x", expand=True)
        p["focus"] = Bar(bars, "CONCENTRAZIONE", ACCENT)
        p["relax"] = Bar(bars, "CALMA", GREEN)
        p["speed"] = Bar(bars, "VELOCITÀ", ACCENT2)
        p["agit"] = Bar(bars, "AGITAZIONE", RED)
        for b in (p["focus"], p["relax"], p["speed"], p["agit"]):
            b.pack(anchor="w", pady=2)
        p["compass"] = Compass(mid)
        p["compass"].pack(side="right", padx=(8, 0))

        info = tk.Frame(c, bg=CARD)
        info.pack(fill="x", padx=12)
        p["hr"] = lbl(info, "♥ —", fg=RED, font=FONT_B)
        p["hr"].pack(side="left")
        p["extra"] = lbl(info, "", fg=MUTED, font=("Segoe UI", 9))
        p["extra"].pack(side="left", padx=12)

        p["msg"] = tk.Label(c, text="", bg=PANEL, fg=FG, font=FONT_B, wraplength=420, justify="left", anchor="w",
                            padx=10, pady=8)
        p["msg"].pack(fill="x", padx=12, pady=6)

        low = tk.Frame(c, bg=CARD)
        low.pack(fill="x", padx=12, pady=(0, 10))
        p["path"] = PathView(low)
        p["path"].pack(side="left")
        btns = tk.Frame(low, bg=CARD)
        btns.pack(side="left", fill="y", padx=(10, 0))
        ttk.Button(btns, text=f"🎯 Mira  [{self.AIM[i].upper()}]", command=lambda: self.key(self.AIM[i])).pack(fill="x", pady=2)
        ttk.Button(btns, text=f"↻ Ricalibra  [{self.CAL[i]}]", command=lambda: self.key(self.CAL[i])).pack(fill="x", pady=2)
        if self.mode in ("free", "race"):
            ttk.Button(btns, text=f"🏁 Arrivato  [{self.FIN[i].upper()}]", command=lambda: self.key(self.FIN[i])).pack(fill="x", pady=2)
        p["sim"] = tk.Frame(c, bg=CARD)
        p["sim"].pack(fill="x", padx=12, pady=(0, 10))
        return p

    def _build_sim(self, i: int) -> None:
        k = self.SIM_KEYS[i]
        f = self.panels[i]["sim"]
        lbl(f, "SIMULATORE", fg=MUTED, font=("Segoe UI", 8)).grid(row=0, column=0, columnspan=4, sticky="w")
        self.panels[i]["sim_focus"] = ttk.Button(f, text=f"Concentrato [{k['focus'].upper()}]", command=lambda: self.key(k["focus"]))
        self.panels[i]["sim_calm"] = ttk.Button(f, text=f"Calmo [{k['calm'].upper()}]", command=lambda: self.key(k["calm"]))
        self.panels[i]["sim_focus"].grid(row=1, column=0, sticky="ew", padx=1, pady=1)
        self.panels[i]["sim_calm"].grid(row=1, column=1, sticky="ew", padx=1, pady=1)
        ttk.Button(f, text=f"Sì col capo [{k['nod'].upper()}]", command=lambda: self.key(k["nod"])).grid(row=1, column=2, sticky="ew", padx=1, pady=1)
        ttk.Button(f, text=f"Doppio blink [{k['double'].upper()}]", command=lambda: self.key(k["double"])).grid(row=1, column=3, sticky="ew", padx=1, pady=1)
        for col, (key, text) in enumerate(((k["left"], "◀ Testa"), (k["right"], "Testa ▶"), (k["jaw"], "Denti stretti"))):
            b = ttk.Button(f, text=f"{text} [{key.upper()}]")
            b.grid(row=2, column=col, sticky="ew", padx=1, pady=1)
            b.bind("<ButtonPress-1>", lambda e, key=key: self._hold(key, True))
            b.bind("<ButtonRelease-1>", lambda e, key=key: self._hold(key, False))
        lbl(f, "tieni premuto", fg=MUTED, font=("Segoe UI", 8)).grid(row=2, column=3, sticky="w", padx=4)
        for col in range(4):
            f.columnconfigure(col, weight=1)

    def _hold(self, key: str, down: bool) -> None:
        if down:
            self._holds[key] = True
            self._repeat(key)
        else:
            self._holds.pop(key, None)

    def _repeat(self, key: str) -> None:
        if self._holds.get(key):
            self.key(key)
            self.after(300, lambda: self._repeat(key))

    # ---------------------------------------------------------------- input
    def key(self, ch: str) -> None:
        self.bridge.push(ch)

    def _on_key(self, e) -> None:
        ch = (e.char or "").lower()
        if e.keysym == "space":
            ch = " "
        if not ch:
            return
        sim = {v for k in self.SIM_KEYS for v in k.values()}
        if ch in self.GAME_KEYS or ch in sim:
            if ch == "q":
                self.quit_game()
            else:
                self.key(ch)

    def quit_game(self) -> None:
        if self.bridge.phase == "fine":
            self.destroy()
            return
        self.bridge.push("q")
        self.status.config(text="chiusura: fermo gli Ollie e salvo i report...", fg=YELLOW)

    # ---------------------------------------------------------------- aggiornamento
    def refresh(self) -> None:
        if not self.winfo_exists():
            return
        b = self.bridge
        if b.phase == "fine":
            self.status.config(text=("errore: " + b.error) if b.error else "partita finita: report salvati", fg=RED if b.error else GREEN)
            self.after(2500 if not b.error else 1500, lambda: self.winfo_exists() and self.destroy())
            return
        st = b.state or {}
        if b.phase == "gioco":
            self.status.config(text="in gioco", fg=GREEN)
        g = st.get("game")
        if g:
            names = [p["name"] for p in st.get("players", [])]
            if g.get("done"):
                self.gameinfo.config(text="🏆 " + g["summary"], fg=YELLOW)
            elif not g.get("started"):
                self.gameinfo.config(text=f"{g['title']}: parte appena finite le calibrazioni", fg=MUTED)
            elif g["key"] == "zen":
                left = g["live"][0].get("left", 0) if g["live"] else 0
                parts = [f"{n}: {lv['zen_percent']:.0f}% nella fascia" for n, lv in zip(names, g["live"])]
                self.gameinfo.config(text=f"ZEN · {left} s · tieni la velocità nella fascia ·  " + "   ".join(parts), fg=FG)
            elif g["key"] == "endurance":
                parts = [f"{n}: serbatoio {round(lv['fuel'] * 100)}% · {lv['distance_m']:.1f} m" for n, lv in zip(names, g["live"])]
                self.gameinfo.config(text="RESISTENZA DEL FOCUS ·  " + "   ".join(parts), fg=FG)
            elif g["key"] == "race":
                self.gameinfo.config(text="GARA · all'arrivo premi «Arrivato» (Z / X)", fg=FG)
        t = st.get("t")
        if t is None:
            self.race.config(text="")
        elif t < 0:
            self.race.config(text=f"GARA: {int(-t) + 1}…")
        else:
            self.race.config(text=f"⏱ {t:.1f} s")
        for pl in st.get("players", []):
            i = pl["i"]
            if i >= len(self.panels):
                continue
            p = self.panels[i]
            if pl.get("sim") and not self.sim_built[i]:
                self.sim_built[i] = True
                self._build_sim(i)
            p["devices"].config(text=f"fascia: {pl['muse']}\nOllie: {pl['ollie']}   ·   accelera con: "
                                     f"{'concentrazione' if pl.get('mode') == 'focus' else 'calma'}")
            state = "MIRA" if pl["aiming"] else ("PAUSA" if pl["paused"] else "")
            if pl.get("finish"):
                state = f"ARRIVATO {pl['finish']:.2f} s"
            p["state"].config(text=state)
            p["focus"].set(pl["focus"])
            p["relax"].set(pl["relax"])
            p["speed"].set(pl["speed"])
            p["agit"].set(pl["agitation"])
            p["compass"].set(pl["heading"], pl["speed"])
            p["hr"].config(text=f"♥ {round(pl['hr'])}" if pl.get("hr") else "♥ —")
            extra = []
            bat = pl.get("battery")
            if bat:
                extra.append(f"batteria {bat['volts']:.2f} V ({bat['state']})")
            if pl.get("level"):
                extra.append(f"livello {pl['level']}")
            p["extra"].config(text=" · ".join(extra))
            cal = pl.get("calib")
            if cal:
                p["msg"].config(text=f"CALIBRAZIONE{' RAPIDA' if cal.get('quick') else ''} · {cal['title']}: "
                                     f"{cal['instructions']}  ({cal['left']} s)", bg="#3a2f12", fg=YELLOW)
            else:
                p["msg"].config(text=pl.get("message") or "", bg=PANEL, fg=FG)
            p["path"].set(pl.get("path") or [], pl.get("distance") or 0, pl.get("path_source") or "stima")
            sm = pl.get("sim_mode") or {}
            if "sim_focus" in p:
                p["sim_focus"].configure(style="On.TButton" if sm.get("focus") else "TButton")
                p["sim_calm"].configure(style="On.TButton" if sm.get("calm") else "TButton")
        self.after(100, self.refresh)


# ------------------------------------------------------------------------------------------------ modalità comuni
# Le stesse modalità per i due giochi; il "Duello contro l'IA" esiste solo con Overdrive e un giocatore.
MODES = [
    ("free", "Libera", "Guida quanto vuoi: fermi tu la partita."),
    ("race", "Gara", "Conto alla rovescia, poi via: vince il tempo migliore."),
    ("zen", "Zen", "Tieni la velocità dentro la fascia: vince la costanza."),
    ("endurance", "Resistenza del focus", "Il serbatoio si svuota col tempo e più in fretta se ti distrai: "
                                          "quanta strada fai?"),
    ("duel", "Duello contro l'IA", "Corri contro una macchinina guidata dal computer."),
]
DIFFICULTY_LEVELS = [("facile", "Facile"), ("media", "Media"), ("difficile", "Difficile")]
DIFFICULTY_HINTS = {
    "facile": "Parte appena inizia la partita e la velocità segue la concentrazione.",
    "media": "Per partire tieni alta la concentrazione per 2 secondi; se cali troppo a lungo si ferma. "
             "Per cambiare corsia inclina di più la testa.",
    "difficile": "Per partire serve molta concentrazione per 4 secondi; appena cali si ferma. "
                 "Andare forte è dura e la testa va inclinata parecchio.",
}
OVERDRIVE_KEY = {"race": "time_trial"}           # stesso gioco, nome diverso nel motore Overdrive
GAMES = {"ollie": ("🤖", "Telekinetic Ollie", "robot Sphero Ollie, BB-8, SPRK+"),
         "overdrive": ("🏎", "Telekinetic Overdrive", "macchinine Anki Overdrive")}

MUSE_SIM = "simulatore"
MUSE_LSL = "stream LSL (muselsl)"
OLLIE_SIM, OLLIE_NONE = "Ollie finto (simulato)", "nessun robot"
CAR_SIM = "pista simulata"
AI_NONE, AI_SIM = "nessuna", "simulata"


def _mode_title(key: str) -> str:
    return next(t for k, t, _ in MODES if k == key)


def _mode_key(title: str) -> str:
    return next((k for k, t, _ in MODES if t == title), "free")


class Advanced(ttk.Frame):
    """Opzioni avanzate: chiuse all'apertura. Ogni etichetta sta a sinistra del suo comando, sulla stessa riga."""

    def __init__(self, master, app: "App", s: dict) -> None:
        super().__init__(master, padding=(12, 8))
        self.app = app
        from .devices import AUTO
        self.v = {
            "drive": tk.StringVar(value=s.get("drive", "la concentrazione")),
            "speed_ollie": tk.DoubleVar(value=s.get("speed_ollie", 0.35)),
            "speed_overdrive": tk.DoubleVar(value=s.get("speed_overdrive", 0.68)),
            "notch": tk.StringVar(value=str(s.get("notch", 50))),
            "laps": tk.IntVar(value=s.get("laps", 5)),
            "dist": tk.DoubleVar(value=s.get("dist", 0.0)),
            "board": tk.StringVar(value=s.get("board", "muse2")),
            "serial": tk.StringVar(value=s.get("serial", "")),
            "ai": tk.StringVar(value=s.get("ai", AI_SIM)),
            "port": tk.IntVar(value=s.get("port", 8000)),
            "config_file": tk.StringVar(value=s.get("config_file", "")),
        }
        self.flags = {k: tk.BooleanVar(value=s.get(k, d)) for k, d in
                      (("recal", False), ("quick", False), ("voice", True), ("progressive", False), ("phone", True))}
        self.dev = [{"muse": tk.StringVar(value=AUTO), "robot": tk.StringVar(value=AUTO)} for _ in range(2)]

        g = self
        r = 0

        def row_label(text, row, col=0, hint=None):
            ttk.Label(g, text=text).grid(row=row, column=col, sticky="w", pady=3, padx=(0 if col == 0 else 18, 6))
            if hint:
                ttk.Label(g, text=hint, style="Muted.TLabel").grid(row=row, column=col + 2, sticky="w")

        row_label("Accelera con", r)
        ttk.Combobox(g, textvariable=self.v["drive"], values=["la concentrazione", "la calma"], state="readonly",
                     width=18).grid(row=r, column=1, sticky="w")
        row_label("Rete elettrica", r, 2)
        ttk.Combobox(g, textvariable=self.v["notch"], values=["50", "60"], state="readonly", width=5).grid(row=r, column=3, sticky="w")
        ttk.Label(g, text="Hz (Italia ed Europa: 50)", style="Muted.TLabel").grid(row=r, column=4, sticky="w", padx=6)

        r += 1
        row_label("Velocità massima", r)
        sf = tk.Frame(g, bg=PANEL)
        sf.grid(row=r, column=1, columnspan=4, sticky="ew")
        self.speed_scale = ttk.Scale(sf, from_=0.1, to=1.0, command=lambda _v: self._upd_speed())
        self.speed_scale.pack(side="left", fill="x", expand=True)
        self.speed_lbl = ttk.Label(sf, text="", width=6)
        self.speed_lbl.pack(side="left", padx=6)

        r += 1
        self.ollie_row = r
        self.dist_w = [ttk.Label(g, text="Distanza massima"),
                       ttk.Spinbox(g, from_=0, to=50, increment=0.5, textvariable=self.v["dist"], width=6),
                       ttk.Label(g, text="metri dal punto di partenza (0 = nessun limite)", style="Muted.TLabel")]
        self.laps_w = [ttk.Label(g, text="Giri della gara"),
                       ttk.Spinbox(g, from_=1, to=50, textvariable=self.v["laps"], width=6),
                       ttk.Label(g, text="per Gara, Duello e Libera a due", style="Muted.TLabel")]
        for ws in (self.dist_w, self.laps_w):
            ws[0].grid(row=r, column=0, sticky="w", pady=3)
            ws[1].grid(row=r, column=1, sticky="w")
            ws[2].grid(row=r, column=2, columnspan=3, sticky="w", padx=6)

        r += 1
        checks = tk.Frame(g, bg=PANEL)
        checks.grid(row=r, column=0, columnspan=5, sticky="w", pady=(6, 2))
        for k, t in (("recal", "Rifai la calibrazione"), ("quick", "Calibrazione rapida (20 s)"),
                     ("voice", "Telecronaca vocale"), ("progressive", "Allenamento progressivo"),
                     ("phone", "Cruscotto anche sul telefono (codice QR)")):
            ttk.Checkbutton(checks, text=t, variable=self.flags[k]).pack(side="left", padx=(0, 14))

        # dispositivi di ogni giocatore
        r += 1
        df = ttk.LabelFrame(g, text="Dispositivi (automatico = il primo trovato dalla ricerca)", padding=8)
        df.grid(row=r, column=0, columnspan=5, sticky="ew", pady=(8, 4))
        self.dev_rows = []
        for i in range(2):
            name = ttk.Label(df, text=f"Giocatore {i + 1}", foreground=ACCENT2 if i == 0 else BLUE, font=FONT_B)
            name.grid(row=i, column=0, sticky="w", padx=(0, 10), pady=3)
            ml = ttk.Label(df, text="Fascia Muse")
            ml.grid(row=i, column=1, sticky="w")
            mcb = ttk.Combobox(df, textvariable=self.dev[i]["muse"], width=30)
            mcb.grid(row=i, column=2, sticky="ew", padx=6)
            rl = ttk.Label(df, text="Robot")
            rl.grid(row=i, column=3, sticky="w", padx=(10, 0))
            rcb = ttk.Combobox(df, textvariable=self.dev[i]["robot"], width=30)
            rcb.grid(row=i, column=4, sticky="ew", padx=6)
            self.dev_rows.append({"widgets": (name, ml, mcb, rl, rcb), "muse": mcb, "robot": rcb, "robot_lbl": rl})
        self.scan_btn = ttk.Button(df, text="🔍  Cerca", command=self.scan)
        self.scan_btn.grid(row=0, column=5, padx=(6, 0))
        self.ai_w = [ttk.Label(df, text="Avversaria IA"),
                     ttk.Combobox(df, textvariable=self.v["ai"], width=30)]
        self.ai_w[0].grid(row=2, column=3, sticky="w", padx=(10, 0), pady=3)
        self.ai_w[1].grid(row=2, column=4, sticky="ew", padx=6)
        self.dev_hint = ttk.Label(df, text="", style="Muted.TLabel", wraplength=760)
        self.dev_hint.grid(row=3, column=0, columnspan=6, sticky="w", pady=(4, 0))
        df.columnconfigure(2, weight=1)
        df.columnconfigure(4, weight=1)

        r += 1
        self.od_w = [ttk.Label(g, text="Modello del Muse"),
                     ttk.Combobox(g, textvariable=self.v["board"], values=["muse2", "muse_s", "muse2_bled"],
                                  state="readonly", width=12),
                     ttk.Label(g, text="Porta del dongle BLED112"),
                     ttk.Entry(g, textvariable=self.v["serial"], width=10),
                     ttk.Label(g, text="solo con muse2_bled (es. COM3)", style="Muted.TLabel")]
        for col, w in enumerate(self.od_w):
            w.grid(row=r, column=col, sticky="w", pady=3, padx=(18 if col == 2 else 0, 6))
        r += 1
        self.port_w = [ttk.Label(g, text="Porta del cruscotto"),
                       ttk.Spinbox(g, from_=1024, to=65535, textvariable=self.v["port"], width=7)]
        for col, w in enumerate(self.port_w):
            w.grid(row=r, column=col, sticky="w", pady=3)

        r += 1
        ttk.Label(g, text="File di configurazione").grid(row=r, column=0, sticky="w", pady=3)
        cf = tk.Frame(g, bg=PANEL)
        cf.grid(row=r, column=1, columnspan=4, sticky="ew")
        ttk.Entry(cf, textvariable=self.v["config_file"]).pack(side="left", fill="x", expand=True)
        ttk.Button(cf, text="Sfoglia…", command=self._pick_config).pack(side="left", padx=(6, 0))
        g.columnconfigure(4, weight=1)
        self.found = None

    # ---------------------------------------------------------------- aggiornamenti
    def speed_var(self) -> tk.DoubleVar:
        return self.v["speed_ollie" if self.app.game.get() == "ollie" else "speed_overdrive"]

    def _upd_speed(self) -> None:
        self.speed_var().set(round(float(self.speed_scale.get()), 2))
        self.speed_lbl.config(text=f"{round(self.speed_var().get() * 100)}%")

    def refresh(self) -> None:
        """Mostra solo le opzioni che valgono per il gioco e il numero di giocatori scelti."""
        from .devices import AUTO, label
        ollie = self.app.game.get() == "ollie"
        duo = self.app.players.get() == 2
        self.speed_scale.set(self.speed_var().get())
        self._upd_speed()
        for w in self.dist_w:
            w.grid() if ollie else w.grid_remove()
        for w in self.laps_w:
            w.grid_remove() if ollie else w.grid()
        for w in self.od_w + self.port_w:
            w.grid_remove() if ollie else w.grid()
        f = self.found
        muses = [label(a, n) for a, n in (f.muses if f else [])]
        robots = [label(a, n) for a, n in ((f.spheros if ollie else f.cars) if f else [])]
        muse_base = [AUTO, MUSE_SIM] + ([] if ollie or duo else [MUSE_LSL])
        robot_base = [AUTO, OLLIE_SIM, OLLIE_NONE] if ollie else [AUTO, CAR_SIM]
        for i, row in enumerate(self.dev_rows):
            row["muse"].configure(values=muse_base + muses)
            row["robot"].configure(values=robot_base + robots)
            row["robot_lbl"].config(text="Robot" if ollie else "Macchinina")
            for v, base in ((self.dev[i]["muse"], muse_base), (self.dev[i]["robot"], robot_base)):
                if v.get() in (MUSE_SIM, MUSE_LSL, OLLIE_SIM, OLLIE_NONE, CAR_SIM) and v.get() not in base:
                    v.set(AUTO)
            for w in row["widgets"]:
                w.grid() if (i == 0 or duo) else w.grid_remove()
        show_ai = not ollie and not duo
        self.ai_w[1].configure(values=[AI_NONE, AI_SIM] + robots)
        for w in self.ai_w:
            w.grid() if show_ai else w.grid_remove()
        if ollie:
            hint = (WAKE_HINT + " Fascia e robot non devono essere collegati all'app del telefono.")
        else:
            hint = ("Togli le macchinine dal caricatore e mettile sulla pista. L'avversaria IA serve solo per il Duello; "
                    "con la Gara a due ogni giocatore ha la sua macchinina.")
        self.dev_hint.config(text=hint)

    def _pick_config(self) -> None:
        f = filedialog.askopenfilename(title="File di configurazione", filetypes=[("JSON", "*.json"), ("Tutti", "*.*")])
        if f:
            self.v["config_file"].set(f)

    def scan(self) -> None:
        self.scan_btn.state(["disabled"])
        self.app.set_status("🔍 Cerco fasce Muse, robot e macchinine (6 secondi)...", YELLOW)

        def done(found):
            self.scan_btn.state(["!disabled"])
            if found is None:
                self.app.set_status("Ricerca non riuscita: il Bluetooth è acceso?", RED)
                return
            self.found = found
            self.refresh()
            self.app.set_status(f"Trovati: {len(found.muses)} Muse, {len(found.spheros)} robot Sphero, "
                                f"{len(found.cars)} macchinine. Scegli dalle tendine.", GREEN)

        from .devices import scan_all
        run_bg(lambda: asyncio.run(scan_all(6.0)), done=done, name="scan")

    def settings(self) -> dict:
        return {**{k: v.get() for k, v in self.v.items()}, **{k: v.get() for k, v in self.flags.items()}}


# ------------------------------------------------------------------------------------------------ finestra principale
class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"Telekinetic {__version__}")
        self.configure(bg=BG)
        self.settings = load_settings().get("home", {})
        s = self.settings
        self._icons = []
        try:
            ico = tk.PhotoImage(file=str(resource("icona-ollie.png")))
            self._icons.append(ico)
            self.iconphoto(True, ico)
        except tk.TclError:
            pass
        self._style()
        self.game = tk.StringVar(value=s.get("game", "ollie"))
        self.players = tk.IntVar(value=s.get("players", 1))
        self.names = [tk.StringVar(value=n) for n in s.get("names", ["Giocatore 1", "Giocatore 2"])]
        self.mode = tk.StringVar(value=_mode_title(s.get("mode", "free")))
        self.difficulty = tk.StringVar(value=s.get("difficulty", "facile"))
        self.sim = tk.BooleanVar(value=s.get("sim", False))
        self.tutorial_on = s.get("tutorial", True)
        # partita in corso
        self.ollie_thread: threading.Thread | None = None
        self.play_win: OlliePlayWindow | None = None
        self.server = None
        self.server_thread: threading.Thread | None = None
        self.url = ""
        self.lan_url = ""

        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=18, pady=14)
        head = tk.Frame(outer, bg=BG)
        head.pack(fill="x")
        lbl(head, "Telekinetic", font=("Segoe UI Semibold", 22), bg=BG).pack(side="left")
        lbl(head, "guida con la mente", fg=MUTED, bg=BG).pack(side="left", padx=12, pady=(8, 0))
        hist = tk.Label(head, text="📊 Storico e report", fg=ACCENT, bg=BG, font=FONT_B, cursor="hand2")
        hist.pack(side="right", pady=(8, 0))
        hist.bind("<Button-1>", lambda e: self.history_dialog())
        guide = tk.Label(head, text="❓ Come si gioca", fg=ACCENT, bg=BG, font=FONT_B, cursor="hand2")
        guide.pack(side="right", pady=(8, 0), padx=(0, 18))
        guide.bind("<Button-1>", lambda e: self.show_tutorial())

        # 1. gioco
        tiles = tk.Frame(outer, bg=BG)
        tiles.pack(fill="x", pady=(12, 10))
        self.tiles = {}
        for i, (key, (icon, title, sub)) in enumerate(GAMES.items()):
            t = tk.Frame(tiles, bg=CARD, highlightthickness=3, highlightbackground=CARD, cursor="hand2")
            t.pack(side="left", fill="x", expand=True, padx=(0 if i == 0 else 10, 0))
            a = tk.Label(t, text=icon, font=("Segoe UI Emoji", 26), bg=CARD, fg=FG)
            a.pack(side="left", padx=(14, 8), pady=10)
            txt = tk.Frame(t, bg=CARD)
            txt.pack(side="left", pady=10)
            b = tk.Label(txt, text=title, font=FONT_H, bg=CARD, fg=FG, anchor="w")
            b.pack(anchor="w")
            c = tk.Label(txt, text=sub, font=("Segoe UI", 9), bg=CARD, fg=MUTED, anchor="w")
            c.pack(anchor="w")
            for w in (t, a, txt, b, c):
                w.bind("<Button-1>", lambda e, k=key: self.pick_game(k))
            self.tiles[key] = t

        # 2. giocatori, nomi, modalità
        main = card(outer)
        main.configure(bg=PANEL)
        main.pack(fill="x")
        inner = tk.Frame(main, bg=PANEL)
        inner.pack(fill="x", padx=16, pady=14)
        lbl(inner, "Giocatori", bg=PANEL, font=FONT_B).grid(row=0, column=0, sticky="w", pady=4)
        seg = tk.Frame(inner, bg=PANEL)
        seg.grid(row=0, column=1, columnspan=3, sticky="w", padx=10)
        self.seg = {}
        for n, t in ((1, "1 giocatore"), (2, "2 giocatori")):
            b = ttk.Button(seg, text=t, command=lambda n=n: self.pick_players(n))
            b.pack(side="left", padx=(0, 6))
            self.seg[n] = b
        lbl(inner, "Nome", bg=PANEL, font=FONT_B).grid(row=1, column=0, sticky="w", pady=4)
        self.name_entries = []
        for i in range(2):
            e = ttk.Entry(inner, textvariable=self.names[i], width=18, font=FONT_B)
            e.grid(row=1, column=1 + i, sticky="w", padx=10)
            self.name_entries.append(e)
        lbl(inner, "Modalità", bg=PANEL, font=FONT_B).grid(row=2, column=0, sticky="w", pady=4)
        self.mode_cb = ttk.Combobox(inner, textvariable=self.mode, state="readonly", width=24, font=FONT)
        self.mode_cb.grid(row=2, column=1, columnspan=2, sticky="w", padx=10)
        self.mode_cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.mode_desc = lbl(inner, "", fg=MUTED, bg=PANEL, font=("Segoe UI", 9), wraplength=620, justify="left")
        self.mode_desc.grid(row=3, column=1, columnspan=3, sticky="w", padx=10)
        self.diff_lbl = lbl(inner, "Difficoltà", bg=PANEL, font=FONT_B)
        self.diff_lbl.grid(row=4, column=0, sticky="w", pady=(8, 4))
        self.diff_box = tk.Frame(inner, bg=PANEL)
        self.diff_box.grid(row=4, column=1, columnspan=3, sticky="w", padx=10, pady=(8, 4))
        self.diff_btn = {}
        for k, t in DIFFICULTY_LEVELS:
            b = ttk.Button(self.diff_box, text=t, command=lambda k=k: self.pick_difficulty(k))
            b.pack(side="left", padx=(0, 6))
            self.diff_btn[k] = b
        self.diff_desc = lbl(inner, "", fg=MUTED, bg=PANEL, font=("Segoe UI", 9), wraplength=620, justify="left")
        self.diff_desc.grid(row=5, column=1, columnspan=3, sticky="w", padx=10)
        ttk.Checkbutton(inner, text="Senza hardware: fascia e robot simulati", variable=self.sim,
                        command=self.refresh).grid(row=6, column=1, columnspan=3, sticky="w", padx=10, pady=(8, 0))

        # 3. Gioca
        act = tk.Frame(outer, bg=BG)
        act.pack(fill="x", pady=(14, 4))
        self.play_btn = ttk.Button(act, text="▶   GIOCA", style="Big.TButton", command=self.play)
        self.play_btn.pack(side="left")
        self.run_box = tk.Frame(act, bg=BG)
        self.open_btn = ttk.Button(self.run_box, text="🗔  Riapri il gioco", command=self.open_game)
        self.open_btn.pack(side="left", padx=(10, 0))
        ttk.Button(self.run_box, text="■  Fine partita", command=self.stop).pack(side="left", padx=6)
        ttk.Button(self.run_box, text="⛔  STOP", style="Danger.TButton", command=self.estop).pack(side="left")
        self.status = lbl(outer, "", fg=MUTED, bg=BG, font=FONT_B, wraplength=760, justify="left", anchor="w")
        self.status.pack(fill="x", pady=(6, 0))
        self.dev_status = lbl(outer, "", fg=FG, bg=BG, font=("Segoe UI", 9), justify="left", anchor="w")
        self.dev_status.pack(fill="x")
        self.qr_box = tk.Frame(outer, bg=BG)
        self.qr_lbl = tk.Label(self.qr_box, bg="white", cursor="hand2")
        self.qr_lbl.pack(side="left")
        self.qr_lbl.bind("<Button-1>", lambda e: self.open_game())
        lbl(self.qr_box, "Gioca anche dal telefono o dal tablet:\ninquadra il codice (stessa rete Wi-Fi).",
            fg=MUTED, bg=BG, justify="left").pack(side="left", padx=12)

        # 4. opzioni avanzate (chiuse) e registro (chiuso)
        self.adv_btn = tk.Label(outer, text="⚙  Opzioni avanzate…", fg=ACCENT, bg=BG, font=FONT_B, cursor="hand2",
                                anchor="w")
        self.adv_btn.pack(fill="x", pady=(12, 0))
        self.adv_btn.bind("<Button-1>", lambda e: self.toggle_adv())
        self.adv_win = tk.Toplevel(self, bg=PANEL)
        self.adv_win.withdraw()
        self.adv_win.title("Opzioni avanzate")
        self.adv_win.transient(self)
        self.adv_win.protocol("WM_DELETE_WINDOW", self.toggle_adv)
        self.adv = Advanced(self.adv_win, self, s.get("advanced", {}))
        self.adv.pack(fill="both", expand=True)
        foot = tk.Frame(self.adv_win, bg=PANEL)
        foot.pack(fill="x", padx=12, pady=(0, 12))
        ttk.Button(foot, text="Fatto", style="Accent.TButton", command=self.toggle_adv).pack(side="right")
        lbl(foot, "Le scelte valgono dalla prossima partita e restano salvate.", fg=MUTED, bg=PANEL,
            font=("Segoe UI", 9)).pack(side="left")
        self.log_btn = tk.Label(outer, text="", fg=MUTED, bg=BG, font=("Segoe UI", 9), cursor="hand2", anchor="w")
        self.log_btn.pack(fill="x", pady=(8, 0))
        self.log_btn.bind("<Button-1>", lambda e: self.toggle_log())
        self.logf = tk.Frame(outer, bg=BG)
        self.log = tk.Text(self.logf, height=8, bg="#0e1015", fg="#c9cfdc", insertbackground=FG, font=MONO,
                           relief="flat", wrap="word", padx=8, pady=6)
        sb = ttk.Scrollbar(self.logf, command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log.pack(fill="both", expand=True)
        self.log_open = False

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self._labels()
        self._fit()
        self.after(50, self._pump)
        self.after(500, self._watch)
        if self.tutorial_on:
            self.after(400, self.show_tutorial)
        log(f"Telekinetic {__version__}. Dati salvati in {Path.cwd()}")

    # ---------------------------------------------------------------- scelte
    def pick_game(self, key: str) -> None:
        if self.busy():
            return
        self.game.set(key)
        self.refresh()

    def pick_players(self, n: int) -> None:
        if self.busy():
            return
        self.players.set(n)
        self.refresh()

    def modes(self) -> list[str]:
        one_od = self.game.get() == "overdrive" and self.players.get() == 1
        return [t for k, t, _ in MODES if k != "duel" or one_od]

    def refresh(self) -> None:
        for k, t in self.tiles.items():
            on = k == self.game.get()
            t.configure(highlightbackground=ACCENT if on else CARD)
        for n, b in self.seg.items():
            b.configure(style="On.TButton" if n == self.players.get() else "TButton")
        duo = self.players.get() == 2
        self.name_entries[1].grid() if duo else self.name_entries[1].grid_remove()
        values = self.modes()
        self.mode_cb.configure(values=values)
        if self.mode.get() not in values:
            self.mode.set(values[0])
        key = _mode_key(self.mode.get())
        desc = next(d for k, _, d in MODES if k == key)
        if duo and key != "free":
            desc += " A fine partita si vede chi ha vinto."
        if key == "race" and self.game.get() == "ollie":
            desc += " All'arrivo premi «Arrivato»."
        self.mode_desc.config(text=desc)
        overdrive = self.game.get() == "overdrive"
        for w in (self.diff_lbl, self.diff_box, self.diff_desc):
            w.grid() if overdrive else w.grid_remove()
        for k, b in self.diff_btn.items():
            b.configure(style="On.TButton" if k == self.difficulty.get() else "TButton")
        self.diff_desc.config(text=DIFFICULTY_HINTS.get(self.difficulty.get(), ""))
        self.adv.refresh()
        self._devices_preview()
        self._regrow()

    def _devices_preview(self) -> None:
        if self.busy():
            return
        ollie = self.game.get() == "ollie"
        if self.sim.get():
            txt = "Fascia simulata e " + ("Ollie finto" if ollie else "pista simulata") + ": puoi provare subito."
        else:
            thing = "il suo robot Sphero" if ollie else "la sua macchinina Anki"
            txt = ("Accendi la fascia Muse e " + thing.replace("il suo ", "il ").replace("la sua ", "la ")
                   if self.players.get() == 1 else f"Ogni giocatore ha la sua fascia Muse e {thing}")
            txt += ": Gioca li cerca e li collega da solo."
        self.set_status(txt, MUTED)
        self.dev_status.config(text="")

    def _labels(self) -> None:
        self.log_btn.config(text=("▾  Nascondi il registro" if self.log_open else "▸  Registro dei messaggi"))

    def toggle_adv(self) -> None:
        w = self.adv_win
        if w.state() == "withdrawn":
            self.adv.refresh()
            w.update_idletasks()
            x = self.winfo_rootx() + 30
            y = self.winfo_rooty() + 60
            w.geometry(f"+{x}+{y}")
            w.deiconify()
            w.lift()
            w.focus_set()
        else:
            w.withdraw()
            self.save()
            self.refresh()

    def toggle_log(self) -> None:
        self.log_open = not self.log_open
        if self.log_open:
            self.logf.pack(fill="both", expand=True, pady=(4, 0))
            self.log.see("end")
        else:
            self.logf.pack_forget()
        self._labels()
        self._regrow()

    def set_status(self, text: str, color: str = MUTED) -> None:
        self.status.config(text=text, fg=color)

    # ---------------------------------------------------------------- Gioca
    def busy(self) -> bool:
        return bool((self.ollie_thread and self.ollie_thread.is_alive()) or
                    (self.server_thread and self.server_thread.is_alive()))

    def player_names(self) -> list[str] | None:
        n = self.players.get()
        names = [(self.names[i].get().strip() or f"Giocatore {i + 1}") for i in range(n)]
        if len(set(n.lower() for n in names)) < len(names):
            messagebox.showwarning("Nomi", "I due giocatori devono avere nomi diversi: calibrazioni e storico sono per nome.",
                                   parent=self)
            return None
        return names

    def play(self) -> None:
        if self.busy():
            self.open_game()
            return
        names = self.player_names()
        if not names:
            return
        self.save()
        self.play_btn.state(["disabled"])
        n = len(names)
        ollie = self.game.get() == "ollie"
        from .devices import AUTO
        muse_ch = [self.adv.dev[i]["muse"].get() for i in range(n)]
        robot_ch = [self.adv.dev[i]["robot"].get() for i in range(n)]
        if self.sim.get():
            muse_ch = [MUSE_SIM] * n
            robot_ch = [OLLIE_SIM if ollie else CAR_SIM] * n
        ai = self.adv.v["ai"].get()
        need_scan = AUTO in muse_ch + robot_ch
        if need_scan:
            self.set_status("🔍 Cerco le fasce Muse e " + ("i robot..." if ollie else "le macchinine..."), YELLOW)

            def work():
                from .devices import scan_all
                return asyncio.run(scan_all(6.0))

            def done(found):
                if found is None:
                    self.play_btn.state(["!disabled"])
                    self.set_status("La ricerca Bluetooth non è riuscita: il Bluetooth del PC è acceso?", RED)
                    if messagebox.askyesno("Bluetooth", "La ricerca Bluetooth non è riuscita.\n\nGioco col simulatore?",
                                           parent=self):
                        self.sim.set(True)
                        self.refresh()
                        self.play()
                    return
                self.adv.found = found
                self.adv.refresh()
                self._resolve(names, muse_ch, robot_ch, ai, found)

            run_bg(work, done=done, name="scan")
        else:
            from .devices import Found
            self._resolve(names, muse_ch, robot_ch, ai, Found())

    def _resolve(self, names, muse_ch, robot_ch, ai, found) -> None:
        from .devices import assign
        ollie = self.game.get() == "ollie"
        muses = assign(muse_ch, found.muses, {MUSE_SIM: "sim", MUSE_LSL: "lsl"})
        robots = assign(robot_ch, found.spheros if ollie else found.cars,
                        {OLLIE_SIM: "fake", OLLIE_NONE: "none", CAR_SIM: "sim"})
        thing = "robot" if ollie else "macchinina"
        missing = []
        for i, name in enumerate(names):
            if muses[i] is None:
                missing.append(f"la fascia Muse di {name}")
            if robots[i] is None:
                missing.append(f"{'il robot' if ollie else 'la macchinina'} di {name}")
        if missing:
            tips = ("Accendi la fascia (non deve essere collegata all'app del telefono)"
                    + (". " + WAKE_HINT if ollie else " e togli la macchinina dal caricatore."))
            ans = messagebox.askyesnocancel(
                "Dispositivi non trovati",
                "Non ho trovato " + ", ".join(missing) + ".\n\n" + tips + "\n\n"
                "Sì = gioca col simulatore al posto di ciò che manca\nNo = cerca di nuovo\nAnnulla = torna indietro",
                parent=self)
            if ans is None:
                self.play_btn.state(["!disabled"])
                self._devices_preview()
                return
            if ans is False:
                self.play_btn.state(["!disabled"])
                self.play()
                return
            muses = [m or "sim" for m in muses]
            robots = [r or ("fake" if ollie else "sim") for r in robots]
        names_of = {a: n for a, n in found.muses + found.spheros + found.cars}

        def nice(v, kind):
            if v in ("sim", "fake"):
                return "simulato" if kind == "robot" else "simulata"
            if v == "none":
                return "nessuno"
            if v == "lsl":
                return "stream LSL"
            return names_of.get(v, v)

        lines = [f"{name}:  fascia {nice(muses[i], 'fascia')}  ·  {thing} {nice(robots[i], thing)}"
                 for i, name in enumerate(names)]
        self.dev_status.config(text="\n".join(lines))
        for line in lines:
            log(line)
        ai_spec = ""
        if not ollie and _mode_key(self.mode.get()) == "duel":
            from .devices import address_of
            if ai == AI_SIM:
                ai_spec = "sim"
            elif ai != AI_NONE:
                ai_spec = "ble:" + address_of(ai)
            else:
                spare = [a for a, _ in found.cars if a not in robots]
                ai_spec = f"ble:{spare[0]}" if spare else "sim"
        try:
            if ollie:
                self._start_ollie(names, muses, robots)
            else:
                self._start_overdrive(names, muses, robots, ai_spec)
        except Exception as exc:  # noqa: BLE001
            log(traceback.format_exc())
            self.play_btn.state(["!disabled"])
            self.set_status(f"Avvio non riuscito: {exc}", RED)
            messagebox.showerror("Avvio non riuscito", str(exc), parent=self)

    # ---------------------------------------------------------------- Ollie
    def _start_ollie(self, names, muses, robots) -> None:
        from .ollie.config import Config, PlayerConfig
        from .ollie.gui_runner import GuiBridge, start_game_thread
        a = self.adv
        cfg = Config.load(a.v["config_file"].get().strip() or None)
        cfg.players = [PlayerConfig(name=n, muse=muses[i], ollie=robots[i]) for i, n in enumerate(names)]
        cfg.drive.max_speed = max(0.05, min(1.0, a.v["speed_ollie"].get()))
        cfg.drive.mode = "calm" if a.v["drive"].get() == "la calma" else "focus"
        cfg.drive.game_mode = _mode_key(self.mode.get())
        cfg.muse.notch_hz = float(a.v["notch"].get())
        cfg.drive.quick_calibration = cfg.drive.quick_calibration or a.flags["quick"].get()
        cfg.drive.voice = cfg.drive.voice or a.flags["voice"].get()
        cfg.drive.progressive = cfg.drive.progressive or a.flags["progressive"].get()
        try:
            if a.v["dist"].get() > 0:
                cfg.drive.max_distance_m = float(a.v["dist"].get())
        except tk.TclError:
            pass
        web_port = 8077 if a.flags["phone"].get() else None
        bridge = GuiBridge(cfg)
        self.set_status("Collego le fasce e i robot: la finestra di gioco si apre da sola.", YELLOW)
        self.play_win = OlliePlayWindow(self, bridge, names, web_port, mode=cfg.drive.game_mode)
        self.ollie_thread = start_game_thread(cfg, bridge, log, recalibrate=a.flags["recal"].get(), web_port=web_port,
                                              on_end=lambda: in_ui(self._ended, bridge))
        self.run_box.pack(side="left")

    def _ended(self, bridge=None) -> None:
        self.play_win = None          # la finestra di gioco mostra il risultato ancora un attimo e si chiude da sola
        self.play_btn.state(["!disabled"])
        self.run_box.pack_forget()
        self.qr_box.pack_forget()
        self.adv.flags["recal"].set(False)
        err = getattr(bridge, "error", None) if bridge else None
        if err:
            self.set_status(f"La partita non è partita: {err}", RED)
            if messagebox.askyesno("Telekinetic Ollie", f"{err}\n\nProvo col simulatore?", parent=self):
                self.sim.set(True)
                self.refresh()
                self.play()
        else:
            self.set_status("Partita finita: i report sono in «📊 Storico e report».", GREEN)

    # ---------------------------------------------------------------- Overdrive
    def _start_overdrive(self, names, muses, robots, ai_spec) -> None:
        import uvicorn

        from .overdrive.config import Config
        from .overdrive.game.engine import Engine
        from .overdrive.web.server import create_app
        a = self.adv
        cfg = Config.load(a.v["config_file"].get().strip() or None)

        def set_devices(c, muse, car):
            if muse in ("sim", "lsl"):
                c.muse.source, c.muse.mac_address = muse, ""
            else:
                c.muse.source, c.muse.mac_address = "brainflow", muse
            if car == "sim":
                c.car.source, c.car.address = "sim", ""
            else:
                c.car.source, c.car.address = "ble", car

        set_devices(cfg, muses[0], robots[0])
        cfg.muse.board = a.v["board"].get()
        if a.v["serial"].get().strip():
            cfg.muse.serial_port = a.v["serial"].get().strip()
        cfg.muse.notch_hz = float(a.v["notch"].get())
        frac = max(0.05, min(1.0, a.v["speed_overdrive"].get()))
        cfg.control.max_speed = int(cfg.control.min_speed + frac * (cfg.control.hard_speed_cap - cfg.control.min_speed))
        cfg.control.drive_with = "calm" if a.v["drive"].get() == "la calma" else "focus"
        cfg.control.difficulty = self.difficulty.get()
        cfg.game.progressive = cfg.game.progressive or a.flags["progressive"].get()
        cfg.game.laps = int(a.v["laps"].get() or 5)
        cfg.car.ai_car = ai_spec
        cfg.web.port = int(a.v["port"].get())
        phone = a.flags["phone"].get()
        cfg.web.host = "0.0.0.0" if phone else "127.0.0.1"
        mode = _mode_key(self.mode.get())
        params = {"modalita": OVERDRIVE_KEY.get(mode, mode), "giri": cfg.game.laps, "accelera": cfg.control.drive_with,
                  "difficolta": cfg.control.difficulty, "voce": int(a.flags["voice"].get()), "rapida": int(a.flags["quick"].get())}
        if a.flags["recal"].get():
            params["calibra"] = 1
        if len(names) == 2:
            from .overdrive.game.duo import Duo, check_devices
            from .overdrive.web.server import create_duo_app
            cfg.car.ai_car = ""
            cfg2 = cfg.for_player2()
            set_devices(cfg2, muses[1], robots[1])
            problems = check_devices(cfg, cfg2)
            if problems:
                raise RuntimeError("\n\n".join(problems))
            app = create_duo_app(Duo(cfg, cfg2))
            params.update(nome1=names[0], nome2=names[1])
        else:
            app = create_app(Engine(cfg))
            params["nome"] = names[0]
        from urllib.parse import urlencode
        from .paths import lan_ip
        q = "?" + urlencode(params)
        self.url = f"http://localhost:{cfg.web.port}/{q}"
        self.lan_url = f"http://{lan_ip()}:{cfg.web.port}/{q}" if phone else ""
        self.server = uvicorn.Server(uvicorn.Config(app, host=cfg.web.host, port=cfg.web.port, log_level="warning",
                                                    log_config=None, ws="auto"))
        server = self.server

        def work():
            server.run()
            log("Overdrive: motore fermato.")

        self.set_status("Collego la fascia e " + ("le macchinine" if len(names) == 2 or ai_spec else "la macchinina")
                        + ": il gioco si apre da solo.", YELLOW)
        self.server_thread = run_bg(work, name="overdrive-server")
        self.run_box.pack(side="left")
        self._open_when_ready(server, time.monotonic())

    def _open_when_ready(self, server, t0: float) -> None:
        if getattr(server, "started", False):
            self.set_status("In gioco! Calibra (la prima volta), poi premi Via nella finestra del gioco.", GREEN)
            self.open_game()
            if self.lan_url:
                qr = qr_image(self, self.lan_url, 110)
                if qr is not None:
                    self._qr = qr
                    self.qr_lbl.config(image=qr)
                    self.qr_box.pack(fill="x", pady=(8, 0), after=self.dev_status)
                    self._regrow()
                    log(f"Dal telefono (stessa Wi-Fi): inquadra il codice QR oppure apri {self.lan_url}")
        elif self.server_thread and self.server_thread.is_alive() and time.monotonic() - t0 < 90:
            self.after(300, lambda: self._open_when_ready(server, t0))

    def open_game(self) -> None:
        if self.ollie_thread and self.ollie_thread.is_alive() and self.play_win is not None and self.play_win.winfo_exists():
            self.play_win.deiconify()
            self.play_win.lift()
        elif self.url and self.server_thread and self.server_thread.is_alive():
            open_app_window(self.url)

    def stop(self) -> None:
        if self.ollie_thread and self.ollie_thread.is_alive() and self.play_win is not None and self.play_win.winfo_exists():
            self.play_win.quit_game()
        if self.server is not None:
            log("Overdrive: fermo il motore e le macchinine...")
            self.server.should_exit = True

    def estop(self) -> None:
        if self.ollie_thread and self.ollie_thread.is_alive() and self.play_win is not None and self.play_win.winfo_exists():
            self.play_win.key(" ")
            return
        if not self.url:
            return
        port = int(self.adv.v["port"].get())

        def work():
            import urllib.request
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/estop", data=b"", method="POST")
            urllib.request.urlopen(req, timeout=3).read()
            log("STOP: macchinine fermate.")

        run_bg(work, name="estop")

    def _watch(self) -> None:
        """Rimette la finestra a riposo quando il motore Overdrive si ferma."""
        if self.server is not None and not (self.server_thread and self.server_thread.is_alive()):
            started = getattr(self.server, "started", False)
            self.server = None
            self.url = self.lan_url = ""
            self.play_btn.state(["!disabled"])
            self.run_box.pack_forget()
            self.qr_box.pack_forget()
            self.adv.flags["recal"].set(False)
            if started:
                self.set_status("Partita finita: storico e report sono in «📊 Storico e report».", GREEN)
            else:
                self.set_status("Il gioco non è partito: apri «Registro dei messaggi» qui sotto per i dettagli.", RED)
                if not self.log_open:
                    self.toggle_log()
        self.after(500, self._watch)

    # ---------------------------------------------------------------- storico
    def history_dialog(self) -> None:
        HistoryDialog(self)

    def show_tutorial(self) -> None:
        w = getattr(self, "_tutorial", None)
        if w is not None and w.winfo_exists():
            w.lift()
            return
        self._tutorial = Tutorial(self)

    # ---------------------------------------------------------------- finestra
    def _fit(self) -> None:
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(max(self.winfo_reqwidth() + 20, int(760 * ui_scale(self))), int(sw * 0.95))
        h = min(self.winfo_reqheight() + 10, int(sh * 0.9))
        self.minsize(min(w, int(sw * 0.95)), min(h, int(sh * 0.9)))
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 4)}")

    def _regrow(self) -> None:
        for ms in (60, 300, 900):          # il ricalcolo delle misure può arrivare in ritardo col motore acceso
            self.after(ms, self.grow)

    def grow(self) -> None:
        """Adatta l'altezza al contenuto (opzioni avanzate e registro aperti o chiusi)."""
        self.update_idletasks()
        sh = self.winfo_screenheight()
        h = min(self.winfo_reqheight() + 10, int(sh * 0.92))
        w = max(self.winfo_width(), min(self.winfo_reqwidth() + 20, int(self.winfo_screenwidth() * 0.95)))
        self.minsize(self.minsize()[0], min(h, int(sh * 0.92)))
        self.geometry(f"{w}x{h}")

    def _style(self) -> None:
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure(".", background=PANEL, foreground=FG, fieldbackground=CARD, bordercolor=LINE, lightcolor=PANEL,
                     darkcolor=PANEL, troughcolor=CARD, focuscolor=ACCENT, font=FONT, insertcolor=FG,
                     selectbackground=ACCENT, selectforeground="white", arrowcolor=FG)
        st.configure("TFrame", background=PANEL)
        st.configure("TLabelframe", background=PANEL, bordercolor=LINE, relief="solid")
        st.configure("TLabelframe.Label", background=PANEL, foreground=ACCENT, font=FONT_B)
        st.configure("TLabel", background=PANEL, foreground=FG)
        st.configure("Muted.TLabel", foreground=MUTED, font=("Segoe UI", 9))
        st.configure("TButton", background=CARD, foreground=FG, padding=(12, 6), borderwidth=1, focusthickness=0)
        st.map("TButton", background=[("disabled", PANEL), ("pressed", LINE), ("active", "#2e3341")],
               foreground=[("disabled", "#555b6b")])
        st.configure("Accent.TButton", background=ACCENT, foreground="white", font=FONT_B)
        st.map("Accent.TButton", background=[("disabled", "#3a4366"), ("pressed", "#5571e0"), ("active", "#819dff")])
        st.configure("Big.TButton", background=GREEN, foreground="#0b1a12", font=("Segoe UI Semibold", 16), padding=(34, 12))
        st.map("Big.TButton", background=[("disabled", "#2c5a42"), ("pressed", "#3cb878"), ("active", "#6be0a0")])
        st.configure("Danger.TButton", background="#5a2430", foreground="#ffd5da")
        st.map("Danger.TButton", background=[("disabled", PANEL), ("active", "#7a2f3d")])
        st.configure("On.TButton", background=ACCENT, foreground="white", font=FONT_B)
        st.map("On.TButton", background=[("active", "#819dff")])
        st.configure("TCheckbutton", background=PANEL, foreground=FG)
        st.map("TCheckbutton", background=[("active", PANEL)], indicatorcolor=[("selected", ACCENT), ("!selected", CARD)])
        st.configure("TEntry", fieldbackground=CARD, foreground=FG, padding=4)
        st.configure("TSpinbox", fieldbackground=CARD, foreground=FG, padding=3)
        st.configure("TCombobox", fieldbackground=CARD, foreground=FG, padding=3)
        st.map("TCombobox", fieldbackground=[("readonly", CARD)], foreground=[("readonly", FG)])
        st.configure("Horizontal.TScale", background=ACCENT, troughcolor=CARD)
        self.option_add("*TCombobox*Listbox.background", CARD)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)

    def _pump(self) -> None:
        chunks = []
        try:
            while True:
                chunks.append(LOGQ.get_nowait())
        except queue.Empty:
            pass
        if chunks:
            self.log.insert("end", "".join(chunks))
            if int(self.log.index("end-1c").split(".")[0]) > 3000:
                self.log.delete("1.0", "1000.0")
            self.log.see("end")
        try:
            while True:
                fn, args = CALLQ.get_nowait()
                try:
                    fn(*args)
                except Exception:  # noqa: BLE001
                    log(traceback.format_exc())
        except queue.Empty:
            pass
        self.after(50, self._pump)

    def pick_difficulty(self, key: str) -> None:
        self.difficulty.set(key)
        self.refresh()
        self.save()

    def save(self) -> None:
        self.settings = {"game": self.game.get(), "players": self.players.get(),
                         "names": [v.get() for v in self.names], "mode": _mode_key(self.mode.get()),
                         "difficulty": self.difficulty.get(), "sim": self.sim.get(), "advanced": self.adv.settings(), "tutorial": self.tutorial_on}
        data = load_settings()
        data["home"] = self.settings
        save_settings(data)

    def close(self) -> None:
        if self.busy():
            if not messagebox.askyesno("Esci", "C'è una partita in corso.\nLa fermo, salvo i report ed esco?", parent=self):
                return
            self.stop()
            self._wait_close(time.monotonic())
            return
        self.save()
        self.destroy()

    def _wait_close(self, t0: float) -> None:
        if self.busy() and time.monotonic() - t0 < 15:
            self.after(200, lambda: self._wait_close(t0))
            return
        self.save()
        self.destroy()


# ------------------------------------------------------------------------------------------------ storico e report
class HistoryDialog(tk.Toplevel):
    def __init__(self, app: App) -> None:
        super().__init__(app, bg=PANEL)
        self.app = app
        self.title("Storico e report")
        self.transient(app)
        ollie = app.game.get() == "ollie"
        f = tk.Frame(self, bg=PANEL)
        f.pack(fill="both", expand=True, padx=16, pady=14)
        lbl(f, GAMES[app.game.get()][1], font=FONT_H, bg=PANEL).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(f, text="Giocatore").grid(row=1, column=0, sticky="w", pady=(10, 4))
        self.name = tk.StringVar(value=app.names[0].get())
        ttk.Combobox(f, textvariable=self.name, values=[v.get() for v in app.names], width=20).grid(
            row=1, column=1, sticky="w", padx=8, pady=(10, 4))
        b = tk.Frame(f, bg=PANEL)
        b.grid(row=2, column=0, columnspan=4, sticky="w", pady=6)
        ttk.Button(b, text="Storico del giocatore", command=self.history).pack(side="left")
        if ollie:
            ttk.Button(b, text="Ultimo report", command=lambda: self._ollie(["report", "ultimo", "--apri"])).pack(side="left", padx=6)
            ttk.Button(b, text="Classifiche", command=lambda: self._ollie(["classifica", "--apri"])).pack(side="left")
        else:
            ttk.Label(f, text="Report e classifiche di Overdrive sono anche nel gioco, nelle schede Report e Storico.",
                      style="Muted.TLabel").grid(row=3, column=0, columnspan=4, sticky="w")
        c = tk.Frame(f, bg=PANEL)
        c.grid(row=4, column=0, columnspan=4, sticky="w", pady=(14, 0))
        ttk.Button(c, text="Backup…", command=self.backup).pack(side="left")
        ttk.Button(c, text="Ripristina…", command=self.restore).pack(side="left", padx=6)
        ttk.Button(c, text="📁 Apri la cartella dei dati", command=self.open_data).pack(side="left")

    def _ollie(self, args: list[str]) -> None:
        from .ollie.cli import main as ollie_main
        log(f"$ telekinetic ollie {' '.join(args)}")
        run_bg(ollie_main, args, name="ollie-cli")

    def _overdrive(self, args: list[str]) -> None:
        from .overdrive.cli import main as overdrive_main
        log(f"$ telekinetic overdrive {' '.join(args)}")
        run_bg(overdrive_main, args, name="overdrive-cli")

    def _od_data(self) -> str:
        from .overdrive.config import Config
        try:
            return Config.load(self.app.adv.v["config_file"].get().strip() or None).data_dir
        except Exception:  # noqa: BLE001
            return Config().data_dir

    def history(self) -> None:
        name = self.name.get().strip()
        if self.app.game.get() == "ollie":
            self._ollie(["storico", name, "--apri"] if name else ["storico"])
        elif name:
            self._overdrive(["storico", name, "--data", self._od_data()])
            if not self.app.log_open:
                self.app.toggle_log()

    def backup(self) -> None:
        from datetime import date
        game = self.app.game.get()
        f = filedialog.asksaveasfilename(parent=self, title="Salva il backup", defaultextension=".zip",
                                         initialfile=f"telekinetic-{game}-backup-{date.today()}.zip",
                                         filetypes=[("Zip", "*.zip")])
        if f:
            self._ollie(["backup", f]) if game == "ollie" else self._overdrive(["backup", f, "--data", self._od_data()])

    def restore(self) -> None:
        game = self.app.game.get()
        f = filedialog.askopenfilename(parent=self, title="Ripristina un backup", filetypes=[("Zip", "*.zip")])
        if f:
            self._ollie(["ripristina", f]) if game == "ollie" else self._overdrive(["ripristina", f, "--data", self._od_data()])

    def open_data(self) -> None:
        if self.app.game.get() == "ollie":
            from .ollie.config import Config
            p = Path(Config().sessions_dir)
        else:
            p = Path(self._od_data())
        p.mkdir(parents=True, exist_ok=True)
        open_path(p.resolve())


# ------------------------------------------------------------------------------------------------ guida a slide
SLIDES = [
    ("👋", "Benvenuto in Telekinetic", "Guidi con la mente: la fascia Muse legge concentrazione, calma e piccoli gesti.", [
        "Ti servono una fascia Muse (Muse 2 o Muse 2016) e un robot Sphero Ollie, BB-8 o SPRK+, "
        "oppure una macchinina Anki Overdrive.",
        "Senza hardware? Spunta «Senza hardware» e prova col simulatore.",
        "Per giocare: scegli il gioco, 1 o 2 giocatori, la modalità e premi ▶ GIOCA. "
        "Fascia e robot vengono cercati e collegati da soli.",
    ]),
    ("🎯", "La calibrazione", "La prima volta il programma impara i tuoi segnali; poi la ricorda per nome.", [
        "Relax a occhi aperti: guarda un punto fisso e respira lentamente.",
        "Occhi chiusi, rilassato, finché non senti il segnale.",
        "Concentrazione: conta a mente all'indietro da 1000 togliendo 7.",
        "Doppio battito di ciglia deciso ogni 2 secondi.",
        "Stringi i denti per un secondo, poi rilassa.",
        "Inclina la testa verso la spalla sinistra, poi verso la destra.",
        "In «Opzioni avanzate» puoi rifarla o scegliere la calibrazione rapida (20 s).",
    ]),
    ("🤖", "Ollie: guida con la mente", "I comandi della fascia per il robot Sphero.", [
        "Concentrazione → velocità (oppure la calma, se scegli «accelera con la calma»).",
        "Testa inclinata a destra o a sinistra → sterza.",
        "Denti stretti → freno.",
        "Sì col capo → scatto.",
        "Doppio blink → giravolta.",
        "Il colore dell'Ollie va dal verde (calmo) al rosso (agitato).",
    ]),
    ("🧭", "Ollie: la mira", "Prima di partire, dì all'Ollie dov'è «avanti».", [
        "Premi «Mira» (tasto A per il giocatore 1, B per il giocatore 2): l'Ollie si ferma e accende la luce di coda.",
        "Inclina la testa finché la luce di coda guarda verso di te.",
        "Premi di nuovo «Mira»: da adesso «avanti» è lontano da te.",
    ]),
    ("⌨", "Ollie: i tasti della partita", "Valgono sia nella finestra di gioco sia da riga di comando.", [
        "SPAZIO ferma o fa ripartire tutti.",
        "A / B mira del giocatore 1 / 2;  1 / 2 rifà la calibrazione.",
        "C fa partire la gara a tempo;  Z / X «arrivato» del giocatore 1 / 2.",
        "Q esce e salva i report.",
        "Simulatore, giocatore 1: T concentrato · G calmo · F / H testa · Y denti · V sì · R doppio blink.",
        "Simulatore, giocatore 2: I concentrato · K calmo · U / O testa · L denti · M sì · P doppio blink.",
    ]),
    ("🏎", "Overdrive: guida con la mente", "I comandi della fascia per la macchinina Anki.", [
        "Concentrazione ↑ → accelera;  calma ↑ → rallenta (al contrario se scegli «accelera con la calma»).",
        "Testa inclinata a sinistra o a destra → cambio corsia.",
        "Doppio blink → turbo: consuma l'energia che accumuli restando calmo.",
        "Mascella serrata → frenata d'emergenza; tenuta a lungo → inversione a U.",
        "Occhi chiusi → cruise control: mantiene la velocità per un tempo limitato.",
        "Battito sopra il tuo solito per qualche secondo → penalità «slittamento».",
        "Segnale perso o elettrodi staccati → la macchinina rallenta e si ferma da sola.",
        "Difficoltà Media e Difficile: per partire tieni alta la concentrazione per qualche secondo; se cali, si spegne.",
    ]),
    ("📊", "Overdrive: il cruscotto", "Si apre da solo quando premi ▶ GIOCA.", [
        "Schede: Gara (partenza e giri), Calibrazione, Report, Storico e, col simulatore, Simulatore.",
        "Esc o il pulsante STOP fermano subito le macchinine.",
        "Con due giocatori c'è la pagina comune della gara a due; ognuno ha anche la sua dashboard completa.",
        "Inquadra il codice QR per usare il cruscotto dal telefono (stessa rete Wi-Fi).",
    ]),
    ("🏁", "Le modalità", "Le stesse nei due giochi. Con due giocatori alla fine si sa chi ha vinto.", [
        "Libera: guidi quanto vuoi.",
        "Gara: vince il tempo migliore. Con Ollie premi «Arrivato» al traguardo; con Overdrive conta i giri.",
        "Zen: tieni la velocità dentro la fascia; vince la costanza.",
        "Resistenza del focus: il serbatoio si svuota, più in fretta se ti distrai; vince chi fa più strada.",
        "Duello contro l'IA: solo Overdrive con un giocatore.",
    ]),
    ("⛔", "Sicurezza", "Pochi consigli prima di partire.", [
        "STOP (o SPAZIO con Ollie, Esc con Overdrive) ferma subito robot e macchinine.",
        "Gioca sul pavimento, lontano da scale, animali e oggetti fragili.",
        "Telekinetic non è un dispositivo medico.",
    ]),
]


class Tutorial(tk.Toplevel):
    """Guida iniziale a slide sui comandi di Ollie e Overdrive. Si disattiva con «Non mostrare all'avvio»."""

    def __init__(self, app: "App") -> None:
        super().__init__(app, bg=BG)
        self.app = app
        self.title("Come si gioca")
        self.transient(app)
        self.i = 0
        k = ui_scale(self)
        self.body = tk.Frame(self, bg=PANEL, width=int(680 * k), height=int(400 * k))
        self.body.pack(fill="both", expand=True, padx=16, pady=(16, 8))
        self.body.pack_propagate(False)
        self.icon = tk.Label(self.body, bg=PANEL, fg=FG, font=("Segoe UI Emoji", 34))
        self.icon.pack(anchor="w", padx=22, pady=(16, 0))
        self.head = lbl(self.body, "", font=("Segoe UI Semibold", 18), bg=PANEL, anchor="w")
        self.head.pack(fill="x", padx=22)
        self.sub = lbl(self.body, "", fg=MUTED, bg=PANEL, anchor="w", justify="left", wraplength=int(630 * k))
        self.sub.pack(fill="x", padx=22, pady=(2, 10))
        self.items = tk.Frame(self.body, bg=PANEL)
        self.items.pack(fill="both", expand=True, padx=22)
        nav = tk.Frame(self, bg=BG)
        nav.pack(fill="x", padx=16, pady=(0, 14))
        self.show = tk.BooleanVar(value=app.tutorial_on)
        tk.Checkbutton(nav, text="Mostra all'avvio", variable=self.show, command=self._save, bg=BG, fg=MUTED,
                       selectcolor=CARD, activebackground=BG, activeforeground=FG, font=("Segoe UI", 9)).pack(side="left")
        self.dots = tk.Label(nav, bg=BG, fg=MUTED, font=("Segoe UI", 12))
        self.dots.pack(side="left", expand=True)
        self.next_b = ttk.Button(nav, text="Avanti  ▶", style="Accent.TButton", command=self.next)
        self.next_b.pack(side="right")
        self.prev_b = ttk.Button(nav, text="◀  Indietro", command=self.prev)
        self.prev_b.pack(side="right", padx=6)
        ttk.Button(nav, text="Salta", command=self.close).pack(side="right", padx=(0, 12))
        for key, fn in (("<Right>", self.next), ("<Left>", self.prev), ("<Return>", self.next), ("<Escape>", self.close)):
            self.bind(key, lambda e, fn=fn: fn())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.render()
        self.update_idletasks()
        x = app.winfo_rootx() + max(0, (app.winfo_width() - self.winfo_width()) // 2)
        y = app.winfo_rooty() + 40
        self.geometry(f"+{x}+{y}")
        self.grab_set()
        self.focus_force()

    def render(self) -> None:
        icon, head, sub, items = SLIDES[self.i]
        self.icon.config(text=icon)
        self.head.config(text=head)
        self.sub.config(text=sub)
        for w in self.items.winfo_children():
            w.destroy()
        k = ui_scale(self)
        for it in items:
            row = tk.Frame(self.items, bg=PANEL)
            row.pack(fill="x", pady=2)
            tk.Label(row, text="•", bg=PANEL, fg=ACCENT, font=FONT_B).pack(side="left", anchor="n")
            lbl(row, it, bg=PANEL, justify="left", anchor="w", wraplength=int(610 * k)).pack(side="left", fill="x", padx=6)
        self.dots.config(text="  ".join("●" if j == self.i else "○" for j in range(len(SLIDES))))
        last = self.i == len(SLIDES) - 1
        self.next_b.config(text="Inizia a giocare  ✓" if last else "Avanti  ▶")
        self.prev_b.state(["disabled"] if self.i == 0 else ["!disabled"])

    def next(self) -> None:
        if self.i == len(SLIDES) - 1:
            self.close()
        else:
            self.i += 1
            self.render()

    def prev(self) -> None:
        if self.i > 0:
            self.i -= 1
            self.render()

    def _save(self) -> None:
        self.app.tutorial_on = self.show.get()
        self.app.save()

    def close(self) -> None:
        self._save()
        self.grab_release()
        self.destroy()


def main() -> None:
    os.chdir(data_home())
    sys.stdout = _QueueStream(sys.stdout)
    sys.stderr = _QueueStream(sys.stderr)
    handler = _QueueLogHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for noisy in ("bleak", "asyncio", "uvicorn.access", "websockets", "comtypes"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Telekinetic.Suite")
        except Exception:  # noqa: BLE001
            pass
    app = App()
    app.mainloop()
