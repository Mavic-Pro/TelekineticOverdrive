"""Report di fine partita e storico per persona.

Ogni postazione registra 10 campioni al secondo (mente, battito, velocità, agitazione, comandi).
All'uscita dal programma ogni giocatore riceve una cartella in ``sessioni/``::

    sessioni/20261201-181500_mattia/
        report.json     tutti i numeri, la timeline ridotta e le osservazioni
        report.html     il report da aprire nel browser (grafici compresi, nessun file esterno)
        campioni.csv    i campioni grezzi, per chi vuole fare analisi

Lo storico di una persona è l'insieme delle sue cartelle: ``telekinetic ollie storico Mattia``.
"""

from __future__ import annotations

import csv
import html
import json
import math
import re
import time
from datetime import datetime
from pathlib import Path

POINTS = 300          # punti della timeline salvata nel report
MIN_SECONDS = 10      # sotto questa durata non si salva niente

EVENT_LABELS = {"boost": "scatti", "spin": "giravolte", "brake": "frenate", "aim": "mire", "unsafe": "stop per contatto scarso",
                "far": "stop per distanza"}
LEVEL_MAX = 10


def slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name.strip().lower()).strip("-")
    return s or "giocatore"


def _mean(v):
    v = [x for x in v if x is not None and math.isfinite(x)]
    return sum(v) / len(v) if v else None


def _r(v, d=3):
    return None if v is None or not math.isfinite(v) else round(v, d)


def _corr(a, b):
    p = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(p) < 20:
        return None
    mx, my = _mean([x for x, _ in p]), _mean([y for _, y in p])
    sxy = sum((x - mx) * (y - my) for x, y in p)
    sx = sum((x - mx) ** 2 for x, _ in p)
    sy = sum((y - my) ** 2 for _, y in p)
    return sxy / math.sqrt(sx * sy) if sx > 1e-9 and sy > 1e-9 else None


def _streak(vals, thr, dt):
    best = cur = 0.0
    for v in vals:
        cur = cur + dt if v is not None and v >= thr else 0.0
        best = max(best, cur)
    return best


def dur(s) -> str:
    if s is None:
        return "–"
    return f"{int(s // 60)}:{int(round(s % 60)):02d}" if s >= 60 else f"{round(s)} s"


# ====================================================================== registrazione
KIND_TITLES = {"race": "gara", "drive": "guida libera", "zen": "zen", "endurance": "resistenza del focus"}


class SessionLog:
    """Registro di un giocatore per tutta la partita."""

    def __init__(self, name: str, info: dict | None = None):
        self.name = name
        self.info = info or {}
        self.t0 = time.monotonic()
        self.started = datetime.now().isoformat(timespec="seconds")
        self.rows: list[dict] = []
        self.events: dict[str, int] = {}
        self.event_times: list[tuple[float, str]] = []
        self.races: list[dict] = []
        self._jaw = False
        self._unsafe = False
        self.path: list[list[float]] = [[0.0, 0.0]]    # percorso in cm
        self.distance = 0.0                            # metri
        self.path_source = "stima"                     # "locator" se il robot dà la sua posizione
        self.alerts: list[str] = []
        self.level: dict | None = None

    def move_to(self, x: float, y: float, source: str) -> None:
        """Nuovo punto del percorso (cm); dal localizzatore il percorso riparte da lì."""
        if source == "locator" and self.path_source != "locator":
            self.path_source, self.path, self.distance = "locator", [[x, y]], 0.0
            return
        lx, ly = self.path[-1]
        d = math.hypot(x - lx, y - ly)
        if d >= 4:
            self.distance += d / 100
            self.path.append([round(x, 1), round(y, 1)])
            if len(self.path) > 4000:
                self.path = self.path[::2]

    def alert(self, text: str) -> None:
        if text not in self.alerts:
            self.alerts.append(text)

    def t(self) -> float:
        return round(time.monotonic() - self.t0, 2)

    def ev(self, kind: str) -> None:
        self.events[kind] = self.events.get(kind, 0) + 1
        self.event_times.append((self.t(), kind))

    def add(self, f, pilot, unsafe: bool = False) -> None:
        """f = Features (o None), pilot = Pilot dopo il passo di guida."""
        evs = f.events if f else []
        if "nod" in evs:
            self.ev("boost")
        if "double_blink" in evs and not pilot.paused and not pilot.aiming:
            self.ev("spin")
        jaw = bool(f and f.jaw_clench)
        if jaw and not self._jaw:
            self.ev("brake")
        if unsafe and not self._unsafe:
            self.ev("unsafe")
        self._jaw, self._unsafe = jaw, unsafe
        self.rows.append({
            "t": self.t(), "focus": _r(f.focus) if f else None, "relax": _r(f.relax) if f else None,
            "hr": f.hr if f else None, "rmssd": f.rmssd if f else None, "roll": _r(f.roll_deg, 1) if f else None,
            "bad": f.bad_channels if f else 4, "speed": _r(0.0 if pilot.paused else pilot.speed),
            "heading": round(pilot.heading), "agitation": _r(pilot.agitation.value), "jaw": int(jaw),
            "eyes": int(bool(f and f.eyes_closed)),
        })

    def race_start(self) -> None:
        self.races.append({"start": self.t(), "time": None})

    def race_finish(self, seconds: float, position: int | None = None, of: int = 1) -> None:
        if self.races and self.races[-1]["time"] is None:
            self.races[-1].update(time=round(seconds, 3), position=position, of=of)


# ====================================================================== report
def build_report(log: SessionLog) -> dict | None:
    rows = log.rows
    if not rows or rows[-1]["t"] < MIN_SECONDS:
        return None
    d = rows[-1]["t"]
    dt = d / len(rows)
    col = lambda k: [r[k] for r in rows]
    focus, relax, speed, agit = col("focus"), col("relax"), col("speed"), col("agitation")
    hr = [v for v in col("hr") if v]
    valid = [r for r in rows if r["focus"] is not None]
    n3 = len(rows)
    thirds = [_r(_mean([r["focus"] for r in rows[n3 * k // 3: n3 * (k + 1) // 3]])) for k in range(3)]
    peak = max((r for r in rows if r["agitation"] is not None), key=lambda r: r["agitation"], default=None)
    s = {
        "duration": round(d, 1),
        "focus_mean": _r(_mean(focus)), "relax_mean": _r(_mean(relax)),
        "focus_high_pct": _r(100 * sum(r["focus"] >= 0.7 for r in valid) / len(valid), 1) if valid else None,
        "relax_high_pct": _r(100 * sum(r["relax"] >= 0.7 for r in valid) / len(valid), 1) if valid else None,
        "focus_streak": _r(_streak(focus, 0.7, dt), 1), "relax_streak": _r(_streak(relax, 0.7, dt), 1),
        "focus_thirds": thirds,
        "hr_mean": _r(_mean(hr), 1), "hr_min": round(min(hr)) if hr else None, "hr_max": round(max(hr)) if hr else None,
        "rmssd_mean": _r(_mean(col("rmssd")), 1),
        "signal_pct": _r(100 * sum(r["bad"] < 3 for r in rows) / len(rows), 1),
        "speed_mean": _r(_mean(speed)), "speed_max": _r(max(speed)),
        "moving_pct": _r(100 * sum(v > 0.02 for v in speed) / len(rows), 1),
        "agitation_mean": _r(_mean(agit)), "agitation_max": _r(peak["agitation"]) if peak else None,
        "agitation_peak_t": peak["t"] if peak else None,
        "control": _r(_corr(focus if log.info.get("mode", "focus") == "focus" else relax, speed), 2),
        "jaw_s": _r(sum(col("jaw")) * dt, 1), "eyes_s": _r(sum(col("eyes")) * dt, 1),
    }
    races = [r for r in log.races if r["time"] is not None]
    result = {}
    game = log.info.get("game") or {}
    if races:
        best = min(r["time"] for r in races)
        result = {"races": len(races), "time": best, "times": [r["time"] for r in races]}
        pos = [r["position"] for r in races if r.get("position") and r.get("of", 1) > 1]
        if pos:
            result.update(positions=pos, position=min(pos), of=max(r.get("of", 1) for r in races), wins=pos.count(1))
    if game.get("mode") in ("zen", "endurance"):
        result = {k: v for k, v in game.items() if k not in ("mode", "title", "elapsed")}
    elif game.get("position") and result:
        result.update(position=game["position"], of=game.get("of", 2), wins=int(game["position"] == 1))
    step = max(1, math.ceil(len(rows) / POINTS))
    tl = {k: [] for k in ("t", "focus", "relax", "speed", "hr", "agitation")}
    for i in range(0, len(rows), step):
        chunk = rows[i:i + step]
        tl["t"].append(chunk[0]["t"])
        for k in ("focus", "relax", "speed", "hr", "agitation"):
            tl[k].append(_r(_mean([c[k] for c in chunk]), 0 if k == "hr" else 3))
    pts = log.path
    stepp = max(1, math.ceil(len(pts) / 400))
    sel = pts[::stepp]
    if sel[-1] is not pts[-1]:
        sel.append(pts[-1])
    path = {"pts": [[round(a), round(b)] for a, b in sel], "distance": round(log.distance, 1),
            "source": log.path_source} if log.distance > 0.2 else None
    return {
        "path": path, "alerts": list(log.alerts), "level": log.level,
        "v": 1, "app": "telekinetic-ollie", "name": log.name, "date": log.started, "kind": game["mode"] if game.get("mode") in ("zen", "endurance") else ("race" if races else "drive"),
        "mode": log.info.get("mode"), "settings": log.info.get("settings", {}), "device": log.info.get("device", {}),
        "summary": s, "events": log.events, "event_times": log.event_times[-400:], "result": result, "timeline": tl,
    }


def insights(rep: dict, previous: list[dict]) -> list[str]:
    s, out = rep["summary"], []
    if s["signal_pct"] is not None and s["signal_pct"] < 80:
        out.append(f"Contatto buono solo nel {s['signal_pct']:.0f}% del tempo: inumidisci gli elettrodi e sposta i capelli.")
    if s["focus_high_pct"] is not None:
        out.append(f"Concentrazione alta (sopra 0,7) per il {s['focus_high_pct']:.0f}% del tempo; "
                   f"la serie più lunga è durata {dur(s['focus_streak'])}.")
    th = s["focus_thirds"]
    if all(v is not None for v in th) and max(th) - min(th) > 0.05:
        where = ["all'inizio", "a metà", "verso la fine"][th.index(max(th))]
        out.append(f"Eri più concentrato {where} della partita ({th[0]:.2f} → {th[1]:.2f} → {th[2]:.2f}).")
    if s["control"] is not None:
        q = "molto bene" if s["control"] > 0.6 else "abbastanza" if s["control"] > 0.3 else "poco"
        what = "concentrazione" if (rep.get("mode") or "focus") == "focus" else "calma"
        out.append(f"L'Ollie ti ha seguito {q}: correlazione {s['control']:.2f} tra {what} e velocità."
                   + (" Una nuova calibrazione può aiutare." if s["control"] < 0.3 else ""))
    if s["hr_min"]:
        out.append(f"Battito tra {s['hr_min']} e {s['hr_max']} bpm (media {s['hr_mean']:.0f}).")
    if s["agitation_max"] and s["agitation_max"] > 0.6 and s["agitation_peak_t"] is not None:
        out.append(f"Momento più agitato dopo {dur(s['agitation_peak_t'])}: lì il battito è salito o hai stretto i denti.")
    evs = [f"{n} {EVENT_LABELS[k]}" for k, n in rep["events"].items() if k in EVENT_LABELS]
    if evs:
        out.append("Comandi dati con la mente: " + ", ".join(evs) + ".")
    res = rep.get("result") or {}
    if rep.get("kind") == "zen" and res.get("zen_percent") is not None:
        out.append(f"Zen: velocità dentro la fascia per il {res['zen_percent']:.0f}% del tempo in movimento.")
    if rep.get("kind") == "endurance" and res.get("distance_m") is not None:
        out.append(f"Resistenza del focus: {res['distance_m']:.1f} m prima di restare a secco.")
    if res.get("position") and res.get("of", 1) > 1:
        out.append("Hai vinto la sfida!" if res["position"] == 1 else "Sfida persa: la prossima volta!")
    if res.get("times") and len(res["times"]) > 1:
        out.append(f"Gare: {len(res['times'])}, la migliore in {res['time']:.2f} s.")
    if len(previous) >= 2:
        st = stats(previous)
        if s["focus_mean"] is not None and st["focus_mean"] is not None:
            d = s["focus_mean"] - st["focus_mean"]
            word = "uguale" if abs(d) < 0.03 else "più alta" if d > 0 else "più bassa"
            out.append(f"Rispetto alla tua media su {len(previous)} partite la concentrazione è {word} ({d:+.2f}).")
        if res.get("time") and st["best_race"] and res["time"] < st["best_race"]:
            out.append(f"Nuovo record personale in gara: {res['time']:.2f} s (prima {st['best_race']:.2f} s).")
        if s["focus_streak"] and st["best_streak"] and s["focus_streak"] > st["best_streak"]:
            out.append(f"Nuovo record di concentrazione continua: {dur(s['focus_streak'])}.")
        if len(previous) >= 3 and s["control"] is not None and st["control"] is not None and s["control"] < st["control"] - 0.2:
            out.append(f"Il controllo è sceso rispetto al solito ({s['control']:.2f} contro {st['control']:.2f}): "
                       "conviene ricalibrare (telekinetic ollie play --calibra).")
    else:
        out.append("Gioca ancora qualche partita: lo storico ti dirà se stai migliorando.")
    lv = rep.get("level")
    if lv and lv["after"] != lv["before"]:
        out.append(f"Sali al livello {lv['after']}: la velocità massima aumenta." if lv["after"] > lv["before"]
                   else f"Torni al livello {lv['after']}: velocità più bassa per riprendere il controllo.")
    p = rep.get("path")
    if p:
        out.append(f"Strada percorsa: {p['distance']:.1f} m" + (" (stimata da velocità e direzione)." if p["source"] == "stima" else "."))
    out += rep.get("alerts", [])
    return out


# ====================================================================== storico
def person_reports(root: Path, name: str) -> list[dict]:
    """Report di una persona, dal più vecchio al più recente."""
    root, slug, out = Path(root), slugify(name), []
    if not root.exists():
        return out
    for d in sorted(root.iterdir()):
        if not d.name.endswith("_" + slug):
            continue
        try:
            rep = json.loads((d / "report.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        rep["dir"] = str(d)
        out.append(rep)
    return out


def people(root: Path) -> dict[str, int]:
    root, out = Path(root), {}
    if root.exists():
        for d in sorted(root.iterdir()):
            p = d / "report.json"
            if p.exists():
                try:
                    n = json.loads(p.read_text(encoding="utf-8"))["name"]
                except (OSError, json.JSONDecodeError, KeyError):
                    continue
                out[n] = out.get(n, 0) + 1
    return out


def stats(reports: list[dict]) -> dict:
    v = lambda k: [r["summary"][k] for r in reports if r["summary"].get(k) is not None]
    races = [r["result"]["time"] for r in reports if (r.get("result") or {}).get("time")]
    return {
        "games": len(reports), "time": round(sum(v("duration")), 1),
        "focus_mean": _r(_mean(v("focus_mean"))), "relax_mean": _r(_mean(v("relax_mean"))), "control": _r(_mean(v("control")), 2),
        "best_focus": max(v("focus_mean"), default=None), "best_streak": max(v("focus_streak"), default=None),
        "best_race": min(races) if races else None, "races": len(races),
        "wins": sum((r.get("result") or {}).get("wins", 0) for r in reports),
        "first": reports[0]["date"] if reports else None, "last": reports[-1]["date"] if reports else None,
    }


def save(log: SessionLog, root: Path) -> Path | None:
    """Crea il report di un giocatore e lo salva. Restituisce la cartella (o None se la partita era troppo breve)."""
    rep = build_report(log)
    if rep is None:
        return None
    root = Path(root)
    previous = person_reports(root, log.name)
    rep["insights"] = insights(rep, previous)
    t = (rep.get("result") or {}).get("time")
    if t:
        rec = record_to_beat(root, log.name)
        if rec and t < rec[1]:
            rep["insights"].append(f"Hai battuto il record di {rec[0]} ({rec[1]:.2f} s)!")
    d = root / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{slugify(log.name)}"
    k = 1
    while d.exists():
        k += 1
        d = root / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{k}_{slugify(log.name)}"
    d.mkdir(parents=True)
    (d / "report.json").write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    (d / "report.html").write_text(report_html(rep, previous), encoding="utf-8")
    if log.rows:
        with open(d / "campioni.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(log.rows[0]))
            w.writeheader()
            w.writerows(log.rows)
    return d


def terminal_summary(rep: dict) -> str:
    s, res = rep["summary"], rep.get("result") or {}
    f = lambda v, d=2: "–" if v is None else f"{v:.{d}f}"
    lines = [f"── {rep['name']} · {dur(s['duration'])}" + (f" · gara migliore {res['time']:.2f} s" if res.get("time") else ""),
             f"   concentrazione {f(s['focus_mean'])} (alta il {f(s['focus_high_pct'], 0)}%) · calma {f(s['relax_mean'])} · "
             f"controllo {f(s['control'])} · contatto {f(s['signal_pct'], 0)}%"]
    if s["hr_mean"]:
        lines.append(f"   battito {s['hr_min']}-{s['hr_max']} bpm (media {s['hr_mean']:.0f})")
    lines += [f"   • {x}" for x in rep.get("insights", [])]
    return "\n".join(lines)


# ====================================================================== HTML
_CSS = """
body{margin:0;background:#0d1116;color:#eef2f5;font:16px/1.5 system-ui,'Segoe UI',Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 18px 60px}
h1{font-size:34px;margin:0}h1 b{color:#2dd4bf}h2{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:#93a1b0;margin:28px 0 8px}
.sub{color:#93a1b0;margin:4px 0 18px}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:10px}
.kpis div{background:#151b22;border:1px solid #253040;border-radius:12px;padding:12px}
.kpis b{display:block;font-size:24px;font-variant-numeric:tabular-nums}.kpis span{color:#93a1b0;font-size:13px}
svg{width:100%;height:auto;background:#151b22;border:1px solid #253040;border-radius:12px}
.legend{display:flex;flex-wrap:wrap;gap:4px 16px;color:#93a1b0;font-size:13px;margin-top:6px}
.legend i{display:inline-block;width:14px;height:4px;border-radius:2px;margin-right:5px;vertical-align:middle}
ul{padding-left:22px}li{margin-bottom:4px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:14px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid #253040}th{color:#93a1b0;font-weight:500}
.print{float:right;background:#2dd4bf;color:#0b0f14;border:0;border-radius:10px;padding:10px 14px;font-weight:700;cursor:pointer}
@media print{body{background:#fff;color:#111}.print{display:none}.kpis div,svg{background:#f4f6f8;border-color:#ccd}h2,.sub,.kpis span{color:#445}}
.chips span{display:inline-block;background:#151b22;border:1px solid #253040;border-radius:999px;padding:4px 12px;margin:0 6px 6px 0}
"""
COLORS = {"focus": "#f472b6", "relax": "#60a5fa", "speed": "#2dd4bf", "agitation": "#fbbf24", "hr": "#f87171"}


def _index_ticks(n: int) -> list[int]:
    return list(range(1, n + 1)) if n <= 8 else sorted({round(1 + (n - 1) * i / 4) for i in range(5)})


def svg_chart(x: list, series: list[dict], w: int = 900, h: int = 220, xfmt=dur, yfmt=lambda v: f"{v:.1f}", ticks=None) -> str:
    L, R, T, B = 40, 10, 10, 26
    pw, ph = w - L - R, h - T - B
    parts = [f'<svg viewBox="0 0 {w} {h}" role="img">']
    for i in range(5):
        y = T + ph * i / 4
        parts.append(f'<line x1="{L}" y1="{y:.1f}" x2="{L + pw}" y2="{y:.1f}" stroke="#253040"/>')
    if len(x) >= 1:
        x0, x1 = x[0], (x[-1] if x[-1] != x[0] else x[0] + 1)
        X = lambda v: L + (v - x0) / (x1 - x0) * pw
        for s in series:
            mn, mx = s.get("min", 0), s.get("max", 1)
            pts, segs = [], []
            for xv, v in zip(x, s["data"]):
                if v is None:
                    if pts:
                        segs.append(pts)
                    pts = []
                    continue
                pts.append(f"{X(xv):.1f},{T + ph - (v - mn) / ((mx - mn) or 1) * ph:.1f}")
            if pts:
                segs.append(pts)
            dash = ' stroke-dasharray="4 3"' if s.get("dash") else ""
            for p in segs:
                parts.append(f'<polyline fill="none" stroke="{s["color"]}" stroke-width="{s.get("width", 2)}"{dash} points="{" ".join(p)}"/>')
                if s.get("dots"):
                    parts += [f'<circle cx="{q.split(",")[0]}" cy="{q.split(",")[1]}" r="3" fill="{s["color"]}"/>' for q in p]
        s0 = series[0]
        parts.append(f'<text x="{L - 5}" y="{T + 10}" fill="#93a1b0" font-size="11" text-anchor="end">{yfmt(s0.get("max", 1))}</text>')
        parts.append(f'<text x="{L - 5}" y="{T + ph}" fill="#93a1b0" font-size="11" text-anchor="end">{yfmt(s0.get("min", 0))}</text>')
        for v in (ticks if ticks is not None else [x0 + (x1 - x0) * i / 4 for i in range(5)]):
            parts.append(f'<text x="{X(v):.1f}" y="{h - 8}" fill="#93a1b0" font-size="11" text-anchor="middle">{html.escape(xfmt(v))}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _kpis(items) -> str:
    return '<div class="kpis">' + "".join(f"<div><b>{html.escape(str(v))}</b><span>{html.escape(l)}</span></div>" for v, l in items if v not in (None, "–")) + "</div>"


def _legend(items) -> str:
    return '<p class="legend">' + "".join(f'<span><i style="background:{c}"></i>{html.escape(l)}</span>' for c, l in items) + "</p>"


def report_html(rep: dict, previous: list[dict]) -> str:
    s, res, tl = rep["summary"], rep.get("result") or {}, rep["timeline"]
    f = lambda v, d=2: None if v is None else f"{v:.{d}f}"
    kpis = _kpis([
        (dur(s["duration"]), "durata"), (f(res.get("time")) and f"{res['time']:.2f} s", "gara migliore"),
        (res.get("position") and f"{res['position']}°", "posizione"),
        (f(s["focus_mean"]), "concentrazione media"), (f(s["relax_mean"]), "calma media"),
        (f(s["focus_high_pct"], 0) and f"{s['focus_high_pct']:.0f}%", "tempo concentrato"), (dur(s["focus_streak"]), "serie più lunga"),
        (f"{round((s['speed_mean'] or 0) * 100)}%", "velocità media"), (f"{s['moving_pct']:.0f}%", "tempo in movimento"),
        (s["hr_mean"] and f"{s['hr_mean']:.0f} bpm", "battito medio"), (s["rmssd_mean"] and f"{s['rmssd_mean']:.0f} ms", "HRV"),
        (f(s["control"]), "controllo"), (f"{s['signal_pct']:.0f}%", "contatto buono"),
    ])
    main = svg_chart(tl["t"], [
        {"data": tl["agitation"], "color": COLORS["agitation"], "width": 1, "dash": True},
        {"data": tl["relax"], "color": COLORS["relax"]}, {"data": tl["focus"], "color": COLORS["focus"]},
        {"data": tl["speed"], "color": COLORS["speed"], "width": 2.5},
    ])
    hr = [v for v in tl["hr"] if v]
    hr_svg = svg_chart(tl["t"], [{"data": tl["hr"], "color": COLORS["hr"], "min": min(hr) - 3, "max": max(hr) + 3}], h=150,
                       yfmt=lambda v: f"{v:.0f}") if hr else ""
    evs = "".join(f"<span>{html.escape(EVENT_LABELS[k])} <b>{n}</b></span>" for k, n in rep["events"].items() if k in EVENT_LABELS)
    hist = ""
    allr = previous + [rep]
    if len(allr) >= 2:
        idx = list(range(1, len(allr) + 1))
        st = stats(allr)
        hist = (f"<h2>Il tuo storico ({len(allr)} partite)</h2>"
                + _kpis([(f(st["focus_mean"]), "concentrazione media"), (f(st["best_focus"]), "record concentrazione"),
                         (dur(st["best_streak"]), "serie più lunga di sempre"), (st["best_race"] and f"{st['best_race']:.2f} s", "gara migliore"),
                         (dur(st["time"]), "tempo totale")])
                + svg_chart(idx, [{"data": [r["summary"]["focus_mean"] for r in allr], "color": COLORS["focus"], "dots": True},
                                  {"data": [r["summary"]["relax_mean"] for r in allr], "color": COLORS["relax"], "dots": True}],
                            h=180, xfmt=lambda v: f"#{round(v)}", ticks=_index_ticks(len(idx)))
                + _legend([(COLORS["focus"], "concentrazione media"), (COLORS["relax"], "calma media")]))
    when = datetime.fromisoformat(rep["date"]).strftime("%d/%m/%Y %H:%M")
    races = ""
    if res.get("times"):
        races = "<h2>Gare</h2><table><tr><th>#</th><th>tempo</th></tr>" + "".join(
            f"<tr><td>{i + 1}</td><td>{t:.2f} s</td></tr>" for i, t in enumerate(res["times"])) + "</table>"
    return f"""<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Report di {html.escape(rep['name'])} · Telekinetic Ollie</title><style>{_CSS}</style></head><body><main>
<button class="print" onclick="print()">Stampa o salva in PDF</button>
<h1>Telekinetic <b>Ollie</b></h1><p class="sub">Report di <b>{html.escape(rep['name'])}</b> · {when} · {KIND_TITLES.get(rep['kind'], 'guida libera')} ·
accelera con {'la concentrazione' if (rep.get('mode') or 'focus') == 'focus' else 'la calma'}</p>
{kpis}
<h2>Mente e velocità nel tempo</h2>{main}
{_legend([(COLORS['focus'], 'concentrazione'), (COLORS['relax'], 'calma'), (COLORS['speed'], 'velocità'), (COLORS['agitation'], 'agitazione')])}
{'<h2>Battito</h2>' + hr_svg if hr_svg else ''}
{races}
{('<h2>Percorso' + (' (stimato)' if rep['path']['source'] == 'stima' else '') + f" · {rep['path']['distance']:.1f} m</h2>" + svg_path(rep['path']['pts'])) if rep.get('path') else ''}
{f"<p>Livello <b>{rep['level']['before']}</b>" + (f" → <b>{rep['level']['after']}</b>" if rep['level']['after'] != rep['level']['before'] else '') + "</p>" if rep.get('level') else ''}
{'<h2>Comandi con la mente</h2><p class="chips">' + evs + '</p>' if evs else ''}
<h2>Cosa è successo</h2><ul>{''.join(f'<li>{html.escape(x)}</li>' for x in rep.get('insights', []))}</ul>
{hist}
</main></body></html>"""


def history_html(name: str, reports: list[dict]) -> str:
    st = stats(reports)
    f = lambda v, d=2: "–" if v is None else f"{v:.{d}f}"
    idx = list(range(1, len(reports) + 1))
    races = [(r.get("result") or {}).get("time") for r in reports]
    rows = "".join(
        f"<tr><td><a href=\"{html.escape(Path(r['dir']).name)}/report.html\" style=\"color:#2dd4bf\">"
        f"{datetime.fromisoformat(r['date']).strftime('%d/%m/%Y %H:%M')}</a></td><td>{KIND_TITLES.get(r['kind'], 'guida')}</td>"
        f"<td>{dur(r['summary']['duration'])}</td><td>{f(r['summary']['focus_mean'])}</td><td>{f(r['summary']['relax_mean'])}</td>"
        f"<td>{f(r['summary']['focus_high_pct'], 0)}%</td><td>{f(r['summary']['control'])}</td>"
        f"<td>{f((r.get('result') or {}).get('time'))}</td></tr>" for r in reversed(reports))
    races_svg = ""
    if any(races):
        ok = [x for x in races if x]
        races_svg = "<h2>Tempo di gara</h2>" + svg_chart(idx, [{"data": races, "color": COLORS["speed"], "dots": True,
                                                                "min": max(0, min(ok) * 0.9), "max": max(ok) * 1.1}],
                                                         h=170, xfmt=lambda v: f"#{round(v)}", yfmt=lambda v: f"{v:.0f} s", ticks=_index_ticks(len(idx)))
    return f"""<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Storico di {html.escape(name)} · Telekinetic Ollie</title><style>{_CSS}</style></head><body><main>
<h1>Telekinetic <b>Ollie</b></h1><p class="sub">Storico di <b>{html.escape(name)}</b></p>
{_kpis([(st['games'], 'partite'), (dur(st['time']), 'tempo totale'), (f(st['focus_mean']), 'concentrazione media'),
        (f(st['best_focus']), 'record concentrazione'), (dur(st['best_streak']), 'serie più lunga'),
        (st['best_race'] and f"{st['best_race']:.2f} s", 'gara migliore'), (st['wins'] or None, 'vittorie'), (f(st['control']), 'controllo medio')])}
<h2>Partita per partita</h2>{svg_chart(idx, [{"data": [r["summary"]["focus_mean"] for r in reports], "color": COLORS["focus"], "dots": True},
                                             {"data": [r["summary"]["relax_mean"] for r in reports], "color": COLORS["relax"], "dots": True}],
                                       h=200, xfmt=lambda v: f"#{round(v)}", ticks=_index_ticks(len(idx)))}
{_legend([(COLORS['focus'], 'concentrazione media'), (COLORS['relax'], 'calma media')])}
{races_svg}
<h2>Partite</h2><table><tr><th>quando</th><th>tipo</th><th>durata</th><th>conc.</th><th>calma</th><th>alta</th><th>controllo</th><th>gara</th></tr>{rows}</table>
</main></body></html>"""


# ====================================================================== livelli
def _levels(path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def get_level(path, name: str) -> int:
    return max(1, min(LEVEL_MAX, int(_levels(path).get(name.strip().lower(), 1))))


def update_level(path, rep: dict) -> dict:
    """Dopo una partita di almeno 30 s: sali se l'Ollie ti seguiva e sei stato concentrato, scendi se era fuori controllo."""
    s, name = rep["summary"], rep["name"].strip().lower()
    before = get_level(path, name)
    after = before
    if s["duration"] >= 30:
        if (s["control"] or 0) >= 0.5 and (s["focus_high_pct"] or 0) >= 25 and (s["signal_pct"] or 0) >= 80:
            after = min(LEVEL_MAX, before + 1)
        elif s["control"] is not None and s["control"] < 0.15 and before > 1:
            after = before - 1
    data = _levels(path)
    data[name] = after
    Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"before": before, "after": after}


def level_max_speed(base: float, level: int) -> float:
    """Velocità massima (0-1) per livello: dal 22% al livello 1 fino al massimo impostato."""
    return min(base, 0.15 + level * 0.07)


# ====================================================================== classifiche
def record_to_beat(root, except_name: str = "") -> tuple[str, float] | None:
    best = None
    for name in people(root):
        if name.strip().lower() == except_name.strip().lower():
            continue
        st = stats(person_reports(root, name))
        if st["best_race"] and (best is None or st["best_race"] < best[1]):
            best = (name, st["best_race"])
    return best


CATEGORIES = [
    ("Gara migliore", "best_race", True, lambda v: f"{v:.2f} s"),
    ("Miglior concentrazione media", "best_focus", False, lambda v: f"{v:.2f}"),
    ("Serie concentrata più lunga", "best_streak", False, dur),
    ("Controllo medio", "control", False, lambda v: f"{v:.2f}"),
    ("Vittorie", "wins", False, str),
    ("Partite giocate", "games", False, str),
    ("Tempo di guida", "time", False, dur),
]


def leaderboard(root, levels_file=None) -> list[dict]:
    ppl = {n: stats(person_reports(root, n)) for n in people(root)}
    out = []
    for label, key, lower, fmt in CATEGORIES:
        rows = [(n, st[key]) for n, st in ppl.items() if st.get(key)]
        rows.sort(key=lambda r: r[1], reverse=not lower)
        if rows:
            out.append({"label": label, "rows": [(n, fmt(v)) for n, v in rows[:5]]})
    if levels_file:
        lv = sorted(((n, get_level(levels_file, n)) for n in ppl), key=lambda r: -r[1])
        if lv:
            out.append({"label": "Livello", "rows": [(n, str(v)) for n, v in lv[:5]]})
    return out


def leaderboard_html(root, levels_file=None) -> str:
    medals = ["🥇", "🥈", "🥉", "4.", "5."]
    body = "".join(
        f"<section class='kpis' style='display:block'><div><h2>{html.escape(c['label'])}</h2><table>"
        + "".join(f"<tr><td>{medals[i]} {html.escape(n)}</td><td style='text-align:right'><b>{html.escape(v)}</b></td></tr>" for i, (n, v) in enumerate(c["rows"]))
        + "</table></div></section>" for c in leaderboard(root, levels_file))
    return f"""<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Classifiche · Telekinetic Ollie</title><style>{_CSS}</style></head><body><main>
<h1>Telekinetic <b>Ollie</b></h1><p class="sub">Classifiche di tutti i giocatori</p>{body or '<p>Ancora nessuna partita.</p>'}</main></body></html>"""


# ====================================================================== backup
def backup(cfg, dest: Path) -> Path:
    """Uno zip con calibrazioni, livelli e tutte le sessioni."""
    import zipfile
    dest = Path(dest)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f, arc in ((cfg.profiles_file, "profili.json"), (cfg.levels_file, "livelli.json")):
            if Path(f).exists():
                z.write(f, arc)
        root = Path(cfg.sessions_dir)
        if root.exists():
            for f in root.rglob("*"):
                if f.is_file():
                    z.write(f, "sessioni/" + str(f.relative_to(root)))
    return dest


def restore(cfg, src: Path) -> int:
    """Ripristina un backup: le sessioni si aggiungono (senza doppioni), calibrazioni e livelli si uniscono."""
    import zipfile
    n = 0
    root = Path(cfg.sessions_dir)
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            name = info.filename
            if name.startswith("sessioni/") and not info.is_dir():
                rel = Path(name[len("sessioni/"):])
                if ".." in rel.parts:
                    continue
                dest = root / rel
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(z.read(info))
                    n += 1
            elif name in ("profili.json", "livelli.json"):
                target = Path(cfg.profiles_file if name == "profili.json" else cfg.levels_file)
                cur = {}
                if target.exists():
                    try:
                        cur = json.loads(target.read_text(encoding="utf-8"))
                    except json.JSONDecodeError:
                        cur = {}
                new = json.loads(z.read(info).decode("utf-8"))
                target.write_text(json.dumps({**new, **cur}, indent=1, ensure_ascii=False), encoding="utf-8")
                n += 1
    return n


def svg_path(pts: list, w: int = 900, h: int = 360, color: str = "#2dd4bf") -> str:
    if not pts or len(pts) < 2:
        return ""
    xs, ys = [p[0] for p in pts] + [0], [p[1] for p in pts] + [0]
    span = max(max(xs) - min(xs), max(ys) - min(ys), 50)
    k = (min(w, h) - 30) / span
    ox, oy = w / 2 - (min(xs) + max(xs)) / 2 * k, h / 2 + (min(ys) + max(ys)) / 2 * k
    P = lambda p: f"{ox + p[0] * k:.1f},{oy - p[1] * k:.1f}"
    grid = ""
    step = 100 * k
    if step > 8:
        gx = ox % step
        while gx < w:
            grid += f'<line x1="{gx:.1f}" y1="0" x2="{gx:.1f}" y2="{h}" stroke="#1c2530"/>'
            gx += step
        gy = oy % step
        while gy < h:
            grid += f'<line x1="0" y1="{gy:.1f}" x2="{w}" y2="{gy:.1f}" stroke="#1c2530"/>'
            gy += step
    sx, sy = P(pts[0]).split(","); ex, ey = P(pts[-1]).split(",")
    return (f'<svg viewBox="0 0 {w} {h}" role="img">{grid}<polyline fill="none" stroke="{color}" stroke-width="3" stroke-linejoin="round" '
            f'points="{" ".join(P(p) for p in pts)}"/><circle cx="{sx}" cy="{sy}" r="6" fill="#eef2f5"/><circle cx="{ex}" cy="{ey}" r="7" fill="{color}"/>'
            + (f'<text x="8" y="{h - 8}" fill="#93a1b0" font-size="12">griglia: 1 m</text>' if step > 8 else "") + "</svg>")
