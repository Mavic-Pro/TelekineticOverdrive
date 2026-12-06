"""Cruscotto web facoltativo (``telekinetic ollie play --web``): da aprire sul PC o sul telefono mentre si gioca.

Solo libreria standard: un piccolo server HTTP su asyncio, con lo stato in diretta via Server-Sent Events.
Mostra per ogni giocatore velocità, direzione, concentrazione, calma, battito, agitazione, batteria e percorso;
ha i pulsanti per fermare tutti, mirare e fare la gara, e i link a report, storico e classifiche.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import report

# tasti che si possono mandare dalla pagina (gli stessi della tastiera)
ALLOWED_KEYS = set(" abc12zx")


class WebDashboard:
    def __init__(self, cfg, host: str = "0.0.0.0", port: int = 8077) -> None:
        self.cfg, self.host, self.port = cfg, host, port
        self.state: dict = {}
        self.keys: list[str] = []
        self.server: asyncio.base_events.Server | None = None

    # ---------------------------------------------------------------- stato dal ciclo di guida
    def update(self, stations, race: dict) -> None:
        now = time.monotonic()
        t = None
        if race.get("t0"):
            t = round(now - race["t0"], 2)
        players = []
        for s in stations:
            f, p, o = s.features, s.pilot, s.pilot.ollie
            calib = None
            if s.calib and s.calib.current:
                key, title, instr, dur = s.calib.current
                left = max(0.0, dur - (now - (s.calib.phase_started or now)))
                calib = {"title": title, "instructions": instr, "left": round(left), "quick": getattr(s.calib, "quick", False)}
            log = s.log
            players.append({
                "i": s.index, "name": s.player.name, "speed": round(p.speed, 3), "heading": round(p.heading),
                "focus": f.focus if f else None, "relax": f.relax if f else None, "hr": f.hr if f else None,
                "agitation": round(p.agitation.value, 3), "paused": p.paused, "aiming": p.aiming,
                "message": p.message if p.message_t > 0 else s.calib_note, "calib": calib,
                "muse": "simulatore" if s.is_sim else f"{getattr(s.source, 'model', 'Muse')} · {s.source.status}",
                "ollie": (o.status if o else "nessuno"), "battery": getattr(o, "battery", None) if o else None,
                "finish": s.finish, "level": getattr(s, "level", None),
                "path": log.path[-600:] if log else [], "distance": round(log.distance, 1) if log else 0,
                "path_source": log.path_source if log else "stima",
            })
        game = race.get("game")
        g = None
        if game is not None:
            g = {"key": game.key, "title": game.title, "started": game.started is not None, "done": game.done,
                 "winner": game.winner, "summary": game.summary_text(stations) if game.done else "",
                 "live": [game.live(s, now) for s in stations] if game.started is not None else []}
        self.state = {"t": t, "players": players, "race": bool(race.get("t0")), "game": g}

    def read_keys(self) -> list[str]:
        k, self.keys = self.keys, []
        return k

    # ---------------------------------------------------------------- server
    async def start(self) -> None:
        self.server = await asyncio.start_server(self._client, self.host, self.port)

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            try:
                await asyncio.wait_for(self.server.wait_closed(), 1)
            except asyncio.TimeoutError:
                pass

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = (await reader.readline()).decode("latin-1").strip()
            while (await reader.readline()) not in (b"\r\n", b"\n", b""):
                pass
            parts = line.split(" ")
            if len(parts) < 2:
                return
            method, url = parts[0], urlparse(parts[1])
            path = unquote(url.path)
            if path == "/stato":
                await self._sse(writer)
                return
            if path == "/tasto" and method == "POST":
                k = parse_qs(url.query).get("k", [""])[0]
                if k in ALLOWED_KEYS and len(k) == 1:
                    self.keys.append(k)
                await self._send(writer, 204, b"", "text/plain")
                return
            root = Path(self.cfg.sessions_dir)
            if path == "/":
                await self._send(writer, 200, PAGE.encode(), "text/html; charset=utf-8")
            elif path == "/classifica":
                await self._send(writer, 200, report.leaderboard_html(root, self.cfg.levels_file).encode(), "text/html; charset=utf-8")
            elif path.startswith("/storico/"):
                name = path[len("/storico/"):]
                reps = report.person_reports(root, name)
                body = report.history_html(name, reps).replace('href="', 'href="/sessioni/') if reps else f"Nessuna partita di {name}."
                await self._send(writer, 200, body.encode(), "text/html; charset=utf-8")
            elif path == "/giocatori":
                await self._send(writer, 200, json.dumps(report.people(root)).encode(), "application/json")
            elif path.startswith("/sessioni/"):
                f = (root / path[len("/sessioni/"):]).resolve()
                if root.resolve() not in f.parents or not f.is_file():
                    await self._send(writer, 404, b"non trovato", "text/plain")
                else:
                    await self._send(writer, 200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            else:
                await self._send(writer, 404, b"non trovato", "text/plain")
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def _send(self, writer, code: int, body: bytes, ctype: str) -> None:
        reason = {200: "OK", 204: "No Content", 404: "Not Found"}.get(code, "OK")
        writer.write(f"HTTP/1.1 {code} {reason}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                     "Cache-Control: no-store\r\nConnection: close\r\n\r\n".encode() + body)
        await writer.drain()

    async def _sse(self, writer) -> None:
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-store\r\nConnection: keep-alive\r\n\r\n")
        while True:
            writer.write(f"data: {json.dumps(self.state, ensure_ascii=False)}\n\n".encode())
            await writer.drain()
            await asyncio.sleep(0.25)


PAGE = r"""<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Telekinetic Ollie · in diretta</title>
<style>
body{margin:0;background:#0d1116;color:#eef2f5;font:16px/1.45 system-ui,'Segoe UI',Roboto,sans-serif}
header{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:14px 18px;border-bottom:1px solid #253040}
h1{font-size:22px;margin:0 auto 0 0}h1 b{color:#2dd4bf}
a,button{font:inherit}a{color:#2dd4bf}
.btn{background:#151b22;color:#eef2f5;border:1px solid #253040;border-radius:10px;padding:9px 14px;cursor:pointer}
.btn.stop{background:#ef4444;border-color:#ef4444;font-weight:700}
main{display:grid;gap:14px;padding:14px;grid-template-columns:repeat(auto-fit,minmax(340px,1fr))}
.card{background:#151b22;border:1px solid #253040;border-top:5px solid var(--c);border-radius:16px;padding:14px;display:grid;gap:10px}
.card h2{margin:0;font-size:22px;display:flex;justify-content:space-between;align-items:baseline}.card h2 small{color:#93a1b0;font-size:13px;font-weight:400}
.big{font-size:56px;font-weight:800;line-height:1;font-variant-numeric:tabular-nums}.big small{font-size:16px;color:#93a1b0;margin-left:4px}
.row{display:grid;grid-template-columns:110px 1fr 44px;gap:8px;align-items:center;color:#93a1b0;font-size:14px}
.bar{height:10px;border-radius:5px;background:#253040;overflow:hidden}.bar i{display:block;height:100%;background:var(--c);width:0}
.msg{min-height:1.4em;font-weight:600}.meta{color:#93a1b0;font-size:13px}
canvas{width:100%;height:220px;background:#0f141a;border-radius:10px}
.race{font-size:42px;font-weight:800;text-align:center;font-variant-numeric:tabular-nums}
.btns{display:flex;flex-wrap:wrap;gap:8px}
</style></head><body>
<header><h1>Telekinetic <b>Ollie</b> · in diretta</h1>
<button class="btn stop" onclick="key(' ')">Ferma / riparti tutti</button>
<button class="btn" onclick="key('c')">Gara: via!</button>
<a class="btn" href="/classifica" target="_blank">Classifiche</a><span id="ppl"></span></header>
<p class="race" id="race"></p>
<main id="cards"></main>
<script>
const COL = ['#2dd4bf', '#fbbf24'], AIM = ['a', 'b'], FIN = ['z', 'x'], CAL = ['1', '2'];
const key = (k) => fetch('/tasto?k=' + encodeURIComponent(k), { method: 'POST' });
const cards = {};
function card(p) {
  const el = document.createElement('article'); el.className = 'card'; el.style.setProperty('--c', COL[p.i]);
  el.innerHTML = `<h2><span class="n"></span><small class="st"></small></h2>
  <div class="big"><span class="sp">0</span><small>%</small> <small class="hd"></small></div>
  <div class="row"><span>Concentrazione</span><span class="bar"><i class="f"></i></span><span class="fv"></span></div>
  <div class="row"><span>Calma</span><span class="bar"><i class="r"></i></span><span class="rv"></span></div>
  <div class="row"><span>Agitazione</span><span class="bar"><i class="a" style="background:#fbbf24"></i></span><span class="av"></span></div>
  <p class="msg"></p><canvas></canvas><p class="meta dist"></p><p class="meta dev"></p>
  <div class="btns"><button class="btn" onclick="key('${AIM[p.i]}')">Mira</button><button class="btn" onclick="key('${FIN[p.i]}')">Arrivato</button>
  <button class="btn" onclick="key('${CAL[p.i]}')">Ricalibra</button><a class="btn" target="_blank" href="/storico/${encodeURIComponent(p.name)}">Storico</a></div>`;
  document.getElementById('cards').appendChild(el); return el;
}
function drawPath(c, pts, col) {
  const r = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight; c.width = w * r; c.height = h * r;
  const x = c.getContext('2d'); x.scale(r, r); x.clearRect(0, 0, w, h);
  if (!pts || pts.length < 2) return;
  const xs = pts.map((p) => p[0]).concat(0), ys = pts.map((p) => p[1]).concat(0);
  const span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 50), k = (Math.min(w, h) - 24) / span;
  const ox = w / 2 - (Math.min(...xs) + Math.max(...xs)) / 2 * k, oy = h / 2 + (Math.min(...ys) + Math.max(...ys)) / 2 * k;
  x.strokeStyle = col; x.lineWidth = 2.5; x.beginPath();
  pts.forEach((p, i) => (i ? x.lineTo : x.moveTo).call(x, ox + p[0] * k, oy - p[1] * k)); x.stroke();
  const e = pts.at(-1); x.fillStyle = col; x.beginPath(); x.arc(ox + e[0] * k, oy - e[1] * k, 6, 0, 7); x.fill();
}
let lastPath = 0;
new EventSource('/stato').onmessage = (ev) => {
  const s = JSON.parse(ev.data);
  document.getElementById('race').textContent = s.t == null ? '' : s.t < 0 ? Math.ceil(-s.t) : 'Gara ' + s.t.toFixed(1) + ' s';
  const doPath = performance.now() - lastPath > 400; if (doPath) lastPath = performance.now();
  for (const p of s.players) {
    const el = cards[p.i] ||= card(p), q = (c) => el.querySelector(c);
    q('.n').textContent = p.name + (p.level ? ' · livello ' + p.level : '');
    q('.st').textContent = p.aiming ? 'MIRA' : p.paused ? 'PAUSA' : p.hr ? '♥ ' + Math.round(p.hr) : '';
    q('.sp').textContent = Math.round(p.speed * 100); q('.hd').textContent = p.heading + '°';
    for (const [c, v] of [['f', p.focus], ['r', p.relax], ['a', p.agitation]]) { q('.' + c).style.width = Math.round((v || 0) * 100) + '%'; q('.' + c + 'v').textContent = v == null ? '–' : v.toFixed(2); }
    q('.msg').textContent = p.calib ? `${p.calib.quick ? 'Calibrazione rapida' : 'Calibrazione'}: ${p.calib.title} · ${p.calib.instructions} (${p.calib.left} s)` : (p.finish != null ? `Arrivato in ${p.finish.toFixed(2)} s` : p.message || '');
    q('.dist').textContent = `Strada percorsa ${p.distance.toFixed(1)} m` + (p.path_source === 'stima' ? ' (stimata)' : '');
    q('.dev').textContent = `Fascia: ${p.muse} · Ollie: ${p.ollie}` + (p.battery ? ` · batteria ${p.battery.volts.toFixed(2)} V (${p.battery.state})` : '');
    if (doPath) drawPath(q('canvas'), p.path, COL[p.i]);
  }
};
fetch('/giocatori').then((r) => r.json()).then((ppl) => {
  document.getElementById('ppl').innerHTML = Object.keys(ppl).map((n) => `<a class="btn" target="_blank" href="/storico/${encodeURIComponent(n)}">${n}</a>`).join(' ');
});
</script></body></html>"""
