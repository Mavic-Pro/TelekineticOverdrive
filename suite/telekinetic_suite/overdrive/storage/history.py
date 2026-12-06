"""Storico per persona: un riassunto piccolo per ogni sessione (summary.json) e le statistiche di una persona.

Il report completo (report.json) può pesare qualche MB per via degli spettrogrammi; lo storico legge solo
i riassunti, così la pagina resta veloce anche dopo centinaia di partite.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .profiles import slugify

SUMMARY_FILE = "summary.json"


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def make_summary(rep: dict) -> dict:
    """Riassunto di una sessione a partire dal report."""
    meta, s = rep.get("meta", {}), rep.get("summary", {})
    laps = rep.get("laps") or []
    times = [l["time"] for l in laps if l.get("time")]
    score = meta.get("score") or {}
    return {
        "id": meta.get("id"), "kind": rep.get("kind"), "mode": meta.get("mode"), "mode_title": meta.get("mode_title"),
        "profile": meta.get("profile_name") or meta.get("profile"), "started": meta.get("started"),
        "duration_s": meta.get("duration_s"), "reason": meta.get("reason"), "score": score,
        "laps": len(times), "best_lap": min(times) if times else None, "avg_lap": round(sum(times) / len(times), 3) if times else None,
        "focus_mean": s.get("focus_mean"), "relax_mean": s.get("relax_mean"),
        "focus_high_pct": s.get("focus_high_pct"), "relax_high_pct": s.get("relax_high_pct"),
        "focus_streak_s": s.get("focus_streak_s"), "relax_streak_s": s.get("relax_streak_s"),
        "hr_mean": s.get("hr_mean"), "hr_min": s.get("hr_min"), "hr_max": s.get("hr_max"), "rmssd_mean": s.get("rmssd_mean"),
        "signal_good_pct": s.get("signal_good_pct"), "focus_speed_corr": s.get("focus_speed_corr"),
        "speed_mean": s.get("speed_mean"), "events": s.get("events", {}),
        "simulated": (meta.get("simulated") or {}).get("muse", False),
    }


def write_summary(sdir: Path, rep: dict) -> dict:
    summ = make_summary(rep)
    (Path(sdir) / SUMMARY_FILE).write_text(json.dumps(summ, ensure_ascii=False), encoding="utf-8")
    return summ


def load_summary(sdir: Path) -> dict | None:
    sdir = Path(sdir)
    p = sdir / SUMMARY_FILE
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    rp = sdir / "report.json"
    if rp.exists():   # sessioni vecchie, prima dello storico: il riassunto si crea la prima volta
        try:
            return write_summary(sdir, json.loads(rp.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            return None
    return None


def person_sessions(data_path: Path, name: str, kind: str | None = "game") -> list[dict]:
    """Riassunti delle sessioni di una persona, dalla più vecchia alla più recente."""
    root = Path(data_path) / "sessions"
    slug = slugify(name)
    out = []
    if not root.exists():
        return out
    for d in sorted(root.iterdir()):
        mp = d / "meta.json"
        if not mp.exists():
            continue
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        who = meta.get("profile_name") or meta.get("profile") or ""
        if slugify(who) != slug or (kind and meta.get("kind") != kind):
            continue
        s = load_summary(d)
        if s:
            s["id"] = d.name
            out.append(s)
    return out


def stats(sessions: list[dict]) -> dict:
    """Totali, medie e record di una lista di riassunti."""
    def vals(k):
        return [v for v in (_num(s.get(k)) for s in sessions) if v is not None]

    def avg(k):
        v = vals(k)
        return round(sum(v) / len(v), 3) if v else None

    laps = vals("best_lap")
    tt = [(_num((s.get("score") or {}).get("total_time")), s) for s in sessions
          if s.get("mode") == "time_trial" and (s.get("score") or {}).get("laps") == (s.get("score") or {}).get("target_laps")]
    tt = [x for x in tt if x[0]]
    by_mode: dict[str, int] = {}
    for s in sessions:
        by_mode[s.get("mode_title") or s.get("mode") or "?"] = by_mode.get(s.get("mode_title") or s.get("mode") or "?", 0) + 1
    duel = [s for s in sessions if s.get("mode") == "duel"]
    return {
        "games": len(sessions), "time_s": round(sum(vals("duration_s")), 1), "laps": int(sum(vals("laps"))),
        "focus_mean": avg("focus_mean"), "relax_mean": avg("relax_mean"), "control": avg("focus_speed_corr"),
        "signal_good_pct": avg("signal_good_pct"),
        "best_lap": min(laps) if laps else None,
        "best_time_trial": min(x[0] for x in tt) if tt else None,
        "best_focus_mean": max(vals("focus_mean"), default=None),
        "best_focus_streak_s": max(vals("focus_streak_s"), default=None),
        "best_zen": max((_num((s.get("score") or {}).get("zen_percent")) or 0 for s in sessions if s.get("mode") == "zen"), default=None),
        "duel_wins": sum(1 for s in duel if (s.get("score") or {}).get("winner") == "tu"), "duels": len(duel),
        "by_mode": by_mode, "first": sessions[0]["started"] if sessions else None, "last": sessions[-1]["started"] if sessions else None,
    }


def trend(sessions: list[dict], key: str, window: int = 5) -> str | None:
    """'su', 'giù' o 'stabile' confrontando le ultime `window` partite con le precedenti."""
    v = [x for x in (_num(s.get(key)) for s in sessions) if x is not None]
    if len(v) < window + 2:
        return None
    a, b = sum(v[:-window]) / len(v[:-window]), sum(v[-window:]) / window
    if abs(b - a) < 0.02 * max(abs(a), 1e-6) + (0.02 if key.endswith("_mean") else 0):
        return "stabile"
    return "su" if b > a else "giù"


def person_history(data_path: Path, name: str) -> dict:
    sessions = person_sessions(data_path, name)
    return {"name": name, "stats": stats(sessions),
            "trends": {k: trend(sessions, k) for k in ("focus_mean", "relax_mean", "best_lap", "focus_speed_corr")},
            "sessions": sessions}


def compare(previous: list[dict], current: dict) -> dict | None:
    """Confronto di una partita con le precedenti della stessa persona."""
    if not previous:
        return None
    st = stats(previous)
    out = {"games_before": len(previous), "avg": {}, "delta": {}, "records": []}
    for k in ("focus_mean", "relax_mean", "focus_speed_corr", "hr_mean", "signal_good_pct"):
        vals = [x for x in (_num(s.get(k)) for s in previous) if x is not None]
        if vals and _num(current.get(k)) is not None:
            a = sum(vals) / len(vals)
            out["avg"][k] = round(a, 3)
            out["delta"][k] = round(current[k] - a, 3)
    if current.get("best_lap") and st["best_lap"] and current["best_lap"] < st["best_lap"]:
        out["records"].append({"what": "best_lap", "value": current["best_lap"], "before": st["best_lap"]})
    if current.get("focus_streak_s") and st["best_focus_streak_s"] and current["focus_streak_s"] > st["best_focus_streak_s"]:
        out["records"].append({"what": "focus_streak_s", "value": current["focus_streak_s"], "before": st["best_focus_streak_s"]})
    if current.get("focus_mean") and st["best_focus_mean"] and current["focus_mean"] > st["best_focus_mean"]:
        out["records"].append({"what": "focus_mean", "value": current["focus_mean"], "before": st["best_focus_mean"]})
    tt = _num((current.get("score") or {}).get("total_time"))
    if current.get("mode") == "time_trial" and tt and st["best_time_trial"] and tt < st["best_time_trial"]:
        out["records"].append({"what": "time_trial", "value": tt, "before": st["best_time_trial"]})
    return out
