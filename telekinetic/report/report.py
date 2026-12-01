"""Report di fine partita: la mappa più dettagliata possibile di cosa ha fatto il tuo cervello.

Il report è un dizionario JSON che la dashboard disegna:

* spettrogramma per ognuno dei 4 elettrodi (1-45 Hz);
* andamento delle 5 bande, per canale e in media;
* mappa degli elettrodi (potenza per banda) e asimmetria alpha frontale;
* focus, relax (con i suoi tre ingredienti), battito, HRV, velocità;
* "mappa mentale della pista": focus/relax/velocità pezzo per pezzo;
* giri, confronto con il ghost, momenti salienti e osservazioni.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict

import numpy as np
from scipy.signal import spectrogram

from ..car import protocol as P
from ..muse.base import EEG_CHANNELS, EEG_FS
from ..signal import dsp
from ..signal.dsp import BAND_NAMES

MAX_POINTS = 600
MAX_SPEC_COLS = 300


def _f(v, nd=3):
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x, nd) if math.isfinite(x) else None


def _downsample_idx(n: int, max_n: int = MAX_POINTS) -> np.ndarray:
    if n <= max_n:
        return np.arange(n)
    return np.linspace(0, n - 1, max_n).round().astype(int)


def _series(rows, key, idx, nd=3):
    return [_f(rows[i].get(key), nd) for i in idx]


def _mean(vals):
    v = [x for x in vals if x is not None and math.isfinite(x)]
    return float(np.mean(v)) if v else None


def _spectrograms(eeg: np.ndarray, notch_hz: float) -> dict | None:
    if eeg is None or len(eeg) < EEG_FS * 4:
        return None
    x = dsp.clean_eeg(eeg.astype(np.float64), EEG_FS, notch_hz)
    f, t, s = spectrogram(x, fs=EEG_FS, nperseg=512, noverlap=448, axis=0)
    # s: (freq, canali, tempo)
    keep = (f >= 1) & (f <= 45)
    f, s = f[keep], s[keep]
    # bin da 1 Hz
    edges = np.arange(1, 46)
    rows = []
    for lo in edges[:-1]:
        m = (f >= lo) & (f < lo + 1)
        rows.append(s[m].mean(axis=0) if m.any() else np.zeros(s.shape[1:]))
    s = np.stack(rows)  # (44, canali, tempo)
    # colonne nel tempo
    if s.shape[2] > MAX_SPEC_COLS:
        k = int(math.ceil(s.shape[2] / MAX_SPEC_COLS))
        cut = (s.shape[2] // k) * k
        s = s[:, :, :cut].reshape(s.shape[0], s.shape[1], -1, k).mean(axis=3)
        t = t[:cut].reshape(-1, k).mean(axis=1)
    db = 10 * np.log10(np.maximum(s, 1e-6))
    return {
        "freqs": [int(v) for v in edges[:-1]],
        "times": [round(float(v), 2) for v in t],
        "channels": EEG_CHANNELS,
        "db": [[[round(float(db[fi, ch, ti]), 1) for ti in range(db.shape[2])]
                for fi in range(db.shape[0])] for ch in range(db.shape[1])],
        "range": [round(float(np.percentile(db, 2)), 1), round(float(np.percentile(db, 98)), 1)],
    }


def build_report(session: dict, notch_hz: float = 50.0) -> dict:
    meta, rows, events, raw = session["meta"], session["rows"], session["events"], session["raw"]
    kind = meta.get("kind", "game")
    n = len(rows)
    idx = _downsample_idx(n)
    t = _series(rows, "t", idx, 2)

    rep: dict = {
        "meta": meta, "kind": kind, "n_rows": n,
        "channels": EEG_CHANNELS, "bands": BAND_NAMES,
    }
    rep["spectrogram"] = _spectrograms(raw.get("eeg"), notch_hz)

    # ---------------- bande nel tempo
    bands_ch = {b: {ch: _series(rows, f"band_{b}_{ch}", idx, 4) for ch in EEG_CHANNELS} for b in BAND_NAMES}
    bands_avg = {}
    for b in BAND_NAMES:
        cols = [bands_ch[b][ch] for ch in EEG_CHANNELS]
        bands_avg[b] = [_f(_mean([c[i] for c in cols]), 4) for i in range(len(idx))]
    rep["timeline"] = {
        "t": t,
        "focus": _series(rows, "focus", idx), "relax": _series(rows, "relax", idx),
        "relax_alpha": _series(rows, "relax_alpha", idx), "relax_heart": _series(rows, "relax_heart", idx),
        "relax_hrv": _series(rows, "relax_hrv", idx),
        "hr": _series(rows, "hr", idx, 1), "rmssd": _series(rows, "rmssd", idx, 1),
        "speed": _series(rows, "speed", idx, 0), "speed_cmd": _series(rows, "speed_cmd", idx, 0),
        "energy": _series(rows, "energy", idx, 1), "roll": _series(rows, "roll", idx, 1),
        "quality": [_f(_mean([rows[i].get(f"q_{ch}") for ch in EEG_CHANNELS]), 3) for i in idx],
        "phase": [rows[i].get("phase") for i in idx],
        "bands_avg": bands_avg, "bands_ch": bands_ch,
    }

    # ---------------- mappa degli elettrodi
    emap_rel, emap_abs = {}, {}
    for b in BAND_NAMES:
        emap_rel[b] = [_f(_mean([r.get(f"band_{b}_{ch}") for r in rows]), 4) for ch in EEG_CHANNELS]
        emap_abs[b] = [_f(_mean([r.get(f"abs_{b}_{ch}") for r in rows]), 3) for ch in EEG_CHANNELS]
    rep["electrodes"] = {"relative": emap_rel, "absolute": emap_abs,
                         "positions": {"TP9": [-0.92, 0.25], "AF7": [-0.45, -0.85],
                                       "AF8": [0.45, -0.85], "TP10": [0.92, 0.25]}}
    asym = []
    for i in idx:
        a7, a8 = rows[i].get("abs_alpha_AF7"), rows[i].get("abs_alpha_AF8")
        asym.append(_f(math.log(a8) - math.log(a7), 3) if a7 and a8 and a7 > 0 and a8 > 0 else None)
    rep["timeline"]["alpha_asymmetry"] = asym
    rep["alpha_asymmetry_mean"] = _f(_mean(asym))

    # ---------------- sintesi
    focus = [r.get("focus") for r in rows if r.get("focus") is not None]
    relax = [r.get("relax") for r in rows if r.get("relax") is not None]
    hr = [r.get("hr") for r in rows if r.get("hr")]
    summary = {
        "duration_s": meta.get("duration_s"),
        "focus_mean": _f(_mean(focus)), "relax_mean": _f(_mean(relax)),
        "focus_high_pct": _f(100 * np.mean(np.array(focus) > 0.7), 1) if focus else None,
        "relax_high_pct": _f(100 * np.mean(np.array(relax) > 0.7), 1) if relax else None,
        "hr_mean": _f(_mean(hr), 1), "hr_min": _f(min(hr), 1) if hr else None,
        "hr_max": _f(max(hr), 1) if hr else None,
        "rmssd_mean": _f(_mean([r.get("rmssd") for r in rows]), 1),
        "signal_good_pct": _f(100 * np.mean([(r.get("bad_channels") or 0) < 3 for r in rows]), 1) if rows else None,
        "events": dict(Counter(e["type"] for e in events)),
    }
    # serie più lunghe sopra 0,7 e andamento nei tre terzi della sessione
    game_rows = [r for r in rows if r.get("phase") in (None, "game")] or rows
    ts = [r.get("t") for r in game_rows if r.get("t") is not None]
    dt = (ts[-1] - ts[0]) / max(1, len(ts) - 1) if len(ts) > 1 else 0.1
    for key in ("focus", "relax"):
        best = cur = 0.0
        for r in game_rows:
            v = r.get(key)
            cur = cur + dt if v is not None and v >= 0.7 else 0.0
            best = max(best, cur)
        summary[f"{key}_streak_s"] = _f(best, 1)
    n3 = len(game_rows)
    summary["focus_thirds"] = [_f(_mean([r.get("focus") for r in game_rows[n3 * k // 3: n3 * (k + 1) // 3]])) for k in range(3)] if n3 >= 3 else None
    sp = [r.get("speed") for r in game_rows if r.get("speed") is not None]
    summary["speed_mean"] = _f(_mean(sp), 0)
    summary["moving_pct"] = _f(100 * np.mean(np.array(sp) > 50), 1) if sp else None
    rep["summary"] = summary
    rep["events"] = events[-2000:]

    # ---------------- per fase (calibrazione)
    phases = defaultdict(list)
    for r in rows:
        phases[r.get("phase") or "game"].append(r)
    rep["phases"] = {k: {"focus": _f(_mean([r.get("focus") for r in v])),
                         "relax": _f(_mean([r.get("relax") for r in v])),
                         "hr": _f(_mean([r.get("hr") for r in v]), 1),
                         "alpha": _f(_mean([r.get("alpha_raw") for r in v]), 4),
                         "n": len(v)} for k, v in phases.items()}

    if kind == "game":
        rep.update(_game_sections(meta, rows, summary))
    rep["insights"] = _insights(rep, rows, kind)
    return rep


def _game_sections(meta: dict, rows: list[dict], summary: dict) -> dict:
    out: dict = {}
    layout = meta.get("layout") or []
    # ---------------- mappa mentale della pista (per pezzo del giro)
    by_seg: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("lap_no") and r.get("segment") is not None and (r.get("lap_no") or 0) >= 1:
            by_seg[int(r["segment"])].append(r)
    n_seg = len(layout) if layout else (max(by_seg) + 1 if by_seg else 0)
    segs = []
    for s in range(n_seg):
        rs = by_seg.get(s, [])
        pid = layout[s] if s < len(layout) else (rs[0].get("piece") if rs else None)
        segs.append({
            "segment": s, "piece": pid, "kind": P.piece_kind(int(pid)) if pid is not None else "straight",
            "focus": _f(_mean([r.get("focus") for r in rs])), "relax": _f(_mean([r.get("relax") for r in rs])),
            "speed": _f(_mean([r.get("speed") for r in rs]), 0), "hr": _f(_mean([r.get("hr") for r in rs]), 1),
            "samples": len(rs),
        })
    out["track"] = {"segments": segs, "layout": layout,
                    "curve_direction": meta.get("curve_direction", "right")}
    # ---------------- giri
    laps = []
    for lap in meta.get("laps", []):
        rs = [r for r in rows if r.get("lap_no") == lap["number"]]
        laps.append({"number": lap["number"], "time": _f(lap["time_s"]),
                     "focus": _f(_mean([r.get("focus") for r in rs])),
                     "relax": _f(_mean([r.get("relax") for r in rs])),
                     "speed": _f(_mean([r.get("speed") for r in rs]), 0),
                     "turbos": sum("turbo" in str(r.get("events") or "").split(",") for r in rs)})
    if laps:
        best = min(laps, key=lambda l: l["time"] or 1e9)
        for l in laps:
            l["best"] = l is best
    out["laps"] = laps
    out["ai_laps"] = meta.get("ai_laps", [])
    out["score"] = meta.get("score", {})
    # ---------------- ghost: confronto col tuo giro migliore precedente
    ghost = meta.get("ghost_before")
    if ghost and laps:
        best_no = min(laps, key=lambda l: l["time"] or 1e9)["number"]
        mine = defaultdict(list)
        for r in rows:
            if r.get("lap_no") == best_no and r.get("segment") is not None:
                mine[int(r["segment"])].append(r.get("focus"))
        out["ghost"] = {"lap_time": ghost.get("lap_time"), "ghost_focus": ghost.get("focus"),
                        "my_focus": [_f(_mean(mine.get(i, []))) for i in range(len(ghost.get("focus", [])))]}
    # ---------------- correlazione focus/velocità comandata (quanto la macchinina ti seguiva)
    pairs = [(r.get("focus"), r.get("speed_cmd")) for r in rows
             if r.get("focus") is not None and r.get("speed_cmd") is not None and r.get("phase") == "game"
             and not r.get("brake") and not r.get("turbo") and not r.get("cruise")]
    if len(pairs) > 10:
        a = np.array(pairs, dtype=float)
        if a[:, 0].std() > 1e-6 and a[:, 1].std() > 1e-6:
            summary["focus_speed_corr"] = _f(np.corrcoef(a[:, 0], a[:, 1])[0, 1])
    return out


def _insights(rep: dict, rows: list[dict], kind: str) -> list[str]:
    s, out = rep["summary"], []
    if not rows:
        return ["Sessione troppo breve per dire qualcosa."]
    if s.get("signal_good_pct") is not None and s["signal_good_pct"] < 80:
        out.append(f"Il contatto degli elettrodi è stato buono solo per il {s['signal_good_pct']:.0f}% "
                   "del tempo: inumidisci la pelle e sistema il Muse dietro le orecchie.")
    if kind == "calibration":
        ph = rep["phases"]
        if "focus" in ph and "relax" in ph and ph["focus"]["focus"] is not None and ph["relax"]["focus"] is not None:
            d = ph["focus"]["focus"] - ph["relax"]["focus"]
            out.append("Ottima separazione tra concentrazione e relax: il controllo sarà preciso."
                       if d > 0.3 else
                       "Concentrazione e relax si somigliano: prova a contare più velocemente nella fase focus.")
        return out
    laps = rep.get("laps") or []
    if len(laps) >= 2:
        best = min(laps, key=lambda l: l["time"] or 1e9)
        fmax = max(laps, key=lambda l: l["focus"] or -1)
        if best is fmax:
            out.append(f"Il giro migliore (#{best['number']}, {best['time']:.2f} s) è stato anche quello "
                       f"con il focus medio più alto ({best['focus']:.2f}).")
        else:
            out.append(f"Giro migliore: #{best['number']} ({best['time']:.2f} s). Il focus più alto l'hai "
                       f"avuto nel giro #{fmax['number']} ({fmax['focus']:.2f}).")
    segs = (rep.get("track") or {}).get("segments") or []
    curves = [x["focus"] for x in segs if x["kind"] == "curve" and x["focus"] is not None]
    straights = [x["focus"] for x in segs if x["kind"] != "curve" and x["focus"] is not None]
    if curves and straights:
        c, st = np.mean(curves), np.mean(straights)
        where = "nelle curve" if c > st else "sui rettilinei"
        out.append(f"Sei più concentrato {where} (curve {c:.2f}, rettilinei {st:.2f}).")
    if s.get("focus_speed_corr") is not None:
        r = s["focus_speed_corr"]
        verdict = ("la macchinina ti seguiva bene" if r > 0.6 else
                   "il relax pesava quanto il focus" if r > 0.3 else
                   "il controllo era poco reattivo: prova a ricalibrare")
        out.append(f"Correlazione tra focus e velocità comandata: {r:.2f} ({verdict}).")
    ev = s.get("events", {})
    bits = []
    for key, label in (("turbo", "turbo"), ("brake", "frenate"), ("uturn", "inversioni"),
                       ("cruise_on", "cruise"), ("stress", "momenti di stress"),
                       ("lane_left", "corsie a sinistra"), ("lane_right", "corsie a destra")):
        if ev.get(key):
            bits.append(f"{ev[key]} {label}")
    if bits:
        out.append("Comandi usati: " + ", ".join(bits) + ".")
    if s.get("focus_high_pct") is not None and kind == "game":
        out.append(f"Concentrazione alta (sopra 0,7) per il {s['focus_high_pct']:.0f}% del tempo; "
                   f"la serie più lunga è durata {s.get('focus_streak_s') or 0:.0f} s.")
    th = s.get("focus_thirds")
    if th and all(v is not None for v in th) and max(th) - min(th) > 0.05:
        k = th.index(max(th))
        where = ["all'inizio", "a metà", "verso la fine"][k]
        out.append(f"Eri più concentrato {where} della partita ({th[0]:.2f} → {th[1]:.2f} → {th[2]:.2f}).")
    if s.get("hr_min") and s.get("hr_max"):
        out.append(f"Battito tra {s['hr_min']:.0f} e {s['hr_max']:.0f} bpm (media {s['hr_mean']:.0f}).")
    if rep.get("alpha_asymmetry_mean") is not None:
        a = rep["alpha_asymmetry_mean"]
        side = "destra" if a > 0 else "sinistra"
        out.append(f"Asimmetria alpha frontale media {a:+.2f} (più alpha a {side}). È un indicatore "
                   "molto discusso: prendilo come curiosità, non come diagnosi.")
    return out


_RECORD_TXT = {
    "best_lap": "Nuovo record personale sul giro: {v:.2f} s (prima {b:.2f} s).",
    "time_trial": "Nuovo record a cronometro: {v:.2f} s (prima {b:.2f} s).",
    "focus_streak_s": "Nuovo record di concentrazione continua: {v:.0f} s (prima {b:.0f} s).",
    "focus_mean": "La tua concentrazione media più alta di sempre: {v:.2f} (prima {b:.2f}).",
}


def compare_insights(cmp: dict) -> list[str]:
    """Frasi sul confronto con le partite precedenti della stessa persona."""
    out = []
    n = cmp.get("games_before", 0)
    d = cmp.get("delta", {})
    if "focus_mean" in d and n >= 2:
        v = d["focus_mean"]
        word = "uguale" if abs(v) < 0.03 else ("più alta" if v > 0 else "più bassa")
        out.append(f"Rispetto alla tua media su {n} partite la concentrazione è {word} ({v:+.2f}).")
    if "focus_speed_corr" in d and n >= 2 and abs(d["focus_speed_corr"]) >= 0.1:
        out.append("La macchinina ti ha seguito " + ("meglio" if d["focus_speed_corr"] > 0 else "peggio") +
                   f" del solito (correlazione {d['focus_speed_corr']:+.2f}).")
    if "focus_speed_corr" in d and n >= 3 and d["focus_speed_corr"] <= -0.2:
        out.append("Il controllo è sceso parecchio rispetto al solito: conviene ricalibrare (scheda Calibrazione, "
                   "anche solo la rapida).")
    for r in cmp.get("records", []):
        if r["what"] in _RECORD_TXT and r.get("before") is not None:
            out.append(_RECORD_TXT[r["what"]].format(v=r["value"], b=r["before"]))
    return out
